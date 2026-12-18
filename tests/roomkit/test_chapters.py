"""Chapters for long records: pack data, the reader's menu and the start line (owner ask 2026-12-15)."""
import json

import pytest

from roomkit import pack as P
from roomkit import view as V
from roomkit.manifest import parse
from tests.roomkit.test_roomkit import _manifest

LIST = [{"page": 1, "title": "Cover"}, {"page": 2, "title": "Terms"}]


def _view(chapters):
    doc = next(d for d in parse(_manifest()).documents if d.slug == "camera-contract")
    return V._chapters_view(doc, {"chapters": {"camera-contract": chapters}})


def test_a_record_with_chapters_gets_the_menu_and_the_start_line():
    v = _view({"list": LIST, "note": "Begin with the terms.", "start": 2})
    assert json.loads(v["chapters"]) == LIST
    assert v["chapter_note"] == "Begin with the terms." and v["chapter_start"] == 2


def test_a_chapter_past_the_last_page_is_refused():
    with pytest.raises(ValueError, match="past the last page"):
        _view({"list": LIST + [{"page": 999, "title": "Gone"}]})


@pytest.mark.parametrize("bad, why", [
    ({"list": LIST[::-1]}, "pages must go up"),
    ({"list": LIST, "start": 2}, "go together"),
    ({"list": LIST, "note": "x", "start": 5}, "not a chapter's page"),
])
def test_pack_mistakes_are_named(bad, why):
    assert any(why in p for p in P.chapter_problems({"chapters": {"a": bad}}))


def test_chapters_on_a_record_without_pages_are_refused_not_dropped():
    data = _manifest()
    next(d for d in data["documents"] if d["slug"] == "camera-contract")["pages"] = []
    doc = next(d for d in parse(data).documents if d.slug == "camera-contract")
    with pytest.raises(ValueError, match="page texts"):
        V._chapters_view(doc, {"chapters": {"camera-contract": {"list": LIST}}})
