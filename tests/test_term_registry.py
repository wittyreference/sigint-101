# ABOUTME: Offline term lock for what a lesson introduces, defines and shows before asking.
# ABOUTME: Resolves teaching evidence against raw pack fields and actual Jinja stage branches.

import re
from dataclasses import dataclass
from html import unescape

from jinja2 import DictLoader, Environment, FileSystemLoader, TemplateError, select_autoescape

from sigint101.lessons import INSTRUMENT_PANELS, OVERLAY_PANELS, LessonError, parse_lesson
from sigint101.spectrum import DEFAULT_HIGH, DEFAULT_LOW
from sigint101.units import teaching_order
from tests.test_kit_manifest import (
    HARDWARE_BADGES,
    KNOWN_GAPS,
    ROOT,
    Pack,
    _add,
    _allowed,
    _assert_lock,
    _check_comparer,
    _flipper_owned,
    _json,
    _load_packs,
    _read_manifest,
    _stock_path,
    _strings,
)

TERM_REGISTRY = "docs/curriculum/term_registry.json"
RETIRED_TERM_GAP_IDS = {
    "term.show_kind|lesson:13|stage:predict|adsb",
    "term.show_kind|lesson:52|stage:predict|adsb",
    "term.unresolved_locator|lesson:61|stage:predict|overload",
}
CONSOLE = "sigint101/templates/console.html"
APT_IMAGE = "sigint101/static/apt/noaa19-apt-2021-06-18.jpg"
PILOT_TERMS = {
    "recon": (1, 1),
    "receiver": (1, 1),
    "antenna": (1, 1),
    "sdr": (1, 1),
    "rtl-sdr": (1, 1),
    "frequency": (1, 2),
    "hz": (1, 2),
    "khz": (1, 2),
    "mhz": (1, 2),
    "band": (1, 3),
    "fm": (1, 3),
    "span": (1, 4),
    "bin": (1, 5),
    "sweep": (1, 5),
    "waterfall": (1, 6),
    "received-power": (1, 7),
    "stripe": (1, 7),
    "tune": (1, 10),
    "ant500": (2, 1),
    "front-end": (2, 1),
    "gain": (2, 1),
    "db": (2, 2),
    "noise-floor": (2, 3),
    "floor": (2, 3),
    "peak": (2, 3),
    "snr": (2, 4),
    "overload": (2, 9),
    "reference": (3, 1),
    "provenance": (3, 1),
    "ref": (3, 1),
    "baseline": (3, 3),
    "base": (3, 3),
    "fixed-share": (4, 1),
    "ppm": (4, 2),
    "sample": (4, 3),
    "stereo-pilot": (4, 4),
    "raw": (4, 12),
    "pilot-tolerance": (4, 12),
    "decoder": (13, 1),
    "dump1090": (13, 1),
    "traffic-scope": (13, 1),
    "nautical-mile": (13, 2),
    "bearing": (13, 3),
    "ft": (13, 6),
    "decryption-key": (13, 8),
    "radar-query": (13, 8),
    "adsb": (13, 13),
    "mode-s": (13, 14),
    "callsign": (13, 15),
    "aircraft-address": (13, 15),
    "uv-5r": (57, 2),
    "channel": (57, 3),
    "vfo-mr": (57, 3),
    "ab": (57, 4),
    "dual-watch": (57, 4),
    "squelch": (57, 15),
    "sql": (57, 15),
    "ptt": (57, 1),
    "noaa-weather-radio": (58, 2),
    "trace": (58, 4),
    "moni": (58, 8),
    "simplex": (58, 17),
    "pixel": (1, 5),
}
TEACHING_SEEDS = set(PILOT_TERMS) | {
    "clock-error", "sweep", "fft", "received-power", "usb-client", "broadcast-in-clear",
}
IN_HAND = {
    "cardputer-display": ("cardputer", r"\b(cardputer|screen|display|fresh phrase|meshtastic)\b"),
    "baofeng-display": ("baofeng", r"\b(baofeng|handheld|screen|display|vfo|mr|moni|sk2|fm)\b"),
    "detector-display": ("", r"\b(handheld|screen|display|alert|search screen)\b"),
}
LOOK = re.compile(
    r"\b(find|look|read|check|see|watch|compare|notice|observe|spot|point|press|open|shows?)\b",
    re.I,
)


def _match_text(text):
    return " ".join(text.casefold().split())


def _lid(value):
    return (
        int(value)
        if type(value) in (int, str) and str(value).isascii() and str(value).isdigit()
        else None
    )


@dataclass(frozen=True)
class Location:
    pack: Pack
    stage: str
    field: str
    x: tuple[int, int, int, int]
    end: int
    source: str
    text: str

    @property
    def description(self):
        lesson = f"pack {self.pack.id} (L{self.pack.position})"
        return f"{lesson} {self.stage}.{self.field} at {self.source}"


def _fields(pack, stage, field):
    """Yield visible text in reading order with its raw YAML field and display phase."""
    if stage == "check":
        check = pack.raw.get("check") or {}
        if field in {"prompt", "text"}:
            yield ("check", "prompt"), check.get("prompt"), 0
        for index, choice in enumerate(check.get("choices", [])):
            for kind, offset in (("label", 1), ("why", 1 + len(check["choices"]))):
                if field == f"{kind}:{choice.get('key')}":
                    yield ("check", "choices", index, kind), choice.get(kind), index + offset
        return
    if stage == "predict" and field.startswith("label:"):
        for index, choice in enumerate(pack.raw.get("choices", [])):
            if field == f"label:{choice.get('key')}":
                yield ("choices", index, "label"), choice.get("label"), 1 + index
        return
    if field == "text" or (field == "prompt" and stage == "predict"):
        yield ("stages", stage), pack.raw.get("stages", {}).get(stage), 0
        cues = pack.raw.get("cues") or {}
        if isinstance(cues, dict) and stage in cues:
            entry = cues.get(stage)
            if isinstance(entry, dict):
                for idx, mode in enumerate(("picture", "controls"), 1):
                    if mode in entry:
                        yield ("cues", stage, mode), entry.get(mode), idx
            else:
                yield ("cues", stage), entry, 1
        if stage == "explain":
            # The takeaway is after the explain prose. It never rides the Predict header.
            yield ("concept",), pack.raw.get("concept"), 1


def _locate(locator, packs, order):
    if not isinstance(locator, dict):
        return None, "no locator"
    lid, stage, field = _lid(locator.get("lesson")), locator.get("stage"), locator.get("field")
    anchor = locator.get("anchor")
    occurrence = locator.get("occurrence")
    pack = packs.get(lid)
    address = f"pack {lid or locator.get('lesson')} {stage}.{field}"
    if pack is None:
        return None, f"{address}: pack is not built (lesson_packs/)"
    address = f"{address} at {pack.at('stages', stage) if stage != 'check' else pack.at('check')}"
    if (
        stage not in pack.stage_order
        or stage != "check"
        and not pack.raw.get("stages", {}).get(stage)
    ):
        return None, f"{address}: stage is absent"
    if not isinstance(field, str) or not isinstance(anchor, str) or not anchor.strip():
        return None, f"{address}: locator needs a field and literal anchor"
    if occurrence is not None and (type(occurrence) is not int or occurrence < 1):
        return None, f"{address}: occurrence must be a one-based integer"

    matches = []
    sources = []
    for keys, text, phase in _fields(pack, stage, field):
        source = pack.at(*keys)
        sources.append(source)
        if not isinstance(text, str):
            continue
        bounded = rf"(?<!\w){re.escape(_match_text(anchor))}(?!\w)"
        for found in re.finditer(bounded, _match_text(text)):
            matches.append(
                Location(
                    pack,
                    stage,
                    field,
                    (order.index(lid), pack.stage_order.index(stage), phase, found.start()),
                    found.end(),
                    source,
                    text,
                )
            )
    if occurrence is None and len(matches) == 1:
        return matches[0], ""
    if occurrence is not None and occurrence <= len(matches):
        return matches[occurrence - 1], ""
    return (
        None,
        f"{address} ({', '.join(sources)}): {anchor!r} has {len(matches)} matching occurrences",
    )


def _same_phrase(left, right):
    # Overlapping literal anchors in one field can point to the same defining phrase.
    return left.x[:3] == right.x[:3] and max(left.x[3], right.x[3]) < min(left.end, right.end)


def _prior(left, right):
    return left.x <= right.x or _same_phrase(left, right)


def _available(part_id, pack, manifest):
    part = manifest["parts"].get(part_id)
    if not _allowed(part_id, part):
        return False
    if part["kit_class"] == "recipient-owned":
        return _flipper_owned(pack, manifest, HARDWARE_BADGES)
    if part["kit_class"] == "handover":
        return str(pack.id) in {str(lid) for lid in part.get("lessons", ())} or any(
            part_id in manifest["hardware_keys"].get(key, {}).get("parts", ())
            for key in pack.raw.get("hardware", ())
        )
    return True


def _fits_kit_sdr(pack, lesson, manifest):
    if "rtl-sdr" not in lesson.hardware:
        return False
    part = _stock_path(pack, manifest)
    row = manifest["parts"].get(part)
    if not _allowed(part, row) or row.get("rated_hz") is None:
        return False
    low, high = row["rated_hz"]
    tune = lesson.tune or {"low_hz": DEFAULT_LOW, "high_hz": DEFAULT_HIGH}
    return low <= tune["low_hz"] <= tune["high_hz"] <= high


class Shows:
    def __init__(self, manifest, packs, exists):
        self.manifest = manifest
        self.packs = packs
        self.pages = {}
        # Inject path membership for controls. The real hook does not open any recording.
        self.exists = exists
        self.env = Environment(
            loader=FileSystemLoader(ROOT / "sigint101/templates"),
            autoescape=select_autoescape(["html", "xml"]),
        )

    def screens(self, lid):
        # Cache a render shared by a lesson's evidence terms. The pack's stages still have
        # their raw field identity and source marks in the locator, outside the template.
        if lid in self.pages:
            return self.pages[lid]
        pack = self.packs[lid]
        lesson = self.parsed(pack)
        try:
            page = self.env.get_template("console.html").render(
                lesson=lesson,
                current_stage=lesson.stage_order[0],
                prediction_committed=False,
                committed_choice=None,
                predict_choices=lesson.choices,
                reached_at=0,
                tune_band=lesson.tune,
            )
        except TemplateError as exc:
            raise AssertionError(
                f"{CONSOLE}:{exc.lineno if hasattr(exc, 'lineno') else 1}: "
                f"pack {lid} (L{pack.position}): {exc}"
            ) from exc
        self.pages[lid] = lesson, page
        return self.pages[lid]

    def parsed(self, pack):
        # A removed stage is reported for all its consumers. It must not prevent evaluating
        # the remaining stages or be mistaken for surviving evidence in the rendered source.
        stages = pack.raw.get("stages", {})
        missing = {name for name in pack.stage_order if name != "check" and not stages.get(name)}
        if not missing:
            return pack.parsed()
        try:
            return parse_lesson(
                {
                    **pack.raw,
                    "stages": {**stages, **dict.fromkeys(missing, "[missing source stage]")},
                }
            )
        except (LessonError, TypeError, ValueError) as exc:
            raise AssertionError(pack.witness("schema", pack.at("stages"), str(exc))) from exc

    def rendered(self, pack, stage, anchor):
        lesson, page = self.screens(pack.id)
        matches = re.findall(
            rf'<section[^>]+data-stage="{re.escape(stage)}"[^>]*>.*?</section>', page, re.S
        )
        # In a split step the learner must see the words before or beside the display.
        # A later panel cannot supply evidence for an earlier, unrelated screen.
        for index, section in enumerate(matches):
            words = _match_text(unescape(re.sub(r"<[^>]*>", " ", section)))
            if anchor in words:
                return lesson, "\n".join(matches[index:index + 2])
        return lesson, ""

    def show_error(self, show, loc):
        kind, parts = show.get("kind"), show.get("parts")
        pack, stage = loc.pack, loc.stage
        if not isinstance(parts, list) or not all(isinstance(part, str) for part in parts):
            return "show parts must be a list of canonical part ids"
        unavailable = [part for part in parts if not _available(part, pack, self.manifest)]
        if unavailable:
            return f"kit cannot supply {', '.join(unavailable)}"
        if not isinstance(kind, str):
            return "no screen or object kind is declared"
        anchor = _match_text(loc.text)[loc.x[-1] : loc.end]
        lesson, screen = self.rendered(pack, stage, anchor)
        text = _match_text(unescape(re.sub(r"<[^>]*>", " ", screen)))
        # Feedback is conditional on a Check answer, but cannot teach before that Check.
        if not loc.field.startswith("why:") and anchor not in text:
            return f"{CONSOLE}: {loc.field} anchor is not rendered on this stage"
        family, _, key = kind.partition(":")
        if kind == "handheld":
            if ("baofeng" in lesson.hardware and _available("baofeng", pack, self.manifest)
                    and re.search(r"\b(uv-5r|handheld|ptt|a/b|tdr|vfo/mr|moni|channel)\b", anchor)):
                return None
            return "missing handheld control or display"
        if kind == "example":
            # A concrete example on a teaching screen can show a relationship or a value.
            if lesson.screens and any(
                s.step == stage and s.kind in {"text", "result"} and anchor in _match_text(s.text)
                for s in lesson.screens
            ):
                return None
            return "missing example on the named teaching screen"
        if family == "object":
            aliases = self.manifest.get("aliases", {}).get(key, [key.replace("-", " ")])
            if key == "cardputer-lora-cap":
                aliases = [*aliases, "cap", "LoRa add-on", "antenna socket"]
            referent = any(
                re.search(rf"(?<!\w){re.escape(_match_text(name))}(?!\w)", _match_text(loc.text))
                for name in aliases
            )
            if (
                _available(key, pack, self.manifest)
                and referent
                and LOOK.search(loc.text)
                and stage not in {"predict", "check"}
            ):
                return None
            return f"object {key!r} is unavailable or the stage has no concrete look/read step"
        if family == "panel" and key in IN_HAND:
            part_id, device_words = IN_HAND[key]
            if key == "detector-display":
                # Unit 16's handheld is a hand-over device, not the Marauder monitor board.
                candidates = {
                    part
                    for part, value in self.manifest["parts"].items()
                    if value.get("kit_class") == "handover" and value.get("unit") == 16
                }
            else:
                candidates = {part_id}
            if (
                any(_available(part, pack, self.manifest) for part in candidates)
                and LOOK.search(loc.text)
                and re.search(device_words, loc.text, re.I)
                and stage not in {"predict", "check"}
            ):
                return None
            return f"{kind} needs an available in-hand device and a concrete look/read step"
        if family == "recording" and key != "apt-image":
            if not re.fullmatch(r"[\w-]+", key):
                return f"invalid recording stem {key!r}"
            if f"sigmf:{key}" not in (pack.raw.get("recordings") or {}).values():
                return f"{pack.at('recordings')}: recording {key!r} is not declared by the pack"
            if all(self.exists(f"recordings/{key}.sigmf-{ext}") for ext in ("meta", "data")):
                return None
            return f"recordings/{key}.sigmf-meta and .sigmf-data must both be present"

        if kind == "waterfall":
            if re.search(r'<canvas\b[^>]*\bclass="waterfall"', screen) and _fits_kit_sdr(
                pack, lesson, self.manifest
            ):
                return None
            return (
                f"{CONSOLE}: no live waterfall on this stage or the SDR path is outside its rating"
            )
        if kind == "recording:apt-image":
            if (
                "data-apt-recording-panel" in screen
                and f'src="/{APT_IMAGE.removeprefix("sigint101/")}"' in screen
                and self.exists(APT_IMAGE)
            ):
                return None
            return f"{CONSOLE}: no backed APT image on this stage ({APT_IMAGE})"
        if kind == "worked_picture":
            for path in re.findall(r'<img\b[^>]*\bsrc="(/static/[^"]+)"', screen):
                if self.exists("sigint101" + path):
                    return None
            if re.search(r'<svg\b[^>]*(?:data-worked-picture|role="img")[^>]*>', screen):
                return None
            return f"{CONSOLE}: no reachable worked image or diagram, only copy"
        if family == "panel" and key in (*OVERLAY_PANELS, *INSTRUMENT_PANELS):
            marker = {
                "gain": "data-gain-meter",
                "provenance": "data-prov-panel",
                "apt": "data-apt-recording-panel",
            }.get(key, f"data-{key}-panel")
            if key not in lesson.panels or marker not in screen:
                return f"{CONSOLE}: this stage does not render the declared {key} panel"
            if key == "flipper" and not _flipper_owned(pack, self.manifest, HARDWARE_BADGES):
                return "Flipper panel needs a hardware key carrying the owner label"
            if key == "apt" and not self.exists(APT_IMAGE):
                return f"{APT_IMAGE}: the displayed recording is not present"
            if (
                "rtl-sdr" in lesson.hardware
                and key != "apt"
                and not _fits_kit_sdr(pack, lesson, self.manifest)
            ):
                return f"{key} panel needs a live SDR path within the antenna rating"
            return None
        return f"{CONSOLE}: unrecognized show kind {kind!r}"


def _item_witness(pack, stage, detail):
    key = ("check", "prompt") if stage == "check" else ("stages", stage)
    return pack.witness(stage, pack.at(*key), detail)


def _collect_terms(registry, packs, order, manifest, exists):
    issues = {}
    shows = Shows(manifest, packs, exists)
    terms, items, empty = (registry[key] for key in ("terms", "items", "empty_uses"))
    built = {
        f"{lid}.{stage}": (packs[lid], stage)
        for lid in order
        if lid in packs
        for stage in ("predict", "check")
        if stage in packs[lid].stage_order
        and (stage == "check" or packs[lid].raw.get("stages", {}).get(stage))
    }
    used = set()
    resolved = {}

    def catalog(rule, field, subject, detail):
        _add(
            issues,
            "term",
            rule,
            "catalog:term-registry",
            f"field:{field}",
            subject,
            f"{TERM_REGISTRY} {field}: {detail}",
        )

    for name, (pack, stage) in built.items():

        def consumer(rule, subject, detail):
            _add(
                issues,
                "term",
                rule,
                pack.scope,
                f"stage:{stage}",
                subject,
                _item_witness(pack, stage, detail),
            )

        if name not in items:
            consumer("unregistered_item", name, f"no item row in {TERM_REGISTRY}")
            continue
        item = items[name]
        uses = item.get("uses")
        if not isinstance(uses, list) or not all(isinstance(term, str) for term in uses):
            consumer("uses_missing", name, "item needs a uses list of canonical term ids")
            continue
        if len(uses) != len(set(uses)):
            consumer("uses_missing", name, "item repeats canonical term ids")
        reason = empty.get(name)
        if not uses and (not isinstance(reason, str) or not reason.strip()):
            consumer("uses_missing", name, "empty uses has no reviewed reason")
        if uses and name in empty:
            consumer("orphan", name, "nonempty uses still has an empty_uses row")

        for term in dict.fromkeys(uses):
            used.add(term)
            if term not in terms:
                consumer("uses_missing", term, f"term is not registered in {TERM_REGISTRY}")
                continue
            if term not in resolved:
                resolved[term] = _term_evidence(terms[term], packs, order, shows)
            evidence, problems = resolved[term]
            for rule, detail in problems:
                consumer(rule, term, detail)
            for role, loc in evidence.items():
                # Split Predict steps can teach before the question within the same step.
                if stage == "predict" and loc.pack.id == pack.id and loc.stage == stage:
                    screens = shows.parsed(pack).screens
                    anchor = _match_text(loc.text)[loc.x[-1]:loc.end]
                    if any(s.step == stage and s.kind == "text" and anchor in _match_text(s.text)
                           for s in screens):
                        continue
                if loc.x[:2] >= (order.index(pack.id), pack.stage_order.index(stage)):
                    consumer(
                        "order", term, f"{role} must precede its use; evidence is {loc.description}"
                    )

        if "same_case" in item:
            same = item["same_case"]
            before, before_err = _locate(same.get("try"), packs, order)
            asked, asked_err = _locate(same.get("predict"), packs, order)
            if (
                stage != "predict"
                or not before
                or not asked
                or not same.get("case", "").strip()
                or before.pack.id != pack.id
                or asked.pack.id != pack.id
                or asked.stage != "predict"
                or before.x[:2] >= asked.x[:2]
            ):
                consumer(
                    "unresolved_locator",
                    name,
                    f"invalid same-case evidence: {before_err or before.description}; "
                    f"{asked_err or asked.description}",
                )
            else:
                consumer(
                    "same_case",
                    name,
                    f"Predict repeats the case {same['case']!r}; "
                    f"taught at {before.description}, asked at {asked.description}",
                )

    for name in items.keys() - built.keys():
        lid = _lid(name.partition(".")[0])
        if lid in packs:
            pack, stage = packs[lid], name.partition(".")[2]
            _add(
                issues,
                "term",
                "orphan",
                pack.scope,
                f"stage:{stage}",
                name,
                _item_witness(pack, stage, "registry row has no built assessment"),
            )
        else:
            catalog("orphan", "items", name, "registry row has no built assessment")
    for name in empty.keys() - (items.keys() & built.keys()):
        catalog("orphan", "empty_uses", name, "empty-use reason has no built item row")
    for term in terms.keys() - used:
        if term not in TEACHING_SEEDS:
            catalog("orphan", "terms", term, "no assessment depends on this registered term")
        # Genuine teaching seeds need not have an assessment. Validate their existing evidence,
        # without turning an intentionally omitted role into an invented use.
        _, problems = _term_evidence(terms[term], packs, order, shows, unused=True)
        for rule, detail in problems:
            catalog(rule, "terms", term, detail)
    # A broken pack is not allowed to slip through because none of its items use a term.
    # Missing stages already named at their consumers need no duplicate issue.
    for pack in packs.values():
        for stage in pack.stage_order:
            if stage == "check" or pack.raw.get("stages", {}).get(stage):
                continue
            if not any(
                f"pack {pack.id} {stage}." in witness and "stage is absent" in witness
                for witnesses in issues.values()
                for witness in witnesses
            ):
                _add(
                    issues,
                    "term",
                    "unresolved_locator",
                    pack.scope,
                    f"stage:{stage}",
                    stage,
                    _item_witness(pack, stage, "required teaching stage is absent"),
                )
        if pack.id not in shows.pages:
            shows.parsed(pack)
    return issues


def _term_evidence(row, packs, order, shows, *, unused=False):
    evidence, problems = {}, []
    for role in ("introduce", "define", "show"):
        value = row.get(role)
        if unused and value is None:
            continue
        locator = value.get("locator") if role == "show" and isinstance(value, dict) else value
        loc, why = _locate(locator, packs, order)
        if loc is None:
            problems.append(("unresolved_locator", f"{role}: {why} ({TERM_REGISTRY})"))
        else:
            evidence[role] = loc
            if role == "show":
                error = shows.show_error(value, loc)
                if error:
                    problems.append(("show_kind", f"show at {loc.description}: {error}"))
    for first, second in (("introduce", "define"), ("define", "show"), ("introduce", "show")):
        if (
            first in evidence
            and second in evidence
            and not _prior(evidence[first], evidence[second])
        ):
            problems.append(
                (
                    "order",
                    f"{first} at {evidence[first].description} must precede "
                    f"{second} at {evidence[second].description}",
                )
            )
    return evidence, problems


def _term_controls():
    def raw(lid, **extra):
        return {
            "id": lid,
            "slug": f"control-{lid}",
            "title": "Source control",
            "concept": "Takeaway",
            "type": "intro",
            "hardware": ["rtl-sdr"],
            "panels": ["gain"],
            "stages": {
                "frame": "The GO    signal is a green light. Afterward, ready.",
                "demo": "Look at the GO signal on the meter and find the cap.",
                "try": "Compare the two settings.",
                "predict": "Does the light change?",
                "observe": "Look at the result.",
                "explain": "A late definition.",
            },
            **extra,
        }

    def loc(lesson, stage, anchor, field="text", **extra):
        return {"lesson": lesson, "stage": stage, "field": field, "anchor": anchor, **extra}

    check = {
        "prompt": "Check a case.",
        "choices": [
            {"key": "a", "label": "Here", "why": "A check-only explanation."},
            {"key": "b", "label": "There", "why": "Another choice."},
        ],
        "answer": "a",
    }
    packs = {
        9: Pack(9, raw(9), "control/9.yaml", 1),
        2: Pack(2, raw(2, check=check), "control/2.yaml", 2),
    }
    order = (9, 2)
    intro = loc(9, "frame", "signal is a green light")
    # One defining phrase, two overlapping anchors. Match case and whitespace but not a
    # substring inside a word, and do not treat the Check feedback as pre-question copy.
    define = loc(9, "frame", "GO signal is a green light")
    demo = loc(9, "demo", "Look at the GO signal")
    term = {
        "aliases": ["GO signal"],
        "introduce": intro,
        "define": define,
        "show": {"locator": demo, "kind": "waterfall", "parts": ["ant500"]},
    }
    registry = {
        "terms": {"go": term},
        "items": {
            "9.predict": {"uses": []},
            "2.predict": {"uses": ["go"]},
            "2.check": {"uses": ["go"]},
        },
        "empty_uses": {"9.predict": "No term in this item."},
    }
    manifest = {
        "parts": {
            "ant500": {
                "kit_class": "shipped",
                "type": "antenna",
                "rated_hz": [75_000_000, 1_000_000_000],
            },
            "cardputer-lora-cap": {"kit_class": "handover", "unit": 12, "lessons": [9]},
        },
        "hardware_keys": {},
        "owner_marker": "your own",
    }
    assets = {
        "recordings/clip.sigmf-meta",
        "recordings/clip.sigmf-data",
        "sigint101/static/course.png",
    }

    def collect():
        return _collect_terms(registry, packs, order, manifest, assets.__contains__)

    def consumers(rule):
        return {f"term.{rule}|lesson:2|stage:{stage}|go" for stage in ("predict", "check")}

    assert not collect(), "term introduced, defined and shown before both consumers"
    for field, anchor in (
        ("prompt", "Check a case"),
        ("label:a", "Here"),
        ("why:a", "check-only explanation"),
    ):
        resolved, problem = _locate(loc(2, "check", anchor, field), packs, order)
        assert resolved, problem
    assert _locate(loc(9, "frame", "GO sign"), packs, order)[0] is None, "anchors must be bounded"
    assert _locate(loc(9, "explain", "Takeaway"), packs, order)[0], "concept renders in Explain"

    text = packs[9].raw["stages"].pop("demo")
    assert set(collect()) == consumers("unresolved_locator"), "a cut stage must name both consumers"
    packs[9].raw["stages"]["demo"] = "Look at the meter and find the cap."
    assert set(collect()) == consumers("unresolved_locator"), (
        "a cut anchor must name both consumers"
    )
    packs[9].raw["stages"]["demo"] = text

    term["define"] = loc(9, "explain", "A late definition")
    assert set(collect()) == consumers("order"), (
        "definition cannot appear after the show in stage order"
    )
    term["define"] = define
    term["show"]["locator"] = loc(2, "observe", "Look at the result")
    assert set(collect()) == {"term.order|lesson:2|stage:predict|go"}, (
        "Observe can precede Check only"
    )
    term["show"]["locator"] = demo
    order = (2, 9)
    assert set(collect()) == consumers("order"), "teaching order, not id order, determines priority"
    order = (9, 2)

    for kind in ("prose", "panel:decode", "recording:unavailable", "worked_picture"):
        term["show"]["kind"] = kind
        assert set(collect()) == consumers("show_kind"), (
            f"{kind} does not show the concept on this stage"
        )
    term["show"]["kind"] = "panel:gain"
    assert not collect(), "the declared gain overlay is rendered"
    term["show"]["kind"] = "waterfall"
    old = term["show"]["locator"]
    term["show"]["locator"] = loc(9, "predict", "Does the light change")
    assert set(collect()) == consumers("show_kind"), "frozen Predict chrome is not a live canvas"
    term["show"]["locator"] = old

    term["show"]["kind"] = "object:cardputer-lora-cap"
    assert not collect(), "a concrete in-hand step can show an available part"
    term["show"]["kind"] = "object:dipole"
    assert set(collect()) == consumers("show_kind"), "off-kit objects cannot show the concept"
    term["show"]["kind"] = "recording:clip"
    assert set(collect()) == consumers("show_kind"), (
        "an existing recording still needs a pack binding"
    )
    packs[9].raw["recordings"] = {"demo": "sigmf:clip"}
    assert not collect(), "pack binding plus both paths suffice without reading recording bytes"
    assets.remove("recordings/clip.sigmf-data")
    assert set(collect()) == consumers("show_kind"), "the recording needs both path entries"

    # A worked image is checked using the same show detector with an isolated template.
    displays = Shows(manifest, packs, assets.__contains__)
    displays.env.loader = DictLoader(
        {
            "console.html": (
                '<section data-stage="demo"><img src="/static/course.png">'
                "<p>Look at the GO signal.</p></section>"
            )
        }
    )
    resolved, problem = _locate(demo, packs, order)
    assert resolved, problem
    assert not displays.show_error({"kind": "worked_picture", "parts": []}, resolved)
    words = '<section data-stage="demo"><p>Look at the GO signal.</p></section>'
    picture = '<section data-stage="demo"><img src="/static/course.png"></section>'
    spacer = '<section data-stage="demo">Another screen.</section>'
    for page, valid in ((words + picture, True), (picture + words, False),
                        (words + spacer + picture, False)):
        probe = Shows(manifest, packs, assets.__contains__)
        probe.env.loader = DictLoader({"console.html": page})
        error = probe.show_error({"kind": "worked_picture", "parts": []}, resolved)
        assert (error is None) == valid, page
    assets.remove("sigint101/static/course.png")
    assert displays.show_error({"kind": "worked_picture", "parts": []}, resolved)

    term["show"]["kind"] = "waterfall"
    registry["items"]["2.check"] = {}
    assert set(collect()) == {"term.uses_missing|lesson:2|stage:check|2.check"}
    registry["items"]["2.check"] = {"uses": []}
    assert set(collect()) == {"term.uses_missing|lesson:2|stage:check|2.check"}
    del registry["items"]["2.check"]
    assert set(collect()) == {"term.unregistered_item|lesson:2|stage:check|2.check"}

    registry["items"]["2.check"] = {"uses": ["go"]}
    registry["items"]["2.predict"]["same_case"] = {
        "try": loc(2, "try", "Compare the two settings"),
        "predict": loc(2, "predict", "Does the light change"),
        "case": "the light on the same two settings",
    }
    assert set(collect()) == {"term.same_case|lesson:2|stage:predict|2.predict"}, (
        "Predict must ask a different case"
    )
    _check_comparer("term")


def test_term_registry_lock():
    _term_controls()
    registry = _read_registry()
    packs = _load_packs()
    issues = _collect_terms(
        registry, packs, teaching_order(), _read_manifest(), lambda path: (ROOT / path).is_file()
    )
    rows = _json(KNOWN_GAPS, ("kit", "term"))["term"]
    retired = RETIRED_TERM_GAP_IDS & {row["id"] for row in rows}
    assert not retired, f"{KNOWN_GAPS}: retired term ids still listed: {', '.join(sorted(retired))}"
    _assert_lock("term", issues)


def _read_registry():
    data = _json(TERM_REGISTRY, ("terms", "items", "empty_uses"))
    for key in ("terms", "items", "empty_uses"):
        assert isinstance(data[key], dict), f"{TERM_REGISTRY}: {key} must be an object"
    for term, row in data["terms"].items():
        at = f"{TERM_REGISTRY}: terms.{term}"
        assert isinstance(row, dict) and row.keys() == {"aliases", "introduce", "define", "show"}, (
            f"{at}: expected aliases and introduce, define and show slots"
        )
        assert _strings(row["aliases"]), f"{at}: aliases must be text phrases"
        aliases = [_match_text(phrase) for phrase in row["aliases"]]
        assert len(aliases) == len(set(aliases)), f"{at}: repeated alias"
    for item, row in data["items"].items():
        at = f"{TERM_REGISTRY}: items.{item}"
        assert isinstance(row, dict), f"{at}: must be an object"
        if "same_case" in row:
            same = row["same_case"]
            assert isinstance(same, dict) and same.keys() == {"try", "predict", "case"}, (
                f"{at}.same_case: expected try and Predict locators plus shared case text"
            )
            assert isinstance(same["case"], str), f"{at}.same_case.case: must be text"
    return data


def test_term_pilot_reading_order():
    from sigint101.lessons import load_lessons

    lessons = load_lessons(ROOT / "lesson_packs")
    terms = _read_registry()["terms"]
    assert PILOT_TERMS.keys() <= terms.keys()
    pending = set(terms)
    for lid in (1, 2, 3, 4, 13, 57, 58):
        lesson = lessons[lid]
        for screen in lesson.screens:
            words = [screen.heading, screen.text]
            if screen.mode:
                words.append(lesson.cues[screen.step][screen.mode])
            if screen.kind == "question":
                words.extend(c["label"] for c in lesson.choices)
            if screen.kind == "result":
                words.append(lesson.verdict)
            if screen.kind == "check":
                words.append(lesson.check["prompt"])
                for choice in lesson.check["choices"]:
                    words.extend([choice["label"], choice["why"]])
            for term in sorted(pending):
                where = f"lesson {lid} screen {screen.number} {term}"
                if PILOT_TERMS.get(term) == (lid, screen.number):
                    assert term in terms, where
                    definition = terms[term]["define"]
                    assert (definition["lesson"], definition["stage"]) == (lid, screen.step), where
                    assert _match_text(definition["anchor"]) in _match_text(screen.text), where
                    assert terms[term]["show"], where
                    pending.remove(term)
                else:
                    copy = " ".join(words)
                    # The FM expansion is taught as a phrase. Capture baseline is a
                    # different control from the PortaPack Capture application.
                    if term == "modulation":
                        copy = copy.replace("frequency modulation", "")
                    if term == "portapack-capture":
                        copy = re.sub(r"\b[Cc]apture baseline\b|skip the capture", "", copy)
                    for alias in terms[term]["aliases"]:
                        pattern = rf"(?<!\w){re.escape(alias)}(?!\w)"
                        assert not re.search(pattern, copy, re.I), where
    assert not pending.intersection(PILOT_TERMS)
