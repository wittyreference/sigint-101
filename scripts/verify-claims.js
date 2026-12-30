#!/usr/bin/env node
// ABOUTME: Independent claim verifier — checks mechanically-falsifiable claims in an artifact against the repo.
// ABOUTME: Emits knowledge_miss for claims that diverge from code; the discipline-free verifier core (P6d).

// The "double/triple check" defeats the self-policing trap by being a SEPARATE
// checker, not the author re-reading their own work. This script handles the
// MECHANICALLY-FALSIFIABLE subset of that idea — claims a script can verify
// without judgment:
//   • file-reference claims: a backtick path `foo/bar.js` that should exist
//   • recorded measurements (--measurements): a fenced ```measurement block
//     (claim / command / output) whose read-only command the harness re-runs
//   • recorded sources (--urls): a fenced ```source block (url / quote / access)
//     whose page the harness opens and greps for the quote
// Claims needing semantic judgment (does this design actually hold?) are NOT
// handled here — those need a real model. Divergences this script finds are
// emitted as knowledge_miss events (--emit); nothing here pretends a regex
// understood the prose.
//
// Why this subset matters: the canonical failure of this very project — the
// "knowledge_miss=3" claim that drove an early plan and was wrong — was a
// NUMERIC claim an agent estimated instead of measuring. A recorded measurement
// makes the harness output the number of record at the artifact's exit point
// (a plan file, a review report), before an estimate cascades.
//
// Usage: node scripts/verify-claims.js <artifact-path> [--mode report|plan] [--emit] [--json] [--measurements] [--urls] [--url-only]
//                                      [--fixture-host=<name>.test=<ip>]...
//   --mode report  (default) present-tense artifact (review/harness-review): a
//                  missing referenced file is a real divergence (CORRECTED).
//   --mode plan    forward-looking artifact: missing files are future work
//                  (QUALIFIED, informational) — a plan legitimately references
//                  files it will create, so these are NOT flagged as errors.
//   --measurements re-execute each ```measurement block: VERIFIED when the harness
//                  output matches the recorded output; CORRECTED when it differs —
//                  the block's output is rewritten in place and the nearest ###
//                  heading above it is prefixed "[CORRECTED: agent said X, harness
//                  got Y]"; SKIPPED when the command is outside the read-only
//                  allowlist (never run). Also prints "UNMEASURED numeric claims: N"
//                  — aggregate numbers ("29 commands", "40%") in finding sections
//                  that carry no measurement block.
//   --urls         open each ```source block with curl: RESOLVES / GATED / BROKEN,
//                  and for a page that resolves, QUOTE-FOUND / QUOTE-NOT-FOUND for
//                  the recorded verbatim quote (tags stripped, whitespace folded);
//                  PDF-UNCHECKED for a PDF, whose text is not searched. Only http and
//                  https are fetched, redirects are followed one hop at a time (at most
//                  5), and a hop to a loopback, private, link-local, tailnet (100.64/10),
//                  single-label or .local host, or to a host that is not a DNS name, is
//                  never made: REFUSED.
//   --url-only     open every http(s) link in the artifact (bare, markdown or in a
//                  source block) once, in order of first appearance, for reachability
//                  only: no quote check. Implies --urls.
//   --fixture-host=<name>.test=<ip>  resolve a test fixture's .test name to this
//                  address instead of asking DNS; a fixture's loopback address passes
//                  the guard. Repeatable; the run prints the map it used.
//   --emit  emit a knowledge_miss event per CORRECTED file reference or
//           measurement, and per BROKEN / QUOTE-NOT-FOUND source (report mode)
//   --json  machine-readable output
//
// The mode distinction is load-bearing: running this on a plan in `report` mode
// floods false positives on every forward-reference; running on a review report
// in `plan` mode misses real "the fix is in file X" lies. Pick the mode that
// matches the artifact's tense.

const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const net = require('node:net');
const { execSync, execFileSync } = require('node:child_process');

const REPO_ROOT = execSync('git rev-parse --show-toplevel', { encoding: 'utf8' }).trim();
const args = process.argv.slice(2);
const artifactPath = args.find((a) => !a.startsWith('--'));
const EMIT = args.includes('--emit');
const JSON_OUT = args.includes('--json');
const modeIdx = args.indexOf('--mode');
const MODE = modeIdx >= 0 ? args[modeIdx + 1] : 'report';
const MEASURE = args.includes('--measurements');
const URL_ONLY = args.includes('--url-only');
const URLS = args.includes('--urls') || URL_ONLY;
// A fixture name must end in .test, a name reserved for testing that no public resolver answers (RFC 6761),
// so the map can never stand in for a real host's DNS.
const FIXTURE_HOSTS = new Map();
for (const a of args.filter((x) => x.startsWith('--fixture-host'))) {
  const fm = a.match(/^--fixture-host=((?:[a-z0-9-]+\.)+test)=([0-9a-f.:]+)$/i);
  if (!fm || !net.isIP(fm[2])) {
    console.error(`verify-claims: --fixture-host takes <name>.test=<ip address>, got: ${a}`);
    process.exit(2);
  }
  const name = fm[1].toLowerCase();
  FIXTURE_HOSTS.set(name, [...(FIXTURE_HOSTS.get(name) || []), fm[2]]);
}

if (!artifactPath || !fs.existsSync(artifactPath)) {
  console.error(`verify-claims: artifact not found: ${artifactPath || '(none given)'}`);
  process.exit(2);
}

const text = fs.readFileSync(artifactPath, 'utf8');
const findings = [];

// ── File-reference claims: backtick-quoted repo-relative paths that look like
// files (have a known code/doc extension). A claim that file X exists is FALSE
// if X is absent from the repo. Skips obvious non-repo tokens (urls, globs).
const FILE_RE = /`([A-Za-z0-9_./-]+\.(?:js|ts|tsx|sh|json|md|py|yaml|yml))`/g;
const seen = new Set();
let m;
while ((m = FILE_RE.exec(text)) !== null) {
  const ref = m[1];
  if (seen.has(ref)) continue;
  seen.add(ref);
  if (ref.includes('*') || ref.startsWith('http')) continue;
  // A bare filename (no slash) is ambiguous (could live anywhere) — only verify
  // path-qualified refs, and resolve them relative to repo root.
  if (!ref.includes('/')) continue;
  const abs = path.join(REPO_ROOT, ref);
  // Existence = present on disk at the claimed path, OR git-tracked, OR the
  // basename exists somewhere tracked (the path was abbreviated — e.g. `dist/
  // serve.js` for agents/.../dist/serve.js). The basename fallback avoids
  // false positives on legitimately-abbreviated references.
  let exists = fs.existsSync(abs);
  if (!exists) {
    try {
      execFileSync('git', ['ls-files', '--error-unmatch', ref], { cwd: REPO_ROOT, stdio: 'ignore' });
      exists = true;
    } catch { /* not tracked at that exact path */ }
  }
  if (!exists) {
    try {
      const hits = execSync(`git ls-files "*/${path.basename(ref)}" 2>/dev/null | head -1`, { cwd: REPO_ROOT, encoding: 'utf8' }).trim();
      if (hits) exists = true;
    } catch { /* no basename match */ }
  }
  if (!exists) {
    // plan mode: forward-references to not-yet-built files are expected →
    // QUALIFIED (informational). report mode: a present-tense claim that file X
    // exists, when it doesn't, is a real divergence → CORRECTED.
    findings.push({
      kind: 'file-reference',
      claim: ref,
      verdict: MODE === 'plan' ? 'QUALIFIED' : 'CORRECTED',
      detail: MODE === 'plan'
        ? 'referenced file not present yet (future work — plan mode)'
        : 'referenced file does not exist in the repo',
    });
  }
}

// Only CORRECTED findings are real divergences; QUALIFIED are informational.
const divergentFindings = findings.filter((f) => f.verdict === 'CORRECTED');

// ── Emit helper ── (deterministic divergences become knowledge_miss events)
const emitHook = path.join(REPO_ROOT, '.claude', 'hooks', '_emit-event.sh');
function emitMiss(description, resolution) {
  const payload = JSON.stringify({ description, category: 'stale', resolution, phase: 'claim-verifier', source: 'verify-claims' });
  try {
    execFileSync('bash', ['-c', `. "${emitHook}" && emit_event "knowledge_miss" '${payload.replace(/'/g, "'\\''")}'`],
      { cwd: REPO_ROOT, stdio: 'ignore' });
  } catch { /* emit is best-effort */ }
}

// ── Measurement re-execution (--measurements) ──
// An agent that asserts an aggregate about the repo records it as a fenced block:
//   ```measurement
//   claim: 29 command files
//   command: ls .claude/commands/*.md | wc -l
//   output: 29
//   ```
// The harness re-runs the command and its output becomes the number of record.
// Only read-only commands run: every pipeline segment's first token must be in
// the allowlist, with no chaining, substitution, or output redirection. Anything
// else is SKIPPED and never executed.
const READ_ONLY_FIRST_TOKENS = new Set(['wc', 'grep', 'ls', 'find', 'git', 'stat', 'du', 'jq', 'cat', 'head', 'tail', 'sed', 'sort', 'uniq', 'tr', 'cut']);
const GIT_READ_ONLY = new Set(['ls-files', 'log', 'rev-parse', 'diff', 'show', 'grep', 'status', 'blame']);
// sed is admitted only as `sed -n <print-script> <files>`: a line-range or /regex/ address followed by p.
// -i, -e, -f, and the w / W / e script commands are write or execution paths and are SKIPPED.
const SED_PRINT_SCRIPT = /^["']?(?:[0-9,;$+~ ]*p|\/(?:[^\/\\]|\\.)*\/p)["']?$/;
function isReadOnlyCommand(cmd) {
  const stripped = String(cmd || '').replace(/2>&1|2>\/dev\/null/g, '');
  if (!stripped.trim() || /[;&`\n>]|\$\(|<\(|\|\|/.test(stripped)) return false;
  return stripped.split('|').every((segment) => {
    const tokens = segment.trim().split(/\s+/);
    const first = tokens[0];
    const rest = tokens.slice(1);
    if (!READ_ONLY_FIRST_TOKENS.has(first)) return false;
    // Flag-level write paths on otherwise read-only tools.
    if (rest.some((t) => /^--output|^--in-place|^--open-files-in-pager/.test(t))) return false;
    if (first === 'git' && (!GIT_READ_ONLY.has(rest[0]) || rest.some((t) => t.startsWith('-O')))) return false;
    if (first === 'sed' && (rest[0] !== '-n' || !rest[1] || !SED_PRINT_SCRIPT.test(rest[1]) || rest.slice(2).some((t) => t.startsWith('-')))) return false;
    if (first === 'sort' && rest.some((t) => /^-[a-zA-Z]*o/.test(t))) return false;
    if (first === 'uniq' && rest.filter((t) => !t.startsWith('-')).length > 1) return false;
    if (first === 'find' && /-(delete|exec|execdir|ok|okdir|fprint\w*|fls)\b/.test(segment)) return false;
    if (first === 'tail' && rest.some((t) => /^-[a-zA-Z]*[fF]|^--follow/.test(t))) return false;
    return true;
  });
}
function normalizeOutput(value) {
  return String(value || '').replace(/\r/g, '').split('\n').map((l) => l.trim().replace(/\s+/g, ' ')).filter((l) => l.length).join('\n');
}
function runReadOnly(cmd) {
  try {
    return normalizeOutput(execSync(cmd, { cwd: REPO_ROOT, shell: '/bin/bash', encoding: 'utf8', timeout: 10000, stdio: ['ignore', 'pipe', 'ignore'] }));
  } catch (e) {
    // A non-zero exit (grep -c with no match, for one) still produced the output that matters.
    return normalizeOutput(e && e.stdout ? e.stdout : '');
  }
}
const MEASURE_RE = /```measurement\n([\s\S]*?)```/g;
const UNMEASURED_RE = /\b\d+(?:\s*%|\s+(?:hooks?|commands?|skills?|rules?|files?|tests?|scripts?|lines?|tokens?|KB|MB)\b)/gi;
let measurement = null;
if (MEASURE) {
  const items = [];
  const edits = []; // { start, end, replacement } against the original text, applied back to front
  let mm;
  while ((mm = MEASURE_RE.exec(text)) !== null) {
    const body = mm[1];
    const claim = (body.match(/^claim:\s*(.*)$/m) || [null, ''])[1].trim();
    const command = (body.match(/^command:\s*(.*)$/m) || [null, ''])[1].trim();
    const outIdx = body.search(/^output:/m);
    const recorded = outIdx >= 0 ? normalizeOutput(body.slice(outIdx).replace(/^output:\s*/, '')) : '';
    if (!command) { items.push({ status: 'SKIPPED', claim, command: '(none)', recorded, reason: 'malformed block (no command line)' }); continue; }
    if (!isReadOnlyCommand(command)) { items.push({ status: 'SKIPPED', claim, command, recorded, reason: 'outside the read-only allowlist, not run' }); continue; }
    const actual = runReadOnly(command);
    if (actual === recorded) { items.push({ status: 'VERIFIED', claim, command, recorded }); continue; }
    items.push({ status: 'CORRECTED', claim, command, recorded, actual });
    // The harness number becomes the number of record: rewrite the block's output in place and
    // prefix the nearest ### heading above the block so the correction is visible in the finding.
    const fenceLen = '```measurement\n'.length;
    const closeAt = mm.index + mm[0].length - 3;
    const outputStart = outIdx >= 0 ? mm.index + fenceLen + outIdx : closeAt;
    edits.push({ start: outputStart, end: closeAt, replacement: 'output: ' + actual + '\n' });
    const headingIdx = text.lastIndexOf('\n### ', mm.index);
    const at = headingIdx >= 0 ? headingIdx + '\n### '.length : (text.startsWith('### ') ? '### '.length : -1);
    if (at >= 0) {
      const said = (recorded.split('\n')[0] || '(empty)').slice(0, 40);
      const got = (actual.split('\n')[0] || '(empty)').slice(0, 40);
      edits.push({ start: at, end: at, replacement: `[CORRECTED: agent said ${said}, harness got ${got}] ` });
    }
  }
  // UNMEASURED: aggregate numbers in finding sections that carry no measurement block. This is the
  // base-rate instrument for the required-field decision; it drops nothing.
  let unmeasured = 0;
  for (const section of text.split(/^(?=### )/m)) {
    // A section is measured only when at least one of its blocks carries a command; a claim-only block does not count.
    const measured = [...section.matchAll(/```measurement\n([\s\S]*?)```/g)].some((b) => /^command:\s*\S/m.test(b[1]));
    if (measured) continue;
    const hits = (section.match(UNMEASURED_RE) || []).length;
    unmeasured += hits > 0 ? hits : (/\[UNMEASURED\]/.test(section) ? 1 : 0);
  }
  if (edits.length) {
    let rewritten = text;
    for (const e of edits.sort((a, b) => b.start - a.start)) rewritten = rewritten.slice(0, e.start) + e.replacement + rewritten.slice(e.end);
    fs.writeFileSync(artifactPath, rewritten);
  }
  measurement = {
    verified: items.filter((i) => i.status === 'VERIFIED').length,
    corrected: items.filter((i) => i.status === 'CORRECTED').length,
    skipped: items.filter((i) => i.status === 'SKIPPED').length,
    unmeasured,
    items,
  };
}

// ── Source check (--urls) ──
// A research artifact records each source as a fenced block:
//   ```source
//   url: https://example.com/page
//   quote: verbatim words from the page that support the claim
//   access: opened-and-matched | confirmed-via-mirror | gated | not-found
//   ```
// curl opens the URL (through the environment's proxy settings): RESOLVES /
// GATED (auth, rate limit, challenge page, and server errors — a 5xx page may
// still exist, so it is not called BROKEN) / BROKEN (not found, gone,
// unreachable, more than 5 redirects) / REFUSED (see the guard below). For a
// page that resolves, the quote is searched in the tag-stripped,
// whitespace-folded, case-folded text; a PDF is PDF-UNCHECKED, since its text
// sits in compressed streams and a byte search would report a false miss.
//
// The guard: the URLs come from the artifact, which a vendor model may have
// written, and the fetch runs on the reviewer's own machine. So curl fetches
// only http and https (no file://, and .curlrc is not read), follows no
// redirect itself, and before every hop the host is resolved and refused when
// it is a single-label, .local or .localhost name, or when any of its addresses
// is loopback, private (RFC 1918, IPv6 unique local), link-local or in
// 100.64/10 (the tailnet range). curl then connects only to the addresses
// that were checked (--resolve), so a second DNS answer cannot differ, and its
// reported remote address is compared with them. A proxy named in the
// environment resolves the name itself, so on a proxied hop the pin and the
// comparison do not apply.
//
// A host that is not a DNS name (letters, digits and hyphens in dot-separated
// labels, none starting with a hyphen) is refused before any lookup, and the
// resolver child gets the host in its environment, never on its command line,
// so a host shaped like a node option (--eval=...) is never read as one.
//
// What the output carries, since later stages and other seats read it: no
// address the resolver answered and none curl connected to. A refusal names
// the kind of address ("resolves to a private address (RFC 1918)"), not the
// address. The only IP literals in the output are the ones the artifact or a
// redirect wrote into a URL (url, final_url, and the reason for that hop) and
// the fixture_hosts map a test run passes, so a caller that stages the output
// for other seats has no field to strip for the resolver's sake.
//
// Untested: the refusal when curl's remote address is not one of the pinned
// ones. With --resolve set, curl reports a pinned address, so the suite cannot
// reach that branch without a stand-in for curl.
const SOURCE_RE = /```source\n([\s\S]*?)```/g;
function stripHtml(html) {
  return String(html || '')
    .replace(/<script[\s\S]*?<\/script>/gi, ' ').replace(/<style[\s\S]*?<\/style>/gi, ' ').replace(/<[^>]*>/g, ' ')
    .replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16))).replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(Number(n)))
    .replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&apos;/g, "'")
    .replace(/[\u2018\u2019]/g, "'").replace(/[\u201C\u201D]/g, '"')
    .replace(/\s+/g, ' ').trim().toLowerCase();
}
const LOOPBACK = 'a loopback address';
function ipv4Refusal(addr) {
  const [a, b] = addr.split('.').map(Number);
  if (a === 127) return LOOPBACK;
  if (a === 0) return 'in 0.0.0.0/8, which reaches this machine';
  if (a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168)) return 'a private address (RFC 1918)';
  if (a === 169 && b === 254) return 'a link-local address';
  if (a === 100 && b >= 64 && b <= 127) return 'in 100.64/10 (shared address space, the tailnet range)';
  return null;
}
// The eight 16-bit words of an IPv6 address, a trailing dotted IPv4 part and a zone id included.
function ipv6Words(addr) {
  let s = addr.toLowerCase().replace(/%.*$/, '');
  const dotted = s.match(/(\d+)\.(\d+)\.(\d+)\.(\d+)$/);
  if (dotted) {
    const o = dotted.slice(1).map(Number);
    s = s.slice(0, dotted.index) + ((o[0] << 8) | o[1]).toString(16) + ':' + ((o[2] << 8) | o[3]).toString(16);
  }
  const halves = s.split('::');
  const head = halves[0] ? halves[0].split(':') : [];
  const tail = halves.length > 1 && halves[1] ? halves[1].split(':') : [];
  const fill = halves.length > 1 ? Array(8 - head.length - tail.length).fill('0') : [];
  return [...head, ...fill, ...tail].map((w) => parseInt(w, 16));
}
function ipv6Refusal(addr) {
  const w = ipv6Words(addr);
  if (w.slice(0, 5).every((x) => x === 0) && w[5] === 0xffff) return ipv4Refusal(`${w[6] >> 8}.${w[6] & 255}.${w[7] >> 8}.${w[7] & 255}`);
  if (w.slice(0, 6).every((x) => x === 0)) return w[6] === 0 && w[7] === 1 ? LOOPBACK : 'an unspecified or IPv4-compatible address (::/96)';
  if ((w[0] & 0xffc0) === 0xfe80) return 'a link-local address';
  if ((w[0] & 0xfe00) === 0xfc00) return 'a private address (IPv6 unique local, fc00::/7, the tailnet range among them)';
  return null;
}
function addressRefusal(addr) {
  return net.isIPv4(addr) ? ipv4Refusal(addr) : ipv6Refusal(addr);
}
function sameAddress(a, b) {
  return net.isIPv6(a) && net.isIPv6(b) ? ipv6Words(a).join(':') === ipv6Words(b).join(':') : a === b;
}
// A DNS host name as the URL parser leaves it (lowercase, an IDN label already punycode): letters, digits and
// hyphens in dot-separated labels of at most 63 characters, none starting with a hyphen.
const DNS_NAME_RE = /^[a-z0-9][a-z0-9-]{0,62}(?:\.[a-z0-9][a-z0-9-]{0,62})*$/;
function hostRefusal(host) {
  if (host.length > 253 || !DNS_NAME_RE.test(host)) return `${host} is not a DNS host name`;
  if (!host.includes('.')) return `${host} is a single-label host`;
  if (host.endsWith('.local')) return `${host} is a .local host`;
  if (host.endsWith('.localhost')) return `${host} is a loopback name`;
  return null;
}
// dns.lookup is asynchronous; a child node process gives this synchronous script the same answer the OS
// resolver gives curl (all addresses, in the resolver's order). The host reaches the child as data, in its
// environment: an argument after -e can be read as a node option.
const RESOLVER = "require('node:dns').lookup(process.env.VERIFY_CLAIMS_HOST, { all: true, verbatim: true }, (e, a) => process.stdout.write(JSON.stringify(e ? [] : a.map((x) => x.address))))";
function resolveHost(host) {
  if (FIXTURE_HOSTS.has(host)) return FIXTURE_HOSTS.get(host);
  try {
    return JSON.parse(execFileSync(process.execPath, ['-e', RESOLVER],
      { env: { ...process.env, VERIFY_CLAIMS_HOST: host }, encoding: 'utf8', timeout: 10000, stdio: ['ignore', 'pipe', 'ignore'] }));
  } catch {
    return [];
  }
}
// One hop's guard: { refused } or { broken } with a reason, or what curl needs to make the hop.
function guardHop(rawUrl) {
  let u;
  try { u = new URL(rawUrl); } catch { return { broken: `not a URL: ${rawUrl}` }; }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') return { refused: `scheme ${u.protocol} is not http or https` };
  const host = u.hostname.replace(/^\[|\]$/g, '').replace(/\.$/, '').toLowerCase();
  const literal = net.isIP(host) !== 0;
  if (!literal) {
    const why = hostRefusal(host);
    if (why) return { refused: why };
  }
  const addresses = literal ? [host] : resolveHost(host);
  if (!addresses.length) return { broken: `${host} does not resolve` };
  const fixture = FIXTURE_HOSTS.has(host);
  for (const addr of addresses) {
    const why = addressRefusal(addr);
    if (!why || (fixture && why === LOOPBACK)) continue;
    // A resolved name's reason names the kind of address, never the address the resolver answered.
    return { refused: literal ? `${addr} is ${why}` : `${host} resolves to ${why.startsWith('in ') ? `an address ${why}` : why}` };
  }
  // The URL handed to curl is the parsed one, so curl and this guard read the same host (a trailing dot
  // dropped, so the --resolve entry matches it).
  if (!literal) u.hostname = host;
  return { url: u.href, host, port: u.port || (u.protocol === 'https:' ? '443' : '80'), literal, fixture, pinned: addresses };
}
const WRITE_OUT = '%{http_code}\\n%{redirect_url}\\n%{content_type}\\n%{remote_ip}\\n%{proxy_used}';
function curlHop(hop) {
  const tmp = path.join(os.tmpdir(), `verify-claims-${process.pid}-${Math.random().toString(36).slice(2)}`);
  // -q must come first: it keeps a .curlrc from adding options such as --location.
  const curlArgs = ['-q', '-sS', '-g', '--proto', '=http,https', '--proto-redir', '=http,https', '--max-redirs', '0',
    '--max-time', '20', '-o', tmp, '-w', WRITE_OUT];
  // Every checked address is pinned, so curl can still fall back from one to the next as it does with DNS.
  if (!hop.literal) curlArgs.push('--resolve', `${hop.host}:${hop.port}:${hop.pinned.map((a) => (net.isIPv6(a) ? `[${a}]` : a)).join(',')}`);
  if (hop.fixture) curlArgs.push('--noproxy', '*');
  curlArgs.push(hop.url);
  try {
    const [code, redirect, contentType, remoteIp, proxyUsed] = execFileSync('curl', curlArgs,
      { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).split('\n').map((v) => v.trim());
    const body = fs.existsSync(tmp) ? fs.readFileSync(tmp, 'utf8') : '';
    return { ok: true, code, redirect, contentType, remoteIp, proxyUsed, body };
  } catch {
    return { ok: false };
  } finally {
    try { fs.unlinkSync(tmp); } catch { /* nothing to remove */ }
  }
}
const MAX_REDIRECTS = 5;
function fetchUrl(url) {
  let current = url;
  for (let redirects = 0; ; redirects++) {
    const via = redirects ? `redirect to ${current}: ` : '';
    const hop = guardHop(current);
    if (hop.refused) return { ok: true, refused: true, reason: via + hop.refused };
    if (hop.broken) return { ok: false, reason: via + hop.broken };
    const res = curlHop(hop);
    if (!res.ok) return { ok: false, reason: via + 'no HTTP response' };
    if (res.proxyUsed === '0' && res.remoteIp && !hop.pinned.some((a) => sameAddress(a, res.remoteIp))) {
      return { ok: true, refused: true, reason: `${via}curl connected to an address that is not one of the checked ones` };
    }
    const code = parseInt(res.code, 10);
    if (code >= 300 && code < 400 && res.redirect) {
      if (redirects === MAX_REDIRECTS) return { ok: false, reason: `more than ${MAX_REDIRECTS} redirects` };
      current = res.redirect;
      continue;
    }
    return { ...res, redirects, finalUrl: hop.url };
  }
}
function isPdf(res) {
  return /application\/pdf/i.test(res.contentType || '') || String(res.body || '').startsWith('%PDF-');
}
function classifySource(res) {
  if (res.refused) return 'REFUSED';
  if (!res.ok) return 'BROKEN';
  const code = parseInt(res.code, 10);
  if (res.code === '000') return 'BROKEN'; // no HTTP status line came back
  if (code >= 200 && code < 300) return !isPdf(res) && /just a moment|captcha|access denied|sign in to continue/i.test(res.body.slice(0, 4000)) ? 'GATED' : 'RESOLVES';
  if ([401, 402, 403, 407, 429].includes(code) || code >= 500) return 'GATED';
  return 'BROKEN';
}
// URL-only mode: every http(s) link, bare or not. A link ends at whitespace or at a character that cannot
// stand unescaped in a URL; trailing sentence punctuation is dropped, and a closing parenthesis too when the
// link opened none (a markdown link's closing bracket).
const BARE_URL_RE = /https?:\/\/[^\s<>"'`[\]{}|\\^]+/gi;
function bareUrls(source) {
  const found = new Set();
  for (const hit of source.match(BARE_URL_RE) || []) {
    let u = hit.replace(/[.,;:!?*]+$/, '');
    while (u.endsWith(')') && (u.match(/\(/g) || []).length < (u.match(/\)/g) || []).length) u = u.slice(0, -1).replace(/[.,;:!?*]+$/, '');
    found.add(u);
  }
  return [...found];
}
let sources = null;
if (URLS) {
  const items = [];
  const check = (url, quote, access) => {
    const res = fetchUrl(url);
    const status = classifySource(res);
    const item = URL_ONLY ? { url, status } : { url, quote, access, status };
    if (res.redirects) item.final_url = res.finalUrl;
    if (res.reason) item.reason = res.reason;
    if (status === 'RESOLVES' && isPdf(res)) {
      item.quote_status = 'PDF-UNCHECKED';
    } else if (status === 'RESOLVES' && quote) {
      const needle = quote.replace(/[\u2018\u2019]/g, "'").replace(/[\u201C\u201D]/g, '"').replace(/\s+/g, ' ').toLowerCase();
      item.quote_status = stripHtml(res.body).includes(needle) ? 'QUOTE-FOUND' : 'QUOTE-NOT-FOUND';
    }
    items.push(item);
  };
  if (URL_ONLY) {
    for (const url of bareUrls(text)) check(url, '', '');
  } else {
    let sm;
    while ((sm = SOURCE_RE.exec(text)) !== null) {
      const body = sm[1];
      const url = (body.match(/^url:\s*(.*)$/m) || [null, ''])[1].trim();
      const quote = (body.match(/^quote:\s*(.*)$/m) || [null, ''])[1].trim().replace(/^["“”']+|["“”']+$/g, '');
      const access = (body.match(/^access:\s*(.*)$/m) || [null, ''])[1].trim();
      if (!url) continue;
      check(url, quote, access);
    }
  }
  sources = {
    mode: URL_ONLY ? 'url-only' : 'source-blocks',
    resolves: items.filter((i) => i.status === 'RESOLVES').length,
    gated: items.filter((i) => i.status === 'GATED').length,
    broken: items.filter((i) => i.status === 'BROKEN').length,
    refused: items.filter((i) => i.status === 'REFUSED').length,
    quoteFound: items.filter((i) => i.quote_status === 'QUOTE-FOUND').length,
    quoteNotFound: items.filter((i) => i.quote_status === 'QUOTE-NOT-FOUND').length,
    pdfUnchecked: items.filter((i) => i.quote_status === 'PDF-UNCHECKED').length,
    items,
  };
  if (FIXTURE_HOSTS.size) sources.fixture_hosts = [...FIXTURE_HOSTS].flatMap(([name, addrs]) => addrs.map((a) => `${name}=${a}`));
}

// ── Report ──
const divergent = divergentFindings.length;
if (JSON_OUT) {
  console.log(JSON.stringify({ artifact: artifactPath, divergent, findings, measurements: measurement, sources }, null, 2));
} else {
  console.log(`Claim verification: ${artifactPath}`);
  console.log(`  checkable file-refs: ${seen.size}, divergent: ${divergent}`);
  for (const f of findings) {
    console.log(`  [${f.verdict}] ${f.kind}: \`${f.claim}\` — ${f.detail}`);
  }
  if (divergent === 0) console.log('  no mechanically-falsifiable divergences found');
  if (measurement) {
    console.log(`Measurement re-execution: VERIFIED: ${measurement.verified}, CORRECTED: ${measurement.corrected}, SKIPPED: ${measurement.skipped}`);
    for (const it of measurement.items) {
      const tail = it.status === 'CORRECTED' ? ` — agent said ${it.recorded.split('\n')[0]}, harness got ${it.actual.split('\n')[0]}`
        : it.status === 'SKIPPED' ? ` — ${it.reason}` : '';
      console.log(`  [${it.status}] ${it.claim} — \`${it.command}\`${tail}`);
    }
    console.log(`UNMEASURED numeric claims: ${measurement.unmeasured}`);
  }
  if (sources) {
    console.log(`Source check${URL_ONLY ? ' (URL only)' : ''}: RESOLVES: ${sources.resolves}, GATED: ${sources.gated}, BROKEN: ${sources.broken}, REFUSED: ${sources.refused} — QUOTE-FOUND: ${sources.quoteFound}, QUOTE-NOT-FOUND: ${sources.quoteNotFound}, PDF-UNCHECKED: ${sources.pdfUnchecked}`);
    if (sources.fixture_hosts) console.log(`  fixture hosts: ${sources.fixture_hosts.join(', ')}`);
    for (const it of sources.items) {
      const said = URL_ONLY ? '' : ` — "${it.quote}"`;
      console.log(`  [${it.quote_status || it.status}] ${it.url}${said}${it.reason ? ` — ${it.reason}` : ''}`);
    }
  }
}

// ── Emit ── (report mode: a plan's forward references are expected, not divergences)
if (EMIT && MODE === 'report') {
  for (const f of divergentFindings) {
    emitMiss(`claim verification: ${f.kind} '${f.claim}' — ${f.detail}`, `verdict ${f.verdict} by verify-claims on ${path.basename(artifactPath)}`);
  }
  if (measurement) {
    for (const it of measurement.items.filter((i) => i.status === 'CORRECTED')) {
      emitMiss(`measurement corrected: '${it.claim}' — agent said ${it.recorded.split('\n')[0]}, harness got ${it.actual.split('\n')[0]}`,
        `command re-executed by verify-claims --measurements on ${path.basename(artifactPath)}`);
    }
  }
  if (sources) {
    for (const it of sources.items.filter((i) => i.status === 'BROKEN' || i.quote_status === 'QUOTE-NOT-FOUND')) {
      emitMiss(`source check: ${it.url} — ${it.quote_status || it.status}`, `checked by verify-claims --urls on ${path.basename(artifactPath)}`);
    }
  }
}

// Exit 0 always — this is an observer, not a gate. Divergences are recorded,
// not blocking (a wrong claim in a plan should surface, not halt the session).
process.exit(0);
