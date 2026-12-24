# ABOUTME: Offline kit lock for the equipment and settings the course puts in front of a learner.
# ABOUTME: Collects located source claims and compares them against the reviewed curriculum ledger.

import hashlib
import inspect
import json
import os
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from sigint101.bandmap import RADIO_NOTE, build_map
from sigint101.lessons import (
    BUILT_IN_HARDWARE,
    DEFAULT_TYPE,
    HARDWARE_BADGES,
    REQUIRED_STAGES,
    Lesson,
    parse_lesson,
)
from sigint101.operate import instrument
from sigint101.solos import SOLO_AUDITS, SOLOS, solo_is_audited
from sigint101.spectrum import DEFAULT_HIGH, DEFAULT_LOW
from sigint101.units import UNITS, teaching_order, teaching_position

ROOT = Path(__file__).resolve().parents[1]
QUICKSTART = "docs/quickstart.md"
README = "README.md"
KIT_MANIFEST = "docs/curriculum/kit_manifest.json"
ACCEPT = "tests/fixtures/kit_rating_accept.json"
KNOWN_GAPS = "docs/curriculum/known_gaps.json"
LESSONS_SOURCE = "sigint101/lessons.py"
UNITS_SOURCE = "sigint101/units.py"
BANDMAP_SOURCE = "sigint101/bandmap.py"
SOLOS_SOURCE = "sigint101/solos.py"
TILE_TEMPLATE = "sigint101/templates/_tilegrid.html"
KIT_HEADING = "## Kit pieces some lessons use"
OWNER_MARKER = "your own"
REFERENCE_LENGTHS = {
    88_000_000: 85,
    100_000_000: 75,
    108_000_000: 69,
    162_550_000: 46,
    915_000_000: 8.2,
    1_090_000_000: 6.9,
}

OWNED_ROWS_RENUMBERED = (
    "| Your own Flipper Zero (not shipped; use a **data** USB cable) | L29 meets it. "
    "The shipped Marauder Wi-Fi board fits it |",
    "| Marauder Wi-Fi board (shipped; it fits your own Flipper Zero) | L24 Flock detector "
    "and L53 compare two receivers use it as the Wi-Fi monitor |",
    "| Orbic hotspot running Rayhunter (SIM card seated) | L25 and Unit 14's live panels "
    "(L46 to L50). Power it from its own battery, or from a charger if you have one. "
    "Join the Orbic's Wi-Fi to read its reports. You can finish the lessons without pairing. |",
    "| A second Meshtastic node | L10 LoRa and L28 Meshtastic need someone to hear. "
    "Attach the antenna before powering it and leave it on. Match the box's region, "
    "Long Turbo preset and default primary channel. "
    "The Cardputer with its LoRa cap, below, is that node |",
    "| PortaPack H4M handheld SDR (shipped, with its antennas and a fitted microSD card) "
    "| L34 to L39 use it |",
    "| Baofeng handheld radio (hand-over) | L40 to L45 use it |",
    "| M5Stack Cardputer pocket computer (hand-over) | L31 meets it. L32 and L33 use it too. "
    "With its LoRa cap it is also the second node for L10 and L28 |",
    "| Flock-You handheld detector (hand-over) | L51 to L54 use it |",
)
RETIRED_CELLS = (
    "RTL-SDR Blog V3 (1 ppm clock)",
    "USB Wi-Fi adapter (RTL8821CU) + a **self-powered USB hub**",
    "An antenna for the band",
)
RETIRED_KIT_GAP_IDS = {
    "kit.class|lesson:51|stage:predict|computer",
    "kit.range|lesson:13|stage:frame|ant500",
    "kit.range|lesson:13|stage:explain|ant500",
    "kit.range|lesson:51|stage:demo|ant500",
    "kit.range|lesson:57|stage:observe|ant500",
    "kit.range|lesson:61|stage:demo|ant500",
}


def _text(path):
    return (ROOT / path).read_text(encoding="utf-8")


def _line(path, phrase):
    return next((i for i, text in enumerate(_text(path).splitlines(), 1) if phrase in text), 1)


def _json(path, keys):
    source = ROOT / path
    if not source.is_file():
        raise AssertionError(f"curriculum data missing: {path}")

    def unique_object(pairs):
        data = {}
        for key, value in pairs:
            assert key not in data, f"{path}: duplicate JSON key {key!r}"
            data[key] = value
        return data

    try:
        # Read the original line endings so CRLF cannot pass the canonical form check.
        with source.open(encoding="utf-8", newline="") as handle:
            raw = handle.read()
        data = json.loads(raw, object_pairs_hook=unique_object)
    except (OSError, UnicodeError, ValueError) as exc:
        raise AssertionError(f"{path}: invalid UTF-8 JSON: {exc}") from exc

    assert raw == json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n", (
        f"{path}: expected sorted, two-space UTF-8 JSON with LF and one final newline"
    )
    assert isinstance(data, dict) and data.keys() == set(keys) | {"version"}, (
        f"{path}: unexpected top-level keys"
    )
    assert type(data["version"]) is int and data["version"] == 1, f"{path}: expected version 1"

    def sorted_rows(value, field_path):
        if isinstance(value, dict):
            for key, child in value.items():
                sorted_rows(child, f"{field_path}.{key}")
        elif isinstance(value, list):
            if any(isinstance(row, dict) and "id" in row for row in value):
                ids = set()
                for i, row in enumerate(value):
                    at = f"{field_path}[{i}]"
                    assert isinstance(row, dict) and isinstance(row.get("id"), str), (
                        f"{at}: expected a string id"
                    )
                    row_id = row["id"]
                    assert row_id not in ids, f"{at}: duplicate id {row_id!r}"
                    ids.add(row_id)
                assert [row["id"] for row in value] == sorted(ids), (
                    f"{field_path}: expected rows sorted by id"
                )
            for i, child in enumerate(value):
                sorted_rows(child, f"{field_path}[{i}]")

    sorted_rows(data, path)
    return data


def _read_manifest():
    data = _json(
        KIT_MANIFEST,
        (
            "parts",
            "hardware_keys",
            "aliases",
            "off_list",
            "tiles",
            "reference_lengths_cm",
            "owner_marker",
        ),
    )
    for key in ("parts", "hardware_keys", "aliases", "off_list", "tiles"):
        assert isinstance(data[key], dict), f"{KIT_MANIFEST}: {key} must be an object"
    for part, row in data["parts"].items():
        at = f"{KIT_MANIFEST}: parts.{part}"
        required = {
            "kit_class",
            "integrated",
            "type",
            "rated_hz",
            "length_cm",
            "nominal_hz",
            "nominal_cm",
            "connector",
            "source",
            "lessons",
        }
        assert isinstance(row, dict) and required <= row.keys(), f"{at}: incomplete part facts"
        assert type(row["integrated"]) is bool, f"{at}: integrated must be a boolean"
        for key in ("type", "source"):
            assert isinstance(row[key], str) and row[key].strip(), f"{at}: {key} must be text"
        for key in ("rated_hz", "length_cm"):
            bounds = row[key]
            assert bounds is None or (
                isinstance(bounds, list)
                and len(bounds) == 2
                and all(type(n) in (int, float) and n > 0 for n in bounds)
                and bounds[0] <= bounds[1]
            ), f"{at}: {key} needs ordered numeric endpoints or null"
        for key in ("nominal_hz", "nominal_cm"):
            assert row[key] is None or type(row[key]) in (int, float), f"{at}: invalid {key}"
        assert isinstance(row["lessons"], list), f"{at}: lessons must be a list of pack ids"
    for key, row in data["hardware_keys"].items():
        at = f"{KIT_MANIFEST}: hardware_keys.{key}"
        assert isinstance(row, dict) and set(row) == {"parts", "built_in", "badge"}, (
            f"{at}: expected parts, built_in and badge"
        )
        assert _strings(row["parts"]) and type(row["built_in"]) is bool, f"{at}: invalid binding"
        assert row["badge"] is None or isinstance(row["badge"], str), f"{at}: invalid badge"
    for part, aliases in data["aliases"].items():
        assert _strings(aliases), f"{KIT_MANIFEST}: aliases.{part} must be a list of phrases"
    for phrase, row in data["off_list"].items():
        assert isinstance(row, dict) and set(row) == {"reason", "scope"}, (
            f"{KIT_MANIFEST}: off_list.{phrase} needs a reason and scope"
        )
    for tile, row in data["tiles"].items():
        assert isinstance(row, dict) and set(row) == {"title", "disposition", "parts"}, (
            f"{KIT_MANIFEST}: tiles.{tile} needs title, disposition and parts"
        )
        assert _strings(row["parts"]), f"{KIT_MANIFEST}: tiles.{tile}.parts is not a part list"
    return data


def _strings(value):
    return isinstance(value, list) and all(isinstance(text, str) and text.strip() for text in value)


def _difference(issues, known, *, strict):
    """Compare the same collector's full result in both modes. Keep witnesses for added ids."""
    expected = set() if strict else set(known())
    lines = [
        f"{'issue' if strict else 'added'} {issue}: {'; '.join(sorted(issues[issue]))}"
        for issue in sorted(issues.keys() - expected)
    ]
    lines.extend(
        f"stale {issue}: no longer found in source" for issue in sorted(expected - issues.keys())
    )
    return lines


def _assert_lock(lock, issues):
    def known():
        rows = _json(KNOWN_GAPS, ("kit", "term"))[lock]
        assert isinstance(rows, list), f"{KNOWN_GAPS}: {lock} must be a list"
        for row in rows:
            assert isinstance(row, dict) and set(row) == {"id", "owner"}, (
                f"{KNOWN_GAPS}: {lock} rows need id and owner"
            )
            assert isinstance(row["id"], str) and row["id"].startswith(f"{lock}."), (
                f"{KNOWN_GAPS}: misplaced {lock} id {row['id']!r}"
            )
        return (row["id"] for row in rows)

    lines = _difference(issues, known, strict=os.getenv("SIGINT101_STRICT_CURRICULUM") == "1")
    if lines:
        raise AssertionError("\n".join(lines))


def _check_comparer(lock):
    scope = "lesson:2|stage:predict|term" if lock == "term" else "unit:3|field:title|part"
    current, stale = f"{lock}.rule|{scope}", f"{lock}.other_rule|{scope}"
    issues = {current: {"located source witness"}}
    assert _difference(issues, lambda: [current], strict=False) == [], "equal id sets must pass"
    assert _difference(issues, lambda: [stale], strict=False) == [
        f"added {current}: located source witness",
        f"stale {stale}: no longer found in source",
    ], "a new gap and a fixed gap must both be actionable"

    def forbidden():
        pytest.fail("strict mode must not read known gaps")

    assert _difference(issues, forbidden, strict=True) == [
        f"issue {current}: located source witness"
    ]
    assert _difference({}, forbidden, strict=True) == []


def _add(issues, lock, rule, scope, where, subject, witness):
    issue = f"{lock}.{rule}|{scope}|{where}|{subject}"
    issues.setdefault(issue, set()).add(witness)


@dataclass
class Pack:
    id: int
    raw: dict
    source: str
    position: int | None
    lines: dict = field(default_factory=dict)

    @property
    def scope(self):
        return f"lesson:{self.id}"

    @property
    def stage_order(self):
        # Keep missing raw stages addressable. The validator must name their consumers, even
        # though parse_lesson would already refuse the cut pack.
        shape = SimpleNamespace(
            type=self.raw.get("type") or DEFAULT_TYPE, check=self.raw.get("check")
        )
        return Lesson.stage_order.fget(shape)

    def at(self, *keys):
        for end in range(len(keys), 0, -1):
            if keys[:end] in self.lines:
                return f"{self.source}:{self.lines[keys[:end]]}"
        return f"{self.source}:1"

    def witness(self, where, at, detail):
        return f"pack {self.id} (L{self.position}) {where}, {at}: {detail}"

    def parsed(self):
        try:
            return parse_lesson(self.raw)
        except (KeyError, TypeError, ValueError) as exc:
            keys = re.findall(r"'([\w.-]+)'", str(exc))
            where = next(
                (path for key in keys for path in (("stages", key), (key,)) if path in self.lines),
                ("id",),
            )
            raise AssertionError(self.witness("schema", self.at(*where), str(exc))) from exc


def _load_packs():
    def marks(node, keys=()):
        if isinstance(node, yaml.MappingNode):
            for key, value in node.value:
                child = (*keys, key.value)
                yield child, key.start_mark.line + 1
                yield from marks(value, child)
        elif isinstance(node, yaml.SequenceNode):
            for i, value in enumerate(node.value):
                child = (*keys, i)
                yield child, value.start_mark.line + 1
                yield from marks(value, child)

    packs = {}
    order = teaching_order()
    for path in sorted((ROOT / "lesson_packs").glob("*.yaml")):
        source = path.relative_to(ROOT).as_posix()
        try:
            raw = _text(source)
            data = yaml.safe_load(raw)
            lines = dict(marks(yaml.compose(raw, Loader=yaml.SafeLoader)))
        except (OSError, UnicodeError, yaml.YAMLError) as exc:
            line = getattr(getattr(exc, "problem_mark", None), "line", 0) + 1
            pytest.fail(f"{source}:{line}: invalid pack YAML: {exc}", pytrace=False)
        assert isinstance(data, dict), f"{source}:1: pack must be a mapping"
        lid = data.get("id")
        pack = Pack(lid, data, source, teaching_position(lid), lines)
        assert type(lid) is int and lid in order, f"{pack.at('id')}: unplaced pack id {lid!r}"
        assert lid not in packs, f"{pack.at('id')}: duplicate pack id {lid}"
        shape = data.get("type") or DEFAULT_TYPE
        assert isinstance(shape, str) and shape in REQUIRED_STAGES, (
            f"{pack.at('type')}: pack {lid} has an unknown stage shape"
        )
        for key, typ in (
            ("stages", dict),
            ("hardware", list),
            ("panels", list),
            ("choices", list),
            ("check", dict),
            ("recordings", dict),
        ):
            if key in data and (key != "check" or data[key] is not None):
                assert isinstance(data[key], typ), f"{pack.at(key)}: pack {lid} has invalid {key}"
        for key in ("hardware", "panels"):
            assert _strings(data.get(key, [])), f"{pack.at(key)}: pack {lid} {key} must be text"
        assert _strings(list((data.get("recordings") or {}).values())), (
            f"{pack.at('recordings')}: pack {lid} recordings must be text"
        )
        packs[lid] = pack
    assert packs, "lesson_packs/: no built lessons"
    return {lid: packs[lid] for lid in order if lid in packs}


@dataclass(frozen=True)
class Claim:
    scope: str
    where: str
    source: str
    text: str
    pack: Pack | None = None
    scan_range: bool = True

    def add(self, issues, rule, subject, detail):
        witness = (
            self.pack.witness(self.where, self.source, detail)
            if self.pack
            else f"{self.scope} {self.where}, {self.source}: {detail}"
        )
        _add(issues, "kit", rule, self.scope, self.where, subject, witness)


def _pack_claims(pack):
    def claim(where, keys, value):
        return Claim(pack.scope, where, pack.at(*keys), value, pack)

    def prose(value, keys=()):
        if isinstance(value, str):
            yield keys, value
        elif isinstance(value, list):
            for i, child in enumerate(value):
                yield from prose(child, (*keys, i))
        elif isinstance(value, dict):
            for key, child in value.items():
                if key not in {
                    "answer",
                    "answers",
                    "key",
                    "id",
                    "cite",
                    "source",
                    "sources",
                    "command",
                    "correct",
                    "file",
                    "path",
                    "kind",
                }:
                    yield from prose(child, (*keys, key))

    for key, where in (
        ("title", "field:title"),
        ("concept", "stage:explain"),
        ("verdict", "stage:explain"),
    ):
        for keys, text in prose(pack.raw.get(key), (key,)):
            yield claim(where, keys, text)
    for stage in pack.stage_order:
        for keys, text in prose(pack.raw.get("stages", {}).get(stage), ("stages", stage)):
            yield claim(f"stage:{stage}", keys, text)
    raw_answer = pack.raw.get("answer")
    if raw_answer in (None, "", []):
        accepted = set()
    else:
        keys = raw_answer if isinstance(raw_answer, list) else [raw_answer]
        accepted = {str(key).strip() for key in keys}
    for root, key, stage in (
        (pack.raw, (), "predict"),
        (pack.raw.get("check") or {}, ("check",), "check"),
    ):
        if "prompt" in root:
            for keys, text in prose(root["prompt"], (*key, "prompt")):
                yield claim(f"stage:{stage}", keys, text)
        for i, choice in enumerate(root.get("choices", [])):
            if isinstance(choice, dict):
                if stage == "predict":
                    # Unscored choices cannot be ruled out as distractors.
                    if not accepted or str(choice.get("key")).strip() in accepted:
                        label = choice.get("label")
                        if label is not None:
                            yield claim(
                                "stage:predict", ("choices", i, "label"), str(label).strip()
                            )
                    continue
                for role in ("label", "why"):
                    for keys, text in prose(choice.get(role), (*key, "choices", i, role)):
                        yield claim(f"stage:{stage}", keys, text)
    for key in ("hints", "quiz", "artifact", "sort"):
        for keys, text in prose(pack.raw.get(key), (key,)):
            yield claim(f"field:{key}", keys, text)


_DASHES = r"[-‐‑‒–—−]"
_SENTENCES = re.compile(r"\.(?=\s|$)|[;!?\n]+")
_CLAUSES = re.compile(r"\s+(?:but|whereas|instead of)\s+|,(?=\s+(?:then|now|use|fit|set)\b)", re.I)
_GENERICS = {
    "antenna": r"\b(fit|attach|extend|kit|stock|tune|need|ship|plug|band|second|supply)\w*\b",
    "rod": r"\b(antenna|dipole|telescop|radiat|element|cm|extend)\w*\b",
    "rods": r"\b(antenna|dipole|telescop|radiat|element|cm|extend)\w*\b",
    "load": r"\b(ohm|antenna|dummy|match|jack|power|transmit|rf)\w*\b",
    "handheld": r"\b(radio|screen|antenna|battery|receiver|detector|alert|baofeng|cardputer)\b",
}
_NUMBER = r"\d+(?:\.\d+)?"
_UNIT = r"ghz|mhz|khz|hz|cm|m"
_SETTING = re.compile(
    rf"(?<![\w.])(?:(?P<start>{_NUMBER})\s*(?P<first>{_UNIT})?\s*(?:{_DASHES}|\bto\b)\s*)?"
    rf"(?P<end>{_NUMBER})\s*(?P<last>{_UNIT})(?!\w)",
    re.I,
)
_SCALE = {"hz": 1, "khz": 1000, "mhz": 10**6, "ghz": 10**9, "cm": 1, "m": 100}
_OPTIONAL_BENCH = re.compile(
    r"\b(optional|historical|historically|used to|not shipped|on a bench)\b"
)
_SIGNAL_SOURCE = re.compile(
    r"\b(hears?|hearing|heard|signals? from|bursts from|being heard|emits?)\b"
)
_EXTERNAL_DEVICES = ("phone", "computer", "charger")


def _pin(sentence):
    return " ".join(unicodedata.normalize("NFKC", sentence).casefold().split())


def _load_accept(path=ACCEPT):
    rows = _json(path, ("accept",))["accept"]
    assert isinstance(rows, list), f"{path}.accept: expected a list"
    accepted = {}
    for i, row in enumerate(rows):
        at = f"{path}.accept[{i}]"
        assert isinstance(row, dict) and row.keys() == {"id", "reason", "text"}, (
            f"{at}: expected id, reason and text"
        )
        match = (
            re.fullmatch(r"(lesson:[0-9]+)\|([0-9a-f]{64})", row["id"])
            if isinstance(row["id"], str) else None
        )
        assert match, f"{at}: expected a lesson scope and lower-case SHA-256 digest"
        text, reason = row["text"], row["reason"]
        assert isinstance(text, str) and text and _pin(text) == text, (
            f"{at}: expected pinned sentence text"
        )
        assert hashlib.sha256(text.encode("utf-8")).hexdigest() == match[2], (
            f"{at}: digest does not match the pinned text"
        )
        assert (
            isinstance(reason, str)
            and 20 <= len(reason) <= 160
            and reason.strip()
            and reason.splitlines() == [reason]
        ), f"{at}: expected a one-line reason of 20 to 160 characters"
        accepted[match.groups()] = reason
    return accepted


def _norm(text):
    text = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    return " ".join(re.sub(_DASHES, " ", text).split())


def _word(phrase):
    return rf"(?<!\w){re.escape(phrase)}(?!\w)"


def _settings(text):
    text = unicodedata.normalize("NFKC", text)
    for match in _SETTING.finditer(text):
        end = match["last"].casefold()
        start = (match["first"] or end).casefold()
        dimension = "rated_hz" if end.endswith("hz") else "length_cm"
        if start.endswith("hz") != end.endswith("hz"):
            continue
        high = Decimal(match["end"]) * _SCALE[end]
        low = Decimal(match["start"]) * _SCALE[start] if match["start"] else high
        offset = len(_norm(text[: match.start()]))
        yield dimension, min(low, high), max(low, high), match.group(), offset


def _optional_external(sentence, word):
    # "Use a phone if you have an antenna" still requires a phone.
    return bool(re.search(rf"\bif you have (?:one\b|[^,.;!?]*{_word(word)})", sentence))


def _allowed(part_id, part):
    if not part:
        return False
    kit_class = part.get("kit_class")
    if kit_class == "recipient-owned":
        return part_id == "flipper-zero"
    if kit_class == "handover":
        return part.get("unit") in range(12, 17) and part.get("integrated") is not True
    return kit_class == "shipped"


def _flipper_owned(pack, manifest, badges):
    return bool(pack) and any(
        "flipper-zero" in manifest["hardware_keys"].get(key, {}).get("parts", ())
        and manifest["owner_marker"].casefold() in badges.get(key, "").casefold()
        for key in pack.raw.get("hardware", ())
    )


def _check_range(issues, claim, manifest, part, dimension, low, high, description):
    row = manifest["parts"].get(part, {})
    limits = row.get(dimension)
    # Null is not an unlimited rating. An explicit nominal value can prove that point only.
    nominal = row.get({"rated_hz": "nominal_hz", "length_cm": "nominal_cm"}[dimension])
    if limits is None and nominal is not None:
        limits = (nominal, nominal)
    if limits is None or not Decimal(str(limits[0])) <= low <= high <= Decimal(str(limits[1])):
        limit = (
            f"rated {limits[0]}–{limits[1]} {dimension}" if limits else f"no sourced {dimension}"
        )
        claim.add(issues, "range", part, f"{description} is not supported by {part} ({limit})")


def _stock_path(pack, manifest):
    """An explicit approved receive antenna wins. A tuner binding is not an antenna rating."""
    for key in pack.raw.get("hardware", []):
        for part in manifest["hardware_keys"].get(key, {}).get("parts", []):
            row = manifest["parts"].get(part)
            if (
                part != "ant500"
                and _allowed(part, row)
                and "antenna" in row.get("type", "").lower()
                and key != "lora"
            ):
                return part
    return "ant500"


class KitScanner:
    def __init__(self, manifest, badges, accept=None):
        self.manifest = manifest
        self.badges = badges
        self.accept = {} if accept is None else accept
        self.cleared = set()
        terms = [
            (_norm(phrase), "part", part)
            for part, phrases in manifest["aliases"].items()
            for phrase in phrases
        ]
        terms += [(_norm(phrase), "off_list", phrase) for phrase in manifest["off_list"]]
        terms += [(word, "external", word) for word in _EXTERNAL_DEVICES]
        self.terms = sorted(terms, key=lambda term: (-len(term[0]), term))

    def hits(self, local):
        """Prefer a specific phrase over a generic word inside it, even across aliases."""
        occupied = []
        for phrase, kind, key in self.terms:
            if not phrase or (phrase in _GENERICS and not re.search(_GENERICS[phrase], local)):
                continue
            for match in re.finditer(_word(phrase), local):
                start, end = match.span()
                if any(start < hi and end > lo for lo, hi in occupied):
                    continue
                occupied.append((start, end))
                yield start, end, kind, key

    def scan(self, claim, issues, *, default_antenna=None, document_parts=None):
        for sentence in _SENTENCES.split(claim.text):
            sentence_norm = _norm(sentence)
            range_issues = {}
            for clause in _CLAUSES.split(sentence):
                local = _norm(clause)
                parts = set(document_parts or ())
                antennas = []
                if re.search(_word("reference recon"), local):
                    claim.add(
                        issues, "class", "reference Recon", 'learner copy names "reference Recon"'
                    )
                for start, end, kind, key in self.hits(local):
                    before = local[:start]
                    if kind == "external" or (
                        kind == "off_list" and _norm(key) in _EXTERNAL_DEVICES
                    ):
                        # Optional permission must be in this sentence. Do not count the Recon's
                        # computer or the Orbic's phone radio as external equipment.
                        if (
                            _optional_external(sentence_norm, _norm(key))
                            or re.search(r"\b(?:no|without|not a|pocket|own)\s*$", before)
                            or "that is the computer" in local
                            or (key == "computer" and before.endswith("the recon is the "))
                            or local[start:].startswith("phone radio")
                        ):
                            continue
                        claim.add(issues, "class", key, f"unbound external {key}: {clause.strip()}")
                    elif kind == "off_list":
                        if key == "ruler" and local == "use that width as your ruler":
                            continue
                        if _OPTIONAL_BENCH.search(local) or _SIGNAL_SOURCE.search(before):
                            continue
                        if re.search(
                            r"\b(no|without|never need|not another)\s+(extra\s+)?$", before
                        ):
                            continue
                        reason = self.manifest["off_list"][key]["reason"]
                        claim.add(issues, "off_list", key, f"{reason}: {clause.strip()}")
                        if re.search(r"antenna|dipole|\brods?\b|notch", _norm(key)):
                            antennas.append((start, end, None))
                    else:
                        part = self.manifest["parts"].get(key)
                        parts.add(key)
                        if part and (
                            "antenna" in part.get("type", "").lower() or key.endswith("whip")
                        ):
                            antennas.append((start, end, key))
                        if not _allowed(key, part):
                            claim.add(
                                issues, "class", key, f"{key} is outside the three kit classes"
                            )
                if (
                    "flipper-zero" in parts
                    and claim.pack
                    and not _flipper_owned(claim.pack, self.manifest, self.badges)
                ):
                    claim.add(
                        issues,
                        "owner_label",
                        "flipper-zero",
                        "Flipper Zero needs a hardware key with an owner-labelled badge "
                        f"({claim.pack.at('hardware')})",
                    )
                if not claim.scan_range:
                    continue
                for dimension, low, high, token, offset in _settings(clause):
                    # Off-kit rods and the stock antenna can occur in the same sentence.
                    # A nearby off-kit part has no stock range to check.
                    if antennas:
                        nearest = min(
                            antennas, key=lambda a: min(abs(a[0] - offset), abs(a[1] - offset))
                        )[2]
                        candidates = {nearest} if nearest else set()
                    else:
                        candidates = self._setting_parts(parts, default_antenna, dimension, local)
                    for key in candidates:
                        _check_range(
                            range_issues, claim, self.manifest, key, dimension, low, high, token
                        )
            if range_issues:
                key = (claim.scope, hashlib.sha256(_pin(sentence).encode("utf-8")).hexdigest())
                if key in self.accept:
                    self.cleared.add(key)
                else:
                    for issue, witnesses in range_issues.items():
                        issues.setdefault(issue, set()).update(witnesses)
        return issues

    def _setting_parts(self, parts, stock, dimension, local):
        candidates = {stock} if stock and parts <= {"recon-sdr"} else set()
        unrated = set()
        nominal = {"rated_hz": "nominal_hz", "length_cm": "nominal_cm"}[dimension]
        for key in parts:
            row = self.manifest["parts"].get(key, {})
            if row.get(dimension) is not None or row.get(nominal) is not None:
                candidates.add(key)
            elif not any(
                row.get(field) is not None
                for field in ("rated_hz", "length_cm", "nominal_hz", "nominal_cm")
            ):
                unrated.add(key)
        # Require a source for an unrated device only in actionable context.
        if dimension == "rated_hz" and re.search(
            r"\b(tune|set|cover|rated|range|dial)\w*\b", local
        ):
            candidates.update(unrated - {"recon-sdr"})
        return candidates


def _hardware_claim(issues, claim, manifest, key, badges, built_in):
    binding = manifest["hardware_keys"].get(key)
    badge = badges.get(key)
    if (
        not binding
        or not binding.get("parts")
        or (key not in built_in and key not in badges)
        or binding.get("built_in") is not (key in built_in)
        or binding.get("badge") != badge
    ):
        claim.add(
            issues,
            "hardware_key",
            key,
            f"{key!r} has no matching manifest and console hardware binding",
        )
    for part_id in (binding or {}).get("parts", []):
        if not _allowed(part_id, manifest["parts"].get(part_id)):
            claim.add(issues, "class", part_id, f"{key!r} binds an unavailable part")
        if (
            part_id == "flipper-zero"
            and manifest["owner_marker"].casefold() not in (badge or "").casefold()
        ):
            claim.add(
                issues, "owner_label", part_id, f"{key!r} badge {badge!r} does not name ownership"
            )


def _tile_claim(issues, claim, binding, parts):
    if (
        not binding
        or binding.get("title") != claim.text
        or binding.get("disposition")
        not in {
            "topic",
            "part",
            "non-equipment",
        }
    ):
        claim.add(
            issues, "tile", claim.text, "no reviewed disposition for this tile title or subtitle"
        )
        return
    bound_parts = binding.get("parts", [])
    if binding["disposition"] == "part" and not bound_parts:
        claim.add(issues, "tile", claim.text, "part tile has no manifest parts")
    for key in bound_parts:
        if not _allowed(key, parts.get(key)):
            claim.add(issues, "class", key, f"tile binds unavailable part {key!r}")


def _kit_table(text):
    lines = text.splitlines()
    assert lines.count(KIT_HEADING) == 1, f"{QUICKSTART}: expected one {KIT_HEADING} heading"
    start = lines.index(KIT_HEADING) + 1
    assert lines[start : start + 2] == ["| Piece | Lessons |", "|---|---|"], (
        f"{QUICKSTART}:{start + 1}: cannot locate the kit table"
    )
    for i in range(start + 2, len(lines)):
        row = lines[i]
        if not row.startswith("|"):
            break
        cells = [cell.strip() for cell in row.strip("|").split("|")]
        assert len(cells) == 2, f"{QUICKSTART}:{i + 1}: expected two kit-table cells"
        yield i + 1, row, *cells


def _quickstart_labels(claim, row_parts, manifest, positions, issues):
    allowed = {
        int(lid)
        for part in row_parts
        for lid in manifest["parts"].get(part, {}).get("lessons", [])
        if str(lid).isdigit()
    }
    for match in re.finditer(
        r"\b(?:M\d+|Lesson\s+\d+|L\d+)(?:\s*(?:to|[-–])\s*L\d+)?\b", claim.text
    ):
        label = match.group()
        if not label.startswith("L") or label.startswith("Lesson"):
            claim.add(issues, "quickstart_label", label, "use the learner-facing L-number")
            continue
        numbers = [int(n) for n in re.findall(r"\d+", label)]
        for number in range(min(numbers), max(numbers) + 1):
            if positions.get(number) not in allowed:
                claim.add(
                    issues,
                    "quickstart_label",
                    f"L{number}",
                    "no built lesson using this row's part",
                )


def _quickstart_row(scanner, issues, line, part, text, positions):
    scope = f"doc:{QUICKSTART}"
    where = f"row:{part}"
    source = f"{QUICKSTART}:{line}"
    first = Claim(scope, where, source, part)
    second = Claim(scope, where, source, text)
    row_parts = {key for _, _, kind, key in scanner.hits(_norm(part)) if kind == "part"}
    # Fit/ownership notes can name another part, but they do not own the row's L-number.
    primary = re.sub(r"\([^()]*\)", "", part)
    hits = [list(scanner.hits(_norm(piece))) for piece in re.split(r"\s+\+\s+", primary)]
    primary_parts = {key for piece in hits for _, _, kind, key in piece if kind == "part"}
    if (
        any(not any(kind == "part" for _, _, kind, _ in piece) for piece in hits)
        or any(not _allowed(key, scanner.manifest["parts"].get(key)) for key in row_parts)
        or any(kind == "off_list" for piece in hits for _, _, kind, _ in piece)
    ):
        first.add(issues, "quickstart_row", part, "table lists equipment outside the approved kit")
    scanner.scan(first, issues)
    scanner.scan(
        second,
        issues,
        document_parts=primary_parts,
        default_antenna="ant500" if not primary_parts else None,
    )
    _quickstart_labels(second, primary_parts, scanner.manifest, positions, issues)


def _stock_range(issues, pack, lesson, manifest):
    if (
        "rtl-sdr" not in lesson.hardware
        or lesson.uses_apt
        or (lesson.band_map or {}).get("status") == "replay-only"
    ):
        return
    tune = lesson.tune or {"low_hz": DEFAULT_LOW, "high_hz": DEFAULT_HIGH}
    field_name = "tune" if lesson.tune else "default_sweep"
    claim = Claim(pack.scope, f"field:{field_name}", pack.at("tune", "center_hz"), "", pack)
    low, high = tune["low_hz"], tune["high_hz"]
    _check_range(
        issues,
        claim,
        manifest,
        _stock_path(pack, manifest),
        "rated_hz",
        low,
        high,
        f"live SDR sweep {low}–{high} Hz",
    )


def _static_tiles(source):
    # Only literal labels are subject to reviewed classification here. Unit names and lesson
    # needs are handled from their structured sources, not by matching the generic Jinja markup.
    for match in re.finditer(r'<a class="tile tile--track"[^>]*>(.*?)</a>', source, re.S):
        href = re.search(r'href="([^"]+)"', match.group()).group(1)
        for role in ("name", "sub"):
            for label in re.finditer(rf'class="tile__{role}"[^>]*>(.*?)<', match[1], re.S):
                for text in re.split(r"{%.*?%}", label[1], flags=re.S):
                    if text.strip():
                        line = source.count("\n", 0, match.start(1) + label.start(1)) + 1
                        yield href, role, text.strip(), line


def _live_stock(pack, lesson, claim, manifest):
    if (
        "rtl-sdr" in lesson.hardware
        and claim.where in {"stage:demo", "stage:try", "stage:operate", "stage:observe"}
        and not lesson.uses_apt
        and (lesson.band_map or {}).get("status") != "replay-only"
    ):
        return _stock_path(pack, manifest)
    return None


def _collect_kit(manifest, packs, accept=None, cleared=None):
    issues = {}
    accept = _load_accept() if accept is None else accept
    scanner = KitScanner(manifest, HARDWARE_BADGES, accept=accept)
    for key in sorted(
        set(HARDWARE_BADGES) | set(BUILT_IN_HARDWARE) | manifest["hardware_keys"].keys()
    ):
        label = HARDWARE_BADGES.get(key, key)
        entry = f'"{key}":' if key in HARDWARE_BADGES else "BUILT_IN_HARDWARE ="
        claim = Claim(
            "catalog:hardware",
            f"field:{key}",
            f"{LESSONS_SOURCE}:{_line(LESSONS_SOURCE, entry)}",
            label,
        )
        _hardware_claim(issues, claim, manifest, key, HARDWARE_BADGES, BUILT_IN_HARDWARE)
        scanner.scan(claim, issues)
    for part, row in manifest["parts"].items():
        claim = Claim("catalog:parts", f"field:{part}", KIT_MANIFEST, part)
        if not _allowed(part, row) or (
            row.get("integrated")
            and not (row.get("kit_class") == "shipped" and part.startswith("recon-"))
        ):
            claim.add(
                issues, "class", part, "invalid kit class, hand-over unit or integrated binding"
            )
    for part, aliases in manifest["aliases"].items():
        for alias in aliases:
            if not _allowed(part, manifest["parts"].get(part)) or "reference recon" in _norm(alias):
                Claim("catalog:aliases", f"field:{part}", KIT_MANIFEST, alias).add(
                    issues, "class", part, f"invalid alias binding: {alias!r}"
                )

    lessons = {lid: pack.parsed() for lid, pack in packs.items()}
    for lid, pack in packs.items():
        lesson = lessons[lid]
        for i, key in enumerate(pack.raw.get("hardware", [])):
            claim = Claim(pack.scope, "field:hardware", pack.at("hardware", i), key, pack)
            _hardware_claim(issues, claim, manifest, key, HARDWARE_BADGES, BUILT_IN_HARDWARE)
            if key not in BUILT_IN_HARDWARE:
                scanner.scan(
                    Claim(
                        pack.scope, "field:tile", claim.source, HARDWARE_BADGES.get(key, key), pack
                    ),
                    issues,
                )
        for claim in _pack_claims(pack):
            scanner.scan(claim, issues, default_antenna=_live_stock(pack, lesson, claim, manifest))
        _stock_range(issues, pack, lesson, manifest)

    for unit in UNITS:
        scope = f"unit:{unit.id}"
        claim = Claim(
            scope,
            "field:title",
            f"{UNITS_SOURCE}:{_line(UNITS_SOURCE, f'Unit({unit.id},')}",
            unit.title,
        )
        _tile_claim(issues, claim, manifest["tiles"].get(scope), manifest["parts"])
        scanner.scan(claim, issues)
    # These fixed tracks are topics, not equipment. Any other literal title/subtitle needs review.
    static = {
        ("/exam", "name"): {"License exam"},
        ("/exam", "sub"): {"Trainer disabled", "Technician study"},
        ("/operate", "name"): {"Operator mode"},
        ("/operate", "sub"): {"The radios, no script"},
    }
    for href, role, label, line in _static_tiles(_text(TILE_TEMPLATE)):
        claim = Claim(
            "catalog:home",
            f"field:{'title' if role == 'name' else 'subtitle'}",
            f"{TILE_TEMPLATE}:{line}",
            label,
        )
        binding = (
            {"title": label, "disposition": "non-equipment"}
            if label in static.get((href, role), ())
            else None
        )
        _tile_claim(issues, claim, binding, manifest["parts"])
        scanner.scan(claim, issues)

    positions = {pack.position: lid for lid, pack in packs.items()}
    quickstart = _text(QUICKSTART)
    for line, _, part, text in _kit_table(quickstart):
        _quickstart_row(scanner, issues, line, part, text, positions)
    in_box = False
    for line, text in enumerate(quickstart.splitlines(), 1):
        if text.startswith("## "):
            in_box = text == "## What's in the box"
        if in_box and text and not text.startswith("## "):
            # The listed tuner coverage is not an antenna rating.
            scanner.scan(
                Claim(
                    f"doc:{QUICKSTART}",
                    "field:contents",
                    f"{QUICKSTART}:{line}",
                    text,
                    scan_range=False,
                ),
                issues,
            )
    for line, text in enumerate(_text(README).splitlines(), 1):
        if line > 1 and text.startswith("#"):
            break
        scanner.scan(Claim(f"doc:{README}", "field:intro", f"{README}:{line}", text), issues)

    # Source model of /bands. Catalog notes are only visible when a built row uses them.
    band_eligible = {}
    for lid, lesson in lessons.items():
        if (
            not lesson.hardware
            or lesson.tune is not None
            or "rtl-sdr" in lesson.hardware
            or (lesson.band_map or {}).get("note")
            or any(key in RADIO_NOTE for key in lesson.hardware)
        ):
            band_eligible[lid] = lesson
        else:
            pack = packs[lid]
            Claim(pack.scope, "field:band-map", pack.at("hardware"), "", pack).add(
                issues,
                "hardware_key",
                lesson.hardware[0],
                "off-dial lesson has no RADIO_NOTE or pack note",
            )
    band_map = build_map(band_eligible)
    for row in (*band_map.dial_rows, *band_map.off_dial):
        pack = packs[row.lesson_id]
        lesson = lessons[row.lesson_id]
        stock = (
            _stock_path(pack, manifest)
            if row.kind != "off-dial" and row.status != "replay-only"
            else None
        )
        scanner.scan(
            Claim(pack.scope, "field:band-map-title", pack.at("title"), row.title, pack),
            issues,
            default_antenna=stock,
        )
        if row.note:
            source = (
                pack.at("band_map", "note")
                if (lesson.band_map or {}).get("note")
                else f"{BANDMAP_SOURCE}:{_line(BANDMAP_SOURCE, row.note)}"
            )
            scanner.scan(
                Claim(pack.scope, "field:band-map-note", source, row.note, pack),
                issues,
                default_antenna=stock,
            )

    for solo in SOLOS:
        if not solo_is_audited(solo, SOLO_AUDITS):
            continue
        scope = f"unit:{solo.unit_id}" if solo.unit_id is not None else "catalog:capstone"
        scanner.scan(
            Claim(
                scope,
                f"field:{solo.id}.title",
                f"{SOLOS_SOURCE}:{_line(SOLOS_SOURCE, solo.title)}",
                solo.title,
            ),
            issues,
        )
        for leg in solo.legs:
            stock = "ant500" if instrument(leg.instrument).radio == "rtl-sdr" else None
            for field_name in ("clue", "hardware_note"):
                text = getattr(leg, field_name)
                claim = Claim(
                    scope,
                    f"field:{solo.id}.{leg.slot}.{field_name}",
                    f"{SOLOS_SOURCE}:{_line(SOLOS_SOURCE, text[:35])}",
                    text,
                )
                scanner.scan(claim, issues, default_antenna=stock)
            if stock:
                claim = Claim(
                    scope,
                    f"field:{solo.id}.{leg.slot}.band_hz",
                    f"{SOLOS_SOURCE}:{_line(SOLOS_SOURCE, leg.band_label.split('–')[0])}",
                    "",
                )
                for lo, hi in leg.band_hz:
                    _check_range(
                        issues,
                        claim,
                        manifest,
                        stock,
                        "rated_hz",
                        lo,
                        hi,
                        f"live Solo {lo}–{hi} Hz",
                    )
    if cleared is not None:
        cleared.update(scanner.cleared)
    return issues


def _kit_control_scanner():
    def part(kit_class, **fields):
        return {"kit_class": kit_class, "type": "device", **fields}

    manifest = {
        "parts": {
            "ant500": part(
                "shipped",
                type="telescopic antenna",
                rated_hz=[75_000_000, 1_000_000_000],
                length_cm=[20, 88],
            ),
            "flipper-zero": part("recipient-owned"),
            "orbic": part("handover", unit=15, lessons=[19]),
            "power-supply": part("shipped"),
            "unlisted": part("bench"),
        },
        "hardware_keys": {
            "flipper": {"parts": ["flipper-zero"], "built_in": False, "badge": "Your own Flipper"},
        },
        "aliases": {
            "ant500": ["ANT500"],
            "orbic": ["Orbic"],
            "flipper-zero": ["Flipper Zero", "Flipper"],
            "power-supply": ["power supply"],
            "unlisted": ["special widget"],
        },
        "off_list": {
            key: {"reason": "not on the kit", "scope": "local claim"}
            for key in ("test fixture", "rod", "load", "handheld")
        },
        "owner_marker": OWNER_MARKER,
    }
    badges = {"flipper": "Your own Flipper"}
    return KitScanner(manifest, badges), manifest


def _kit_controls():
    scanner, manifest = _kit_control_scanner()
    issues = {}
    tile = Claim("unit:1", "field:title", "control:1", "No vocabulary here")
    _tile_claim(issues, tile, None, manifest["parts"])
    _hardware_claim(
        issues, Claim("lesson:1", "field:hardware", "control:2", "extra"), manifest, "extra", {}, ()
    )
    assert set(issues) == {
        "kit.tile|unit:1|field:title|No vocabulary here",
        "kit.hardware_key|lesson:1|field:hardware|extra",
    }, "an unreviewed title and a hardware need without a binding must fail independently"

    token = "Fit the test‑fixture."
    raw = {
        "type": "intro",
        "title": token,
        "concept": token,
        "verdict": token,
        "stages": dict.fromkeys(REQUIRED_STAGES["intro"], token),
        "choices": [{"key": "test fixture", "label": token}],
        "check": {
            "prompt": token,
            "choices": [{"key": "test fixture", "label": token, "why": token}],
        },
        "hints": [token],
        "quiz": [{"prompt": token, "answer": token}],
        "artifact": token,
        "sort": [{"text": token, "why": token, "cite": token}],
        "answer": ["test fixture"],
        "sources": [token],
        "command": token,
    }
    pack = Pack(1, raw, "control.yaml", 1)
    claims = list(_pack_claims(pack))
    assert Counter(claim.where for claim in claims) == {
        "field:title": 1,
        "stage:frame": 1,
        "stage:demo": 1,
        "stage:try": 1,
        "stage:predict": 2,
        "stage:observe": 1,
        "stage:explain": 3,
        "stage:check": 3,
        "field:hints": 1,
        "field:quiz": 1,
        "field:artifact": 1,
        "field:sort": 2,
    }, "scan every kind of visible pack copy but not answers, identifiers, sources or commands"
    for claim in claims:
        assert set(scanner.scan(claim, {})) == {f"kit.off_list|lesson:1|{claim.where}|test fixture"}

    def predict_issues(answer, stem):
        predict_raw = {
            "type": "intro",
            "stages": {"predict": stem},
            "choices": [
                {"key": "disk", "label": "A computer's disk"},
                {"key": "card", "label": "A memory card"},
            ],
            "answer": [answer],
        }
        predict_pack = Pack(1, predict_raw, "control.yaml", 1)
        issues = {}
        for claim in _pack_claims(predict_pack):
            scanner.scan(claim, issues, default_antenna="ant500")
        return set(issues)

    external_computer = {"kit.class|lesson:1|stage:predict|computer"}
    assert not predict_issues("card", "Where does the capture go?")
    assert predict_issues("disk", "Where does the capture go?") == external_computer
    assert predict_issues("card", "Plug the kit into a computer.") == external_computer

    def scan(text, pack=None, stock=None, scanner=scanner):
        return scanner.scan(
            Claim("lesson:1", "stage:try", "control:3", text, pack), {}, default_antenna=stock
        )

    assert not scan("Rod and staff. Load the file. On the handheld")
    assert set(scan("Fit the antenna rod.")) == {"kit.off_list|lesson:1|stage:try|rod"}
    assert not scan("Use the Orbic and the power supply.")
    assert set(scan("Fit the special widget.")) == {"kit.class|lesson:1|stage:try|unlisted"}
    assert set(scan("Read the Flipper Zero.", pack)) == {
        "kit.owner_label|lesson:1|stage:try|flipper-zero"
    }
    pack.raw["hardware"] = ["flipper"]
    assert set(
        scan("Read the Flipper Zero.", pack, scanner=KitScanner(manifest, {"flipper": "Flipper"}))
    ) == {
        "kit.owner_label|lesson:1|stage:try|flipper-zero",
    }
    assert not scan("Read the Flipper Zero.", pack)
    for words in (
        "75 MHz",
        "1 GHz",
        "20 cm",
        "88 cm",
        "0.20 m",
        "75000 kHz",
        "1000000000 Hz",
        "88–108 MHz",
    ):
        assert not scan(f"Set the ANT500 to {words}."), words
    for words in ("6.9 cm", "8.2 cm", "1090 MHz", "0.069 m", "74–88 MHz", "990 MHz–1.09 GHz"):
        assert set(scan(f"Set the ANT500 to {words}.")) == {
            "kit.range|lesson:1|stage:try|ant500"
        }, words
    reviewed = (
        "Calculate the quarter wavelength at 1090 MHz on paper for the ANT500.",
        "Replay the ANT500 capture at 1090 MHz.",
        "1090 MHz is above the ANT500's rated range of 75 MHz to 1 GHz.",
        "Set Rate, the sample rate, to 500 kHz.",
        "The Recon sweeps 20 MHz in steps with no audio.",
        "The span includes a 2 m simplex segment.",
    )
    for words in reviewed:
        assert set(scan(words, stock="ant500")) == _ANT500_TRY_ISSUES, words
    assert "accept" in inspect.signature(KitScanner).parameters
    assert "_pin" in globals()
    accept = {
        ("lesson:1", hashlib.sha256(_pin(words.removesuffix(".")).encode("utf-8")).hexdigest()):
        "This number does not set the stock antenna."
        for words in reviewed
    }
    listed = KitScanner(manifest, scanner.badges, accept=accept)
    for words in reviewed:
        assert not scan(words, stock="ant500", scanner=listed), words
    assert listed.cleared == set(accept)
    assert not scan("Tune the ANT500 for the 70 cm band.", stock="ant500")
    assert not scan("162.55 MHz is a national Weather Radio channel.", stock="ant500")
    assert not scan("The ANT500 at 1.2 GHz–90 cm.", stock="ant500")
    assert not scanner.scan(
        Claim("lesson:1", "stage:try", "control:3", "The ANT500 at 20 MHz.", scan_range=False),
        {},
    )
    # The same weather value is out of range for a part with only a 915 MHz nominal rating.
    manifest["parts"]["nominal-whip"] = {"nominal_hz": 915_000_000}
    assert set(scan("162.55 MHz is a national Weather Radio channel.", stock="nominal-whip")) == {
        "kit.range|lesson:1|stage:try|nominal-whip"
    }
    for words in (
        "Tune the ANT500 to 1090 MHz.",
        "Tune to 1090 MHz, above the ANT500's rated range.",
        "Tune the ANT500 to 500 kHz.",
        "Extend the ANT500 to 2 m.",
    ):
        assert set(scan(words, stock="ant500")) == {"kit.range|lesson:1|stage:try|ant500"}, words
    for word in ("phone", "computer"):
        assert not scan(f"If you have a {word}, use it.")
        assert set(scan(f"Use your {word} to finish.")) == {f"kit.class|lesson:1|stage:try|{word}"}
    assert set(scan("Plug in a separate charger.")) == {"kit.class|lesson:1|stage:try|charger"}
    assert not scan("Use the power supply or a charger if you have one.")
    assert set(scan("Use a phone if you have an antenna.")) == {
        "kit.class|lesson:1|stage:try|phone",
    }

    for label in ("M7", "Lesson 19", "L19", "L26"):
        issues = {}
        _quickstart_row(scanner, issues, 1, "Orbic", label, {26: 19, 19: 39})
        assert bool(issues) == (label != "L26"), (label, issues)
    issues = {}
    _quickstart_row(scanner, issues, 1, "Orbic", "L26", {26: 39})
    assert set(issues) == {f"kit.quickstart_label|doc:{QUICKSTART}|row:Orbic|L26"}
    issues = {}
    _quickstart_row(scanner, issues, 1, "Orbic", "Set it next to the reference Recon.", {26: 19})
    assert set(issues) == {f"kit.class|doc:{QUICKSTART}|row:Orbic|reference Recon"}
    _check_comparer("kit")


_NO_ANSWER = object()
_COMPUTER_CHIP_ISSUES = {"kit.class|lesson:1|stage:predict|computer"}
_ANT500_TRY_ISSUES = {"kit.range|lesson:1|stage:try|ant500"}


def _predict_claim_issues(raw):
    scanner, _ = _kit_control_scanner()
    pack = Pack(1, raw, "control.yaml", 1)
    issues = {}
    try:
        for claim in _pack_claims(pack):
            scanner.scan(claim, issues, default_antenna="ant500")
    except TypeError as exc:
        return type(exc).__name__, str(exc)
    return set(issues)


@pytest.mark.parametrize(
    ("keys", "answer", "expected"),
    [
        pytest.param(("disk", "card"), [" disk "], _COMPUTER_CHIP_ISSUES, id="padded-key"),
        pytest.param(("disk", "card"), "disk", _COMPUTER_CHIP_ISSUES, id="scalar-correct"),
        pytest.param(("disk", "card"), ["card"], set(), id="list-wrong"),
        pytest.param(("disk", "card"), "card", set(), id="scalar-wrong"),
        pytest.param(("a", "ab"), "ab", set(), id="scalar-prefix"),
        pytest.param(("disk", "card"), _NO_ANSWER, _COMPUTER_CHIP_ISSUES, id="missing-answer"),
        pytest.param(("disk", "card"), None, _COMPUTER_CHIP_ISSUES, id="null-answer"),
        pytest.param(("disk", "card"), [], _COMPUTER_CHIP_ISSUES, id="empty-answer"),
    ],
)
def test_kit_predict_claims_follow_the_lessons_accepted_keys(keys, answer, expected):
    raw = {
        "type": "intro",
        "stages": {"predict": "Where does the capture go?"},
        "choices": [
            {"key": keys[0], "label": "A computer's disk"},
            {"key": keys[1], "label": "A memory card"},
        ],
    }
    if answer is not _NO_ANSWER:
        raw["answer"] = answer
    assert _predict_claim_issues(raw) == expected


def test_kit_correct_chips_match_the_loader_on_every_shipped_pack():
    for pack in _load_packs().values():
        lesson = parse_lesson(pack.raw)
        if "predict" not in lesson.stage_order:
            continue
        sources = {pack.at("choices", i, "label") for i in range(len(lesson.choices))}
        labels = [
            claim.text for claim in _pack_claims(pack)
            if claim.where == "stage:predict" and claim.source in sources
        ]
        assert labels == [
            choice["label"] for choice in lesson.choices if choice["key"] in lesson.answer
        ], pack.source


def _try_claim_issues(sentence):
    scanner, _ = _kit_control_scanner()
    claim = Claim("lesson:1", "stage:try", "control:3", sentence)
    return set(scanner.scan(claim, {}, default_antenna="ant500"))


@pytest.mark.parametrize(
    "sentence",
    [
        pytest.param("Dial the ANT500 to 1.2 GHz even though it is outside its rated range.",
                     id="dial-above-rating"),
        pytest.param("At 1.2 GHz, outside the ANT500's rated range, tune the antenna.",
                     id="action-after-rating"),
        pytest.param("Set the ANT500 center frequency, not the sample rate, to 500 kHz.",
                     id="not-the-sample-rate"),
        pytest.param("Tune the ANT500 to 20 MHz in small steps.", id="tune-in-steps"),
        pytest.param("Dial the ANT500 to 20 MHz in small steps.", id="dial-in-steps"),
        pytest.param("The ANT500 was tuned to 20 MHz in small steps.", id="tuned-in-steps"),
        pytest.param("Keep tuning the ANT500 to 20 MHz in small steps.", id="tuning-in-steps"),
        pytest.param(
            "Take 20 MHz in small steps and tune the ANT500 there.",
            id="verb-after-value-in-steps",
        ),
        pytest.param(
            "20 MHz in small steps is where you dial the ANT500.",
            id="dial-after-value-in-steps",
        ),
        pytest.param("Park the ANT500 at 20 MHz in small steps.", id="park-in-steps"),
        pytest.param("Move the ANT500 to 20 MHz in small steps.", id="move-in-steps"),
        pytest.param("Dial the ANT500 to 20 MHz wide.", id="dial-wide"),
        pytest.param("Extend the ANT500 to its 2 m simplex setting, measured from base to tip.",
                     id="simplex-fitted-length"),
        pytest.param("Set the ANT500 to 1.2 GHz even though it is outside its rated range.",
                     id="set-above-rating"),
        pytest.param("Set the sample rate and tune the ANT500 center to 500 kHz.",
                     id="sample-rate-near-tune"),
        pytest.param("For simplex operation extend the ANT500 to 2 m before fitting it.",
                     id="simplex-before-fitted-length"),
        pytest.param("Set Rate, the sample rate, to 500 kHz, then tune the ANT500 to 1.2 GHz.",
                     id="sample-rate-then-tune"),
        pytest.param("The span includes a 2 m simplex segment, so extend the ANT500 to 2 m.",
                     id="simplex-segment-then-extend"),
        pytest.param("1090 MHz is above the ANT500's rated range, so tune the ANT500 to 1090 MHz.",
                     id="comparison-then-tune"),
        pytest.param("Adjust the ANT500 to 20 MHz in small steps.", id="adjust-in-steps"),
        pytest.param(
            "Adjust the Recon to 20 MHz in small steps with the stock ANT500.",
            id="adjust-the-recon-stock",
        ),
        pytest.param(
            "Try centring the sweep at 20 MHz in small steps with the stock ANT500.",
            id="centring-in-steps",
        ),
        pytest.param(
            "Keep centering the ANT500 sweep on 20 MHz in small steps.", id="centering-in-steps"
        ),
        pytest.param("Set the ANT500 to 20 MHz in small steps.", id="set-in-steps"),
        pytest.param("The ANT500 at 20 MHz in small steps.", id="no-verb-in-steps"),
        pytest.param("20 MHz in small steps with the ANT500.", id="no-verb-before-part"),
        pytest.param("A 20 MHz wide sweep with the ANT500.", id="no-verb-wide"),
        pytest.param("The ANT500 sweep is 20 MHz wide.", id="no-verb-width-is"),
        pytest.param("In this recording, tune the ANT500 to 1.2 GHz.", id="recording-wording"),
        pytest.param("In this recording the ANT500 covers 1.2 GHz.", id="no-verb-recording"),
        pytest.param("This is hypothetical: the ANT500 at 1.2 GHz.", id="hypothetical-wording"),
        pytest.param("The ANT500 on a 2 m amateur band.", id="amateur-band-length"),
        pytest.param("Set the sample rate to 500 kHz.", id="plain-sample-rate"),
        pytest.param(
            "Use a 20 MHz wide sweep on the Recon to compare it with the single channel.",
            id="use-wide-note",
        ),
        pytest.param("1090 MHz is above the ANT500's rated range of 75 MHz to 1 GHz.",
                     id="unlisted-rating-comparison"),
        pytest.param(
            "This scope is a labelled worked example with made-up planes, not a reception: "
            "1090 MHz is above the ANT500's rated 75 MHz to 1 GHz.",
            id="unlisted-worked-comparison",
        ),
        pytest.param("Set Rate, the sample rate, to 500 kHz.", id="unlisted-sample-rate-target"),
        pytest.param(
            "The Recon sweeps 20 MHz in steps with no audio.", id="unlisted-sweep-in-steps"
        ),
        pytest.param("The Recon sweep is 20 MHz wide.", id="unlisted-sweep-width"),
        pytest.param("The span includes a 2 m simplex segment.", id="unlisted-simplex-segment"),
        pytest.param("The ANT500 is rated 75 MHz to 1 GHz, so 1.2 GHz is outside its rated range.",
                     id="unlisted-rating-then-comparison"),
    ],
)
def test_kit_range_exemptions_need_the_claims_own_wording(sentence):
    assert _try_claim_issues(sentence) == _ANT500_TRY_ISSUES


@pytest.mark.parametrize(
    "sentence",
    [
        pytest.param(
            "Use a wide sweep on the Recon to compare it with the single channel.",
            id="use-without-width",
        ),
        pytest.param("Tune the ANT500 to 146.520 MHz in small steps.", id="tune-in-rating"),
        pytest.param("Dial the ANT500 to 100 MHz wide.", id="width-in-rating"),
        pytest.param("Extend the ANT500 to 40 cm.", id="length-in-rating"),
        pytest.param("The ANT500 hears 146.520 MHz.", id="signal-in-rating"),
        pytest.param("The ANT500 is rated 75 MHz to 1 GHz.", id="rating-limits"),
    ],
)
def test_kit_range_exemptions_clear_only_non_actionable_wording(sentence):
    assert _try_claim_issues(sentence) == set()


@pytest.mark.parametrize(
    "verb",
    [
        "dial", "tune", "tuned", "tuning", "set", "adjust", "centre", "centring", "centering",
        "extend", "fit", "attach", "use", "move", "park", "slide", "nudge", "walk", "pull",
        pytest.param("", id="no-verb"),
    ],
)
@pytest.mark.parametrize(
    "shape",
    [
        pytest.param("{verb} the ANT500 to 20 MHz in small steps.", id="before-steps"),
        pytest.param("20 MHz in small steps on the ANT500 — {verb}.", id="after-steps"),
        pytest.param("The ANT500 sweep, {verb} at 20 MHz wide.", id="before-width"),
    ],
)
def test_kit_range_flags_do_not_depend_on_the_verb(verb, shape):
    assert _try_claim_issues(shape.format(verb=verb)) == _ANT500_TRY_ISSUES


def test_kit_accept_list_clears_only_the_pinned_sentence():
    assert "accept" in inspect.signature(KitScanner).parameters
    assert "_pin" in globals()
    control, manifest = _kit_control_scanner()
    width = "Use a 20 MHz wide sweep on the Recon to compare it with the single channel"
    dash = "The ANT500 sweep is 20 MHz wide — not a tune"
    mixed = (
        "The ANT500 sweep is 20 MHz wide with a test fixture and a Flipper Zero "
        "on the reference Recon"
    )
    entries = (width, dash, mixed, "The ANT500 at 100 MHz", "An unmatched sentence")
    keys = {
        text: ("lesson:1", hashlib.sha256(_pin(text).encode("utf-8")).hexdigest())
        for text in entries
    }
    scanner = KitScanner(
        manifest, control.badges, accept=dict.fromkeys(keys.values(), "The value is not a tune.")
    )

    def scan(text, scope="lesson:1"):
        claim = Claim(scope, "stage:try", "control:3", text, Pack(1, {}, "control.yaml", 1))
        return scanner.scan(claim, {}, default_antenna="ant500")

    assert set(scan(width + ".", "lesson:2")) == {"kit.range|lesson:2|stage:try|ant500"}
    assert not scan("The ANT500 at 100 MHz.")
    for edit in (width + " again", width.replace("20", "21"), dash.replace("—", "–")):
        assert set(scan(edit + ".")) == _ANT500_TRY_ISSUES
    assert not scanner.cleared

    for variant in (
        width, width.upper(), width.replace(" ", "  "), width.replace("20 MHz", "２０ ＭＨｚ"),
    ):
        assert not scan(variant + ".")
    assert not scan(dash + ".")
    combined = scan(width + ". The ANT500 at 30 MHz.")
    assert set(combined) == _ANT500_TRY_ISSUES
    witnesses = combined[next(iter(_ANT500_TRY_ISSUES))]
    assert len(witnesses) == 1 and "30 MHz" in next(iter(witnesses))
    assert set(scan(mixed + ".")) == {
        "kit.off_list|lesson:1|stage:try|test fixture",
        "kit.class|lesson:1|stage:try|reference Recon",
        "kit.owner_label|lesson:1|stage:try|flipper-zero",
    }
    assert scanner.cleared == {keys[text] for text in (width, dash, mixed)}


@pytest.mark.parametrize(
    ("stage", "hardware", "uses_apt", "band_map", "expected"),
    [
        *(pytest.param(stage, ["rtl-sdr"], False, None, "ant500", id=stage)
          for stage in ("demo", "try", "operate", "observe")),
        *(pytest.param(stage, ["rtl-sdr"], False, None, None, id=stage)
          for stage in ("explain", "predict", "frame")),
        pytest.param("demo", [], False, None, None, id="no-rtl-sdr"),
        pytest.param("demo", ["rtl-sdr"], True, None, None, id="apt"),
        pytest.param("demo", ["rtl-sdr"], False, {"status": "replay-only"}, None, id="replay-only"),
    ],
)
def test_kit_live_stock_is_structure_not_wording(stage, hardware, uses_apt, band_map, expected):
    assert "_live_stock" in globals()
    scanner, manifest = _kit_control_scanner()
    pack = Pack(1, {"hardware": hardware}, "control.yaml", 1)
    lesson = SimpleNamespace(hardware=hardware, uses_apt=uses_apt, band_map=band_map)
    sentence = "Adjust the Recon to 20 MHz in small steps."
    claim = Claim(pack.scope, f"stage:{stage}", pack.source, sentence, pack)
    stock = _live_stock(pack, lesson, claim, manifest)
    assert stock == expected
    assert set(scanner.scan(claim, {}, default_antenna=stock)) == (
        {f"kit.range|lesson:1|stage:{stage}|ant500"} if expected else set()
    )


def test_kit_rated_part_is_a_candidate_whatever_the_clause_says():
    control, manifest = _kit_control_scanner()
    manifest["parts"]["rated-receiver"] = {
        "kit_class": "shipped",
        "type": "receiver",
        "rated_hz": [100_000_000, 200_000_000],
    }
    manifest["aliases"]["rated-receiver"] = ["Control Receiver"]
    scanner = KitScanner(manifest, control.badges)
    claim = Claim("lesson:1", "stage:try", "control:3", "The Control Receiver at 20 MHz.")
    assert set(scanner.scan(claim, {})) == {"kit.range|lesson:1|stage:try|rated-receiver"}


@pytest.mark.parametrize(
    "defect",
    [
        "valid", "wildcard", "non-lesson", "wrong-digest", "unpinned", "multiline-reason",
        "empty-reason", "short-reason", "long-reason", "duplicate", "extra-key", "missing-key",
    ],
)
def test_kit_accept_list_form(tmp_path, defect):
    assert "_load_accept" in globals()
    if defect == "valid":
        assert len(_load_accept()) == 17
        return
    text = "the ant500 sweep is 20 mhz wide"
    reason = "20 MHz is a width, not a tune."
    scopes = {"wildcard": "lesson:*", "non-lesson": "unit:1"}
    if defect == "unpinned":
        text = text.upper()
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if defect == "wrong-digest":
        digest = "0" * 64
    reasons = {
        "multiline-reason": reason + "\nAnother line.",
        "empty-reason": "",
        "short-reason": "Width only.",
        "long-reason": "x" * 161,
    }
    row = {
        "id": f"{scopes.get(defect, 'lesson:1')}|{digest}",
        "reason": reasons.get(defect, reason),
        "text": text,
    }
    if defect == "extra-key":
        row["pattern"] = "*"
    if defect == "missing-key":
        del row["id"]
    rows = [row, row] if defect == "duplicate" else [row]
    fixture = tmp_path / "accept.json"
    fixture.write_text(json.dumps({"accept": rows, "version": 1}, indent=2, sort_keys=True) + "\n")
    bad_index = 1 if defect == "duplicate" else 0
    with pytest.raises(AssertionError, match=rf"\.accept\[{bad_index}\]"):
        _load_accept(fixture)


_ACCEPTED_KIT_RANGE_IDS = {
    f"kit.range|lesson:{lesson}|stage:{stage}|ant500"
    for lesson, stage in (
        (1, "demo"), (4, "observe"), (6, "demo"), (8, "demo"), (10, "observe"), (12, "demo"),
        (51, "demo"), (52, "explain"),
        (57, "try"), (58, "operate"), (58, "observe"), (61, "demo"),
    )
}


def test_kit_accept_list_is_exactly_what_the_shipped_packs_need():
    assert {"accept", "cleared"} <= inspect.signature(_collect_kit).parameters.keys()
    assert "_load_accept" in globals()
    manifest, packs = _read_manifest(), _load_packs()
    known = {row["id"] for row in _json(KNOWN_GAPS, ("kit", "term"))["kit"]}
    assert len(known) == 47
    assert known.isdisjoint(_ACCEPTED_KIT_RANGE_IDS)
    unlisted = _collect_kit(manifest, packs, accept={})
    assert unlisted.keys() - known == _ACCEPTED_KIT_RANGE_IDS, "\n".join(
        _difference(unlisted, lambda: known | _ACCEPTED_KIT_RANGE_IDS, strict=False)
    )
    cleared = set()
    assert _collect_kit(manifest, packs, cleared=cleared).keys() == known
    assert cleared == _load_accept().keys()


def test_quickstart_kit_table_rows():
    # Other lanes own the dipole row and the paragraphs around this table.
    table = list(_kit_table(_text(QUICKSTART)))
    rows = [raw for _, raw, _, _ in table]
    problems = [
        f"expected exactly one byte-exact row: {row}"
        for row in OWNED_ROWS_RENUMBERED if rows.count(row) != 1
    ]
    problems.extend(
        f"{QUICKSTART}:{i}: retired equipment row still listed: {part}"
        for i, _, part, _ in table
        if part.startswith(RETIRED_CELLS)
    )
    if all(rows.count(row) == 1 for row in OWNED_ROWS_RENUMBERED):
        order = [rows.index(row) for row in OWNED_ROWS_RENUMBERED]
        if order != sorted(order):
            problems.append("the owned rows are not in their documented order")
    problems.extend(
        f"{QUICKSTART}:{i}: use 'the Recon' in the kit table"
        for i, row, _, _ in table
        if "reference recon" in _norm(row)
    )
    assert not problems, "\n".join(problems)


def test_kit_manifest_lock():
    _kit_controls()
    manifest = _read_manifest()
    assert manifest["owner_marker"] == OWNER_MARKER, f"{KIT_MANIFEST}: wrong owner marker"
    assert manifest["reference_lengths_cm"] == {
        str(hz): cm for hz, cm in REFERENCE_LENGTHS.items()
    }, f"{KIT_MANIFEST}: quarter-wave reference lengths are not attainable ANT500 settings"
    stock = manifest["parts"].get("ant500", {})
    assert stock.get("rated_hz") == [75_000_000, 1_000_000_000], (
        f"{KIT_MANIFEST}: ANT500 rating is 75 MHz to 1 GHz, not the receiver's tuner range"
    )
    assert stock.get("length_cm") == [20, 88], (
        f"{KIT_MANIFEST}: ANT500 attainable length is 20 to 88 cm"
    )
    rows = _json(KNOWN_GAPS, ("kit", "term"))["kit"]
    retired = RETIRED_KIT_GAP_IDS & {row["id"] for row in rows}
    assert not retired, f"{KNOWN_GAPS}: retired kit ids still listed: {', '.join(sorted(retired))}"
    _assert_lock("kit", _collect_kit(manifest, _load_packs()))


def test_flipper_owner_label():
    # The same ownership fact must be visible before choosing the lesson and in the repo overview.
    problems = []
    badge = HARDWARE_BADGES.get("flipper", "")
    if OWNER_MARKER not in badge.casefold():
        problems.append(f"{LESSONS_SOURCE}: Flipper tile badge {badge!r} needs 'your own'")
    lines = [
        (i, line)
        for i, line in enumerate(_text(README).splitlines(), 1)
        if re.search(r"\bflipper\b", line, re.I)
    ]
    if not lines:
        problems.append(f"{README}: missing recipient-owned Flipper description")
    problems.extend(
        f"{README}:{i}: Flipper description needs 'your own': {line}"
        for i, line in lines
        if OWNER_MARKER not in line.casefold()
    )
    assert not problems, "\n".join(problems)


def test_lesson_60_programming_cable_is_named_in_kit_work_list():
    manifest = _read_manifest()
    packs = _load_packs()
    scanner = KitScanner(manifest, HARDWARE_BADGES)
    issues = {}
    for claim in _pack_claims(packs[60]):
        scanner.scan(claim, issues)
    cable_issues = {
        issue
        for issue in issues
        if issue.startswith("kit.off_list|lesson:60|stage:operate|") and "cable" in issue
    }
    assert cable_issues, (
        "lesson 60 operate requires an off-list programming cable that the kit lock must emit"
    )
    known_kit = {row["id"] for row in _json(KNOWN_GAPS, ("kit", "term"))["kit"]}
    assert cable_issues <= known_kit, (
        f"known_gaps.json must list lesson 60's programming cable gap(s): {sorted(cable_issues)}"
    )
    for phrase in (
        "No app or cable? Tap Next step.",
        "Without a cable, you can tune a frequency with the keypad.",
        "Read the version without a cable or a write.",
        "Send it to another radio with no phone or cable.",
    ):
        assert not scanner.scan(
            Claim("lesson:60", "stage:operate", "control:cable", phrase), {}
        ), phrase
    for phrase in (
        "On a computer with CHIRP-next and a cable, fill a CSV.",
        "Connect a programming cable to upload channels.",
    ):
        found = scanner.scan(Claim("lesson:60", "stage:operate", "control:cable", phrase), {})
        assert any(
            issue.startswith("kit.off_list|lesson:60|stage:operate|") and "cable" in issue
            for issue in found
        ), (phrase, found)


def test_unit_15_seated_sim_is_named_in_kit_manifest():
    manifest = _read_manifest()
    packs = _load_packs()
    orbic_fields = set(manifest["parts"]["orbic"])
    sim_parts = {
        part_id: row
        for part_id, row in manifest["parts"].items()
        if row.get("kit_class") == "handover"
        and row.get("unit") == 15
        and ("sim" in part_id.casefold() or "sim" in row.get("type", "").casefold())
    }
    assert sim_parts, "Unit 15 hand-over must name the seated SIM in kit_manifest.json"
    for part_id, row in sim_parts.items():
        assert _allowed(part_id, row), (
            f"{KIT_MANIFEST}: parts.{part_id} must be an allowed handover part"
        )
        assert set(row) == orbic_fields, (
            f"{KIT_MANIFEST}: parts.{part_id} must use the existing handover field shape"
        )
        assert 65 in row["lessons"], f"{KIT_MANIFEST}: parts.{part_id} must include lesson 65"
        assert part_id in manifest["hardware_keys"]["orbic-rayhunter"]["parts"], (
            f"{KIT_MANIFEST}: hardware_keys.orbic-rayhunter must bind {part_id}"
        )
        assert part_id in manifest["tiles"]["unit:15"]["parts"], (
            f"{KIT_MANIFEST}: tiles.unit:15 must bind {part_id}"
        )

    scanner = KitScanner(manifest, HARDWARE_BADGES)
    explain_claims = [c for c in _pack_claims(packs[65]) if c.where == "stage:explain"]
    recognized = {
        key
        for claim in explain_claims
        for _, _, kind, key in scanner.hits(_norm(claim.text))
        if kind == "part" and key in sim_parts
    }
    assert recognized, "KitScanner must recognize lesson 65's seated SIM claims as the Unit 15 SIM"
    for phrase in (
        "Use a seated SIM card for normal cellular signalling.",
        "Without a working SIM card, SIM-dependent checks can miss events.",
    ):
        assert not scanner.scan(
            Claim("lesson:65", "stage:explain", "control:sim", phrase, packs[65]), {}
        ), phrase
    known_kit = {row["id"] for row in _json(KNOWN_GAPS, ("kit", "term"))["kit"]}
    assert not any(
        issue.startswith("kit.") and "|lesson:65|" in issue and "sim" in issue.casefold()
        for issue in known_kit
    ), "known_gaps.json must not list a kit gap for lesson 65's seated SIM"
