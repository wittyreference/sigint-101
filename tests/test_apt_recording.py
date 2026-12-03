# ABOUTME: Pins the NOAA-19 APT recording and its attribution for lesson 24.
# ABOUTME: Checks that the lesson displays the recording without starting a pass or earning credit.

import re
from hashlib import sha256
from html import unescape

from sigint101.app import BASE_DIR, PACK_DIR
from tests.test_app import _stage
from tests.test_lesson_m24 import RECORDING_DATE
from tests.test_operate_routes import _client, _events

ASSET_DIR = BASE_DIR / "static" / "apt"
IMAGE_NAME = "noaa19-apt-2021-06-18.jpg"
IMAGE_URL = f"/static/apt/{IMAGE_NAME}"
IMAGE_SHA256 = "638562c62e25410531a019d5fe8d1da5e8acdeba48f8c935984464fdb6801834"
SOURCE_URL = "https://commons.wikimedia.org/wiki/File:NOAA_19_APT_Image.jpg"
CAPTION = "RECORDING · NOAA-19 · 18 Jun 2021 01:14 UTC · public domain (NOAA)"


def test_noaa19_recording_ships_with_its_pinned_sha256():
    image = ASSET_DIR / IMAGE_NAME
    assert image.is_file(), "the NOAA-19 recording must ship in static/apt"
    assert image.stat().st_size < 1_000_000
    assert sha256(image.read_bytes()).hexdigest() == IMAGE_SHA256


def test_noaa19_recording_notice_names_source_and_public_domain_basis():
    path = ASSET_DIR / "NOTICE.txt"
    assert path.is_file(), "the NOAA-19 recording must ship with NOTICE.txt"
    notice = " ".join(path.read_text(encoding="utf-8").split())
    assert SOURCE_URL in notice
    assert "public domain" in notice.lower()
    attribution = notice.replace(SOURCE_URL, "")
    assert re.search(r"\b(?:NOAA(?![\s-]*19\b)|federal government)\b", attribution, re.I), (
        "the notice must credit NOAA or the US federal government"
    )
    assert RECORDING_DATE.search(notice)
    assert re.search(r"\b137\.100\s*MHz\b", notice)
    assert "WXtoImg" in notice
    assert re.search(r"\b(?:metadata|EXIF|XMP)\b[^.]*\b(?:removed|stripped)\b"
                     r"|\b(?:removed|stripped)\b[^.]*\b(?:metadata|EXIF|XMP)\b", notice, re.I), (
        "the notice must describe the metadata removal"
    )
    assert IMAGE_SHA256 in notice.lower()


def _demo_page(client):
    assert _stage(client, 24, "demo").status_code == 200
    response = client.get("/lesson/24")
    assert response.status_code == 200
    demo = re.search(r'<section\b[^>]*\sdata-stage="demo">(.*?)(?=<section\b[^>]*\sdata-stage=)',
                     response.text, re.S)
    assert demo is not None, "lesson 24 must open on its demo instrument"
    return response.text, demo.group(1)


def test_lesson_24_panel_shows_the_recording_with_a_replay_mark_and_caption(tmp_path):
    with _client(tmp_path, pack_dir=PACK_DIR) as client:
        _, demo = _demo_page(client)
        src = re.compile(rf'\ssrc="{re.escape(IMAGE_URL)}"')
        images = re.findall(r"<img\b[^>]*>", demo)
        image = next((tag for tag in images if src.search(tag)), None)
        assert image is not None, "the lesson 24 demo must show the shipped NOAA-19 image"
        alt = re.search(r'\salt="([^"]+)"', image)
        assert alt is not None, "the recording needs alt text"
        alt_text = unescape(alt[1])
        assert "noaa-19" in alt_text.lower()
        assert RECORDING_DATE.search(alt_text) or "2021-06-18" in alt_text
        assert re.search(
            r'<span class="[^"]*\blogbook-mark--replay\b[^"]*">\s*REPLAY\s*</span>', demo
        )
        assert CAPTION in " ".join(unescape(demo).split())

        asset = client.get(IMAGE_URL)
        assert asset.status_code == 200
        assert asset.headers.get("content-type", "").split(";", 1)[0] == "image/jpeg"


def test_lesson_24_page_starts_no_live_apt_pass(tmp_path):
    with _client(tmp_path, pack_dir=PACK_DIR) as client:
        page, demo = _demo_page(client)
        assert not re.search(r"<[^>]+\sdata-apt-panel(?:[\s=>])", page), (
            "apt.js polls for a live pass whenever it finds a data-apt-panel element"
        )
        assert re.search(r'class="tune__caption">\s*NOAA APT · recording\s*<', unescape(demo))
        assert "NOAA APT · satdump" not in unescape(demo)
        assert not _events(tmp_path, "reception")
        stamps = client.get("/api/stamps")
        assert stamps.status_code == 200
        catalog = stamps.json()
        assert catalog["error"] is None
        [apt] = [row for row in catalog["stamps"] if row["instrument"] == "apt"]
        assert apt["count"] == 0
        assert "logbook-mark--stamp" not in demo
