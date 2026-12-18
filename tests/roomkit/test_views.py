"""layout.views: the visitor count low in a record's details.

The room only asks and shows; the site's route decides who counts."""

from __future__ import annotations

import copy
import functools
import json
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from roomkit import build as B
from roomkit.manifest import parse
from tests.roomkit import test_golden as G


def _files(views: str | None) -> dict[str, bytes]:
    m = G._base()
    pack = copy.deepcopy(B.pack_for_site(m["site"].get("template") or "default"))
    pack["layout"].pop("views", None)
    if views:
        pack["layout"]["views"] = views
    return B.render(parse(m), engine=G.ENGINE, indexer=G.S.stand_in, pack=pack)


def test_absent_ships_nothing():
    files = _files(None)
    assert not [p for p in files if "room-views" in p]
    assert not any(b"data-room-visitors" in v for p, v in files.items() if p.endswith(".html"))


def test_the_line_is_hidden_until_the_route_answers():
    files = _files("/count")
    page = files["camera-contract/index.html"].decode()
    assert 'data-room-visitors="/count" data-slug="camera-contract" hidden' in page
    assert "room-views" not in files["index.html"].decode()


@pytest.fixture(scope="module")
def browser():
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no browser: {e}")
        yield b
        b.close()


@pytest.fixture
def room(tmp_path):
    for p, v in _files("/count").items():
        f = tmp_path / "reading-room" / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(v)

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(tmp_path)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/reading-room/camera-contract/"
    srv.shutdown()


@pytest.mark.parametrize("answer,status,shown", [
    ({"visitors": 1214}, 200, "Viewed by 1,214 visitors"), ({"visitors": 1}, 200, "Viewed by 1 visitor Each"),
    ({"visitors": 0}, 200, None), ({"found": False}, 404, None), ({}, 500, None)])
@pytest.mark.parametrize("quiet", [False, True])
def test_the_number_shows_and_a_do_not_track_visit_is_not_counted(browser, room, answer, status, shown, quiet):
    ctx = browser.new_context()
    if quiet:
        ctx.add_init_script("Object.defineProperty(navigator, 'globalPrivacyControl', { get: () => true })")
    pg = ctx.new_page()
    asked = []

    def count(route):
        asked.append((route.request.method, json.loads(route.request.post_data)))
        route.fulfill(status=status, content_type="application/json", body=json.dumps(answer))
    pg.route("**/count", count)
    try:
        pg.goto(room)
        pg.wait_for_timeout(500)
        assert asked == [("POST", {"slug": "camera-contract", "count": not quiet})]
        line = pg.locator("[data-room-visitors]")
        assert line.is_visible() == bool(shown)
        if shown:
            assert shown in " ".join(line.inner_text().split())
    finally:
        ctx.close()
