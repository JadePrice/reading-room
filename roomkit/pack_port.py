"""What porting one pack's features to another would take: `roomkit pack port`.

    roomkit pack port --from PACK_DIR --to PACK_DIR [--from-manifest M] [--to-manifest M] [--json]

A site that grew a feature (a pager, a gallery, a recently-added list, citation styles)
and a site that should get it differ in two places: the pack's switches and layout, and
what the site's exporter puts in the manifest. This lists both, so a port starts from a
checklist and not from memory:

- every switch in `features` and every key in `layout` (the names and their meaning come
  from packs/pack.schema.json, so a new option shows up here with no change to this file)
  that the source sets and the target does not;
- for each, the manifest data it reads (NEEDS below) and how many of the target's records
  carry it, from real exports (a publish dry run leaves manifest.json in its folder). A
  switch whose data the target's exporter does not write yet is "needs data": turning it on
  alone would draw nothing, or be refused;
- record fields the source's exporter fills that the target's does not, though no switch
  names them (citation styles, the file check line, text-only search text). Those are
  site work: roomkit never composes them;
- size hints for a smaller corpus: a pager over fewer records than one page, or a "newest"
  list longer than the share it is on the source.

Read-only: it changes no pack and no manifest. Deciding what to turn on stays a person's.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from . import pack as K

# option -> the manifest data it reads: ("top", key) a top-level block, ("site", key) a
# site.index key, ("doc", key) a record field, ("index", key) a record's index field.
# An option missing here reads nothing from the manifest.
NEEDS: dict[str, tuple[tuple[str, str], ...]] = {
    "features.collections": (("top", "collections"),),
    "features.topics": (("top", "topics"),),
    "features.entities": (("top", "entities"),),
    "features.machine-text": (("top", "machine_text"),),
    "features.head-meta": (("top", "head_meta"),),
    "features.passage-cite": (("top", "passages"), ("doc", "document_id")),
    "features.read-aloud": (("doc", "pages"),),
    "features.page-text": (("doc", "pages"),),
    "features.corpus-search": (("doc", "pages"),),
    "features.facet-pages": (("site", "browse"),),
    "features.server-search": (("site", "server_search"),),
    "layout.newest": (("doc", "date"),),
    "layout.added": (("index", "added"),),
    "layout.thumbs": (("index", "thumb"),),
    "layout.gallery": (("index", "thumb"),),
}
# A site's own look, not a feature: listed apart, never as something to port.
LOOK = ("layout.style", "layout.toggle", "layout.show_empty_groups")
# option -> other options it works only with (view.gallery_on: rows only).
REQUIRES: dict[str, dict[str, Any]] = {"layout.gallery": {"layout.style": "rows"}}
# The shortest newest / added list worth drawing, whatever the share.
MIN_LIST = 3
# Record fields that options above read; the rest of a record's filled fields are
# compared as "exporter fields" (no switch shows them; the template does when present).
_READ = {k for needs in NEEDS.values() for scope, k in needs if scope == "doc"}
_ALWAYS = {"slug", "title", "visibility", "display", "index", "citation", "agency", "summary", "file"}


def _empty(v: Any) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _read_pack(d: Path) -> dict:
    p = Path(d) / "pack.json"
    if not p.is_file():
        raise K.PackError([f"{d}: no pack.json"])
    return json.loads(p.read_text(encoding="utf-8"))


def _schema_options() -> dict[str, str]:
    """'features.x' / 'layout.y' -> the schema's description, first sentence."""
    props = json.loads(K.SCHEMA.read_text(encoding="utf-8"))["properties"]
    out = {}
    for group in ("features", "layout"):
        for name, spec in props.get(group, {}).get("properties", {}).items():
            desc = (spec.get("description") or "").strip()
            out[f"{group}.{name}"] = desc.split(". ")[0].rstrip(".") if desc else ""
    return out


def _value(pack: dict, option: str) -> Any:
    group, name = option.split(".", 1)
    return (pack.get(group) or {}).get(name)


def _set(v: Any) -> bool:
    return not (v is None or v is False or v == 0 or v == "")


class _Census:
    """How much of each kind of manifest data an export carries."""

    def __init__(self, manifest: dict | None):
        self.m = manifest
        docs = (manifest or {}).get("documents") or []
        self.n = len(docs)
        self.doc = Counter(k for d in docs for k, v in d.items() if not _empty(v))
        self.index = Counter(k for d in docs for k, v in (d.get("index") or {}).items() if not _empty(v))

    def count(self, scope: str, key: str) -> int | None:
        """Records (or 1/0 for a block) that carry it; None with no manifest."""
        if self.m is None:
            return None
        if scope == "top":
            return int(not _empty(self.m.get(key)))
        if scope == "site":
            return int(not _empty(((self.m.get("site") or {}).get("index") or {}).get(key)))
        return (self.doc if scope == "doc" else self.index)[key]


def _need_text(scope: str, key: str) -> str:
    return {"top": f"manifest `{key}` block", "site": f"site.index.{key}",
            "doc": f"record `{key}`", "index": f"record index.{key}"}[scope]


def compare(src_dir: Path, dst_dir: Path, src_manifest: dict | None = None,
            dst_manifest: dict | None = None) -> dict:
    src, dst = _read_pack(src_dir), _read_pack(dst_dir)
    sc, dc = _Census(src_manifest), _Census(dst_manifest)
    rows = []
    for option, about in _schema_options().items():
        a, b = _value(src, option), _value(dst, option)
        if not _set(a) or a == b:
            continue
        needs = []
        for scope, key in NEEDS.get(option, ()):
            have = dc.count(scope, key)
            needs.append({"what": _need_text(scope, key), "target_has": have,
                          "target_of": 1 if scope in ("top", "site") else dc.n,
                          "source_has": sc.count(scope, key)})
        blocked = [f"{o} {json.dumps(v)} (target: {json.dumps(_value(dst, o))})"
                   for o, v in REQUIRES.get(option, {}).items() if _value(dst, o) != v]
        if option in LOOK:
            status = "look"
        elif blocked:
            status = "needs option"
        elif any(n["target_has"] is None for n in needs):
            status = "unknown"  # no target manifest to count
        elif any(n["target_has"] == 0 for n in needs):
            status = "needs data"
        else:
            status = "ready"
        hint = _size_hint(option, a, sc.n, dc.n)
        rows.append({"option": option, "about": about, "source": a, "target": b,
                     "needs": needs, "requires": blocked, "status": status, "hint": hint})
    fields = []
    if src_manifest is not None and dst_manifest is not None:
        for k, n in sorted(sc.doc.items()):
            if k in _ALWAYS or k in _READ:
                continue
            if dc.doc[k] < (dc.n if sc.n == n else 1):
                fields.append({"field": k, "source_has": n, "source_of": sc.n,
                               "target_has": dc.doc[k], "target_of": dc.n})
    return {"from": str(src_dir), "to": str(dst_dir), "source_records": sc.n if src_manifest else None,
            "target_records": dc.n if dst_manifest else None, "options": rows, "exporter_fields": fields}


def _size_hint(option: str, value: Any, n_src: int, n_dst: int) -> str:
    if not n_dst or not isinstance(value, int) or isinstance(value, bool):
        return ""
    if option == "layout.page_size" and n_dst <= value:
        return f"{n_dst} records fit on one page of {value}: no pager at this size"
    if option in ("layout.newest", "layout.added") and n_src:
        share = max(MIN_LIST, round(value * n_dst / n_src))
        if share < value:
            return f"{value} of {n_src} on the source; at {n_dst} records about {share}"
    return ""


def text(rep: dict) -> str:
    n = rep["target_records"]
    lines = [f"port {rep['from']} -> {rep['to']}"
             + (f" ({rep['source_records']} -> {n} records)" if n is not None else " (no manifests: data not counted)")]
    order = ("ready", "needs option", "needs data", "unknown", "look")
    heads = {"ready": "ready (the target's export already has the data)",
             "needs option": "needs another option first",
             "needs data": "needs data (the target's exporter does not write it yet)",
             "unknown": "data not counted (no target manifest)",
             "look": "the site's own look (not a port; listed so nothing is missed)"}
    for status in order:
        group = [r for r in rep["options"] if r["status"] == status]
        if not group:
            continue
        lines.append(f"\n{heads[status]}:")
        for r in group:
            lines.append(f"  [ ] {r['option']}: {json.dumps(r['source'])} (target: {json.dumps(r['target'])})"
                         + (f"  {r['about']}" if r["about"] else ""))
            for nd in r["needs"]:
                have = "?" if nd["target_has"] is None else f"{nd['target_has']}/{nd['target_of']}"
                lines.append(f"        reads {nd['what']}: target {have}")
            for req in r["requires"]:
                lines.append(f"        works only with {req}")
            if r["hint"]:
                lines.append(f"        size: {r['hint']}")
    if rep["exporter_fields"]:
        lines.append("\nexporter fields the source fills and the target does not (site work; no switch):")
        for f in rep["exporter_fields"]:
            lines.append(f"  [ ] {f['field']}: source {f['source_has']}/{f['source_of']}, "
                         f"target {f['target_has']}/{f['target_of']}")
    if len(lines) == 1:
        lines.append("nothing to port: the target sets every option the source does")
    return "\n".join(lines)


def load_manifest(path: Path | None) -> dict | None:
    return json.loads(Path(path).read_text(encoding="utf-8")) if path else None
