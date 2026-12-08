# ABOUTME: Polls an Orbic's EFF Rayhunter HTTP API for M19 — the IMSI-catcher / cell-site detector.
# ABOUTME: Read-only over WiFi; no finding is an empty list, an unreachable Orbic honest refusal.

from __future__ import annotations

import json
import re
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass

# The Orbic hotspot's Rayhunter web server. The console joins the Orbic's WiFi and polls this HTTP
# API read-only: it reads the report and never controls the modem, though the box's WiFi still
# transmits to the Orbic, as any WiFi client does. The Orbic is a separate radio over WiFi, like the
# Flock detector's wlan1 or the LoRa listener's meshtasticd, so there is no SDR release/resume
# arbitration: this is not an SDR consumer.
DEFAULT_RAYHUNTER_HOST = "192.168.1.1"
DEFAULT_RAYHUNTER_PORT = 8080
DEFAULT_TIMEOUT = 4.0

# Rayhunter's routes, confirmed in EFForg/rayhunter daemon/src/main.rs get_router():
#   GET /api/qmdl-manifest         -> ManifestStats { entries, current_entry }
#   GET /api/analysis-report/{name} -> newline-delimited JSON (metadata line, then AnalysisRows)
MANIFEST_PATH = "/api/qmdl-manifest"
ANALYSIS_REPORT_PATH = "/api/analysis-report/{name}"

# Rayhunter's EventType (lib/src/analysis/analyzer.rs), ordered Informational < Low < Medium < High.
# Informational "does not result in any alert on the display" — it is diagnostic, never an alert —
# so only Low/Medium/High are surfaced as warnings. Mapped to the lesson's own severity words.
_SEVERITY = {"low": "low", "medium": "medium", "high": "high"}

# "(packet N)" is appended to every analyzer message by the Harness (packet_suffix); it is the only
# per-event offset the row carries, so it is read back out when present.
_PACKET_RE = re.compile(r"\(packet (\d+)\)")

# Lesson 19's panel shows a refusal's reason on one line; a second line falls below the panel's
# fixed height and is cut off. At 800x480, 66 characters fit in Chrome on Windows with 1.4 px to
# spare (11.16 px each). Chromium on Linux at scale 1 may set each glyph on a whole pixel (11.36 px
# each), where 64 fit, so every reason stays within 64.
REASON_MAX = 64


class RayhunterUnavailable(RuntimeError):
    """The Orbic's Rayhunter API cannot be reached or read. Never a reason to invent a finding — the
    panel says the detector is offline rather than imply the air is clear."""


@dataclass(frozen=True)
class RayhunterRecording:
    """One capture in Rayhunter's manifest (a ManifestEntry), as the panel needs it.

    `active` marks the recording Rayhunter is writing right now (the manifest's current_entry) — the
    green/red "line" is only live while a recording is active. `size_bytes` is qmdl_size_bytes.
    """

    name: str
    start_time: str | None
    last_message_time: str | None
    size_bytes: int | None
    active: bool

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "start_time": self.start_time,
            "last_message_time": self.last_message_time,
            "size_bytes": self.size_bytes,
            "active": self.active,
        }


@dataclass(frozen=True)
class RayhunterManifest:
    """The parsed qmdl-manifest: the past recordings and the active one, if any.

    `recordings` keeps Rayhunter's order (oldest first, so the last is the most recent completed
    capture); `current` is the active recording or None when the Orbic is not recording.
    """

    recordings: tuple[RayhunterRecording, ...]
    current: RayhunterRecording | None


@dataclass(frozen=True)
class RayhunterWarning:
    """One alert-level heuristic finding from an analysis report (a non-Informational Event).

    `name` is the analyzer that fired (IMSI Requested, 2G downgrade, Incomplete SIB, ...), resolved
    from the report metadata; `severity` is low/medium/high; `description` is the analyzer's own
    message; `timestamp` and `packet` locate it when the report carries them. A heuristic can never
    prove a catcher, so a finding is reported as exactly that — a finding — never as certainty.
    """

    name: str
    severity: str
    description: str
    timestamp: str | None
    packet: int | None

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "severity": self.severity,
            "description": self.description,
            "timestamp": self.timestamp,
            "packet": self.packet,
        }


def _recording(entry: dict, *, active: bool) -> RayhunterRecording:
    """Build a RayhunterRecording from a manifest entry dict, tolerating missing fields."""
    size = entry.get("qmdl_size_bytes")
    return RayhunterRecording(
        name=str(entry.get("name", "")),
        start_time=entry.get("start_time"),
        last_message_time=entry.get("last_message_time"),
        size_bytes=size if isinstance(size, int) else None,
        active=active,
    )


def _is_manifest(raw: bytes) -> bool:
    """True when a body is Rayhunter's manifest: a JSON object with entries and current_entry.

    Rayhunter always sends both keys (current_entry is null while it is not recording), so a body
    without them came from something else at the Orbic's address: an error page, a router's or a
    captive portal's own page.
    """
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return False
    return isinstance(data, dict) and "entries" in data and "current_entry" in data


def parse_manifest(raw: bytes) -> RayhunterManifest:
    """Parse a /api/qmdl-manifest body (ManifestStats JSON) into a RayhunterManifest.

    Rayhunter removes the active recording from `entries` and returns it separately as
    `current_entry`, so the two never double-count. A malformed body parses as an empty manifest;
    the monitor refuses such a body before it gets here, since it is not an idle Orbic.
    """
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return RayhunterManifest(recordings=(), current=None)
    if not isinstance(data, dict):
        return RayhunterManifest(recordings=(), current=None)

    entries = data.get("entries")
    recordings = tuple(
        _recording(e, active=False) for e in entries if isinstance(e, dict)
    ) if isinstance(entries, list) else ()

    current_entry = data.get("current_entry")
    current = _recording(current_entry, active=True) if isinstance(current_entry, dict) else None
    return RayhunterManifest(recordings=recordings, current=current)


def _severity_of(event_type) -> str | None:
    """Map a Rayhunter EventType to low/medium/high, or None when it is not an alert.

    Handles both the current string form ("Informational"/"Low"/"Medium"/"High") and the legacy
    tagged form ({"type":"QualitativeWarning","severity":"High"} / {"type":"Informational"}).
    Informational (and anything unrecognised) returns None — it is not a warning.
    """
    if isinstance(event_type, str):
        return _SEVERITY.get(event_type.lower())
    if isinstance(event_type, dict):
        if event_type.get("type") == "QualitativeWarning":
            severity = event_type.get("severity")
            if isinstance(severity, str):
                return _SEVERITY.get(severity.lower())
    return None


def _events_of(row: dict):
    """Yield (event_dict, timestamp) for each event slot in a row, across report formats.

    v2 rows carry `events` at the top level with `packet_timestamp`; legacy v1 rows nest them under
    `analysis[].events`, each with its own `timestamp`. The slot index is kept so it can be matched
    to the analyzer that produced it.
    """
    if isinstance(row.get("events"), list):
        ts = row.get("packet_timestamp")
        for index, event in enumerate(row["events"]):
            yield index, event, ts
    elif isinstance(row.get("analysis"), list):
        for entry in row["analysis"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("events"), list):
                continue
            ts = entry.get("timestamp")
            for index, event in enumerate(entry["events"]):
                yield index, event, ts


def _report_objects(raw: bytes):
    """Yield each line of a newline-delimited JSON body that parses to an object; skip the rest."""
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except (ValueError, TypeError):
            continue
        if isinstance(obj, dict):
            yield obj


def _parse_report(raw: bytes) -> tuple[list[RayhunterWarning], int] | None:
    """Read warnings, newest first, and count analyzed rows from the same report.

    The first line is the report metadata, whose `analyzers` list names each heuristic; every later
    line is an AnalysisRow whose `events` align by index to that list, so a non-null event's name is
    `analyzers[index].name`. Only Low/Medium/High events become warnings — Informational diagnostic
    events are not alerts. A header or skipped row is readable but not evidence of analysis.
    Return None only when no recognizable report lines were read.
    """
    analyzer_names: list[str] = []
    warnings: list[RayhunterWarning] = []
    readable = False
    analyzed_rows = 0

    for obj in _report_objects(raw):
        # The metadata line carries the analyzer roster; capture the names and move on.
        if isinstance(obj.get("analyzers"), list):
            readable = True
            analyzer_names = [
                a.get("name", "") for a in obj["analyzers"] if isinstance(a, dict)
            ]
            continue

        if not (isinstance(obj.get("events"), list) or isinstance(obj.get("analysis"), list)):
            continue
        readable = True
        if obj.get("skipped_message_reason") is not None:
            continue
        analyzed_rows += 1
        for index, event, ts in _events_of(obj):
            if not isinstance(event, dict):
                continue
            severity = _severity_of(event.get("event_type"))
            if severity is None:
                continue
            message = str(event.get("message", ""))
            match = _PACKET_RE.search(message)
            packet = int(match.group(1)) if match else None
            name = analyzer_names[index] if index < len(analyzer_names) else ""
            warnings.append(RayhunterWarning(
                name=name or "unknown heuristic",
                severity=severity,
                description=message,
                timestamp=ts,
                packet=packet,
            ))

    warnings.reverse()  # rows are in capture order, so the panel wants the latest finding first
    return (warnings, analyzed_rows) if readable else None


def parse_analysis(raw: bytes) -> list[RayhunterWarning]:
    """Parse a newline-delimited Rayhunter analysis report to warnings, newest first."""
    report = _parse_report(raw)
    return report[0] if report is not None else []


def _recording_status(active: bool, warnings: list[RayhunterWarning], analyzed_rows: int) -> str:
    if not active:
        return "off"
    if not analyzed_rows:
        return "no-report"
    return "warning" if warnings else "clean"


def _default_fetch(url: str, timeout: float) -> tuple[int, bytes]:
    """GET a URL with the stdlib, returning (status_code, body). No new pip dependency.

    An HTTP error status (e.g. 404 for a report that does not exist yet) is a real response and is
    returned as (code, body); only a transport failure — connection refused, DNS, timeout — raises,
    which is how the monitor learns the Orbic is unreachable.
    """
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 (http on the LAN)
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, exc.read()


def _no_answer(where: str, exc: Exception) -> str:
    """The reason for a fetch that got no answer, naming its cause when that still fits one line.

    urlopen wraps the cause in URLError.reason, an OSError with a strerror or plain text; the raw
    "<urlopen error [Errno 113] ...>" form ran past the panel's one line.
    """
    reason = f"Rayhunter unreachable at {where}"
    cause = getattr(exc, "reason", exc)
    detail = str(getattr(cause, "strerror", None) or cause).strip().lower()
    with_detail = f"{reason} ({detail})"
    return with_detail if detail and len(with_detail) <= REASON_MAX else reason


class RayhunterMonitor:
    """Polls the Orbic's Rayhunter HTTP API for the recording state and its heuristic findings.

    Read-only: it reads the manifest and analysis reports and never controls the Orbic. Being a
    separate radio over WiFi, it takes no turns with the RTL-SDR — there is no release()/resume().
    An unreachable or unreadable Orbic raises RayhunterUnavailable rather than inventing a clean or
    a caught line.
    """

    def __init__(self, *, host=DEFAULT_RAYHUNTER_HOST, port=DEFAULT_RAYHUNTER_PORT,
                 fetch=_default_fetch, timeout=DEFAULT_TIMEOUT):
        self.host = host
        self.port = int(port)
        self._fetch = fetch
        self.timeout = float(timeout)
        self._running = False
        self.error = None
        # Called with each warning dict the first time it is parsed from the Orbic's analysis, in
        # the order the analyser raised them, outside the lock that guards which have been seen.
        # Polling the same report again reports nothing. The console's hook logs it as a reception
        # and never raises, so the call is made directly.
        self.on_reception = None
        self._lock = threading.Lock()
        self._seen = set()

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def running(self) -> bool:
        """True once start() or snapshot() has read a valid manifest."""
        return self._running

    def start(self) -> None:
        """Probe the Orbic once; an unreachable one is an honest RayhunterUnavailable, not a panel.

        Like the LoRa listener and the Flock detector, this refuses rather than quietly showing an
        empty state when the radio it reads is not there.
        """
        self._manifest()  # raises RayhunterUnavailable if the Orbic cannot be reached
        self._running = True
        self.error = None

    def stop(self) -> None:
        """Stop polling. Nothing on the Orbic is touched — the console only ever read from it."""
        self._running = False

    def snapshot(self, limit: int | None = None) -> dict:
        """One poll selects a recording once and describes that recording's report."""
        manifest = self._manifest()
        self._running = True
        recording = self._subject(manifest)
        active = manifest.current is not None
        warnings, analyzed_rows = self._analysis_for(recording.name) if recording else ([], 0)
        return {
            "status": _recording_status(active, warnings, analyzed_rows),
            "warnings": [warning.as_dict() for warning in warnings[:limit]],
            "recording_source": "current" if active else ("last" if recording else None),
            "analyzed_rows": analyzed_rows,
        }

    def status(self) -> str:
        """The green/red/white line: 'warning', 'clean', 'no-report' or 'off'.

        'off' when the Orbic is not recording; otherwise 'warning' when the active recording's
        analysis holds any Low/Medium/High finding, 'clean' when its analysis was read and holds
        none (recording, nothing flagged — which never means no catcher, only that no heuristic has
        fired), and 'no-report' when Rayhunter has no analysis report for it yet: nothing has been
        read, so there is no clean to show.
        """
        manifest = self._manifest()
        if manifest.current is None:
            return "off"
        warnings, analyzed_rows = self._analysis_for(manifest.current.name)
        return _recording_status(True, warnings, analyzed_rows)

    def warnings(self, limit: int | None = None) -> list[dict]:
        """Heuristic findings for the active (or, when stopped, the most recent) recording.

        Newest first, as plain dicts for the API. An empty list is the honest answer when nothing is
        flagged or nothing is recorded — it is never dressed up as 'all clear'.
        """
        recording = self._subject(self._manifest())
        if recording is None:
            return []
        rows, _ = self._analysis_for(recording.name)
        return [w.as_dict() for w in rows[:limit]]

    def recording(self) -> dict | None:
        """The active recording, or the most recent completed one, as a dict — or None if there is
        no recording at all."""
        recording = self._subject(self._manifest())
        return recording.as_dict() if recording is not None else None

    @staticmethod
    def _subject(manifest: RayhunterManifest) -> RayhunterRecording | None:
        """The recording the panel reports on: the active one, else the most recent completed."""
        if manifest.current is not None:
            return manifest.current
        if manifest.recordings:
            return manifest.recordings[-1]
        return None

    def _manifest(self) -> RayhunterManifest:
        """Fetch and parse the qmdl-manifest, or raise RayhunterUnavailable.

        Only a 200 carrying Rayhunter's manifest is read. An HTTP error, or a router or captive
        portal answering at the Orbic's address, is not an Orbic that is not recording.
        """
        status, body = self._get(MANIFEST_PATH)
        if status == 200 and _is_manifest(body):
            return parse_manifest(body)
        # No Rayhunter at the address: as when it is unreachable, "running" must not outlive it.
        self._running = False
        where = f"{self.host}:{self.port}"
        if status != 200:
            raise self._unreadable(f"{where} answered HTTP {status}, not Rayhunter's manifest")
        raise self._unreadable(f"{where} answered with a page that is not Rayhunter's")

    def _analysis_for(self, name: str) -> tuple[list[RayhunterWarning], int]:
        """Read one report and log its warnings; a 404 has no warnings or analyzed rows.

        Any other failed answer, or a 200 whose body holds no recognizable report line, is an
        analysis the console could not read, never an empty one, so it raises RayhunterUnavailable
        rather than let the line read clean. The Orbic itself was reached, so it stays running.
        """
        status, body = self._get(ANALYSIS_REPORT_PATH.format(name=name))
        if status == 404:
            return [], 0
        if status != 200:
            raise self._unreadable(
                f"Rayhunter answered, but its analysis report gave HTTP {status}")
        report = _parse_report(body)
        if report is None:
            raise self._unreadable("Rayhunter answered, but its analysis report could not be read")
        warnings, _ = report
        self._report_new(name, warnings)
        return report

    def _unreadable(self, reason: str) -> RayhunterUnavailable:
        """Note in `error` what was answered instead, and return the refusal to raise.

        The panel keeps its one "unreachable" headline for every refusal and shows this reason
        under it, so the reason says which it was: an HTTP error, a page that is not Rayhunter's,
        or a report that could not be read (no answer at all is _no_answer's), each within the
        panel's one line (REASON_MAX).
        """
        self.error = reason
        return RayhunterUnavailable(reason)

    def _report_new(self, name: str, warnings: list[RayhunterWarning]) -> None:
        """Hand each warning not parsed before to on_reception, oldest first, exactly once."""
        fresh = []
        with self._lock:
            for warning in reversed(warnings):     # parse_analysis lists the newest first
                key = (name, warning)
                if key not in self._seen:
                    self._seen.add(key)
                    fresh.append(warning)
        report = self.on_reception
        if report is not None:
            for warning in fresh:
                report(warning.as_dict())

    def _get(self, path: str) -> tuple[int, bytes]:
        """GET a Rayhunter path, turning any transport failure into RayhunterUnavailable."""
        url = f"{self.base_url}{path}"
        try:
            status, body = self._fetch(url, self.timeout)
        except Exception as exc:  # connection refused, timeout, the Orbic off the WiFi
            self.error = _no_answer(f"{self.host}:{self.port}", exc)
            # Not running any more: "running" must not outlive the Orbic it was reached on.
            self._running = False
            raise RayhunterUnavailable(self.error) from exc
        self.error = None
        return status, body
