"""Share cards (roomkit share_cards.py, pack features.share-cards): the PNG, its name, and
what a page's head says about it (head_meta.own_image replace mode, build wiring).

"""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from roomkit import build as B
from roomkit import head_meta as HM
from roomkit import search as S
from roomkit import share_cards as SC
from roomkit.manifest import parse

GOLDEN = Path(__file__).resolve().parent / "golden"
ENGINE = GOLDEN / "engine"
ROOM = "https://example.test/library/"


def _meta_page(title: str, url: str) -> dict:
    return {"title": title, "meta": [
        ["name", "description", "Browse public records."],
        ["property", "og:title", title],
        ["property", "og:url", url],
        ["property", "og:site_name", "Example Archive"],
        ["property", "og:image", "https://example.test/wp-content/uploads/logo.png"],
        ["property", "og:image:width", "500"],
        ["property", "og:image:height", "500"],
        ["property", "og:image:type", "image/png"],
        ["name", "twitter:card", "summary"],
    ]}


def _block() -> dict:
    return {
        "pages": {
            "": _meta_page("Reading Room - Example Archive", ROOM),
            "camera-contract/": _meta_page("Camera Contract - Example Archive", ROOM + "camera-contract/"),
        },
        "site": {"robots": "index, follow"},
    }


def _raw(block: dict | None = None) -> dict:
    m = json.loads((GOLDEN / "manifest.json").read_text(encoding="utf-8"))
    m["site"].update({"template": "example", "room_path": "/library/"})
    if block is not None:
        m["head_meta"] = block
    return m


def _render(raw: dict, cards: bool = False) -> dict[str, bytes]:
    m = parse(raw)
    assert not m.refusals, m.refusals
    p = copy.deepcopy(B.pack_for_site("example"))
    p["features"] = {**p.get("features", {}), "head-meta": True, "share-cards": cards}
    return B.render(m, engine=ENGINE, indexer=S.stand_in, pack=p)


def _size(png: bytes) -> tuple[str, tuple[int, int]]:
    im = Image.open(io.BytesIO(png))
    return im.format, im.size


# --- the PNG ------------------------------------------------------------------------------

@pytest.mark.parametrize("preset", sorted(SC.SIZES))
def test_each_preset_draws_a_png_of_its_size(preset):
    png = SC.render_collection_card("FBI COINTELPRO: New Left", stamp="Declassified FBI - COINTELPRO",
                                    years="1968-1971", count_label="12 files", size=preset)
    assert _size(png) == ("PNG", SC.SIZES[preset])


def test_og_is_1200_by_630():
    assert SC.SIZES["og"] == (1200, 630)
    assert _size(SC.render_document_card("Exhibit A", collection_label="UW CDIS"))[1] == (1200, 630)


def test_a_card_is_deterministic_and_moves_with_its_title():
    a = SC.render_document_card("Exhibit A", collection_label="UW CDIS", agency="UW Police", date="2025")
    assert a == SC.render_document_card("Exhibit A", collection_label="UW CDIS", agency="UW Police", date="2025")
    assert a != SC.render_document_card("Exhibit B", collection_label="UW CDIS", agency="UW Police", date="2025")


def test_an_unknown_preset_is_refused():
    with pytest.raises(ValueError):
        SC.share_asset_name("col", "agloso", "poster")
    assert SC.share_asset_name("col", "agloso") == "assets/share/col-agloso.png"
    assert SC.share_asset_name("doc", "x", "square") == "assets/share/doc-x-square.png"


# --- own_image ----------------------------------------------------------------------------

LOGO = [("property", "og:title", "T"),
        ("property", "og:image", "https://example.test/logo.png"),
        ("property", "og:image:width", "500"),
        ("property", "og:image:height", "500"),
        ("property", "og:image:type", "image/png"),
        ("name", "twitter:card", "summary"),
        ("name", "twitter:image", "https://example.test/logo.png")]


def test_replace_drops_the_logos_image_tags_and_names_the_card():
    out = HM.own_image(LOGO, "https://example.test/card.png", "image/png", width=1200, height=630,
                       alt="Card", replace=True, twitter_large=True)
    keys = [k for _a, k, _v in out]
    assert keys.count("og:image") == 1 and keys.count("og:image:width") == 1 and keys.count("twitter:image") == 1
    d = {k: v for _a, k, v in out}
    assert d["og:image"] == d["twitter:image"] == "https://example.test/card.png"
    assert (d["og:image:width"], d["og:image:height"], d["og:image:alt"]) == ("1200", "630", "Card")
    assert d["twitter:card"] == "summary_large_image"
    assert keys[0] == "og:title"   # the card takes the logo's place, not the top of the head


def test_without_replace_the_page_picture_goes_first_and_the_logo_stays():
    out = HM.own_image(LOGO, "https://example.test/thumb.webp", "image/webp")
    images = [v for _a, k, v in out if k == "og:image"]
    assert images == ["https://example.test/thumb.webp", "https://example.test/logo.png"]


# --- the build ----------------------------------------------------------------------------

def test_the_switch_on_publishes_the_card_the_head_names():
    files = _render(_raw(_block()), cards=True)
    head = HM.read_head(files["camera-contract/index.html"].decode())
    url = head["og"]["og:image"][0]
    assert head["og"]["og:image:width"] == ["1200"] and head["og"]["og:image:height"] == ["630"]
    assert head["og"]["og:image:type"] == ["image/png"] and head["og"]["og:image:alt"][0]
    assert head["twitter"]["twitter:card"] == "summary_large_image"
    assert head["twitter"]["twitter:image"] == url
    # The URL is the fingerprinted file the build writes, not a name that 404s.
    path = url.split("/library/", 1)[1]
    assert path in files and _size(files[path]) == ("PNG", (1200, 630))


def test_the_switch_off_draws_no_card():
    files = _render(_raw(_block()), cards=False)
    assert not [p for p in files if p.startswith("assets/share/")]
    head = HM.read_head(files["camera-contract/index.html"].decode())
    assert "/assets/share/" not in head["og"]["og:image"][0]


def test_no_block_no_card():
    # Cards are written into the site's head block; a build without one has nowhere to name them.
    assert not [p for p in _render(_raw(), cards=True) if p.startswith("assets/share/")]


def test_the_cards_draw_the_card_logo_when_the_pack_names_one(tmp_path, monkeypatch):
    # A wide header lockup shrinks to a sliver in the card's square logo box, so a pack may
    # name identity.card_logo (a stacked lockup, say); without one, the header logo.
    (tmp_path / "head.png").write_bytes(b"header-logo")
    (tmp_path / "card.png").write_bytes(b"card-logo")
    drawn = []
    for fn in ("render_document_card", "render_collection_card"):
        monkeypatch.setattr(SC, fn, lambda *a, **k: drawn.append(k.get("logo_bytes")) or b"png")
    m = parse(_raw(_block()))
    pack = copy.deepcopy(B.pack_for_site("example"))
    pack["identity"]["logo"] = {"src": "head.png", "alt": "Example"}
    pack["identity"]["card_logo"] = "card.png"
    B._share_cards(m, pack, tmp_path)
    assert drawn and set(drawn) == {b"card-logo"}
    drawn.clear()
    del pack["identity"]["card_logo"]
    B._share_cards(m, pack, tmp_path)
    assert drawn and set(drawn) == {b"header-logo"}
