# ABOUTME: Tier C solo engine, catalog validator, audit gate, and reception state machine.
# ABOUTME: Enforces one instrument per leg, leak-free pre-pass payloads, and US allocation labels.

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from . import operate
from .challenges import (
    FORBIDDEN_INSTRUMENTS,
    AttemptKind,
    attempt_status,
    format_freq,
    in_window,
    rack_label,
)
from .stamps import STAMP_INSTRUMENTS
from .units import UNITS

NO_FREQ_INSTRUMENTS = frozenset({"lora"})

# Known non-US / decoder-internal band ranges that must never appear in learner band labels.
_DISALLOWED_BAND_SUBSTRINGS = (
    "87.5",
    "300–928",
    "300-928",
    "433.05",
    "434.79",
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Shipped second-node part name allowed only as an exact phrase in Solo hardware notes.
_HARDWARE_NOTE_ALLOWED_PHRASE = re.compile(r"(?<![\w-])LoRa cap(?![\w-])")

SOLO_KIND = AttemptKind(
    kind="solo",
    attempts_table="solo_attempts",
    passes_table="solo_passes",
    key_column="solo_id",
    slot_column="band_slot",
    identity_column="attempt_id",
    start_event="solo_start",
    pass_event="solo_pass",
    credit="live_reception",
    attempt_columns=("boot_id", "attempt_order"),
    event_key_field="solo_id",
    label="solo",
)


@dataclass(frozen=True)
class SoloBandLeg:
    """One signal leg of a solo: one instrument, its band clue, and its audit metadata."""

    slot: int
    unit_id: int
    band_label: str
    clue: str
    instrument: str
    band_hz: tuple[tuple[int, int], ...]
    hardware_note: str
    audit_id: str
    item_revision: str


@dataclass(frozen=True)
class Solo:
    """One timed Tier C solo (per-unit when unit_id is set; capstone when unit_id is None)."""

    id: str
    unit_id: int | None
    title: str
    legs: tuple[SoloBandLeg, ...]
    window_s: int


@dataclass(frozen=True)
class SoloAuditRecord:
    """Independent blind-expert audit verdict gating whether a solo leg may be shown."""

    audit_id: str
    solo_id: str
    slot: int
    author: str
    evaluator: str
    verdict: str
    date: str
    item_revision: str


# Shipped solo catalog. Each solo stays hidden by the app's audit gate (solo_is_audited) until an
# independent blind-expert audit record matching its item_revision is added to SOLO_AUDITS.
SOLOS: tuple[Solo, ...] = (
    Solo(
        id="u4-solo",
        unit_id=4,
        title="Short-range sensor solo",
        window_s=900,
        legs=(
            SoloBandLeg(
                slot=0,
                unit_id=4,
                band_label="420\u2013450 MHz",
                clue=(
                    "Short, unencrypted 433 MHz bursts from nearby weather or home sensors."
                ),
                instrument="ism",
                band_hz=((420_000_000, 450_000_000),),
                hardware_note="The Recon's ANT500 suffices indoors; no extra antenna needed.",
                audit_id="audit-u4-0",
                item_revision="rev-u4-1",
            ),
        ),
    ),
    Solo(
        id="u5-solo",
        unit_id=5,
        title="VHF air-band message solo",
        window_s=900,
        legs=(
            SoloBandLeg(
                slot=0,
                unit_id=5,
                band_label="117.975\u2013137 MHz",
                clue=(
                    "Short VHF bursts carrying aircraft tail numbers, flight IDs, "
                    "and operational text."
                ),
                instrument="acars",
                band_hz=((117_975_000, 137_000_000),),
                hardware_note=(
                    "The ANT500 on the Recon's SDR covers VHF air-band; near a window "
                    "or outdoors helps."
                ),
                audit_id="audit-u5-1",
                item_revision="rev-u5-3",
            ),
        ),
    ),
    Solo(
        id="u8-solo",
        unit_id=8,
        title="70 cm amateur image solo",
        window_s=900,
        legs=(
            SoloBandLeg(
                slot=0,
                unit_id=8,
                band_label="420\u2013450 MHz",
                clue=(
                    "Warbling FM audio tones on 70 cm (such as 437.550 MHz) that paint a "
                    "still picture line by line."
                ),
                instrument="sstv",
                band_hz=((420_000_000, 450_000_000),),
                hardware_note=(
                    "The shipped ANT500 telescopic antenna covers the 70 cm band; clear sky "
                    "outdoors helps for orbital passes."
                ),
                audit_id="audit-u8-1",
                item_revision="rev-u8-3",
            ),
        ),
    ),
    Solo(
        id="u9-solo",
        unit_id=9,
        title="Default-channel mesh solo",
        window_s=900,
        legs=(
            SoloBandLeg(
                slot=0,
                unit_id=9,
                band_label="902\u2013928 MHz",
                clue=(
                    "Low-power chirp text packets from a peer node on the default public channel."
                ),
                instrument="lora",
                band_hz=(),
                hardware_note=(
                    "Needs a second mesh node in range (the Cardputer with its LoRa cap works) "
                    "on the same preset and default channel."
                ),
                audit_id="audit-u9-1",
                item_revision="rev-u9-5",
            ),
        ),
    ),
)
SOLO_AUDITS: dict[str, SoloAuditRecord] = {
    "audit-u4-0": SoloAuditRecord(
        audit_id="audit-u4-0",
        solo_id="u4-solo",
        slot=0,
        author="agy",
        evaluator="codex",
        verdict="pass",
        date="2026-11-29",
        item_revision="rev-u4-1",
    ),
    "audit-u5-0": SoloAuditRecord(
        audit_id="audit-u5-0",
        solo_id="u5-solo",
        slot=0,
        author="agy",
        evaluator="codex",
        verdict="pass",
        date="2026-11-29",
        item_revision="rev-u5-2",
    ),
    "audit-u8-0": SoloAuditRecord(
        audit_id="audit-u8-0",
        solo_id="u8-solo",
        slot=0,
        author="agy",
        evaluator="codex",
        verdict="pass",
        date="2026-11-30",
        item_revision="rev-u8-2",
    ),
    "audit-u9-0": SoloAuditRecord(
        audit_id="audit-u9-0",
        solo_id="u9-solo",
        slot=0,
        author="agy",
        evaluator="codex",
        verdict="pass",
        date="2026-11-29",
        item_revision="rev-u9-4",
    ),
    "audit-capstone-4-9-0": SoloAuditRecord(
        audit_id="audit-capstone-4-9-0",
        solo_id="capstone-4-9",
        slot=0,
        author="agy",
        evaluator="codex",
        verdict="pass",
        date="2026-11-29",
        item_revision="rev-u4-1",
    ),
    "audit-capstone-4-9-1": SoloAuditRecord(
        audit_id="audit-capstone-4-9-1",
        solo_id="capstone-4-9",
        slot=1,
        author="agy",
        evaluator="codex",
        verdict="pass",
        date="2026-11-29",
        item_revision="rev-u5-2",
    ),
    "audit-capstone-4-9-2": SoloAuditRecord(
        audit_id="audit-capstone-4-9-2",
        solo_id="capstone-4-9",
        slot=2,
        author="agy",
        evaluator="codex",
        verdict="pass",
        date="2026-11-29",
        item_revision="rev-u9-4",
    ),
    # EM approval: run38/466/em-audit-approval.md
    "audit-u5-1": SoloAuditRecord(
        audit_id="audit-u5-1",
        solo_id="u5-solo",
        slot=0,
        author="agy",
        evaluator="engineering-manager",
        verdict="pass",
        date="2026-12-09",
        item_revision="rev-u5-3",
    ),
    # EM approval: run38/466/em-audit-approval.md
    "audit-u8-1": SoloAuditRecord(
        audit_id="audit-u8-1",
        solo_id="u8-solo",
        slot=0,
        author="agy",
        evaluator="engineering-manager",
        verdict="pass",
        date="2026-12-09",
        item_revision="rev-u8-3",
    ),
    # EM approval: run38/466/em-audit-approval.md
    "audit-u9-1": SoloAuditRecord(
        audit_id="audit-u9-1",
        solo_id="u9-solo",
        slot=0,
        author="agy",
        evaluator="engineering-manager",
        verdict="pass",
        date="2026-12-09",
        item_revision="rev-u9-5",
    ),
    # EM approval: run38/466/em-audit-approval.md
    "audit-capstone-4-9-3": SoloAuditRecord(
        audit_id="audit-capstone-4-9-3",
        solo_id="capstone-4-9",
        slot=1,
        author="agy",
        evaluator="engineering-manager",
        verdict="pass",
        date="2026-12-09",
        item_revision="rev-u5-3",
    ),
    # EM approval: run38/466/em-audit-approval.md
    "audit-capstone-4-9-4": SoloAuditRecord(
        audit_id="audit-capstone-4-9-4",
        solo_id="capstone-4-9",
        slot=2,
        author="agy",
        evaluator="engineering-manager",
        verdict="pass",
        date="2026-12-09",
        item_revision="rev-u9-5",
    ),
}


def _capstone_from_units(unit_solos: tuple[Solo, ...]) -> Solo:
    """Compose the 3-leg capstone by reusing each unit solo's reviewed leg unchanged."""
    by_id = {solo.id: solo for solo in unit_solos}
    return Solo(
        id="capstone-4-9",
        unit_id=None,
        title="Three-band solo capstone",
        window_s=2700,
        legs=(
            replace(by_id["u4-solo"].legs[0], slot=0, audit_id="audit-capstone-4-9-0"),
            replace(by_id["u5-solo"].legs[0], slot=1, audit_id="audit-capstone-4-9-3"),
            replace(by_id["u9-solo"].legs[0], slot=2, audit_id="audit-capstone-4-9-4"),
        ),
    )


SOLOS = (*SOLOS, _capstone_from_units(SOLOS))


def forbidden_leak_words() -> tuple[str, ...]:
    """Derive every instrument key, label token, tool token, and rack label that must not leak."""
    tokens: set[str] = {"Meshtastic"}
    for inst in operate.INSTRUMENTS:
        tokens.add(inst.key)
        tokens.add(inst.label)
        for part in re.split(r"[/|]", inst.label):
            part = part.strip()
            if part:
                tokens.add(part)
        for part in re.split(r"[/|]", inst.tool):
            part = part.strip()
            if part:
                tokens.add(part)
        tokens.add(rack_label(inst.key))
    # Sort longest first for deterministic diagnostics.
    return tuple(sorted((t for t in tokens if t), key=lambda s: (-len(s), s.lower())))


def find_leaked_words(text: str) -> list[str]:
    """Return every derived forbidden word matching `text` case-insensitively on whole words."""
    if not text:
        return []
    hits: list[str] = []
    for tok in forbidden_leak_words():
        pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(tok)}(?![A-Za-z0-9_])", re.I)
        if pattern.search(text):
            hits.append(tok)
    return hits


def solo_is_audited(solo: Solo, audits: dict[str, SoloAuditRecord] | None) -> bool:
    """True only when every leg has an independent passing audit record for its item_revision."""
    if not audits or not solo.legs:
        return False
    for leg in solo.legs:
        rec = audits.get(leg.audit_id)
        if rec is None:
            return False
        if rec.audit_id != leg.audit_id or rec.solo_id != solo.id or rec.slot != leg.slot:
            return False
        if rec.item_revision != leg.item_revision:
            return False
        if rec.verdict != "pass":
            return False
        author = (rec.author or "").strip().lower()
        evaluator = (rec.evaluator or "").strip().lower()
        if not author or not evaluator or author == evaluator:
            return False
        if not _DATE_RE.match(rec.date or ""):
            return False
    return True


def _bands_overlap(
    first: tuple[tuple[int, int], ...],
    second: tuple[tuple[int, int], ...],
) -> bool:
    for lo1, hi1 in first:
        for lo2, hi2 in second:
            if lo1 <= hi2 and lo2 <= hi1:
                return True
    return False


def validate_solo_catalog(
    catalog: tuple[Solo, ...],
    audits: dict[str, SoloAuditRecord] | None = None,
    *,
    require_audit: bool = True,
) -> None:
    """Validate a solo catalog; raises ValueError (never assert) on any contract breach."""
    known_units = {unit.id for unit in UNITS}
    seen_ids: set[str] = set()
    seen_units: set[int | None] = set()

    for solo in catalog:
        if not isinstance(solo.id, str) or not solo.id.strip():
            raise ValueError("solo id must be a non-empty string")
        if solo.id in seen_ids:
            raise ValueError(f"duplicate solo id {solo.id!r}")
        seen_ids.add(solo.id)
        if solo.unit_id is not None and solo.unit_id not in known_units:
            raise ValueError(f"solo {solo.id!r} references unknown unit {solo.unit_id!r}")
        if solo.unit_id in seen_units:
            raise ValueError(f"duplicate solo for unit {solo.unit_id!r}")
        seen_units.add(solo.unit_id)
        if type(solo.window_s) is not int or solo.window_s <= 0:
            raise ValueError(f"solo {solo.id!r} window_s must be a positive int")
        if not isinstance(solo.title, str) or not solo.title.strip():
            raise ValueError(f"solo {solo.id!r} has a blank title")
        if leaks := find_leaked_words(solo.title):
            raise ValueError(f"solo {solo.id!r} title leaks forbidden word(s): {leaks}")
        if not solo.legs:
            raise ValueError(f"solo {solo.id!r} must have at least one leg")

        seen_leg_units: set[int] = set()
        seen_instruments: set[str] = set()
        seen_bands: list[tuple[tuple[int, int], ...]] = []
        for idx, leg in enumerate(solo.legs):
            if leg.slot != idx:
                raise ValueError(f"solo {solo.id!r} leg {idx} has mismatched slot {leg.slot!r}")
            if leg.unit_id not in known_units:
                raise ValueError(f"solo {solo.id!r} leg {idx} unknown unit {leg.unit_id!r}")
            if leg.unit_id in seen_leg_units:
                raise ValueError(f"solo {solo.id!r} leg {idx} duplicates unit {leg.unit_id}")
            seen_leg_units.add(leg.unit_id)

            if not isinstance(leg.instrument, str) or not leg.instrument:
                raise ValueError(f"solo {solo.id!r} leg {idx} must name exactly one instrument")
            if leg.instrument in FORBIDDEN_INSTRUMENTS:
                raise ValueError(
                    f"solo {solo.id!r} leg {idx} forbids instrument {leg.instrument!r}"
                )
            if leg.instrument not in STAMP_INSTRUMENTS:
                raise ValueError(
                    f"solo {solo.id!r} leg {idx} instrument {leg.instrument!r} "
                    "not in STAMP_INSTRUMENTS"
                )
            if operate.instrument(leg.instrument) is None:
                raise ValueError(
                    f"solo {solo.id!r} leg {idx} instrument {leg.instrument!r} not in rack"
                )
            if leg.instrument in seen_instruments:
                raise ValueError(
                    f"solo {solo.id!r} leg {idx} duplicates instrument {leg.instrument!r}"
                )
            seen_instruments.add(leg.instrument)

            if leg.instrument in NO_FREQ_INSTRUMENTS:
                if leg.band_hz != ():
                    raise ValueError(
                        f"solo {solo.id!r} leg {idx} ({leg.instrument}) must have empty band_hz"
                    )
            else:
                if not isinstance(leg.band_hz, tuple) or not leg.band_hz:
                    raise ValueError(
                        f"solo {solo.id!r} leg {idx} ({leg.instrument}) requires non-empty band_hz"
                    )
                for pair in leg.band_hz:
                    if (
                        not isinstance(pair, tuple)
                        or len(pair) != 2
                        or type(pair[0]) is not int
                        or type(pair[1]) is not int
                        or pair[0] <= 0
                        or pair[0] > pair[1]
                    ):
                        raise ValueError(
                            f"solo {solo.id!r} leg {idx} has invalid band_hz bound {pair!r}"
                        )
                for prev in seen_bands:
                    if _bands_overlap(prev, leg.band_hz):
                        raise ValueError(
                            f"solo {solo.id!r} leg {idx} band_hz overlaps another leg"
                        )
                seen_bands.append(leg.band_hz)

            if not isinstance(leg.band_label, str) or not leg.band_label.strip():
                raise ValueError(f"solo {solo.id!r} leg {idx} has a blank band_label")
            for bad in _DISALLOWED_BAND_SUBSTRINGS:
                if bad in leg.band_label:
                    raise ValueError(
                        f"solo {solo.id!r} leg {idx} band_label uses non-US/internal range {bad!r}"
                    )
            for field_name, value in (
                ("band_label", leg.band_label),
                ("clue", leg.clue),
                ("hardware_note", leg.hardware_note),
            ):
                if field_name != "hardware_note" and (
                    not isinstance(value, str) or not value.strip()
                ):
                    raise ValueError(f"solo {solo.id!r} leg {idx} has a blank {field_name}")
                leak_text = (
                    _HARDWARE_NOTE_ALLOWED_PHRASE.sub(" ", value)
                    if field_name == "hardware_note"
                    else value
                )
                if leaks := find_leaked_words(leak_text):
                    raise ValueError(
                        f"solo {solo.id!r} leg {idx} {field_name} leaks forbidden word(s): {leaks}"
                    )

            if not isinstance(leg.item_revision, str) or not leg.item_revision.strip():
                raise ValueError(f"solo {solo.id!r} leg {idx} missing item_revision")

        if require_audit and not solo_is_audited(solo, audits):
            raise ValueError(
                f"solo {solo.id!r} lacks a valid independent passing blind-expert audit record"
            )


# Validate catalog structure at import time; audit presence is enforced by the app's visibility
# gate (solo_is_audited) so unaudited solos stay hidden until a blind-expert audit lands.
validate_solo_catalog(SOLOS, SOLO_AUDITS, require_audit=False)


def _freq_in_bands(freq_hz, band_hz: tuple[tuple[int, int], ...]) -> bool:
    if isinstance(freq_hz, list):
        nums = [hz for hz in freq_hz if type(hz) in (int, float) and hz > 0]
        return bool(nums) and all(
            any(lo <= hz <= hi for lo, hi in band_hz) for hz in nums
        )
    if type(freq_hz) in (int, float) and freq_hz > 0:
        return any(lo <= freq_hz <= hi for lo, hi in band_hz)
    return False


def qualifies_leg(leg: SoloBandLeg, attempt: dict, stamp: dict | None) -> bool:
    """True when a minted live stamp satisfies this leg's instrument, band, and window."""
    if not stamp or not attempt or not in_window(attempt, stamp):
        return False
    if stamp.get("instrument") != leg.instrument:
        return False
    prov = stamp.get("provenance") or {}
    freq_hz = prov.get("freq_hz")
    if leg.instrument in NO_FREQ_INSTRUMENTS:
        return leg.band_hz == () and freq_hz is None
    return _freq_in_bands(freq_hz, leg.band_hz)


def qualifies_slot(solo: Solo, attempt: dict, stamp: dict | None) -> int | None:
    """Return the matching leg slot (int) for `stamp` on `solo`, or None."""
    for leg in solo.legs:
        if qualifies_leg(leg, attempt, stamp):
            return leg.slot
    return None


def format_heard_evidence(pass_row: dict) -> str:
    """Compact heard-evidence line shown on Result only after reception passes."""
    prov = pass_row.get("provenance") or {}
    inst = pass_row["instrument"]
    parts = [rack_label(inst)]
    tool = prov.get("tool")
    if tool:
        parts.append(str(tool))
    freq = format_freq(prov.get("freq_hz"))
    if freq:
        parts.append(freq)
    else:
        radio = prov.get("radio") or {}
        host = radio.get("host")
        if host:
            parts.append(str(host))
    passed_at = pass_row.get("passed_at")
    if type(passed_at) in (int, float):
        stamp = datetime.fromtimestamp(passed_at, tz=timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S UTC"
        )
        parts.append(stamp)
    return " · ".join(parts)


def format_solo_payload(
    solo: Solo,
    attempt: dict | None,
    attempt_passes: list[dict],
    latest_complete_pass_ts: float | None,
    now: float,
    *,
    error: str | None = None,
) -> dict:
    """Build the leak-free public API payload for one solo.

    Before a leg's reception passes on the current attempt, emits zero instrument, tool, or
    frequency fields. Once every leg in the solo has a qualifying live reception, the solo passes.
    """
    passes_by_slot = {p["band_slot"]: p for p in attempt_passes}
    all_receptions = attempt is not None and all(leg.slot in passes_by_slot for leg in solo.legs)

    if attempt is None:
        state = "idle"
        started_at = None
        window_s = solo.window_s
        remaining_s: float = 0
        reason = None
    elif all_receptions:
        state = "passed"
        started_at = attempt["started_at"]
        window_s = attempt["window_s"]
        remaining_s = 0
        reason = None
    else:
        base = attempt_status(solo.window_s, attempt, None, now)
        state = base["state"]
        started_at = base["started_at"]
        window_s = base["window_s"]
        remaining_s = base["remaining_s"]
        reason = base["reason"]

    passed_before_date = None
    if type(latest_complete_pass_ts) in (int, float):
        passed_before_date = datetime.fromtimestamp(
            latest_complete_pass_ts, tz=timezone.utc
        ).strftime("%Y-%m-%d")

    legs_out: list[dict] = []
    for leg in solo.legs:
        pass_row = passes_by_slot.get(leg.slot) if attempt is not None else None
        leg_data: dict = {
            "slot": leg.slot,
            "band_label": leg.band_label,
            "clue": leg.clue,
            "hardware_note": leg.hardware_note,
            "passed": pass_row is not None,
        }
        if pass_row is not None:
            prov = pass_row.get("provenance") or {}
            leg_data["evidence"] = format_heard_evidence(pass_row)
            leg_data["heard"] = {
                "instrument": pass_row["instrument"],
                "label": rack_label(pass_row["instrument"]),
                "tool": prov.get("tool"),
                "freq_hz": prov.get("freq_hz"),
                "passed_at": pass_row["passed_at"],
            }
        legs_out.append(leg_data)

    return {
        "id": solo.id,
        "unit_id": solo.unit_id,
        "title": solo.title,
        "window_s": window_s,
        "state": state,
        "attempt_id": attempt["attempt_id"] if attempt is not None else None,
        "started_at": started_at,
        "remaining_s": remaining_s,
        "reason": reason,
        "error": error,
        "passed_before_date": passed_before_date,
        "legs": legs_out,
    }
