"""A local reading room for the shared reader engine.

Builds a throwaway site in a temp dir: the engine straight from
`reading-room-reader/src/`, the pinned pdf.js from `reading-room-reader/vendor/`,
generated fixture files (a 3-page text PDF, an image-only scan, a corrupt PDF,
an image, a text file) and static JSON stand-ins for the two REST routes the
engine calls (doc-search, passage). Served over http.server on a free port, so
fetch() and the pdf.js worker behave as they do on a real site.

No network. Nothing here is copied from either site's plugin, so these tests
exercise the canonical engine, which is what sync.sh vendors.
"""

from __future__ import annotations

import functools
import json
import shutil
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ENGINE = REPO / "reading-room-reader"


def axe_source() -> str:
    """axe-core 4.13.0, vendored and pinned in tests/vendor/ (see its README)."""
    path = REPO / "tests" / "vendor" / "axe.min.js"
    if not path.exists():
        raise FileNotFoundError(f"axe-core is not vendored at {path}; a missing axe looks like a clean result")
    return path.read_text(encoding="utf-8")


# The doc-search stand-in. The first snippet carries a literal "&" next to a
# query term ("amp"): before 0.4.0 the engine escaped the snippet and then
# highlighted it, so "amp" matched inside "&amp;" and mangled the entity.
DOC_SEARCH = {
    "pages": [
        {"page_number": 2, "snippet": "Flock & ALPR camera amp contract", "offset_start": 10, "offset_end": 30},
        {"page_number": 3, "snippet": "renewal amp terms", "offset_start": 0, "offset_end": 12},
    ]
}

# A roomkit pages.json: the reader searches it in the browser (static mode).
STATIC_PAGES = {
    "slug": "test-doc",
    "total": 3,
    "pages": [
        {"n": 1, "provenance": "pdf", "source": "pdf-text", "text": "Page 1 of the camera contract.\nFlock Safety ALPR retention terms"},
        {"n": 2, "provenance": "pdf", "text": "Page 2: the vendor keeps scans for thirty days; Flock & ALPR renewal"},
        {"n": 3, "provenance": "ocr", "source": "apple-vision", "text": "Page 3 renewal terms. Reflockulated is not a word."},
    ],
}

PASSAGE = {
    "found": True,
    "reference": "Test Agency, Camera Contract (2026), p. 1. https://example.test/library/test-doc/#page-1",
    "passage": {
        "page_number": 1,
        "text": "The vendor shall retain data for 30 days.",
        "provenance_level": "ocr",
        "ocr_confidence": 0.973,
        "stable_key": "test-doc:p1:0-41",
        "minted": False,
    },
}


def _image_pdf(image: bytes, entries: bytes, w: int, h: int) -> bytes:
    """A one-page PDF that is one full-page image, stored as `image` with no re-encoding."""
    draw = b"q 612 0 0 792 0 0 cm /I Do Q"
    objs = [
        b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 5 0 R/Resources<</XObject<</I 4 0 R>>>>>>",
        b"<</Type/XObject/Subtype/Image/Width %d/Height %d%s/Length %d>>stream\n%s\nendstream"
        % (w, h, entries, len(image), image),
        b"<</Length %d>>stream\n%s\nendstream" % (len(draw), draw),
    ]
    out, at = b"%PDF-1.7\n", []
    for n, body in enumerate(objs, 1):
        at.append(len(out))
        out += b"%d 0 obj%s\nendobj\n" % (n, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % a for a in at)
    return out + b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)


def _scan_formats(files: Path) -> None:
    """Old scans use JPEG 2000 and JBIG2, which pdf.js decodes with separate wasm files.
    Each fixture is a page whose left half is black and right half white."""
    import io
    import struct

    from PIL import Image, TiffImagePlugin
    w, h = 400, 520
    gray = Image.new("L", (w, h), 255)
    gray.paste(0, (0, 0, w // 2, h))
    jp2 = io.BytesIO()
    gray.save(jp2, "JPEG2000")
    (files / "jpx.pdf").write_bytes(_image_pdf(jp2.getvalue(), b"/Filter/JPXDecode", w, h))

    # JBIG2: one generic region holding Group 4 (MMR) data, which Pillow can write as TIFF.
    tif = io.BytesIO()
    strip = TiffImagePlugin.ImageFileDirectory_v2()
    strip[278] = h  # RowsPerStrip: the whole page in one strip
    gray.convert("1").save(tif, "TIFF", compression="group4", tiffinfo=strip)
    t = Image.open(io.BytesIO(tif.getvalue()))
    off, size = t.tag_v2[273], t.tag_v2[279]
    assert len(off) == 1
    black_is_one = t.tag_v2[262] == 0
    g4 = tif.getvalue()[off[0]:off[0] + size[0]]

    def segment(n: int, kind: int, data: bytes) -> bytes:
        return struct.pack(">IBBBI", n, kind, 0, 1, len(data)) + data

    page = segment(0, 48, struct.pack(">IIIIBH", w, h, 0, 0, 0, 0))
    region = segment(1, 38, struct.pack(">IIIIB", w, h, 0, 0, 0) + b"\x01" + g4)
    # JBIG2 paints 1 as black; a TIFF that stores white as 1 comes out inverted.
    decode = b"" if black_is_one else b"/Decode[1 0]"
    (files / "jbig2.pdf").write_bytes(_image_pdf(
        page + region, b"/ColorSpace/DeviceGray/BitsPerComponent 1/Filter/JBIG2Decode" + decode, w, h))


def _make_files(root: Path) -> None:
    fitz = pytest.importorskip("fitz")
    files = root / "files"
    files.mkdir()

    doc = fitz.open()
    for n in (1, 2, 3):
        page = doc.new_page(width=612, height=792)
        page.insert_text((72, 120), f"Page {n} of the camera contract", fontsize=20)
        page.insert_text((72, 160), "Flock Safety ALPR retention terms", fontsize=14)
    doc.save(files / "text.pdf")

    # One- and two-page records, for the pairing tests (a record never opens
    # on a half-empty spread).
    for count, name in ((1, "one.pdf"), (2, "two.pdf")):
        short = fitz.open()
        for n in range(1, count + 1):
            sp = short.new_page(width=612, height=792)
            sp.insert_text((72, 120), f"Page {n} of the short record", fontsize=20)
        short.save(files / name)

    # Image-only scan: each page is a raster of the text PDF, no text layer.
    scan = fitz.open()
    for page in doc:
        pix = page.get_pixmap(dpi=50)
        p = scan.new_page(width=page.rect.width, height=page.rect.height)
        p.insert_image(p.rect, pixmap=pix)
    scan.save(files / "scan.pdf")
    doc[0].get_pixmap(dpi=40).save(files / "page.png")

    # A wide scan page (1100pt; FBI Vault scans run wide): at the 0.3 scale
    # floor it is 330px, wider than a 320px phone's stage (engine 0.12.1).
    wide = fitz.open()
    for n in (1, 2, 3):
        wp = wide.new_page(width=1100, height=1400)
        wp.insert_text((72, 120), f"Page {n} of the wide scan", fontsize=24)
    wide.save(files / "wide.pdf")

    _scan_formats(files)

    from PIL import Image
    Image.new("RGB", (1600, 1000), (90, 120, 150)).save(files / "photo.png")
    Image.new("RGB", (1000, 1600), (90, 120, 150)).save(files / "tall.png")

    (files / "corrupt.pdf").write_bytes(b"this is not a pdf at all")
    (files / "notes.txt").write_text("Line one\n<b>shown as source, not bold</b>\n", encoding="utf-8")
    (files / "data.csv").write_text("Year,Agency,Amount\n2025,Police,1000\n2026,Sheriff,2500\n", encoding="utf-8")


def page_html(
    file: str,
    ext: str,
    *,
    features: str | None = "spread,search",
    title: str = "Camera Contract",
    config: dict | None = None,
    modules: tuple[str, ...] = ("rr-reader-pdf", "rr-reader-image", "rr-reader-text"),
    head: str = "",
    file_dir: str = "files",
    poster: str = "",
    pages_url: str = "",
    chapters: str = "",
    downloads: str = "",
    head_extra: str = "",
) -> str:
    """One document page, shaped like the sites' templates."""
    cfg = {
        "pdfJsUrl": "/pdfjs/pdf.min.js",
        "pdfWorkerUrl": "/pdfjs/pdf.worker.min.js",
        "docSearchUrl": "/api/doc-search.json",
        "passageUrl": "/api/passage.json",
    }
    cfg.update(config or {})
    feat = "" if features is None else f' data-features="{features}"'
    if poster:
        feat += f' data-poster="{poster}"'
    if pages_url:
        feat += f' data-pages-url="{pages_url}"'
    if downloads:
        feat += f" data-downloads='{downloads}'"
    if chapters:
        feat += f" data-chapters='{chapters}'"
    scripts = "\n".join(f'<script src="/engine/modules/{m}.js"></script>' for m in modules)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>{head}</head>
<body><main>{head_extra}
<h1>{title}</h1>
<p class="cite">Test Agency, {title} (2026).
  <button type="button" data-rr-cite-copy data-cite="Test Agency, {title} (2026)." hidden>Copy citation</button></p>
<div class="rr-reader" data-file-url="/{file_dir}/{file}" data-ext="{ext}" data-slug="test-doc"
     data-title="{title}"{feat}>
  <p class="rr-reader__status" data-reader-status role="status" aria-live="polite">Loading the reader.</p>
  <div data-reader-fallback>
    <a class="fb-open" href="/files/{file}">Open the file</a>
    <a class="fb-text" href="/text/">Read the text</a>
  </div>
</div>
</main>
<script>window.rrReaderConfig = {json.dumps(cfg)};</script>
<script src="/engine/rr-reader.js"></script>
{scripts}
<script src="/engine/modules/rr-cite.js"></script>
</body></html>"""


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):  # keep pytest output clean
        pass

    def end_headers(self):
        # /csp/<file> is served with the CSP a site sends on its mirror files
        # (rr-reader-archive.js): nothing in an archived page leaves the origin.
        if self.path.startswith("/csp/"):
            self.send_header("Content-Security-Policy", ARCHIVE_CSP)
        super().end_headers()

    def do_GET(self):
        # /slow/<file> is /files/<file> after a pause: a slow link, server-side,
        # so the browser's own timers run while the file is on its way.
        if self.path.startswith("/slow/"):
            time.sleep(SLOW_SECONDS)
            self.path = "/files/" + self.path[len("/slow/"):]
        super().do_GET()


SLOW_SECONDS = 1.5
ARCHIVE_CSP = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'"


@pytest.fixture(scope="session")
def reader_site(tmp_path_factory):
    root = tmp_path_factory.mktemp("reading-room")
    shutil.copytree(ENGINE / "src", root / "engine")
    shutil.copytree(ENGINE / "vendor" / "pdfjs", root / "pdfjs")
    shutil.copytree(ENGINE / "vendor" / "replaywebpage", root / "replay")
    (root / "api").mkdir()
    (root / "api" / "doc-search.json").write_text(json.dumps(DOC_SEARCH))
    (root / "api" / "passage.json").write_text(json.dumps(PASSAGE))
    (root / "api" / "pages.json").write_text(json.dumps(STATIC_PAGES))
    _make_files(root)

    handler = functools.partial(_QuietHandler, directory=str(root))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    class Site:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        dir = root

        def page(self, name: str, html: str) -> str:
            (root / f"{name}.html").write_text(html, encoding="utf-8")
            return f"{self.base}/{name}.html"

    yield Site()
    server.shutdown()
