"""Tests for the static mobile JSON feed (roomkit/mobile_feed.py)."""

from __future__ import annotations

import base64
import copy
import hashlib
import json

import pytest

from roomkit import build as B
from roomkit import cli
from roomkit import mobile_feed as MF
from roomkit import pack as K
from roomkit import pages_headers as PH
from roomkit import search as S
from roomkit import vendor as Vn
from roomkit.manifest import parse

# 1x1 PNG bytes for thumbnail tests
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
PNG_SHA = hashlib.sha256(TINY_PNG).hexdigest()


def _base_manifest_dict():
    return {
        "site": {
            "name": "example.test",
            "title": "Reading Room",
            "base_url": "https://example.test",
            "room_path": "/library/",
            "index": {
                "labels": {"group": "Collection"},
                "facets": [
                    {"name": "agency", "label": "Agency"},
                    {"name": "year", "label": "Year"},
                ],
                "browse": {
                    "heading": "Browse",
                    "facets": [{"name": "agency", "label": "Agency", "title": "{value}"}],
                },
            },
        },
        "documents": [
            {
                "slug": "camera-contract",
                "title": "Camera Contract",
                "visibility": "public",
                "citation": "City Clerk, Camera Contract (2026).",
                "agency": "City Clerk",
                "date": "2026-01-31",
                "summary": "Public contract record.",
                "archive_url": "https://archive.org/details/camera-contract",
                "verified": "SHA-256 verified",
                "file": {
                    "url": "https://example.test/files/camera.pdf",
                    "download_url": "https://example.test/files/camera.pdf?download=1",
                    "sha256": "a" * 64,
                    "bytes": 4096,
                    "ext": "pdf",
                    "mime": "application/pdf",
                    "view_url": "https://example.test/files/camera-view.pdf",
                    "view_sha256": "b" * 64,
                },
                "pages": [
                    {"n": 1, "text": "Automated license plate reader contract.", "provenance": "pdf"},
                    {"n": 2, "text": "Signed in January 2026.", "provenance": "ocr"},
                ],
                "display": {
                    "notes": "Obtained via open records request.",
                    "notice": {"heading": "Content notice", "body": "Contains surveillance contract terms."},
                    "gate": True,
                    "details": [{"label": "Agency", "value": "City Clerk"}],
                },
                "index": {
                    "group": "Surveillance Contracts",
                    "facets": {"agency": "City Clerk", "year": "2026"},
                    "browse": {"agency": ["City Clerk"]},
                    "badge": "Verified",
                    "badge_kind": "verified",
                    "added": "2026-02-01",
                    "sort_title": "camera contract",
                    "thumb": {
                        "mime": "image/png",
                        "sha256": PNG_SHA,
                        "data": base64.b64encode(TINY_PNG).decode("ascii"),
                    },
                },
            },
            {
                "slug": "code-section",
                "title": "Code Section",
                "visibility": "public",
                "citation": "Statute 19.31.",
                "agency": "Legislature",
                "date": "2025-06-01",
                "summary": "Text-only statutory excerpt.",
                "file": None,
                "search_text": "Public records policy declaration.",
                "display": {
                    "no_file": "This is a text-only reference record.",
                },
                "index": {
                    "group": "Statutes",
                    "facets": {"agency": "Legislature", "year": "2025"},
                    "browse": {"agency": ["Legislature"]},
                },
            },
        ],
        "excluded": [
            {"slug": "withheld-record", "problem": "pending redaction"},
        ],
        "collections": {
            "pages": [
                {
                    "slug": "surveillance_contracts",
                    "url": "https://example.test/library/collection/surveillance_contracts/",
                    "head_title": "Surveillance Contracts",
                    "title": "Surveillance Contracts",
                    "count": "1 document",
                    "list_label": "Documents",
                    "empty_text": "None",
                    "blurb": "Municipal surveillance agreements.",
                    "documents": [
                        {
                            "slug": "camera-contract",
                            "title": "Camera Contract",
                            "url": "https://example.test/library/camera-contract/",
                            "num": "1",
                        }
                    ],
                }
            ]
        },
        "entities": {
            "index": {
                "url": "https://example.test/library/entities/",
                "head_title": "Entities",
                "title": "Entities",
                "empty_text": "None",
                "groups": [
                    {
                        "type": "agency",
                        "heading": "Agencies",
                        "count": "1",
                        "entities": [
                            {
                                "type": "agency",
                                "slug": "city-clerk",
                                "label": "City Clerk",
                                "count": "1 document",
                                "url": "https://example.test/library/entity/agency/city-clerk/",
                            }
                        ],
                    }
                ],
            },
            "pages": [
                {
                    "type": "agency",
                    "slug": "city-clerk",
                    "url": "https://example.test/library/entity/agency/city-clerk/",
                    "head_title": "City Clerk",
                    "title": "City Clerk",
                    "empty_text": "None",
                    "description": "Municipal clerk office.",
                    "groups": [
                        {
                            "heading": "Records",
                            "documents": [
                                {
                                    "slug": "camera-contract",
                                    "title": "Camera Contract",
                                    "url": "https://example.test/library/camera-contract/",
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        "redirects": [
            {"from": "agency/old-clerk/", "to": "agency/city-clerk/"},
        ],
    }


def _pack(mobile_feed: bool | None = None, **extra):
    pack = copy.deepcopy(B.pack_for_site("default"))
    features = dict(pack.get("features", {}))
    if mobile_feed is not None:
        features["mobile-feed"] = mobile_feed
    pack["features"] = features
    pack.update(extra)
    return pack


def test_pack_schema_and_vendor_isolation():
    schema = json.loads(K.SCHEMA.read_text(encoding="utf-8"))
    assert "mobile-feed" in schema["properties"]["features"]["properties"]
    assert "mobile-feed" in K.FEATURE_ROWS
    assert "mobile_feed.py" not in Vn.CORE_MODULES
    assert K.validate(_pack(mobile_feed=True)) == []


def test_mobile_feed_disabled_is_byte_identical():
    m = parse(_base_manifest_dict())
    assert not m.refusals, m.refusals
    omitted = B.render(m, pack=_pack(mobile_feed=None), indexer=S.stand_in)
    disabled = B.render(m, pack=_pack(mobile_feed=False), indexer=S.stand_in)
    assert {k: v for k, v in omitted.items() if k != B.LOCK} == {k: v for k, v in disabled.items() if k != B.LOCK}
    assert not any(p.startswith("mobile/") for p in omitted)
    assert not any(p.startswith("mobile/") for p in disabled)
    assert "manifest.v1.json" not in omitted[".htaccess"].decode("utf-8")
    assert "manifest.v1.json" not in disabled[".htaccess"].decode("utf-8")


def test_mobile_feed_emits_deterministic_manifest_and_catalog(tmp_path):
    m = parse(_base_manifest_dict())
    assert not m.refusals, m.refusals
    pack = _pack(
        mobile_feed=True,
        search_generous=True,
    )
    pack["features"].update({
        "collections": True,
        "entities": True,
        "facet-pages": True,
        "corpus-search": True,
    })
    files_a = B.render(m, pack=pack, indexer=S.stand_in)
    files_b = B.render(m, pack=pack, indexer=S.stand_in)
    assert files_a == files_b

    assert "mobile/manifest.v1.json" in files_a
    catalog_paths = [p for p in files_a if p.startswith("mobile/catalog.") and p.endswith(".json")]
    assert len(catalog_paths) == 1
    cat_path = catalog_paths[0]
    cat_bytes = files_a[cat_path]
    cat_sha = hashlib.sha256(cat_bytes).hexdigest()
    assert cat_path == f"mobile/catalog.{cat_sha[:12]}.json"

    manifest = json.loads(files_a["mobile/manifest.v1.json"].decode("utf-8"))
    assert manifest["schema_version"] == 1
    assert manifest["catalog_url"] == f"/library/{cat_path}"
    assert manifest["catalog_sha256"] == cat_sha
    assert manifest["vocab_url"] is not None
    assert manifest["vocab_url"].startswith("/library/assets/search-vocab.")
    assert manifest["search_weights"] == S.DEFAULT_WEIGHTS
    assert manifest["excluded_slugs"] == ["withheld-record"]
    assert manifest["redirects"] == [{"from": "agency/old-clerk/", "to": "agency/city-clerk/"}]
    assert "generated" not in manifest and "timestamp" not in manifest

    lock = json.loads(files_a[B.LOCK].decode("utf-8"))
    assert "mobile/manifest.v1.json" in lock["files"]
    assert cat_path in lock["files"]
    assert lock["files"][cat_path] == cat_sha
    assert manifest["pack_hash"] == lock["pack"]

    catalog = json.loads(cat_bytes.decode("utf-8"))
    assert catalog["schema_version"] == 1
    assert catalog["pack_hash"] == lock["pack"]
    assert catalog["site"]["name"] == "example.test"
    assert catalog["site"]["labels"] == {"group": "Collection"}
    assert catalog["collections"] == [
        {
            "slug": "surveillance_contracts",
            "title": "Surveillance Contracts",
            "count": "1 document",
            "blurb": "Municipal surveillance agreements.",
        }
    ]
    assert catalog["entities"] == [
        {
            "type": "agency",
            "slug": "city-clerk",
            "title": "City Clerk",
            "description": "Municipal clerk office.",
            "documents": ["camera-contract"],
            "count": "1 document",
        }
    ]

    docs = {d["slug"]: d for d in catalog["documents"]}
    pdf_doc = docs["camera-contract"]
    assert pdf_doc["file"] == {
        "url": "https://example.test/files/camera.pdf",
        "download_url": "https://example.test/files/camera.pdf?download=1",
        "sha256": "a" * 64,
        "bytes": 4096,
        "ext": "pdf",
        "mime": "application/pdf",
        "view_url": "https://example.test/files/camera-view.pdf",
        "view_sha256": "b" * 64,
    }
    assert pdf_doc["pages_url"].startswith("/library/camera-contract/pages.")
    assert pdf_doc["thumb_url"].startswith("/library/assets/thumbs/camera-contract.")
    assert pdf_doc["display"]["gate"] is True
    assert pdf_doc["display"]["notice"]["heading"] == "Content notice"
    assert pdf_doc["notes"] == "Obtained via open records request."
    assert pdf_doc["badge"] == "Verified"
    assert pdf_doc["badge_kind"] == "verified"
    assert pdf_doc["added"] == "2026-02-01"
    assert pdf_doc["sort_title"] == "camera contract"

    txt_doc = docs["code-section"]
    assert txt_doc["file"] is None
    assert txt_doc["display"]["no_file"] == "This is a text-only reference record."
    assert txt_doc["pages_url"].startswith("/library/code-section/pages.")
    assert txt_doc["thumb_url"] is None

    # Write and compare round-trip stays clean
    B.write(files_a, tmp_path / "out")
    diff = B.compare(B.render(m, pack=pack, indexer=S.stand_in), tmp_path / "out")
    assert diff == {"missing": [], "stale": [], "extra": []}


def test_mobile_feed_masks_ssn_in_catalog():
    raw = _base_manifest_dict()
    doc0 = raw["documents"][0]
    doc0["title"] = "Camera 123-45-6789 Contract"
    doc0["index"]["sort_title"] = "camera 123-45-6789 contract"
    doc0["summary"] = "Report for 123-45-6789 on camera."
    doc0["citation"] = "File 123-45-6789 citation."
    doc0["display"]["notes"] = "Contains 123-45-6789 note."
    doc0["index"]["group"] = "Group 123-45-6789"
    doc0["agency"] = "Agency 123-45-6789"
    doc1 = raw["documents"][1]
    doc1["title"] = "Code 987-65-4321 Section"
    m = parse(raw)
    files = B.render(m, pack=_pack(mobile_feed=True))
    cat_path = next(p for p in files if p.startswith("mobile/catalog."))
    cat_text = files[cat_path].decode("utf-8")
    assert "123-45-6789" not in cat_text
    assert "987-65-4321" not in cat_text
    assert "123-45-6789" not in files["mobile/manifest.v1.json"].decode("utf-8")
    docs = {d["slug"]: d for d in json.loads(cat_text)["documents"]}
    assert "123-45-6789" not in docs["camera-contract"]["title"]
    assert "123-45-6789" not in docs["camera-contract"]["sort_title"]
    assert "987-65-4321" not in docs["code-section"]["title"]
    assert "987-65-4321" not in docs["code-section"]["sort_title"]


def test_server_configs_emit_no_cache_only_when_mobile_feed_enabled():
    m = parse(_base_manifest_dict())

    pack_nginx = _pack(mobile_feed=True, nginx={"root": "/srv/roomkit/example"})
    files_nginx = B.render(m, pack=pack_nginx)
    ht = files_nginx[B.HTACCESS].decode("utf-8")
    ng = files_nginx[B.NGINX].decode("utf-8")
    assert 'Header set Cache-Control "no-cache"' in ht
    assert "manifest\\.v1\\.json" in ht
    assert "location = /library/mobile/manifest.v1.json" in ng
    assert 'add_header Cache-Control "no-cache";' in ng

    pack_pages = _pack(mobile_feed=True, host="cloudflare-pages")
    files_pages = B.render(m, pack=pack_pages)
    hdrs = files_pages[B.HEADERS_ROOM].decode("utf-8")
    assert "/library/mobile/manifest.v1.json" in hdrs
    rule_block = hdrs.split("/library/mobile/manifest.v1.json", 1)[1]
    assert rule_block.index("! Cache-Control") < rule_block.index("Cache-Control: no-cache")
    assert PH.check(hdrs, "default", "/library/") == []
    assert len(PH.rules(hdrs)) == 3


def test_diff_locks_purges_mobile_manifest_on_change():
    raw = _base_manifest_dict()
    pack = _pack(mobile_feed=True)
    old_files = B.render(parse(raw), pack=pack)
    old_lock = json.loads(old_files[B.LOCK])

    raw2 = copy.deepcopy(raw)
    raw2["documents"][0]["title"] = "Camera Contract Amended"
    new_files = B.render(parse(raw2), pack=pack)
    new_lock = json.loads(new_files[B.LOCK])

    diff = cli.diff_locks(old_lock, new_lock)
    assert "mobile/manifest.v1.json" in diff["purge"]
    old_cat = next(p for p in old_files if p.startswith("mobile/catalog."))
    new_cat = next(p for p in new_files if p.startswith("mobile/catalog."))
    assert old_cat != new_cat
    assert old_cat in diff["remove_now"]
    assert new_cat in diff["added"]


@pytest.mark.parametrize("kind", ["html", "wacz"])
def test_mobile_feed_marks_archived_pages_with_kind_and_page_url(kind):
    """The app hands archived pages to the browser (D3); the feed says which and where."""
    data = _base_manifest_dict()
    data["documents"].append({
        "slug": "archived-page", "title": "Archived page", "visibility": "public",
        "citation": "Archived page.", "summary": "A captured public page.", "file": None,
        "snapshot": {"kind": kind, "url": f"/archive/page.{kind}", "captured": "2026-01-31", "source": "wayback",
                     **({"page": "https://example.test/original", "ts": "20260131000000"} if kind == "wacz" else {})},
    })
    m = parse(data)
    assert not m.refusals, m.refusals
    pack = _pack(mobile_feed=True)
    pack["features"]["web-archive"] = True
    files = B.render(m, pack=pack, indexer=S.stand_in)
    cat_path = next(p for p in files if p.startswith("mobile/catalog.") and p.endswith(".json"))
    docs = {d["slug"]: d for d in json.loads(files[cat_path])["documents"]}
    assert docs["archived-page"]["file"]["snapshot"] == {
        "kind": kind, "captured": "2026-01-31", "source": "wayback",
        "page_url": "https://example.test/library/archived-page/",
    }
    assert "snapshot" not in (docs["camera-contract"]["file"] or {})


def test_mobile_feed_carries_whole_document_citation_styles():
    raw = _base_manifest_dict()
    raw["documents"][0]["citations"] = {
        "mla": "City Clerk. Camera Contract. 2026.",
        "chicago": "City Clerk, Camera Contract (2026).",
        "apa": "City Clerk. (2026). Camera Contract.",
        "harvard": "not a style the feed carries",
    }
    m = parse(raw)
    assert not m.refusals, m.refusals
    files = B.render(m, pack=_pack(mobile_feed=True), indexer=S.stand_in)
    cat = json.loads(next(v for k, v in files.items() if k.startswith("mobile/catalog.")).decode("utf-8"))
    docs = {d["slug"]: d for d in cat["documents"]}
    d = docs["camera-contract"]
    assert d["citation"] == "City Clerk, Camera Contract (2026)."
    assert d["citations"] == {
        "mla": "City Clerk. Camera Contract. 2026.",
        "chicago": "City Clerk, Camera Contract (2026).",
        "apa": "City Clerk. (2026). Camera Contract.",
    }
    # A record with no styles carries an empty object, never a missing key.
    assert all(d2["citations"] == {} for slug, d2 in docs.items() if slug != "camera-contract")


def _power_maps_feed():
    return {
        "schema_version": 1,
        "site": "default",
        "maps": [{
            "slug": "sample-map",
            "title": "Sample Map",
            "description": "Ledger 123-45-6789 in a description.",
            "web_url": "https://room.example/library/power-map/sample-map/",
            "actors": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}],
            "edges": [{
                "from": "a", "to": "b", "relation": "funds", "label": "A funds B", "status": "active",
                "evidence": [
                    {"citation": "Contract", "url": "https://x.example/c", "locator": "p. 2",
                     "quote": "paid 123-45-6789", "claim": "A paid B", "verified_at": "2026-11-10",
                     "room_slug": "camera-contract"},
                    {"citation": "Gone", "url": "https://x.example/g", "locator": "p. 1",
                     "quote": "q", "claim": "c", "verified_at": "2026-11-10",
                     "room_slug": "retracted-record"},
                ],
            }],
            "open_questions": [],
        }],
    }


def _pack_with_power_maps(tmp_path, feed):
    (tmp_path / MF.POWER_MAPS_FILE).write_text(json.dumps(feed), encoding="utf-8")
    pack = _pack(mobile_feed=True)
    pack[K.ROOT_KEY] = str(tmp_path)
    return pack


def test_power_maps_feed_is_fingerprinted_and_pointed_to(tmp_path):
    m = parse(_base_manifest_dict())
    pack = _pack_with_power_maps(tmp_path, _power_maps_feed())
    assert not any(p.startswith("mobile/power-maps.") for p in B.render(m, pack=pack, indexer=S.stand_in))
    files = B.render(m, pack=pack, indexer=S.stand_in, with_power_maps=True)
    assert files == B.render(m, pack=pack, indexer=S.stand_in, with_power_maps=True)

    [pm_path] = [p for p in files if p.startswith("mobile/power-maps.")]
    sha = hashlib.sha256(files[pm_path]).hexdigest()
    assert pm_path == f"mobile/power-maps.{sha[:12]}.json"
    manifest = json.loads(files["mobile/manifest.v1.json"])
    assert manifest["power_maps_url"] == f"/library/{pm_path}"
    assert manifest["power_maps_sha256"] == sha

    text = files[pm_path].decode("utf-8")
    assert "123-45-6789" not in text
    ev = json.loads(text)["maps"][0]["edges"][0]["evidence"]
    assert ev[0]["room_slug"] == "camera-contract"
    assert "room_slug" not in ev[1]


def test_no_power_maps_pointer_without_a_feed_or_with_no_maps(tmp_path):
    m = parse(_base_manifest_dict())
    files = B.render(m, pack=_pack(mobile_feed=True), indexer=S.stand_in)
    assert "power_maps_url" not in json.loads(files["mobile/manifest.v1.json"])
    assert not any(p.startswith("mobile/power-maps.") for p in files)

    empty = _pack_with_power_maps(tmp_path, {"schema_version": 1, "site": "default", "maps": []})
    files = B.render(m, pack=empty, indexer=S.stand_in, with_power_maps=True)
    assert "power_maps_url" not in json.loads(files["mobile/manifest.v1.json"])


def test_collections_carry_their_period_for_newest_first_order():
    from types import SimpleNamespace

    from roomkit.mobile_feed import _extract_collections

    grid = {"eras": [{"groups": [{"rows": [
        {"slug": "new_left", "title": "New Left", "years": "1968–1971", "sources_line": "70 files"},
        {"slug": "huac", "title": "HUAC", "year": "1964"},
        {"slug": "undated", "title": "Undated"},
    ]}]}]}
    pages = [
        {"slug": "new_left", "title": "New Left", "count": "70 files"},
        {"slug": "own", "title": "Own Period", "count": "1", "years": "2026"},
        {"slug": "undated", "title": "Undated", "count": "2"},
    ]
    # Pages take their own period, else the collections table's, matched by slug.
    out = _extract_collections(SimpleNamespace(collections={"pages": pages, "grid": grid}))
    assert [c.get("years") for c in out] == ["1968–1971", "2026", None]
    assert "years" not in out[2]
    # Without pages, the table's rows carry it (years, else year).
    out = _extract_collections(SimpleNamespace(collections={"grid": grid}))
    assert [c.get("years") for c in out] == ["1968–1971", "1964", None]
