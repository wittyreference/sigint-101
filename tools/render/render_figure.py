# ABOUTME: Render an exam card with a figure at a forced 800x480 over CDP, then open the diagram.
# ABOUTME: Checks the card fit, the diagram's Close key, and focus on open and after Escape.

import base64
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from render_scroll import connect, fence  # noqa: E402

RENDER_CHECK = {
    "name": "figure",
    "pages": ("/exam/review/T6C02",),
    "scratch": False,
    "order": 30,
    "target": "/exam/review/T6C02",
    "args": ("dark", "{output}/figure"),
}

URL = sys.argv[1]
THEME = sys.argv[2] if len(sys.argv) > 2 else "dark"
OUT = sys.argv[3] if len(sys.argv) > 3 else "/tmp/fig"

CARD = r"""(function(){
  var btn=document.querySelector('.btn-commit')||document.querySelector('.btn--primary');
  var open=document.querySelector('.exam-figure__open');
  var r=open?open.getBoundingClientRect():null;
  return {theme:document.querySelector('.app').getAttribute('data-theme'),
    commitBottom:btn?Math.round(btn.getBoundingClientRect().bottom):-1,
    openW:r?Math.round(r.width):0, openH:r?Math.round(r.height):0,
    docScroll:document.documentElement.scrollHeight, vh:window.innerHeight};
})()"""
OVERLAY = r"""(function(){
  var f=document.querySelector('.exam-figure:target'); if(!f) return {err:'overlay not open'};
  var image=f.querySelector('img'), close=f.querySelector('.exam-figure__close');
  var img=image.getBoundingClientRect(), key=close.getBoundingClientRect();
  return {imgW:Math.round(img.width), imgH:Math.round(img.height), loaded:image.naturalWidth,
    closeBottom:key.bottom, closeH:key.height, closeFocused:document.activeElement===close};
})()"""
ESCAPE = r"""(function(){
  var f=document.querySelector('.exam-figure'); if(!f) return null;
  var opener=document.querySelector('a[href="#'+f.id+'"]');
  return {closed:getComputedStyle(f).display==='none',
    openerFocused:!!opener && document.activeElement===opener};
})()"""


def shot(c, path):
    data = c.call("Page.captureScreenshot", {"format": "png"})["data"]
    open(path, "wb").write(base64.b64decode(data))


def main():
    c = connect()
    c.call("Page.enable")
    c.call("Network.enable")
    c.call("Network.setCacheDisabled", {"cacheDisabled": True})
    c.call(
        "Emulation.setDeviceMetricsOverride",
        {"width": 800, "height": 480, "deviceScaleFactor": 1, "mobile": False},
    )
    page = fence(URL)   # through the render proxy, never the console itself
    c.call("Page.navigate", {"url": page})
    time.sleep(2)
    c.ev("localStorage.setItem('sigint101.theme','%s')" % THEME)
    c.call("Page.navigate", {"url": page})
    time.sleep(2)
    card = c.ev(CARD)
    print("card", json.dumps(card))
    shot(c, OUT + "-card.png")
    c.ev("location.hash='#'+document.querySelector('.exam-figure').id")
    time.sleep(1)
    ov = c.ev(OVERLAY)
    print("overlay", json.dumps(ov))
    shot(c, OUT + "-overlay.png")
    c.ev("document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', cancelable:true}))")
    time.sleep(1)
    escape = c.ev(ESCAPE)
    print("escape", json.dumps(escape))
    ok = (
        0 < card["commitBottom"] <= 480
        and card["openH"] >= 72
        and card["docScroll"] <= 480
        and isinstance(ov, dict)
        and not ov.get("err")
        and ov["loaded"] > 0
        and ov["closeBottom"] <= 480
        and ov["closeH"] == 72
        and ov["closeFocused"] is True
        and isinstance(escape, dict)
        and escape.get("closed") is True
        and escape.get("openerFocused") is True
    )
    print("VERDICT:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
