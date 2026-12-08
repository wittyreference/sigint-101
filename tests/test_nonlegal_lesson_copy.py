# ABOUTME: Guards the eight D-422 lesson packs against teaching law alongside radio craft.
# ABOUTME: Reads pack metadata and comments as well as the lesson routes' hidden and revealed DOM.

import re
from html.parser import HTMLParser

import pytest
import yaml
from fastapi.testclient import TestClient

from sigint101.app import PACK_DIR, create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import parse_lesson

_PACKS = {
    9: "09-on-off-keying.yaml",
    10: "10-frequency-shift-keying.yaml",
    14: "14-aprs.yaml",
    15: "15-pocsag.yaml",
    16: "16-acars.yaml",
    26: "26-ais.yaml",
    27: "27-digital-voice.yaml",
    39: "39-wifi-survey.yaml",
}

# Match references and claims, not words with ordinary RF senses such as open or permit.
_LEGAL_REFERENCES = (
    r"\b(?:\d+\s+U\.?\s*S\.?\s*C\.?|251[01]\s*\(\w+\)|746\s+F\.?\s*3d\s+920)(?!\w)"
    r"|\b(?:Joffe\s+v\.?\s+Google|Wiretap Act|Communications Act|Supreme Court"
    r"|(?:Ninth|9th)\s+(?:Cir\.|Circuit\b))"
    r"|\b(?:federal\s+(?:law|offen[cs]e)|certiorari|motion\s+to\s+dismiss)\b"
    r"|\b(?:the|under\s+the|against\s+the)\s+law\s*[:.!?]|^the\s+law$"
    r"|\bcan[\s-]+versus[\s-]+may\b"
    r"|\b(?:uscourts\.gov|supremecourt\.gov|uscode\.house\.gov|govinfo\.gov/[^ ]*USCODE"
    r"|law\.cornell\.edu/(?:uscode|cfr))\b"
)
_RULES_REFERENCE = (
    r"\bunit\s+(?:2|two)(?:['’]s|\s+)?\s+[^.!?]{0,25}\brules?\b"
    r"|\b(?:see|per|under|back\s+to|as\s+covered\s+in)\s+(?:the\s+)?rules\b"
    r"(?!\s+of\s+thumb\b)"
    r"|(?:^|[/#])(?:rules(?:\.md)?|rules-of-the-air|lesson/5)(?=[/#?\s)\"']|$)"
)
_SCOPED_CLAIMS = {
    9: r"\b(?:lawfully|legally)\s+decode\b"
       r"|\b(?:only\s+(?:allowed|permitted)\s+to\s+decode|may\s+decode\s+only)\b"
       r"|\bdecode\b[^.!?]*\b(?:owner['’]s\s+permission|permission\s+from\s+the\s+owner)\b",
    10: r"\b(?:reading|decoding)\b[^.!?]*\bis\s+(?:fine|allowed)\b[^.!?]*"
        r"\b(?:acting\s+on|someone\s+else['’]s\s+device)\b"
        r"|\b(?:permitted|allowed)\s+to\s+(?:read|decode)\b[^.!?]*\b(?:sensor|temperature)\b",
    14: r"\b(?:amateur|ham)\s+(?:radio|bands?|traffic)\b[^.!?]*"
        r"\b(?:may\s+not\s+be\s+encrypted|must\s+(?:be\s+unencrypted|stay\s+in\s+the\s+clear)"
        r"|(?:prohibits?|forbids?|bans?)\s+encryption)\b"
        r"|\bencryption\b[^.!?]*\b(?:isn['’]t\s+allowed|is\s+(?:forbidden|prohibited|banned))\b"
        r"[^.!?]*\b(?:amateur|ham)\b",
    15: r"\b(?:readily\s+accessible\s+to\s+the\s+general\s+public|tone-only\s+exemption)\b"
        r"|\b(?:reading|decoding|intercepting)\b[^.!?]*\b(?:a\s+crime|unlawful|illegal)\b",
    16: r"\b(?:listen(?:ing)?|receiv(?:e|ing)|decod(?:e|ing))\b[^.!?]*"
        r"\b(?:is\s+(?:lawful|legal|permitted)|(?:lawfully|legally)\b)",
    26: r"\bno\s+(?:permit|licen[cs]e)\s*(?:[,.;]|(?:is\s+)?(?:needed|required))"
        r"|\b(?:need|requires?)\s+no\s+(?:permit|licen[cs]e)\b"
        r"|\b(?:permit|licen[cs]e)\b\s+(?:isn't|is\s+not)\s+(?:needed|required)\b"
        r"|\b(?:permit|licen[cs]e)[- ]free\s+(?:AIS|reception|listening)\b",
    27: r"\b(?:lawful|legal)\s+to\s+(?:hear|listen|decode)\b"
        r"|\b(?:states?|jurisdictions?)\b[^.!?]*\b(?:restrict|ban|prohibit)\w*\b[^.!?]*"
        r"\b(?:scanners?|decrypt\w*)\b",
    39: r"\b(?:a|the)\s+court\s+(?:found|held|ruled|decided)\b"
        r"|\b(?:beacon\s+metadata|Wi-Fi\s+payload)\b[^.!?]*\b(?:lawful|unlawful|illegal)\b",
}


def _legal_copy_issues(lesson_id, surfaces):
    pattern = re.compile(
        "|".join((_LEGAL_REFERENCES, _RULES_REFERENCE, _SCOPED_CLAIMS[lesson_id])), re.I,
    )
    issues = []
    for field, value in surfaces:
        normalized = " ".join(str(value).split())
        matches = [m[0] for m in pattern.finditer(normalized)]
        if matches:
            issues.append(f"{field}: {matches}")
    return issues


def _pack_surfaces(raw, lesson, source):
    yield "title", lesson.title
    yield "concept", lesson.concept
    yield "verdict", lesson.verdict
    for stage, copy in lesson.stages.items():
        yield f"stage.{stage}", copy
    for index, choice in enumerate(lesson.choices):
        yield f"choice.{index}.label", choice["label"]
    for index, hint in enumerate(lesson.hints):
        yield f"hint.{index}", hint
    if lesson.check:
        yield "check.prompt", lesson.check["prompt"]
        for index, choice in enumerate(lesson.check["choices"]):
            for field in ("label", "why"):
                yield f"check.choice.{index}.{field}", choice[field]
    for index, citation in enumerate(raw.get("sources") or []):
        for field in ("title", "url"):
            yield f"source.{index}.{field}", citation[field]
    for comment in re.finditer(r"(?m)^[ \t]*#[^\n]*(?:\n[ \t]*#[^\n]*)*|[ \t]#[^\n]*", source):
        line = source.count("\n", 0, comment.start()) + 1
        yield f"comment line {line}", re.sub(r"(?m)^[ \t]*# ?", "", comment[0])


_PROBES = {
    # Each pair restates a removed claim and says something fair about the instrument or signal.
    9: ("You may decode only remotes you own.", "Decode the burst and gap lengths."),
    10: ("You're allowed to read a sensor's temperature.",
         "The decoder permits finer frequency measurements than the waterfall."),
    14: ("Encryption isn't allowed on amateur bands.", "APRS packets go out in the clear."),
    15: ("Reading a commercial page is a crime.", "The console drops pager text at parse time."),
    16: ("Receiving aviation messages is permitted.", "Plain-text ACARS is not encrypted."),
    26: ("You need no licence to receive AIS.", "A published format means no key is needed."),
    27: ("Some states ban scanners in cars.", "The codec and encryption are separate steps."),
    39: ("The court ruled that open Wi-Fi was outside the exception.",
         "An open network has no password, but this panel never shows its payload."),
}


@pytest.mark.parametrize("lesson_id", _PACKS, ids=[f"M{n}" for n in _PACKS])
def test_pack_teaches_radio_without_legal_copy(lesson_id):
    defect, fair = _PROBES[lesson_id]
    assert _legal_copy_issues(lesson_id, [("probe", defect)]), defect
    assert not _legal_copy_issues(lesson_id, [("probe", fair)]), fair
    assert _legal_copy_issues(lesson_id, [("hint", "See the Rules before decoding.")])
    assert not _legal_copy_issues(lesson_id, [("hint", "See the rules of thumb for gain.")])
    source = (PACK_DIR / _PACKS[lesson_id]).read_text(encoding="utf-8")
    raw = yaml.safe_load(source)
    issues = _legal_copy_issues(lesson_id, _pack_surfaces(raw, parse_lesson(raw), source))
    assert not issues, "\n".join(issues)


class _LessonDOM(HTMLParser):
    """Include hidden stage text but not HTML comments or script/style contents."""

    def __init__(self, html):
        super().__init__()
        self.stages = {}
        self.hidden = set()
        self._stage = None
        self._omit = False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "section" and "data-stage" in attrs:
            self._stage = attrs["data-stage"]
            self.stages[self._stage] = []
            if "hidden" in attrs:
                self.hidden.add(self._stage)
        if tag in {"script", "style"}:
            self._omit = True
        if self._stage and tag == "a" and attrs.get("href"):
            self.stages[self._stage].append(attrs["href"])

    def handle_endtag(self, tag):
        if tag == "section":
            self._stage = None
        if tag in {"script", "style"}:
            self._omit = False

    def handle_data(self, data):
        if self._stage and not self._omit:
            self.stages[self._stage].append(data)


@pytest.mark.parametrize("lesson_id", _PACKS, ids=[f"M{n}" for n in _PACKS])
def test_lesson_route_omits_legal_copy_in_hidden_stages_and_reveal(tmp_path, lesson_id):
    app = create_app(
        pack_dir=PACK_DIR, data_dir=tmp_path, list_devices=lambda: (),
        probe=lambda: RadioProbe(False, "test", "no radio"),
    )
    url = f"/lesson/{lesson_id}"
    with TestClient(app) as client:
        first = client.get(url)
        assert first.status_code == 200
        hidden = _LessonDOM(first.text)
        if lesson_id == 26:
            assert {"operate", "observe", "explain"} <= hidden.hidden
            assert set(hidden.stages) - hidden.hidden == {"predict"}
        else:
            assert {"predict", "observe", "explain"} <= hidden.hidden
        [key] = app.state.lessons[lesson_id].answer
        commit = client.post(f"/api/predict?lesson_id={lesson_id}", data={"prediction": key},
                             follow_redirects=False)
        assert commit.status_code == 303
        step = client.post(f"/api/stage?lesson_id={lesson_id}", data={"stage": "explain"})
        assert step.status_code == 200 and step.json()["recorded"] is True
        reveal = client.get(url)
        assert reveal.status_code == 200
        shown = _LessonDOM(reveal.text)
        assert set(shown.stages) - shown.hidden == {"explain"}
        assert 'class="verdict__line"' in reveal.text

    issues = _legal_copy_issues(lesson_id, (
        (f"{state}.{stage}", " ".join(nodes))
        for state, dom in (("first", hidden), ("revealed", shown))
        for stage, nodes in dom.stages.items()
    ))
    assert not issues, "\n".join(issues)
