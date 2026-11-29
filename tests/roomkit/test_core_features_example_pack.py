"""Core feature coverage for roomkit using the generic ``example`` pack.

Exercises entities, site_collections, topics, passages, machine_text,
head_meta, page_text, redirects, pages_headers, read-aloud, and the
``roomkit check`` / ``roomkit gate`` CLI commands without referencing any
private site pack or site-specific test fixture.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from roomkit import (
    build as B,
)
from roomkit import (
    cli,
)
from roomkit import (
    gate as G,
)
from roomkit import (
    page_text as PT,
)
from roomkit import (
    pages_headers as PH,
)
from roomkit import (
    passages as PS,
)
from roomkit import (
    search as S,
)
from roomkit.manifest import parse

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / "reading-room-reader"
GOLDEN_MANIFEST = ROOT / "tests" / "roomkit" / "golden" / "manifest.json"
EXAMPLE_PACK_DIR = ROOT / "roomkit" / "packs" / "example"

BASE = "https://example.org"
MOUNT = "/reading-room/"
ROOM = BASE + MOUNT


def _pack(**feature_overrides: object) -> dict:
    pack = copy.deepcopy(B.pack_for_site("example"))
    pack.setdefault("features", {}).update(feature_overrides)
    return pack


def _base_raw(*, external_files: bool = False) -> dict:
    raw = json.loads(GOLDEN_MANIFEST.read_text(encoding="utf-8"))
    raw["site"]["base_url"] = BASE
    raw["site"]["room_path"] = MOUNT
    raw["site"]["name"] = "Example Records"
    raw["site"]["title"] = "Example Reading Room"
    for idx, doc in enumerate(raw["documents"], start=1):
        doc["document_id"] = 400 + idx
        slug = doc["slug"]
        doc["url"] = f"{ROOM}{slug}/"
        if external_files and "file" in doc:
            doc["file"]["url"] = f"/files/{slug}.pdf"
            if "download_url" in doc["file"]:
                doc["file"]["download_url"] = f"/files/{slug}.pdf?download=1"
    return raw


def _doc_title(raw: dict, slug: str) -> str:
    for doc in raw["documents"]:
        if doc["slug"] == slug:
            return doc["title"]
    raise KeyError(slug)


def _render_from_raw(
    raw: dict,
    *,
    pack: dict | None = None,
    mount: str = MOUNT,
    noindex: bool = False,
) -> tuple[object, dict[str, bytes]]:
    m = parse(raw)
    assert m.refusals == [], f"unexpected refusals: {m.refusals}"
    files = B.render(
        m,
        engine=ENGINE,
        mount=mount,
        noindex=noindex,
        pack=pack or _pack(),
        indexer=S.stand_in,
    )
    return m, files


def test_entities_index_pages_and_refusal() -> None:
    raw = _base_raw()
    title = _doc_title(raw, "camera-contract")
    raw["entities"] = {
        "index": {
            "url": f"{ROOM}entities/",
            "head_title": "Entities - Example Records",
            "title": "Entities",
            "empty_text": "No entities yet.",
            "groups": [
                {
                    "type": "agency",
                    "heading": "Agencies",
                    "count": "1",
                    "entities": [
                        {
                            "type": "agency",
                            "slug": "riverbend-clerk",
                            "label": "Riverbend Clerk",
                            "url": f"{ROOM}agency/riverbend-clerk/",
                        }
                    ],
                }
            ],
        },
        "pages": [
            {
                "type": "agency",
                "slug": "riverbend-clerk",
                "url": f"{ROOM}agency/riverbend-clerk/",
                "head_title": "Riverbend Clerk - Example Records",
                "title": "Riverbend Clerk",
                "empty_text": "No records.",
                "groups": [
                    {
                        "heading": "As publisher",
                        "documents": [
                            {
                                "slug": "camera-contract",
                                "title": title,
                                "url": f"{ROOM}camera-contract/",
                            }
                        ],
                    }
                ],
            }
        ],
    }

    m, files = _render_from_raw(raw, pack=_pack(entities=True))
    assert m.entities is not None
    assert "entities/index.html" in files
    assert "agency/riverbend-clerk/index.html" in files
    assert b"Riverbend Clerk" in files["entities/index.html"]
    entity_html = files["agency/riverbend-clerk/index.html"].decode("utf-8")
    assert "Riverbend Clerk" in entity_html
    assert "camera-contract/" in entity_html

    bad = copy.deepcopy(raw)
    bad["entities"]["pages"][0]["groups"][0]["documents"][0]["slug"] = "missing-doc"
    assert parse(bad).refusals


def test_site_collections_index_pages_grid_and_refusal() -> None:
    raw = _base_raw()
    title = _doc_title(raw, "camera-contract")
    raw["collections"] = {
        "index": {
            "url": f"{ROOM}collections/",
            "head_title": "Collections - Example Records",
            "title": "Collections",
            "empty_text": "No collections.",
            "categories": [
                {
                    "key": "series",
                    "heading": "Series",
                    "groups": [
                        {
                            "id": "procurement",
                            "heading": "Procurement",
                            "collections": [
                                {
                                    "slug": "camera-procurement",
                                    "title": "Camera Procurement",
                                    "url": f"{ROOM}collections/camera-procurement/",
                                    "count": "1 record",
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        "pages": [
            {
                "slug": "camera-procurement",
                "url": f"{ROOM}collections/camera-procurement/",
                "head_title": "Camera Procurement - Example Records",
                "title": "Camera Procurement",
                "count": "1 record",
                "list_label": "In this collection",
                "empty_text": "No documents.",
                "documents": [
                    {
                        "slug": "camera-contract",
                        "title": title,
                        "url": f"{ROOM}camera-contract/",
                        "num": "1",
                    }
                ],
            }
        ],
        "grid": {
            "heading": "Browse by era",
            "columns": ["Record", "Category", "Year", "Summary"],
            "eras": [
                {
                    "heading": "2020s",
                    "groups": [
                        {
                            "heading": "Municipal",
                            "rows": [
                                {
                                    "slug": "camera-procurement",
                                    "title": "Camera Procurement",
                                    "url": f"{ROOM}collections/camera-procurement/",
                                }
                            ],
                        }
                    ],
                }
            ],
        },
    }

    m, files = _render_from_raw(raw, pack=_pack(collections=True))
    assert m.collections is not None
    assert "collections/index.html" in files
    assert "collections/camera-procurement/index.html" in files
    index_html = files["collections/index.html"].decode("utf-8")
    assert "Camera Procurement" in index_html
    assert "Browse by era" in files["index.html"].decode("utf-8")
    page_html = files["collections/camera-procurement/index.html"].decode("utf-8")
    assert "camera-contract/" in page_html

    bad = copy.deepcopy(raw)
    bad["collections"]["pages"][0]["documents"][0]["slug"] = "unknown-record"
    assert parse(bad).refusals


def test_topics_index_pages_and_refusal() -> None:
    raw = _base_raw()
    title = _doc_title(raw, "camera-contract")
    raw["topics"] = {
        "index": {
            "url": f"{ROOM}topics/",
            "head_title": "Topics - Example Records",
            "title": "Topics",
            "subtitle": "Browse by topic",
            "empty_text": "No topics.",
            "topics": [
                {
                    "slug": "contracts",
                    "label": "Contracts",
                    "count": "1 record",
                    "url": f"{ROOM}topics/contracts/",
                }
            ],
        },
        "pages": [
            {
                "slug": "contracts",
                "page": 1,
                "url": f"{ROOM}topics/contracts/",
                "head_title": "Contracts - Example Records",
                "title": "Contracts",
                "subtitle": "Contract records",
                "empty_text": "No documents.",
                "documents": [
                    {
                        "slug": "camera-contract",
                        "title": title,
                        "url": f"{ROOM}camera-contract/",
                    }
                ],
            }
        ],
    }

    m, files = _render_from_raw(raw, pack=_pack(topics=True))
    assert m.topics is not None
    assert "topics/index.html" in files
    assert "topics/contracts/index.html" in files
    assert b"Contracts" in files["topics/index.html"]
    assert b"camera-contract/" in files["topics/contracts/index.html"]

    bad = copy.deepcopy(raw)
    bad["topics"]["pages"][0]["documents"][0]["slug"] = "nonexistent-doc"
    assert parse(bad).refusals


def test_passages_citations_rendered_and_verified() -> None:
    raw = _base_raw()
    doc = next(d for d in raw["documents"] if d["slug"] == "camera-contract")
    for idx, page in enumerate(doc["pages"], start=1):
        page["cite"] = {
            "reference": f"Riverbend Procurement Contract p. {idx}",
            "provenance_level": "primary_record",
            "ocr_confidence": 0.99,
        }
    page1_text = doc["pages"][0]["text"]
    start = 0
    end = min(20, len(page1_text))
    snippet = page1_text[start:end]
    stable = PS.stable_key(doc["document_id"], 1, start, end)

    raw["passages"] = {
        "api": f"{BASE}/api/passage",
        "citations": [
            {
                "slug": "camera-contract",
                "stable_key": stable,
                "document_id": doc["document_id"],
                "page_id": 1001,
                "page_number": 1,
                "offset_start": start,
                "offset_end": end,
                "provenance_level": "primary_record",
                "ocr_confidence": 0.99,
                "citation_type": "verbatim",
                "bounding_box": None,
                "text": snippet,
                "file_sha256": doc["file"]["sha256"],
            }
        ],
    }

    m, files = _render_from_raw(raw, pack=_pack(**{"passage-cite": True}))
    assert m.passages is not None
    assert "citations.json" in files
    citations_payload = json.loads(files["citations.json"].decode("utf-8"))
    assert stable in json.dumps(citations_payload)
    pages_keys = [k for k in files if k.startswith("camera-contract/pages.") and k.endswith(".json")]
    assert len(pages_keys) == 1
    assert "Riverbend Procurement Contract p. 1" in files[pages_keys[0]].decode("utf-8")
    assert "rr-cite" in files["camera-contract/index.html"].decode("utf-8")
    cfg_keys = [k for k in files if k.startswith("assets/rr-config.") and k.endswith(".js")]
    assert len(cfg_keys) == 1
    assert f"{BASE}/api/passage" in files[cfg_keys[0]].decode("utf-8")

    bad = copy.deepcopy(raw)
    bad["passages"]["citations"][0]["text"] = "mismatched passage text"
    assert parse(bad).refusals


def test_machine_text_and_head_meta_render_and_validate() -> None:
    raw = _base_raw()
    raw["machine_text"] = {
        "files": [
            {
                "url": f"{ROOM}documents.txt",
                "text": (
                    "# Example Records\n\n"
                    f"- [Camera Contract]({ROOM}camera-contract/)\n"
                ),
            }
        ]
    }
    raw["head_meta"] = {
        "pages": {
            "": {
                "title": "Example Reading Room",
                "meta": [
                    ["name", "description", "Public records archive."],
                    ["property", "og:url", ROOM],
                ],
            },
            "camera-contract/": {
                "title": "Camera Contract - Example Records",
                "meta": [
                    ["property", "og:title", "Camera Contract"],
                    ["property", "og:url", f"{ROOM}camera-contract/"],
                ],
            },
        },
        "site": {
            "robots": "index, follow, max-snippet:-1",
            "schema": {
                "@context": "https://schema.org",
                "@graph": [
                    {
                        "@type": "Organization",
                        "@id": f"{BASE}/#org",
                        "name": "Example Records",
                    }
                ],
            },
        },
    }

    pack = _pack(**{"machine-text": True, "head-meta": True})
    m, files = _render_from_raw(raw, pack=pack)
    assert m.machine_text is not None
    assert m.head_meta is not None
    assert "documents.txt" in files
    assert "Camera Contract" in files["documents.txt"].decode("utf-8")
    assert "<title>Example Reading Room</title>" in files["index.html"].decode("utf-8")
    doc_html = files["camera-contract/index.html"].decode("utf-8")
    assert f"{ROOM}camera-contract/" in doc_html
    assert "application/ld+json" in doc_html

    bad_mt = copy.deepcopy(raw)
    bad_mt["machine_text"]["files"][0]["text"] = f"- [Bad]({ROOM}no-such-slug/)\n"
    assert parse(bad_mt).refusals

    bad_hm = copy.deepcopy(raw)
    bad_hm["head_meta"]["pages"][""]["meta"][1][2] = f"{ROOM}wrong/"
    assert parse(bad_hm).refusals


def test_page_text_index_gates_and_sitemaps() -> None:
    raw = _base_raw()
    gated = next(d for d in raw["documents"] if d["slug"] == "memo-text")
    gated["display"] = {
        "gate": True,
        "notice": {"heading": "Sealed Record", "body": "Held back pending review."},
    }

    pack_noindex = _pack(**{"page-text": True})
    _, files_noindex = _render_from_raw(raw, pack=pack_noindex)

    assert "camera-contract/text/index.html" in files_noindex
    assert "camera-contract/camera-contract.txt" in files_noindex
    txt = files_noindex["camera-contract/camera-contract.txt"].decode("utf-8")
    assert PT.LABEL in txt
    assert "noindex" in files_noindex["camera-contract/text/index.html"].decode("utf-8").lower()
    assert "camera-contract/text/" not in files_noindex["sitemap.xml"].decode("utf-8")
    # Records without extracted pages and gated records do not get page-text views.
    assert "site-photo/text/index.html" not in files_noindex
    assert "memo-text/text/index.html" not in files_noindex

    pack_indexed = _pack(**{"page-text": True})
    pack_indexed["page_text"] = {"index": True}
    _, files_indexed = _render_from_raw(raw, pack=pack_indexed)
    assert "camera-contract/text/" in files_indexed["sitemap.xml"].decode("utf-8")


def test_redirects_written_to_server_configs_and_lock() -> None:
    raw = _base_raw()
    raw["redirects"] = [
        {"from": "legacy/contract/", "to": "camera-contract/"},
        {"from": "broken/self/", "to": "broken/self/"},
    ]
    pack = _pack()
    pack["nginx"] = {"root": "/srv/www"}

    _, files = _render_from_raw(raw, pack=pack)
    htaccess = files[B.HTACCESS].decode("utf-8")
    nginx_conf = files[B.NGINX].decode("utf-8")
    lock = json.loads(files[B.LOCK].decode("utf-8"))

    assert "RedirectMatch 301" in htaccess
    assert "legacy/contract" in htaccess
    assert "camera-contract/" in htaccess
    assert "legacy/contract" in nginx_conf
    assert "redirects" in lock
    assert lock["redirects_skipped"]


def test_pages_headers_generation_and_splice_roundtrip(tmp_path: Path) -> None:
    raw = _base_raw()
    pack = _pack(csp=True, **{"csp-strict": True})
    pack["host"] = "cloudflare-pages"

    _, files = _render_from_raw(raw, pack=pack)
    assert B.HEADERS_ROOM in files
    room_headers = files[B.HEADERS_ROOM].decode("utf-8")
    assert room_headers.startswith(f"# roomkit example {MOUNT} ")
    assert "Content-Security-Policy" in room_headers

    headers_path = tmp_path / "_headers"
    headers_path.write_text("# Static site headers\n/assets/*\n  Cache-Control: max-age=3600\n", encoding="utf-8")

    updated = PH.splice(headers_path.read_text(encoding="utf-8"), room_headers, site="example", mount=MOUNT)
    headers_path.write_text(updated, encoding="utf-8")
    assert PH.check(headers_path.read_text(encoding="utf-8"), site="example", mount=MOUNT) == []
    # Splicing the same block again is idempotent.
    respliced = PH.splice(updated, room_headers, site="example", mount=MOUNT)
    assert respliced == updated


def test_html_cache_helpers_default_and_override() -> None:
    custom = "public, max-age=0, s-maxage=0, must-revalidate"

    ht_default = B._htaccess(MOUNT, text=True)
    assert f'Header set Cache-Control "{B.CACHE_HTML}"' in ht_default
    assert f'Header set Cache-Control "{B.CACHE_ASSET}"' in ht_default
    ht_custom = B._htaccess(MOUNT, text=True, html_cache=custom)
    assert f'Header set Cache-Control "{custom}"' in ht_custom
    assert B.CACHE_HTML not in ht_custom
    assert f'Header set Cache-Control "{B.CACHE_ASSET}"' in ht_custom

    ng_default = B._nginx(MOUNT, "/srv/www", search_param="q", topic_params=("s",))
    assert ng_default.count(f'add_header Cache-Control "{B.CACHE_HTML}";') == 3
    assert f'add_header Cache-Control "{B.CACHE_ASSET}";' in ng_default
    ng_custom = B._nginx(MOUNT, "/srv/www", search_param="q", topic_params=("s",), html_cache=custom)
    assert ng_custom.count(f'add_header Cache-Control "{custom}";') == 3
    assert B.CACHE_HTML not in ng_custom
    assert f'add_header Cache-Control "{B.CACHE_ASSET}";' in ng_custom

    ph_default = B._pages_headers(MOUNT, True, "example")
    assert f"  Cache-Control: {B.CACHE_HTML}" in ph_default
    assert f"  Cache-Control: {B.CACHE_ASSET}" in ph_default
    ph_custom = B._pages_headers(MOUNT, True, "example", html_cache=custom)
    assert f"  Cache-Control: {custom}" in ph_custom
    assert B.CACHE_HTML not in ph_custom
    assert "  ! Cache-Control" in ph_custom
    assert f"  Cache-Control: {B.CACHE_ASSET}" in ph_custom


def test_render_per_pack_html_cache_override_leaves_pages_and_assets_identical() -> None:
    custom = "public, max-age=0, s-maxage=0, must-revalidate"
    raw = _base_raw()

    pack_default = _pack()
    pack_default["nginx"] = {"root": "/srv/www"}
    pack_default["host"] = "cloudflare-pages"
    _, files_default = _render_from_raw(raw, pack=pack_default)

    pack_custom = copy.deepcopy(pack_default)
    pack_custom["html_cache"] = custom
    _, files_custom = _render_from_raw(raw, pack=pack_custom)

    for cfg in (B.HTACCESS, B.NGINX, B.HEADERS_ROOM):
        default_text = files_default[cfg].decode("utf-8")
        custom_text = files_custom[cfg].decode("utf-8")
        assert B.CACHE_HTML in default_text and custom not in default_text
        assert custom in custom_text and B.CACHE_HTML not in custom_text
        assert B.CACHE_ASSET in custom_text

    served_default = {p: b for p, b in files_default.items() if p not in B.SERVER_CONFIG and p != B.LOCK}
    served_custom = {p: b for p, b in files_custom.items() if p not in B.SERVER_CONFIG and p != B.LOCK}
    assert served_custom == served_default

    lock_default = json.loads(files_default[B.LOCK].decode("utf-8"))
    lock_custom = json.loads(files_custom[B.LOCK].decode("utf-8"))
    assert lock_custom["files"] == lock_default["files"]
    assert lock_custom["assets"] == lock_default["assets"]
    assert lock_custom["server_config"] != lock_default["server_config"]
    assert lock_custom["pack"] != lock_default["pack"]

    pack_none = copy.deepcopy(pack_default)
    pack_none["html_cache"] = None
    _, files_none = _render_from_raw(raw, pack=pack_none)
    for cfg in (B.HTACCESS, B.NGINX, B.HEADERS_ROOM):
        assert files_none[cfg] == files_default[cfg]


def test_read_aloud_enabled_disabled_and_gated() -> None:
    raw = _base_raw()
    gated = next(d for d in raw["documents"] if d["slug"] == "memo-text")
    gated["display"] = {
        "gate": True,
        "notice": {"heading": "Audio Held", "body": "Held back from public audio."},
    }

    _, files_off = _render_from_raw(raw, pack=_pack(**{"read-aloud": False}))
    assert B.READ_ALOUD_JS not in files_off
    assert not any(name.startswith("assets/rr-read-aloud.") for name in files_off)
    assert "data-read-aloud" not in files_off["camera-contract/index.html"].decode("utf-8")

    _, files_on = _render_from_raw(raw, pack=_pack(**{"read-aloud": True}))
    assert any(name.startswith("assets/rr-read-aloud.") and name.endswith(".js") for name in files_on)
    assert "data-read-aloud" in files_on["camera-contract/index.html"].decode("utf-8")
    # Records without pages and gated records do not enable read-aloud.
    assert "data-read-aloud" not in files_on["site-photo/index.html"].decode("utf-8")
    assert "data-read-aloud" not in files_on["memo-text/index.html"].decode("utf-8")


def test_cli_build_check_and_gate_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "room"
    assert (
        cli.main(
            [
                "build",
                "--manifest",
                str(GOLDEN_MANIFEST),
                "--site-pack",
                str(EXAMPLE_PACK_DIR),
                "--out",
                str(out),
                "--mount",
                "/records/",
                "--noindex",
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert (
        cli.main(
            [
                "check",
                "--manifest",
                str(GOLDEN_MANIFEST),
                "--site-pack",
                str(EXAMPLE_PACK_DIR),
                "--out",
                str(out),
                "--mount",
                "/records/",
                "--noindex",
            ]
        )
        == 0
    )
    check_out = capsys.readouterr().out
    assert "current" in check_out

    assert cli.main(["gate", "--out", str(out)]) == 0
    gate_out = capsys.readouterr().out
    assert "PASSES" in gate_out

    # Mutating a rendered page causes `roomkit check` to detect drift.
    index_file = out / "index.html"
    index_file.write_text(index_file.read_text(encoding="utf-8") + "\n<!-- drifted -->\n", encoding="utf-8")
    assert (
        cli.main(
            [
                "check",
                "--manifest",
                str(GOLDEN_MANIFEST),
                "--site-pack",
                str(EXAMPLE_PACK_DIR),
                "--out",
                str(out),
                "--mount",
                "/records/",
                "--noindex",
            ]
        )
        != 0
    )
    drift_out = capsys.readouterr().out
    assert "drift" in drift_out or "stale" in drift_out

    # A dead in-mount href inside a built HTML page makes `roomkit gate` fail.
    index_file.write_text(
        index_file.read_text(encoding="utf-8").replace("</body>", '<a href="/records/missing-doc/">dead</a></body>'),
        encoding="utf-8",
    )
    assert cli.main(["gate", "--out", str(out)]) == 1
    capsys.readouterr()

    # External-file manifest with default /reading-room/ mount also gates cleanly.
    raw = _base_raw(external_files=True)
    m, files = _render_from_raw(raw, mount=MOUNT)
    ext_out = tmp_path / "ext_room"
    B.write(files, ext_out)
    gate_report = G.run(ext_out)
    assert m.documents
    assert gate_report["ok"] is True
    assert gate_report["broken"] == []
    assert gate_report["oversize"] == []
