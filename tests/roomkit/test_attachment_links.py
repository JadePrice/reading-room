"""Attachment page links (conductor plan 2026-12-15-attachment-page-links).

A record that was a file inside another record says where ("Attached to <parent>, page N"),
and the parent lists every file it carried, published or not, by page (owner decision D2).
"""
import pytest

from roomkit import build as B
from roomkit.manifest import parse
from tests.roomkit.test_roomkit import _doc, _manifest


def _linked():
    data = _manifest()
    _doc(data, 1)["attached_to"] = {"slug": "camera-contract", "pages": [2]}
    _doc(data, 0)["attachments"] = [
        {"page": 2, "name": "site.png", "sha": "b" * 12, "disposition": "published-as: site-photo",
         "slug": "site-photo"},
        {"page": 1, "name": "logo.png", "sha": "c" * 12, "disposition": "not-a-record: email signature logo"},
        {"page": None, "name": "clip.mov", "disposition": "withheld"},
    ]
    return data


def _html(files, slug):
    return files[B.published(files, f"{slug}/index.html")].decode()


def test_links_parse_and_render_both_ways():
    m = parse(_linked())
    assert not m.refusals
    files = B.render(m)

    child = _html(files, "site-photo")
    assert 'id="room-attached-to"' in child
    assert 'href="/reading-room/camera-contract/#page-2"' in child
    assert "Camera Contract" in child

    parent = _html(files, "camera-contract")
    assert "Attachments (1)" in parent and "carried 3 attached files" in parent
    assert 'href="/reading-room/site-photo/"' in parent
    assert 'href="/reading-room/camera-contract/#page-1"' in parent
    assert "Not a record: email signature logo" in parent
    assert "Withheld" in parent and "No page" in parent
    # Published files first, then the rest; each by page, the file with no page last.
    assert parent.index("site.png") < parent.index("logo.png") < parent.index("clip.mov")
    assert "Not published (2)" in parent
    # Short lists start open. The section sits right under the reader, above the rail.
    assert '<details class="room__fold" open>' in parent
    assert parent.index('id="room-reader"') < parent.index('id="room-attachments"') < parent.index('class="room__rail"')


def test_a_file_on_several_pages_is_listed_once():
    data = _linked()
    att = _doc(data, 0)["attachments"]
    att.append({**att[0], "page": 1})
    att.append({**att[1], "page": 2})
    parent = _html(B.render(parse(data)), "camera-contract")
    assert parent.count('class="room__attach-title"') == 1 and 'data-pages="1 2 "' in parent
    assert parent.count("email signature logo") == 1 and "Not published (3)" in parent


def test_many_attachments_start_folded():
    data = _linked()
    _doc(data, 0)["attachments"] = [
        {"page": 1, "name": f"logo{i}.png", "sha": f"{i:012x}", "disposition": "not-a-record: logo"}
        for i in range(13)]
    parent = _html(B.render(parse(data)), "camera-contract")
    assert "Not published (13)" in parent
    assert '<details class="room__fold">' in parent and '<details class="room__fold" open>' not in parent


def test_parent_without_pages_links_the_record_only():
    data = _manifest()
    _doc(data, 1)["attached_to"] = {"slug": "camera-contract", "pages": []}
    m = parse(data)
    assert not m.refusals
    child = _html(B.render(m), "site-photo")
    assert 'href="/reading-room/camera-contract/"' in child and "#page-" not in child.split("room-attached-to")[1][:400]


def test_records_without_links_render_no_panels():
    files = B.render(parse(_manifest()))
    for slug in ("camera-contract", "site-photo"):
        html = _html(files, slug)
        assert "room-attached-to" not in html and "room-attachments" not in html


@pytest.mark.parametrize("mutate, reason", [
    (lambda d: _doc(d, 1).update(attached_to={"slug": "missing", "pages": [1]}), "not a document"),
    (lambda d: _doc(d, 1).update(attached_to={"slug": "site-photo", "pages": [1]}), "cannot name the document itself"),
    (lambda d: _doc(d, 1).update(attached_to={"slug": "camera-contract", "pages": [9]}), "past the end"),
    (lambda d: _doc(d, 1).update(attached_to={"slug": "camera-contract", "pages": 2}), "not a list"),
    (lambda d: _doc(d, 1).update(attached_to={"slug": "camera-contract"}), "not {slug, pages}"),
    (lambda d: _doc(d, 1).update(attached_to={"slug": "camera-contract", "pages": [0]}), "page numbers"),
    (lambda d: _doc(d, 0).update(attachments=[{"page": 1, "name": "x", "disposition": "withheld", "slug": "nope"}]),
     "not a document"),
    (lambda d: _doc(d, 0).update(attachments=[{"page": 1, "name": "x"}]), "attachments #0"),
    (lambda d: _doc(d, 0).update(attachments=[{"page": 1, "name": "x", "disposition": "withheld", "extra": 1}]),
     "attachments #0"),
    (lambda d: _doc(d, 0).update(attachments=[{"page": 1, "name": "x", "disposition": "withheld", "sha": "zz"}]),
     "hex hash"),
    (lambda d: _doc(d, 0).update(attachments={"page": 1}), "not a list"),
])
def test_bad_links_are_refused(mutate, reason):
    data = _manifest()
    mutate(data)
    refusals = parse(data).refusals
    assert refusals and reason in refusals[0][1]


def test_video_plays_in_a_plain_video_element_with_its_view_copy():
    data = _manifest()
    _doc(data, 1)["file"] = {"url": "/reading-room/clip/file/?v=1", "download_url": "/reading-room/clip/file/?download=1",
                             "sha256": "c" * 64, "ext": "mov", "mime": "video/quicktime",
                             "view_url": "/reading-room/clip/view.mp4", "poster_url": "/reading-room/clip/poster.jpg"}
    m = parse(data)
    assert not m.refusals
    html = _html(B.render(m), "site-photo")
    assert '<video class="room__video-player" controls' in html
    assert 'src="/reading-room/clip/view.mp4"' in html and 'poster="/reading-room/clip/poster.jpg"' in html
    assert 'href="/reading-room/clip/file/?download=1"' in html
    assert "data-read-aloud" not in html and "nothing was re-encoded" in html


def test_video_mime_must_match():
    data = _manifest()
    _doc(data, 1)["file"].update(ext="mp4", mime="audio/mpeg")
    assert parse(data).refusals
