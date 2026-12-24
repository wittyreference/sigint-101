# ABOUTME: Red/regression tests for the gallery QA lane-B navigation, label, and runtime fixes.
# ABOUTME: Covers items B1-B15 over lessons, LoRa, exam sim, solo/find clocks, and no-radio copy.

from __future__ import annotations

import logging
import random
import re
from html import unescape

import pytest
from fastapi.testclient import TestClient

from sigint101.app import PACK_DIR, _planned_sweep_bounds, create_app
from sigint101.decode import Decoder
from sigint101.exam import build_exam
from sigint101.hardware import RadioProbe
from sigint101.lessons import REVEAL_LABELS, load_lessons
from sigint101.lora import LoRaListener, LoRaUnavailable
from sigint101.rds import configured_rds_hz
from sigint101.spectrum import Sweeper
from tests.test_templates import _section, _sections

WORD_JOINER = "\u2060"
FROZEN_WATERFALL_IDS = {1, 2, 3, 4, 6, 7, 8, 9, 50, 51, 57, 58, 61}
KEPT_PREDICT_STRIP_IDS = {1, 7, 8, 9, 50, 58, 61}
UNTUNED_KEPT_STRIP_IDS = {1, 7, 50}
TUNED_STRIP_MIDDLES = (
    (8, "Target 127.500 MHz"),
    (9, "Target 433.920 MHz"),
    (58, "Target 162.475 MHz"),
    (61, "Target 146.520 MHz"),
)
OPERATE_HEADINGS = {
    40: "Operate the radio",
    52: "Operate the radio",
    53: "Try it in hand",
    58: "Operate the radio",
    60: "Try it in hand",
    62: "Try it in hand",
    68: "Operate the kit",
    74: "Try it in hand",
    75: "Operate the kit",
    76: "Try it in hand",
}
SOLO_RACK_HINT = "No hint: pick the instrument. Back returns here; the clock runs."
SOLO_ROUTES = ("/unit/4/solo", "/unit/5/solo", "/unit/8/solo", "/unit/9/solo", "/capstone")


def _absent() -> RadioProbe:
    return RadioProbe(False, "lsusb", "no radio in test")


def _client(tmp_path, **kwargs) -> TestClient:
    kwargs.setdefault("pack_dir", PACK_DIR)
    kwargs.setdefault("data_dir", tmp_path)
    kwargs.setdefault("probe", _absent)
    return TestClient(create_app(**kwargs))


def _clean_text(fragment: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", "", fragment)).split())


def _pip_tag(html: str, stage: str) -> str:
    match = re.search(rf'<\w+ class="rail-pip[^"]*"[^>]*data-stage="{stage}"[^>]*>', html)
    assert match, f"missing rail pip for stage {stage!r}"
    return match.group(0)


def _axis_parts(section_html: str) -> list[tuple[str, str]]:
    match = re.search(r'<div class="waterfall__axis"[^>]*>(.*?)</div>', section_html, re.S)
    assert match, "missing .waterfall__axis"
    parts = re.findall(r"<(span|b)\b[^>]*>(.*?)</\1>", match.group(1), re.S)
    return [(tag, _clean_text(body)) for tag, body in parts]


def _question_section(html: str) -> str:
    """The predict panel that asks: the last one, after any text screens that lead up to it."""
    sections = _sections(html, "predict")
    assert sections, "missing predict panel"
    for lead_up in sections[:-1]:
        assert "waterfall__" not in lead_up, "a text screen before the question draws a strip"
    return sections[-1]


def _eyebrow_text(html: str) -> str:
    match = re.search(
        r'<div class="stage-panel__eyebrow"[^>]*>(.*?)</div>', html, re.S
    )
    assert match, "missing .stage-panel__eyebrow"
    return _clean_text(match.group(1))


# --- B1: explain nudge sends the learner to Predict -------------------------------------------


def test_explain_nudge_sends_the_learner_to_predict(tmp_path):
    with _client(tmp_path) as client:
        lesson = client.app.state.lessons[1]
        choice = lesson.choices[0]
        step = client.post("/api/stage?lesson_id=1", data={"stage": "explain"})
        assert step.status_code == 200

        resp = client.get(f"/lesson/1?unlocked={choice['key']}")
        assert resp.status_code == 200
        explain = _section(resp.text, "explain")
        nudge = re.search(r'<p[^>]*data-explain-nudge[^>]*>(.*?)</p>', explain, re.S)
        assert nudge, "missing [data-explain-nudge] in explain section"
        text = _clean_text(nudge.group(1))
        expected = f"Not locked in ({choice['label']}): step back to Predict to lock it in."
        assert text == expected, f"got {text!r}, expected {expected!r}"
        assert "tap Prev" not in text

        plain = client.get("/lesson/1")
        assert plain.status_code == 200
        plain_nudge = re.search(
            r'<p[^>]*data-explain-nudge[^>]*>(.*?)</p>', _section(plain.text, "explain"), re.S
        )
        assert plain_nudge
        assert _clean_text(plain_nudge.group(1)) == (
            "No prediction logged — predicting first helps it stick."
        )


# --- B2: rail checks only stages moved past ---------------------------------------------------


def test_rail_checks_only_stages_moved_past(tmp_path):
    with _client(tmp_path) as client:
        lesson = client.app.state.lessons[1]
        first_key = lesson.choices[0]["key"]
        commit = client.post(
            "/api/predict?lesson_id=1",
            data={"prediction": first_key},
            follow_redirects=False,
        )
        assert commit.status_code in (200, 303)
        back = client.post("/api/stage?lesson_id=1", data={"stage": "predict"})
        assert back.status_code == 200
        html = client.get("/lesson/1").text

    observe_pip = _pip_tag(html, "observe")
    assert "rail-pip--reached" in observe_pip, f"observe pip should be reached: {observe_pip}"
    assert "rail-pip--done" not in observe_pip, f"observe pip must not be done: {observe_pip}"
    assert "rail-pip--active" in _pip_tag(html, "predict")
    for stage in ("frame", "demo", "try"):
        assert "rail-pip--done" in _pip_tag(html, stage), f"{stage} should stay done"
    for stage in ("explain", "check"):
        assert "rail-pip--ahead" in _pip_tag(html, stage), f"{stage} should stay ahead"


# --- B3: predict strip shows only on the kept lessons -----------------------------------------


def test_predict_strip_shows_only_on_the_kept_lessons(tmp_path):
    with _client(tmp_path) as client:
        lessons = client.app.state.lessons
        frozen_ids: set[int] = set()
        failures: list[str] = []

        for lid in sorted(lessons):
            resp = client.get(f"/lesson/{lid}")
            assert resp.status_code == 200
            predict = _question_section(resp.text)
            if "waterfall__sealed" not in predict:
                continue
            frozen_ids.add(lid)
            if "instrument--frozen" not in predict:
                failures.append(f"L{lid}: missing .instrument--frozen")
            has_axis = "waterfall__axis" in predict
            if lid in KEPT_PREDICT_STRIP_IDS:
                if not has_axis:
                    failures.append(f"L{lid}: kept lesson missing .waterfall__axis")
                elif lid in UNTUNED_KEPT_STRIP_IDS:
                    parts = _axis_parts(predict)
                    if parts != [
                        ("span", "88 MHz"),
                        ("b", "Planned sweep · 98 MHz"),
                        ("span", "108 MHz"),
                    ]:
                        failures.append(f"L{lid}: untuned kept strip changed to {parts!r}")
            else:
                if has_axis:
                    failures.append(f"L{lid}: dropped lesson still renders .waterfall__axis")

    assert frozen_ids == FROZEN_WATERFALL_IDS, f"frozen waterfall set drifted: {sorted(frozen_ids)}"
    assert not failures, "\n".join(failures)


# --- B4: tuned predict strip names the target at dial precision -------------------------------


def test_tuned_strip_names_the_target_at_dial_precision(tmp_path):
    edge_re = re.compile(r"\d+\.\d{1,3} MHz")
    with _client(tmp_path) as client:
        failures: list[str] = []
        for lid, expected_mid in TUNED_STRIP_MIDDLES:
            lesson = client.app.state.lessons[lid]
            low_hz, high_hz, _ = _planned_sweep_bounds(lesson)
            digits = 3 if high_hz - low_hz < 1_000_000 else 1
            expected_low = f"{low_hz / 1_000_000:.{digits}f} MHz"
            expected_high = f"{high_hz / 1_000_000:.{digits}f} MHz"

            resp = client.get(f"/lesson/{lid}")
            assert resp.status_code == 200
            parts = _axis_parts(_question_section(resp.text))
            tags = [tag for tag, _ in parts]
            texts = [text for _, text in parts]
            if tags != ["span", "b", "span"]:
                failures.append(f"L{lid}: expected span/b/span tags, got {tags!r}")
                continue
            if not edge_re.fullmatch(texts[0]) or texts[0] != expected_low:
                failures.append(f"L{lid}: left edge {texts[0]!r} != {expected_low!r}")
            if texts[1] != expected_mid:
                failures.append(f"L{lid}: middle {texts[1]!r} != {expected_mid!r}")
            if not edge_re.fullmatch(texts[2]) or texts[2] != expected_high:
                failures.append(f"L{lid}: right edge {texts[2]!r} != {expected_high!r}")
            if lid == 9:
                pack_mid = f"Target {lesson.tune['center_hz'] / 1_000_000:.3f} MHz"
                if texts[1] != pack_mid:
                    failures.append(f"L9: middle {texts[1]!r} != pack tune center {pack_mid!r}")

    assert not failures, "\n".join(failures)


# --- B5: live RDS axis names the target -------------------------------------------------------


def test_rds_axis_names_the_target(tmp_path):
    with _client(tmp_path) as client:
        lesson = client.app.state.lessons[12]
        center_hz = configured_rds_hz()
        low_hz, high_hz, _ = _planned_sweep_bounds(lesson)
        expected = [
            ("span", f"{low_hz / 1_000_000:.1f} MHz"),
            ("span", f"Target {center_hz / 1_000_000:.1f} MHz"),
            ("span", f"{high_hz / 1_000_000:.1f} MHz"),
        ]

        resp = client.get("/lesson/12")
        assert resp.status_code == 200
        failures: list[str] = []
        for stage in ("demo", "try", "observe"):
            section = _section(resp.text, stage)
            rds_wf = re.search(
                r'data-rds-waterfall.*?<div class="waterfall__axis"[^>]*>(.*?)</div>',
                section,
                re.S,
            )
            if not rds_wf:
                failures.append(f"L12 {stage}: missing RDS waterfall axis")
                continue
            spans = [
                (tag, _clean_text(body))
                for tag, body in re.findall(r"<(span|b)\b[^>]*>(.*?)</\1>", rds_wf.group(1), re.S)
            ]
            if spans != expected:
                failures.append(f"L12 {stage}: got {spans!r}, expected {expected!r}")

    assert not failures, "\n".join(failures)


# --- B6: one reveal label for both predict kinds ----------------------------------------------


def test_one_reveal_label_for_both_predict_kinds(tmp_path):
    lessons = load_lessons(PACK_DIR)
    failures: list[str] = []

    if set(REVEAL_LABELS) != {"instrument", "knowledge"}:
        failures.append(f"REVEAL_LABELS keys drifted: {sorted(REVEAL_LABELS)}")
    for kind, label in REVEAL_LABELS.items():
        if label != "In fact":
            failures.append(f"REVEAL_LABELS[{kind!r}] = {label!r}, expected 'In fact'")

    for lid, lesson in sorted(lessons.items()):
        if lesson.reveal_label != "In fact":
            failures.append(f"L{lid}: reveal_label = {lesson.reveal_label!r}, expected 'In fact'")

    with _client(tmp_path) as client:
        for lid in (1, 2, 8, 9):
            key = client.app.state.lessons[lid].choices[0]["key"]
            commit = client.post(
                f"/api/predict?lesson_id={lid}",
                data={"prediction": key},
                follow_redirects=False,
            )
            assert commit.status_code in (200, 303)
            explain = _section(client.get(f"/lesson/{lid}").text, "explain")
            if "In fact: <b>" not in explain:
                failures.append(f"L{lid}: explain missing 'In fact: <b>'")
            if "What the radio does" in explain:
                failures.append(f"L{lid}: explain still contains 'What the radio does'")

    assert not failures, "\n".join(failures)


# --- B7: text-observe chip reads Not locked in ------------------------------------------------


def test_text_observe_chip_reads_not_locked_in(tmp_path):
    with _client(tmp_path) as client:
        lesson = client.app.state.lessons[20]
        assert not lesson.needs_hardware
        choice = lesson.choices[0]
        step = client.post("/api/stage?lesson_id=20", data={"stage": "observe"})
        assert step.status_code == 200

        resp = client.get(f"/lesson/20?unlocked={choice['key']}")
        assert resp.status_code == 200
        observe = _section(resp.text, "observe")
        chip = re.search(r'<div[^>]*data-unlocked-call[^>]*>(.*?)</div>', observe, re.S)
        assert chip, "missing [data-unlocked-call] on text observe stage"
        text = _clean_text(chip.group(1))
        assert text.startswith("Not locked in:"), f"got {text!r}"
        assert text == f"Not locked in: {choice['label']}", f"got {text!r}"
        assert "Selected (not locked in)" not in observe
        assert "Selected (not locked in)" not in resp.text


# --- B8: Flock lesson spells Wi-Fi ------------------------------------------------------------


def test_flock_lesson_spells_wi_fi(tmp_path):
    with _client(tmp_path) as client:
        resp = client.get("/lesson/75")
        assert resp.status_code == 200
        html = resp.text

    failures: list[str] = []
    predict = _section(html, "predict")
    axis = re.search(r'<div class="decoder__axis"[^>]*>(.*?)</div>', predict, re.S)
    if not axis or "2.4 GHz Wi-Fi" not in _clean_text(axis.group(1)):
        failures.append(f"L75 predict axis missing '2.4 GHz Wi-Fi': {axis and axis.group(1)!r}")

    operate = _section(html, "operate")
    caption = re.search(r'<div class="tune__caption"[^>]*>(.*?)</div>', operate, re.S)
    expected_caption = "Wi-Fi · monitor mode, receive-only"
    if not caption or _clean_text(caption.group(1)) != expected_caption:
        failures.append(
            f"L75 operate caption {_clean_text(caption.group(1)) if caption else None!r} "
            f"!= {expected_caption!r}"
        )

    if "WiFi" in html:
        failures.append("L75 page still contains 'WiFi'")

    assert not failures, "\n".join(failures)


# --- B9: packs 50 and 75 titles are title case ------------------------------------------------


def test_pack_50_and_75_titles_are_title_case(tmp_path):
    lessons = load_lessons(PACK_DIR)
    failures: list[str] = []

    if lessons[50].title != "Find It, Then Hear It":
        failures.append(f"L50 title = {lessons[50].title!r}")
    if lessons[75].title != "Compare Two Receivers":
        failures.append(f"L75 title = {lessons[75].title!r}")

    with _client(tmp_path) as client:
        u13 = client.get("/unit/13")
        assert u13.status_code == 200
        if "Find It, Then Hear It" not in u13.text or "Find it, then hear it" in u13.text:
            failures.append("/unit/13 tile does not show title-case 'Find It, Then Hear It'")

        u16 = client.get("/unit/16")
        assert u16.status_code == 200
        if "Compare Two Receivers" not in u16.text or "Compare two receivers" in u16.text:
            failures.append("/unit/16 tile does not show title-case 'Compare Two Receivers'")

    assert not failures, "\n".join(failures)


# --- B10: operate heading names the kit on non-SDR stages -------------------------------------


def test_operate_heading_names_the_kit_on_non_sdr_stages(tmp_path):
    with _client(tmp_path) as client:
        shipped_operate = {
            lid
            for lid, lesson in client.app.state.lessons.items()
            if "operate" in lesson.stage_order
        }
        assert shipped_operate == set(OPERATE_HEADINGS), (
            f"operate lessons drifted: {sorted(shipped_operate)}"
        )

        failures: list[str] = []
        for lid, expected in sorted(OPERATE_HEADINGS.items()):
            resp = client.get(f"/lesson/{lid}")
            assert resp.status_code == 200
            operate = _section(resp.text, "operate")
            if lid == 58:
                assert "Find the seven positions" in operate
                operate = _sections(resp.text, "operate")[-1]
                assert 'data-screen-kind="instrument"' in operate
            heading = re.search(r"<h1[^>]*>(.*?)</h1>", operate, re.S)
            actual = _clean_text(heading.group(1)) if heading else None
            if actual != expected:
                failures.append(f"L{lid}: operate heading {actual!r} != {expected!r}")

    assert not failures, "\n".join(failures)


# --- B11: LoRa refusal names the cause in plain words -----------------------------------------


def test_lora_refusal_names_the_cause_in_plain_words(caplog):
    cases = (
        (
            ImportError("No module named 'meshtastic'"),
            "(LoRa library missing)",
            "No module named 'meshtastic'",
            ("No module named",),
        ),
        (
            ConnectionRefusedError(111, "Connection refused"),
            "(Connection refused)",
            "Connection refused",
            ("[Errno",),
        ),
        (
            TimeoutError("timed out"),
            "(No answer)",
            "timed out",
            ("timed out",),
        ),
        (
            OSError("odd"),
            None,
            "odd",
            ("odd", "("),
        ),
    )

    failures: list[str] = []
    for exc, cause, raw_token, forbidden in cases:
        caplog.clear()

        def refuse(_host, _port, error=exc):
            raise error

        listener = LoRaListener(connect=refuse)
        prefix = (
            f"no LoRa radio — meshtasticd is not reachable at "
            f"{listener.hostname}:{listener.port}"
        )
        expected = f"{prefix} {cause}" if cause else prefix

        with caplog.at_level(logging.WARNING, logger="sigint101.lora"):
            with pytest.raises(LoRaUnavailable) as info:
                listener.start()

        msg = str(info.value)
        if msg != expected:
            failures.append(f"{type(exc).__name__}: got {msg!r}, expected {expected!r}")
        for bad in forbidden:
            if bad in msg:
                failures.append(f"{type(exc).__name__}: raw token {bad!r} leaked into {msg!r}")

        warn_texts = [
            rec.getMessage()
            for rec in caplog.records
            if rec.name == "sigint101.lora" and rec.levelno == logging.WARNING
        ]
        if not any(raw_token in text for text in warn_texts):
            failures.append(
                f"{type(exc).__name__}: raw cause {raw_token!r} not logged at WARNING "
                f"on sigint101.lora (records={warn_texts!r})"
            )

    assert not failures, "\n".join(failures)


# --- B12: skipped earlier cue on question and review routes -----------------------------------


def test_skipped_earlier_cue_on_question_and_review_routes(tmp_path):
    with _client(tmp_path) as client:
        pool = client.app.state.exam_pool
        store = client.app.state.exam_store
        sheet = [q.id for q in build_exam(pool, rng=random.Random(306))]
        assert len(sheet) == 35
        store.start_sim(sheet)

        failures: list[str] = []

        # Question 1 (never skipped): keeps PRACTICE EXAM prefix and no cue on both routes.
        unskipped_id = sheet[0]
        q1_resp = client.get("/exam/sim")
        assert q1_resp.status_code == 200
        q1_eye = _eyebrow_text(q1_resp.text)
        if q1_eye != "PRACTICE EXAM · Question 1 of 35":
            failures.append(f"unskipped /exam/sim eyebrow = {q1_eye!r}")

        q1 = pool.get(unskipped_id)
        ans1 = client.post(
            f"/api/exam/sim/answer?question_id={unskipped_id}",
            data={"choice": q1.answer},
            follow_redirects=False,
        )
        assert ans1.status_code == 303
        rev1_resp = client.get(f"/exam/sim/review/{unskipped_id}")
        assert rev1_resp.status_code == 200
        rev1_eye = _eyebrow_text(rev1_resp.text)
        if rev1_eye != "PRACTICE EXAM · Question 1 of 35":
            failures.append(f"unskipped review eyebrow = {rev1_eye!r}")

        # Skip question 3 (index 2), answer the rest so question 3 comes back deferred.
        skipped_id = sheet[2]
        store.skip_sim_question(skipped_id)
        for qid in sheet[1:]:
            if qid == skipped_id:
                continue
            q = pool.get(qid)
            assert store.record_sim_answer(qid, q.answer)

        sim_resp = client.get("/exam/sim")
        assert sim_resp.status_code == 200
        sim_eye = _eyebrow_text(sim_resp.text)
        expected_cue = "Question 3 of 35 · skipped earlier"
        if sim_eye != expected_cue:
            failures.append(f"skipped /exam/sim eyebrow = {sim_eye!r}, expected {expected_cue!r}")
        if "PRACTICE EXAM" in sim_eye:
            failures.append(f"skipped /exam/sim eyebrow kept PRACTICE EXAM: {sim_eye!r}")

        q3 = pool.get(skipped_id)
        ans3 = client.post(
            f"/api/exam/sim/answer?question_id={skipped_id}",
            data={"choice": q3.answer},
            follow_redirects=False,
        )
        assert ans3.status_code == 303
        rev3_resp = client.get(f"/exam/sim/review/{skipped_id}")
        assert rev3_resp.status_code == 200
        rev3_eye = _eyebrow_text(rev3_resp.text)
        if rev3_eye != expected_cue:
            failures.append(f"skipped review eyebrow = {rev3_eye!r}, expected {expected_cue!r}")
        if "PRACTICE EXAM" in rev3_eye:
            failures.append(f"skipped review eyebrow kept PRACTICE EXAM: {rev3_eye!r}")

    assert not failures, "\n".join(failures)


# --- B13: solo screen says the rack opens with no hint ----------------------------------------


def test_solo_screen_says_the_rack_opens_with_no_hint(tmp_path):
    with _client(tmp_path) as client:
        failures: list[str] = []
        for path in SOLO_ROUTES:
            resp = client.get(path)
            assert resp.status_code == 200
            hunt_match = re.search(
                r'data-solo-view="hunt".*?(?=data-solo-view="result")', resp.text, re.S
            )
            if not hunt_match:
                failures.append(f"{path}: missing hunt view")
                continue
            hunt = hunt_match.group(0)
            hint_match = re.search(
                r"<([a-z0-9]+)[^>]*data-solo-rack-hint[^>]*>(.*?)</\1>", hunt, re.S
            )
            if not hint_match:
                failures.append(f"{path}: missing [data-solo-rack-hint] in hunt view")
                continue
            text = _clean_text(hint_match.group(2))
            if text != SOLO_RACK_HINT:
                failures.append(f"{path}: hint text {text!r} != {SOLO_RACK_HINT!r}")
            rack_pos = hunt.find("data-solo-rack")
            if rack_pos == -1 or hint_match.start() < rack_pos:
                failures.append(f"{path}: rack hint must sit after the rack button")

    assert not failures, "\n".join(failures)


# --- B14: idle hunt clocks show the full window -----------------------------------------------


def test_idle_hunt_clocks_show_the_full_window(tmp_path):
    cases = (
        ("/unit/4/challenge", "data-find-clock", "15:00", "/api/challenges/4", 900),
        ("/unit/4/solo", "data-solo-clock", "15:00", "/api/solos/u4-solo", 900),
        ("/capstone", "data-solo-clock", "45:00", "/api/solos/capstone-4-9", 2700),
    )
    with _client(tmp_path) as client:
        failures: list[str] = []
        for path, attr, expected_clock, api_path, expected_window in cases:
            resp = client.get(path)
            assert resp.status_code == 200
            match = re.search(rf"<span[^>]*{attr}[^>]*>(.*?)</span>", resp.text, re.S)
            actual = _clean_text(match.group(1)) if match else None
            if actual != expected_clock:
                failures.append(f"{path}: [{attr}] = {actual!r}, expected {expected_clock!r}")

            api = client.get(api_path)
            assert api.status_code == 200
            body = api.json()
            if (
                body["state"] != "idle"
                or body["remaining_s"] != 0
                or body["window_s"] != expected_window
            ):
                failures.append(f"{api_path}: unexpected idle payload {body!r}")

    assert not failures, "\n".join(failures)


# --- B15: radio-missing message never breaks inside RTL-SDR -----------------------------------


def test_radio_missing_message_never_breaks_inside_rtl_sdr(tmp_path):
    joined = f"RTL-{WORD_JOINER}SDR"
    expected_msg = f"No {joined} on the USB bus."
    expected_next = f"Plug in the {joined}."

    with _client(
        tmp_path,
        sweeper_factory=lambda: Sweeper(radio_present=lambda: False),
        decoder_factory=lambda: Decoder(
            radio_present=lambda: False, which=lambda name: "/usr/bin/" + name
        ),
    ) as client:
        failures: list[str] = []
        for path in ("/api/spectrum", "/api/decode"):
            resp = client.get(path)
            assert resp.status_code == 503
            body = resp.json()
            if body.get("cause") != "no_radio":
                failures.append(f"{path}: cause = {body.get('cause')!r}")
            msg = body.get("message", "")
            nxt = body.get("next_step", "")
            if joined not in msg or "RTL-SDR" in msg or msg != expected_msg:
                failures.append(f"{path}: message = {msg!r}, expected {expected_msg!r}")
            if joined not in nxt or "RTL-SDR" in nxt or nxt != expected_next:
                failures.append(f"{path}: next_step = {nxt!r}, expected {expected_next!r}")

    assert not failures, "\n".join(failures)
