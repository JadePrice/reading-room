"""Contract and browser tests for rr-reader-audio.js and transcript.schema.json."""

from __future__ import annotations

import functools
import http.server
import json
import math
import re
import struct
import threading
import wave
from pathlib import Path

import pytest

from tests.reading_room_reader.conftest import ENGINE

AUDIO_JS = ENGINE / "src" / "modules" / "rr-reader-audio.js"
LOADER_JS = ENGINE / "src" / "rr-reader.js"
SCHEMA_PATH = ENGINE / "contract" / "transcript.schema.json"


def _make_wav(path: Path, seconds: float = 2.0, freq: float = 440.0, rate: int = 8000) -> None:
    """Write a tiny synthetic mono 16-bit PCM WAV using Python stdlib only."""
    n = int(seconds * rate)
    frames = bytearray()
    for i in range(n):
        sample = int(16000 * math.sin(2.0 * math.pi * freq * i / rate))
        frames += struct.pack("<h", sample)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(bytes(frames))


def test_audio_module_exists_and_follows_engine_invariants():
    src = AUDIO_JS.read_text(encoding="utf-8")
    assert "window.RRReader.register({ id: 'audio'" in src
    assert "prefers-reduced-motion" in src
    assert "Machine transcript. Check quotes against the audio." in src
    assert "\u2014" not in src  # no em dashes in reader copy
    assert re.search(r"\.(innerHTML|outerHTML)\s*=|insertAdjacentHTML", src) is None
    loader = LOADER_JS.read_text(encoding="utf-8")
    assert "data-view-mime" in loader
    assert "data-transcript-url" in loader


def test_transcript_schema_validates_sidecar():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    valid = {
        "version": "1.0",
        "source_sha256": "a" * 64,
        "model": "faster-whisper-large-v3-turbo",
        "verified_by": "",
        "assert_absent_passed": True,
        "segments": [
            {"start": 0.0, "end": 1.0, "text": "Dispatch check.", "speaker": "Dispatcher"},
            {"start": 1.0, "end": 2.0, "text": "Copy that."},
        ],
    }
    jsonschema.validate(valid, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"version": "1.0"}, schema)


class _RangeHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        path = Path(self.translate_path(self.path))
        rng = self.headers.get("Range")
        if rng and path.is_file() and rng.startswith("bytes="):
            data = path.read_bytes()
            spec = rng.split("=", 1)[1].split(",", 1)[0]
            start_s, _, end_s = spec.partition("-")
            start = int(start_s) if start_s else 0
            end = int(end_s) if end_s else len(data) - 1
            end = min(end, len(data) - 1)
            chunk = data[start : end + 1]
            self.send_response(206)
            self.send_header("Content-Type", self.guess_type(str(path)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
            self.send_header("Content-Length", str(len(chunk)))
            self.end_headers()
            self.wfile.write(chunk)
            return
        super().do_GET()

    def end_headers(self):
        self.send_header("Accept-Ranges", "bytes")
        super().end_headers()


def test_audio_module_mounts_and_syncs_transcript_in_browser(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")

    _make_wav(tmp_path / "sample.wav", seconds=2.0)
    (tmp_path / "transcript.json").write_text(
        json.dumps(
            {
                "version": "1.0",
                "segments": [
                    {"start": 0.0, "end": 1.0, "text": "First test line.", "speaker": "Dispatcher"},
                    {"start": 1.0, "end": 2.0, "text": "Second test line."},
                ],
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "rr-reader.js").write_text(LOADER_JS.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "rr-reader-audio.js").write_text(AUDIO_JS.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "index.html").write_text(
        """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Audio test</title></head>
<body>
<div class="rr-reader"
     data-file-url="/sample.wav"
     data-ext="wav"
     data-mime="audio/wav"
     data-transcript-url="/transcript.json">
  <div data-reader-fallback><a href="/sample.wav">Download WAV</a></div>
</div>
<script src="/rr-reader.js"></script>
<script src="/rr-reader-audio.js"></script>
</body></html>""",
        encoding="utf-8",
    )

    handler = functools.partial(_RangeHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{port}/index.html#t=1", wait_until="networkidle")
            page.wait_for_selector(".rr-audio__player")
            page.wait_for_selector(".rr-audio__seg-btn")

            assert page.locator(".rr-reader").get_attribute("data-reader-mounted") == "1"
            assert "Machine transcript" in page.locator(".rr-audio__notice").inner_text()
            assert page.locator(".rr-audio__seg-btn").count() == 2

            # Speed selector changes playbackRate
            page.select_option(".rr-audio__rate", "1.5")
            assert page.eval_on_selector(".rr-audio__player", "el => el.playbackRate") == 1.5

            # Clicking second segment seeks audio to >= 0.9s
            page.locator(".rr-audio__seg-btn").nth(1).click()
            current = page.eval_on_selector(".rr-audio__player", "el => el.currentTime")
            assert current >= 0.9
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def _contrast(fg: tuple[int, int, int], bg: tuple[int, int, int]) -> float:
    def lum(c):
        def ch(v):
            v /= 255
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
        r, g, b = (ch(x) for x in c)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    hi, lo = sorted((lum(fg), lum(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


_RESOLVE_JS = """(sel) => {
  // Composite the active line's background over its surface and read both colours as sRGB bytes.
  const li = document.querySelector(sel);
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const c = cv.getContext('2d');
  const px = (col) => { c.fillStyle = col; c.fillRect(0, 0, 1, 1); return Array.from(c.getImageData(0, 0, 1, 1).data).slice(0, 3); };
  const layers = [];
  for (let n = li; n; n = n.parentElement) layers.unshift(getComputedStyle(n).backgroundColor);
  c.fillStyle = '#fff'; c.fillRect(0, 0, 1, 1);
  for (const l of layers) { c.fillStyle = l; c.fillRect(0, 0, 1, 1); }
  const bg = Array.from(c.getImageData(0, 0, 1, 1).data).slice(0, 3);
  const fg = px(getComputedStyle(li.querySelector('.rr-audio__seg-body')).color);
  return {bg, fg};
}"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_active_transcript_line_is_readable_and_never_scrolls_the_page(tmp_path, theme):
    sync_api = pytest.importorskip("playwright.sync_api")
    _make_wav(tmp_path / "sample.wav", seconds=6.0)
    segs = [{"start": float(i), "end": float(i) + 0.9, "text": f"Line {i} of the test transcript.",
             "speaker": "Caller" if i % 2 else "Dispatcher"} for i in range(6)]
    (tmp_path / "transcript.json").write_text(json.dumps({"version": "1.0", "segments": segs}), encoding="utf-8")
    (tmp_path / "rr-reader.js").write_text(LOADER_JS.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "rr-reader-audio.js").write_text(AUDIO_JS.read_text(encoding="utf-8"), encoding="utf-8")
    tokens = ("--rr-paper:#211d1a;--rr-paper-raised:#211d1a;--rr-ink:#f1ece4;--rr-rule:#4a443d;--rr-focus:#f08a7a"
              if theme == "dark" else
              "--rr-paper:#fbf7eb;--rr-paper-raised:#fbf7eb;--rr-ink:#1d1b18;--rr-rule:#d9d4cc;--rr-focus:#a33a2c")
    body_bg = "#1a1714" if theme == "dark" else "#f4ecd8"
    (tmp_path / "index.html").write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>t</title>
<style>body{{background:{body_bg};color:var(--rr-ink)}} .rr-reader{{{tokens};color:var(--rr-ink)}}
.rr-audio__transcript{{max-height:120px !important}}</style></head><body>
<div style="height:900px"></div>
<div class="rr-reader" data-file-url="/sample.wav" data-ext="wav" data-mime="audio/wav" data-transcript-url="/transcript.json">
  <div data-reader-fallback><a href="/sample.wav">Download WAV</a></div></div>
<div style="height:1500px"></div>
<script src="/rr-reader.js"></script><script src="/rr-reader-audio.js"></script></body></html>""", encoding="utf-8")

    handler = functools.partial(_RangeHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 800, "height": 600})
            page.goto(f"http://127.0.0.1:{server.server_address[1]}/index.html", wait_until="networkidle")
            page.wait_for_selector(".rr-audio__seg-btn")
            page.evaluate("window.scrollTo(0, 0)")
            # Highlight the last line, which sits below the transcript box's visible area.
            page.evaluate("""() => { const a = document.querySelector('.rr-audio__player');
                Object.defineProperty(a, 'currentTime', {get: () => 5.2, set: () => {}, configurable: true});
                a.dispatchEvent(new Event('timeupdate')); }""")
            page.wait_for_timeout(600)
            assert page.evaluate("window.scrollY") == 0, "highlighting a line scrolled the page"
            assert page.evaluate("document.querySelector('.rr-audio__transcript').scrollTop") > 0
            cols = page.evaluate(_RESOLVE_JS, '.rr-audio__seg[aria-current="true"]')
            ratio = _contrast(tuple(cols["fg"]), tuple(cols["bg"]))
            assert ratio >= 4.5, f"{theme}: active line contrast {ratio:.2f} < 4.5 ({cols})"
            scheme = page.eval_on_selector(".rr-audio__player", "e => e.style.colorScheme")
            assert scheme == theme
            assert "—" not in page.locator(".rr-audio__notice").inner_text()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_native_player_follows_a_site_theme_toggle_on_a_wrapper(tmp_path):
    """Sites flip themes on different elements (site A's room sets data-room-theme on #room-content)."""
    sync_api = pytest.importorskip("playwright.sync_api")
    _make_wav(tmp_path / "sample.wav", seconds=1.0)
    (tmp_path / "rr-reader.js").write_text(LOADER_JS.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "rr-reader-audio.js").write_text(AUDIO_JS.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "index.html").write_text("""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>t</title>
<style>#room{background:#fbf7eb} #room[data-room-theme="dark"]{background:#1a1714}</style></head><body>
<div id="room"><div class="rr-reader" data-file-url="/sample.wav" data-ext="wav" data-mime="audio/wav">
  <div data-reader-fallback><a href="/sample.wav">Download WAV</a></div></div></div>
<script src="/rr-reader.js"></script><script src="/rr-reader-audio.js"></script></body></html>""", encoding="utf-8")
    handler = functools.partial(_RangeHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(color_scheme="light")
            page.goto(f"http://127.0.0.1:{server.server_address[1]}/index.html", wait_until="networkidle")
            page.wait_for_selector(".rr-audio__player")
            scheme = "e => e.style.colorScheme"
            assert page.eval_on_selector(".rr-audio__player", scheme) == "light"
            page.evaluate("document.getElementById('room').setAttribute('data-room-theme', 'dark')")
            page.wait_for_function("document.querySelector('.rr-audio__player').style.colorScheme === 'dark'", timeout=2000)
            page.evaluate("document.getElementById('room').removeAttribute('data-room-theme')")
            page.wait_for_function("document.querySelector('.rr-audio__player').style.colorScheme === 'light'", timeout=2000)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_waveform_slider_renders_and_seeks_on_pointer_and_keyboard(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    _make_wav(tmp_path / "sample.wav", seconds=6.0)
    (tmp_path / "rr-reader.js").write_text(LOADER_JS.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "rr-reader-audio.js").write_text(AUDIO_JS.read_text(encoding="utf-8"), encoding="utf-8")
    peaks = [80 if i < 20 else (0 if i < 40 else 90) for i in range(60)]
    (tmp_path / "index.html").write_text(
        f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Wave</title></head>
<body>
<div class="rr-reader" data-file-url="/sample.wav" data-ext="wav" data-mime="audio/wav" data-peaks='{json.dumps(peaks)}'>
  <div data-reader-fallback><a href="/sample.wav">Download WAV</a></div>
</div>
<script src="/rr-reader.js"></script>
<script src="/rr-reader-audio.js"></script>
</body></html>""",
        encoding="utf-8",
    )
    handler = functools.partial(_RangeHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 900, "height": 700})
            page.goto(f"http://127.0.0.1:{server.server_address[1]}/index.html", wait_until="networkidle")
            page.wait_for_selector(".rr-audio__wave[role='slider']")
            page.wait_for_function("document.querySelector('.rr-audio__player').readyState >= 1", timeout=3000)
            assert page.locator(".rr-audio__wave-bg rect").count() == 60
            assert page.locator(".rr-audio__wave-fg rect").count() == 60

            box = page.locator(".rr-audio__wave").bounding_box()
            assert box and box["width"] > 100
            page.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
            cur_after_click = page.eval_on_selector(".rr-audio__player", "el => el.currentTime")
            assert 2.2 <= cur_after_click <= 3.8, cur_after_click

            page.locator(".rr-audio__wave").focus()
            page.keyboard.press("ArrowRight")
            cur_after_key = page.eval_on_selector(".rr-audio__player", "el => el.currentTime")
            assert cur_after_key > cur_after_click, (cur_after_click, cur_after_key)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_contiguous_transcript_segment_click_sets_aria_current_while_paused(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    _make_wav(tmp_path / "sample.wav", seconds=6.0)
    # Contiguous segments: prev.end == next.start
    segs = [
        {"start": 0.0, "end": 2.0, "text": "Segment zero"},
        {"start": 2.0, "end": 4.0, "text": "Segment one"},
        {"start": 4.0, "end": 6.0, "text": "Segment two"},
    ]
    (tmp_path / "transcript.json").write_text(json.dumps({"version": "1.0", "segments": segs}), encoding="utf-8")
    (tmp_path / "rr-reader.js").write_text(LOADER_JS.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "rr-reader-audio.js").write_text(AUDIO_JS.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "index.html").write_text(
        """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Seg</title></head>
<body>
<div class="rr-reader" data-file-url="/sample.wav" data-ext="wav" data-mime="audio/wav" data-transcript-url="/transcript.json">
  <div data-reader-fallback><a href="/sample.wav">Download WAV</a></div>
</div>
<script src="/rr-reader.js"></script>
<script src="/rr-reader-audio.js"></script>
</body></html>""",
        encoding="utf-8",
    )
    handler = functools.partial(_RangeHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 800, "height": 600})
            page.goto(f"http://127.0.0.1:{server.server_address[1]}/index.html", wait_until="networkidle")
            page.wait_for_selector(".rr-audio__seg-btn")
            page.wait_for_function("document.querySelector('.rr-audio__player').readyState >= 1", timeout=3000)

            # Neutralize autoplay so we specifically verify highlighting when paused / on click.
            page.evaluate("document.querySelector('.rr-audio__player').play = () => Promise.resolve()")
            page.locator(".rr-audio__seg-btn").nth(1).click()

            assert page.locator(".rr-audio__seg").nth(0).get_attribute("aria-current") is None
            assert page.locator(".rr-audio__seg").nth(1).get_attribute("aria-current") == "true"
            assert page.locator(".rr-audio__seg").nth(2).get_attribute("aria-current") is None

            # Seeking via currentTime + seeked event while paused highlights segment 2.
            page.evaluate("() => { const a = document.querySelector('.rr-audio__player'); a.currentTime = 4.5; a.dispatchEvent(new Event('seeked')); }")
            assert page.locator(".rr-audio__seg").nth(1).get_attribute("aria-current") is None
            assert page.locator(".rr-audio__seg").nth(2).get_attribute("aria-current") == "true"
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
