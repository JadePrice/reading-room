"""Static JSON feed emitter for mobile clients (pack feature ``features.mobile-feed``).

Produces deterministic, content-fingerprinted mobile catalog data and a stable
entry-point manifest under ``mobile/``:

- ``mobile/catalog.<12-hex>.json``: Full catalog metadata, collections,
  entities, facets, and document records (with SSN patterns masked).
- ``mobile/power-maps.<12-hex>.json``: The pack's ``power-maps.mobile.json``
  (written by ``powermapkit mobile-feed``), masked, when the pack has one.
- ``mobile/manifest.v1.json``: Pointer to the fingerprinted catalog, search
  vocabulary URL, zone weights, redirects, and excluded slugs. No wall-clock
  timestamps are emitted so ``roomkit check`` remains 100% deterministic.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from . import search as S
from . import view as V
from .manifest import Document, Manifest

FEATURE = "mobile-feed"


def enabled(pack: dict) -> bool:
    """Return True when the pack enables ``features.mobile-feed``."""
    return bool(pack.get("features", {}).get(FEATURE))


def _mask(text: str) -> str:
    return S.mask_sensitive(text, "")


def _with_years(entry: dict[str, Any], years: str) -> dict[str, Any]:
    """Add the collection's period ("1968–1971", "2026") when it has one. The app
    orders collections newest first as the room does (view.py ``_recency``): by the
    newest record date, else this period's last year. Absent when blank."""
    years = (years or "").strip()
    return {**entry, "years": years} if years else entry


def _extract_collections(m: Manifest) -> list[dict[str, Any]]:
    if not m.collections:
        return []
    grid = m.collections.get("grid") or {}
    grid_rows = [r for e in grid.get("eras", []) for g in e.get("groups", []) for r in g.get("rows", [])]
    # The collections table's period, by slug and by title, for pages without their own.
    grid_years: dict[str, str] = {}
    for r in grid_rows:
        y = r.get("years") or r.get("year") or ""
        if y:
            grid_years.setdefault(r["slug"], y)
            grid_years.setdefault(r["title"], y)
    pages = m.collections.get("pages") or []
    if pages:
        return [
            _with_years(
                {
                    "slug": p["slug"],
                    "title": _mask(p["title"]),
                    "count": p.get("count", ""),
                    "blurb": _mask(p.get("blurb") or p.get("description", "")),
                },
                p.get("years") or grid_years.get(p["slug"]) or grid_years.get(p["title"], ""),
            )
            for p in pages
        ]
    if grid:
        return [
            _with_years(
                {
                    "slug": row["slug"],
                    "title": _mask(row["title"]),
                    "count": row.get("sources_line", ""),
                    "blurb": _mask(row.get("blurb", "")),
                },
                row.get("years") or row.get("year") or "",
            )
            for row in grid_rows
        ]
    index = m.collections.get("index") or {}
    out = []
    for cat in index.get("categories", []):
        for group in cat.get("groups", []):
            for col in group.get("collections", []):
                out.append(_with_years({
                    "slug": col["slug"],
                    "title": _mask(col["title"]),
                    "count": col.get("count", ""),
                    "blurb": _mask(col.get("blurb", "")),
                }, col.get("years") or col.get("year") or ""))
    return out


def _extract_entities(m: Manifest) -> list[dict[str, Any]]:
    if not m.entities:
        return []
    counts: dict[tuple[str, str], str] = {}
    index = m.entities.get("index") or {}
    for group in index.get("groups", []):
        for ent in group.get("entities", []):
            if "count" in ent:
                counts[(ent["type"], ent["slug"])] = ent["count"]
    pages = m.entities.get("pages") or []
    if pages:
        out = []
        for p in pages:
            doc_slugs = [
                d["slug"]
                for g in p.get("groups", [])
                for d in g.get("documents", [])
            ]
            entry: dict[str, Any] = {
                "type": p["type"],
                "slug": p["slug"],
                "title": _mask(p["title"]),
                "description": _mask(p.get("description", "")),
                "documents": doc_slugs,
            }
            count = counts.get((p["type"], p["slug"]))
            if count is not None:
                entry["count"] = count
            out.append(entry)
        return out
    out = []
    for group in index.get("groups", []):
        for ent in group.get("entities", []):
            out.append({
                "type": ent["type"],
                "slug": ent["slug"],
                "title": _mask(ent["label"]),
                "count": ent.get("count", ""),
                "description": "",
                "documents": [],
            })
    return out


def _doc_display(raw_display: dict) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "notice" in raw_display:
        notice = raw_display["notice"]
        if isinstance(notice, dict):
            masked_notice = dict(notice)
            for k in ("heading", "body"):
                if isinstance(masked_notice.get(k), str):
                    masked_notice[k] = _mask(masked_notice[k])
            out["notice"] = masked_notice
        else:
            out["notice"] = notice
    if "gate" in raw_display:
        out["gate"] = bool(raw_display["gate"])
    if "no_file" in raw_display:
        val = raw_display["no_file"]
        out["no_file"] = _mask(val) if isinstance(val, str) else val
    if "details" in raw_display:
        details = []
        for row in raw_display["details"]:
            if isinstance(row, dict):
                r = dict(row)
                if isinstance(r.get("value"), str):
                    r["value"] = _mask(r["value"])
                details.append(r)
            else:
                details.append(row)
        out["details"] = details
    return out


def _doc_file(d: Document, page_url: str = "") -> dict[str, Any] | None:
    if d.is_text_only:
        return None
    url = d.snapshot.get("url", d.file_url) if d.is_snapshot else d.file_url
    download_url = d.snapshot.get("url", d.download_url) if d.is_snapshot else d.download_url
    info: dict[str, Any] = {
        "url": url,
        "download_url": download_url,
        "sha256": d.sha256,
        "bytes": d.bytes,
        "ext": d.ext,
        "mime": d.mime,
    }
    if d.view_url:
        info["view_url"] = d.view_url
    if d.duration_secs is not None:
        info["duration_secs"] = d.duration_secs
    if d.view_sha256:
        info["view_sha256"] = d.view_sha256
    if d.is_snapshot:
        # An archived web page (html or wacz). The app does not render these
        # (owner decision D3): it opens the record's page on the site, so it
        # needs to know the kind and that page's canonical URL.
        info["snapshot"] = {
            "kind": d.snapshot.get("kind", ""),
            "captured": d.snapshot.get("captured", ""),
            "source": d.snapshot.get("source", ""),
            "page_url": page_url,
        }
    return info


def _doc_entry(d: Document, files: dict[str, bytes], assets: dict[str, str], at: str, page_base: str = "") -> dict[str, Any]:
    ix = d.index
    pages_key = f"{d.slug}/pages.json"
    pages_url = f"{at}{assets[pages_key]}" if pages_key in assets else None
    tp = V.thumb_path(d)
    thumb_url = f"{at}{assets.get(tp, tp)}" if tp and (tp in assets or tp in files) else None
    return {
        "slug": d.slug,
        "title": _mask(d.title),
        "citation": _mask(d.citation),
        "citations": {k: _mask(d.citations[k]) for k in ("mla", "chicago", "apa") if d.citations.get(k)},
        "agency": _mask(d.agency),
        "date": d.date,
        "summary": _mask(d.summary),
        "notes": _mask(d.display.get("notes", "")),
        "verified": d.verified,
        "archive_url": d.archive_url,
        "group": _mask(ix.get("group", "")),
        "facets": ix.get("facets", {}),
        "browse": ix.get("browse", {}),
        "badge": ix.get("badge", ""),
        "badge_kind": ix.get("badge_kind", ""),
        "added": ix.get("added", ""),
        "sort_title": _mask(ix.get("sort_title") or d.title),
        "display": _doc_display(d.display),
        "file": _doc_file(d, f"{page_base}{d.slug}/" if page_base else ""),
        "pages_url": pages_url,
        "thumb_url": thumb_url,
    }


POWER_MAPS_FILE = "power-maps.mobile.json"
_PM_TEXT_KEYS = {"title", "description", "name", "role", "label", "quote", "claim", "citation", "locator", "question"}


def _mask_power_maps(obj: Any, served: set[str]) -> Any:
    """Mask sensitive patterns in map text, and drop a record link the room no longer serves."""
    if isinstance(obj, list):
        return [_mask_power_maps(v, served) for v in obj]
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "room_slug" and v not in served:
                continue
            out[k] = _mask(v) if k in _PM_TEXT_KEYS and isinstance(v, str) else _mask_power_maps(v, served)
        return out
    return obj


def build_power_maps_file(power_maps: dict[str, Any], m: Manifest) -> tuple[str, bytes]:
    """``mobile/power-maps.<hash>.json`` from powermapkit's ``mobile-feed`` output.

    powermapkit decides which maps are live and what of them is public; this
    only masks text the way the catalog is masked and keeps evidence links
    to documents this build still serves (a retracted record is unlinked).
    """
    served = {d.slug for d in m.documents}
    body = _dump_json(_mask_power_maps(power_maps, served))
    return f"mobile/power-maps.{hashlib.sha256(body).hexdigest()[:12]}.json", body


def _dump_json(obj: Any) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def build_mobile_files(
    m: Manifest,
    files: dict[str, bytes],
    assets: dict[str, str],
    moved: list[tuple[str, str]],
    pack_hash: str,
    at: str,
    power_maps: dict[str, Any] | None = None,
) -> dict[str, bytes]:
    """Build ``mobile/catalog.<hash>.json`` and ``mobile/manifest.v1.json``."""
    catalog = {
        "schema_version": 1,
        "pack_hash": pack_hash,
        "site": {
            "name": m.site.name,
            "title": m.site.title,
            "base_url": m.site.base_url,
            "room_path": m.site.room_path,
            "labels": m.site.index.get("labels", {}),
        },
        "collections": _extract_collections(m),
        "entities": _extract_entities(m),
        "facets": m.site.index.get("facets", []),
        "documents": [_doc_entry(d, files, assets, at, f"{m.site.base_url}{m.site.room_path}") for d in m.documents],
    }
    catalog_bytes = _dump_json(catalog)
    catalog_sha256 = hashlib.sha256(catalog_bytes).hexdigest()
    h12 = catalog_sha256[:12]
    catalog_path = f"mobile/catalog.{h12}.json"

    excluded_slugs = sorted({
        (e["slug"] if isinstance(e, dict) else e[0])
        for e in m.excluded
        if (e["slug"] if isinstance(e, dict) else e[0])
    })
    vocab_key = S.VOCAB
    manifest_v1 = {
        "schema_version": 1,
        "pack_hash": pack_hash,
        "catalog_url": f"{at}{catalog_path}",
        "catalog_sha256": catalog_sha256,
        "vocab_url": f"{at}{assets[vocab_key]}" if vocab_key in assets else None,
        "search_weights": S.DEFAULT_WEIGHTS,
        "redirects": [{"from": a, "to": b} for a, b in moved],
        "excluded_slugs": excluded_slugs,
    }
    out = {catalog_path: catalog_bytes}
    if power_maps and power_maps.get("maps"):
        pm_path, pm_bytes = build_power_maps_file(power_maps, m)
        out[pm_path] = pm_bytes
        manifest_v1["power_maps_url"] = f"{at}{pm_path}"
        manifest_v1["power_maps_sha256"] = hashlib.sha256(pm_bytes).hexdigest()
    out["mobile/manifest.v1.json"] = _dump_json(manifest_v1)
    return out
