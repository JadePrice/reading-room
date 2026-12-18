"""Reading-room search eval: how well does a built room's own Pagefind find known records?

The measuring stick for any later change to search (zone weights, query
expansion, ranking). It changes nothing: it reads a room build directory made
by `roomkit build`, runs a query set against that room's index in headless
Chromium, and reports where each query's expected records ranked.

    $PY -m roomkit.evals.search_eval run --room DIR --queries SET.yaml [SET2.yaml ...]
            [--json OUT.json] [--md OUT.md] [--depth 200] [--room-box] [--max-tier 0..3]
    $PY -m roomkit.evals.search_eval convert-parity LIVE.json [LIVE2.json ...] --name N --out SET.yaml

Query set (YAML):

    name: short-name
    source: where the expected slugs come from
    queries:
      - id: nat-001
        query: how much did the state pay for Flock cameras
        type: natural          # any label; metrics are also sliced by it
        expected: [slug-a, slug-b]     # [] = out of scope: only the no-result rate counts it
        excluded: [slug-c]             # optional: slugs that should not appear in top 10
        note: optional

Never fetches anything. Never invents expectations: `expected` slugs are checked
against the room's own lock (`room.lock.json`); one the room does not hold is
listed as `not_indexed` and left out of the metrics, never counted as a miss.

Metrics (per slice and overall; queries with at least one indexed expected slug):
  hit@1/5/10   share of queries with any expected record in the top 1/5/10
  recall@10    mean over queries of (expected records in the top 10 / expected indexed)
  MRR          mean of 1 / rank of the best-ranked expected record (0 when not found)
  no_result    share of ALL queries (out of scope included) for which the room lists nothing
  median_rank  median rank of the best expected record, over queries that found one
  excluded@10  share of queries with `excluded` that put any excluded record in the top 10

A room built with the pack's `search_generous` (templates/room/room-search-tiers.js) is read
through the finder's own `window.roomSearchSlugs`, so the tiers are measured as users get them:
each query's row carries the highest tier that listed anything, the metrics are also sliced by
it (`by_tier`), and `--max-tier N` stops the fallback after tier N (0 = strict only) to measure
the tiers cumulatively on one room.

Default mode ("index"): the room's own pagefind.js with the pack's ranking weights
(`data-room-ranking`) and the site's reading of a query (`data-room-terms`: words of
at least `min` characters, the first `max`), result ids mapped to records through the
index's `result-urls.json`, so no fragment is loaded and a run takes seconds. It leaves
out the finder's "cards whose row text holds the whole query come first" half.
`--room-box` runs the finder's own `window.roomSearchHits` instead, that half included;
it loads every result's fragment and is slow on a big room (minutes for broad queries). Results
are compared, not bytes: Pagefind's files are not byte-reproducible but its
result order for a fixed index input is, so output here is deterministic.
"""

from __future__ import annotations

import argparse
import functools
import json
import statistics
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import yaml

KS = (1, 5, 10)
DEPTH = 200
SET_KEYS = {"name", "source", "queries"}
Q_KEYS = {"id", "query", "type", "expected", "excluded", "note"}


class EvalError(ValueError):
    """The query set or the room cannot be used as written. Every problem is listed."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def slug_of(hit: str) -> str:
    """`<slug>` from a slug or any URL of a record."""
    path = urlsplit(hit).path if ("/" in hit or ":" in hit) else hit
    parts = [p for p in path.split("/") if p]
    return parts[-1] if parts else ""


# --- the query set -------------------------------------------------------------------


def parse_set(data: object, where: str = "query set") -> dict:
    """A query set, checked. Raises EvalError listing every problem."""
    if not isinstance(data, dict):
        raise EvalError([f"{where}: not a mapping"])
    problems = [f"{where}: unknown key {k!r}" for k in sorted(set(data) - SET_KEYS, key=str)]
    problems += [f"{where}: missing {k!r}" for k in ("name", "queries") if k not in data]
    qs = data.get("queries")
    seen: set[str] = set()
    if not isinstance(qs, list) or not qs:
        problems.append(f"{where}: queries is not a non-empty list")
        qs = []
    for i, q in enumerate(qs):
        tag = f"{where} query #{i + 1}"
        if not isinstance(q, dict):
            problems.append(f"{tag}: not a mapping")
            continue
        problems += [f"{tag}: unknown key {k!r}" for k in sorted(set(q) - Q_KEYS, key=str)]
        qid = q.get("id")
        if not (isinstance(qid, str) and qid.strip()):
            problems.append(f"{tag}: id is not text")
        elif qid in seen:
            problems.append(f"{tag}: duplicate id {qid!r}")
        else:
            seen.add(qid)
        if not (isinstance(q.get("query"), str) and q["query"].strip()):
            problems.append(f"{tag}: query is not text")
        if not (isinstance(q.get("type"), str) and q["type"].strip()):
            problems.append(f"{tag}: type is not text")
        exp = q.get("expected")
        if not (isinstance(exp, list) and all(isinstance(s, str) and s and "/" not in s for s in exp)):
            problems.append(f"{tag}: expected is not a list of slugs")
        if "excluded" in q:
            excl = q.get("excluded")
            if not (isinstance(excl, list) and all(isinstance(s, str) and s and "/" not in s for s in excl)):
                problems.append(f"{tag}: excluded is not a list of slugs")
    if problems:
        raise EvalError(problems)
    return data


def load_set(path) -> dict:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise EvalError([f"cannot read {path}: {exc}"]) from exc
    return parse_set(data, str(path))


def convert_parity(paths: list, name: str) -> dict:
    """Live-search result files (search_parity's input format) as one query set.

    Each query's live hits become its expected slugs, in live order. A query in
    several files keeps its first hit list; type is `parity`.
    """
    queries: dict[str, list[str]] = {}
    sources = []
    for p in paths:
        try:
            data = json.loads(Path(p).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise EvalError([f"cannot read {p}: {exc}"]) from exc
        if not isinstance(data.get("queries"), dict):
            raise EvalError([f"{p}: no queries mapping"])
        sources.append(f"{Path(p).name} (live read {data.get('fetched', '?')})")
        for q, hits in data["queries"].items():
            queries.setdefault(q, list(dict.fromkeys(slug_of(h) for h in hits)))
    out = [{"id": f"parity-{i:03d}", "query": q, "type": "parity", "expected": hits}
           for i, (q, hits) in enumerate(queries.items(), 1)]
    return parse_set({"name": name, "source": "live search hits, converted: " + "; ".join(sources),
                      "queries": out})


# --- the metrics (pure) --------------------------------------------------------------


def score(queryset: dict, room_hits: dict[str, list[str]], in_room: set[str],
          tiers: dict[str, int] | None = None) -> dict:
    """Per-query ranks and aggregate metrics. Pure: no browser, no clock. `tiers` (generous
    search) maps a query to the highest fallback tier that listed anything for it: rows carry it
    and `by_tier` slices the metrics by it."""
    rows = []
    for q in queryset["queries"]:
        hits = list(dict.fromkeys(room_hits.get(q["query"], [])))
        rank_of = {s: i for i, s in enumerate(hits, 1)}
        indexed = [s for s in q["expected"] if s in in_room]
        ranks = {s: rank_of.get(s) for s in indexed}
        found = sorted(r for r in ranks.values() if r)
        excl_indexed = [s for s in (q.get("excluded") or []) if s in in_room]
        excl_ranks = {s: rank_of.get(s) for s in excl_indexed}
        excl_found = sorted(r for r in excl_ranks.values() if r)
        excl_hits = sorted((s for s, r in excl_ranks.items() if r and r <= 10), key=lambda s: excl_ranks[s])
        rows.append({
            "id": q["id"], "query": q["query"], "type": q["type"],
            "expected": len(q["expected"]), "indexed": len(indexed),
            "not_indexed": [s for s in q["expected"] if s not in in_room],
            "results": len(hits), "best_rank": found[0] if found else None, "ranks": ranks,
            "excluded_rank": excl_found[0] if excl_found else None,
            "excluded_hits": excl_hits,
            "excluded_scored": bool(excl_indexed),
            **({"tier": tiers[q["query"]]} if tiers and q["query"] in tiers else {}),
            "recall@10": round(sum(1 for r in found if r <= 10) / len(indexed), 4) if indexed else None,
            "scored": bool(indexed),
        })
    out = {"name": queryset["name"], "rows": rows, "overall": _agg(rows),
           "by_type": {t: _agg([r for r in rows if r["type"] == t])
                       for t in sorted({r["type"] for r in rows})}}
    if tiers:
        out["by_tier"] = {f"tier {t}": _agg([r for r in rows if r.get("tier") == t])
                          for t in sorted({r["tier"] for r in rows if "tier" in r})}
    return out


def _agg(rows: list[dict]) -> dict:
    scored = [r for r in rows if r["scored"]]
    n = len(scored)

    def share(k):
        return round(sum(1 for r in scored if r["best_rank"] and r["best_rank"] <= k) / n, 4) if n else None

    found = [r["best_rank"] for r in scored if r["best_rank"]]
    excl_rows = [r for r in rows if r.get("excluded_scored")]
    return {
        "queries": len(rows), "scored": n,
        **{f"hit@{k}": share(k) for k in KS},
        "recall@10": round(sum(r["recall@10"] for r in scored) / n, 4) if n else None,
        "mrr": round(sum(1 / r["best_rank"] for r in scored if r["best_rank"]) / n, 4) if n else None,
        "median_rank": statistics.median(found) if found else None,
        "no_result": round(sum(1 for r in rows if r["results"] == 0) / len(rows), 4) if rows else None,
        "excluded@10": round(sum(1 for r in excl_rows if r["excluded_rank"] and r["excluded_rank"] <= 10) / len(excl_rows), 4) if excl_rows else None,
    }


# --- the room ------------------------------------------------------------------------


def room_slugs(lock: dict) -> set[str]:
    """The records a built room holds, from its lock (`<slug>/index.html`)."""
    return {p.split("/")[0] for p in lock["files"] if p.count("/") == 1 and p.endswith("/index.html")}


def read_lock(room: Path) -> dict:
    try:
        lock = json.loads((Path(room) / "room.lock.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EvalError([f"{room} is not a built room (room.lock.json: {exc})"]) from exc
    if "search" not in lock:
        raise EvalError([f"{room} was built without corpus search (pack features.corpus-search)"])
    return lock


class _Mounted(SimpleHTTPRequestHandler):
    """Serves the room directory at its mount path, as the site would."""
    mount = "/"

    def translate_path(self, path):
        path = urlsplit(path).path
        rest = path[len(self.mount):] if path.startswith(self.mount) else "__outside_the_mount__"
        return str(Path(self.directory) / rest)

    def log_message(self, *a):
        pass


class _Server(ThreadingHTTPServer):
    request_queue_size = 128  # Pagefind fetches every fragment at once


_SEARCH = """async ([base, queries, n, useBox, maxTier]) => {
  // A room with generous search (pack search_generous): the finder's own tiered hit list, as
  // slugs with no fragment loaded, so the eval measures what users get. Whole-query card hits
  // stay out, as in the strict path below. The tier that listed each query comes back too.
  if (window.roomSearchSlugs && document.querySelector("[data-room-generous]")) {
    const slugs = {}, tiers = {};
    for (const q of queries) {
      const r = await window.roomSearchSlugs(q, maxTier == null ? {} : {maxTier});
      slugs[q] = r.slugs.slice(0, n); tiers[q] = r.tier;
    }
    return {urls: slugs, tiers};
  }
  const pf = await import(base + "pagefind.js");
  const finder = document.querySelector("[data-room-ranking]");
  let ranking = null;
  try { ranking = JSON.parse(finder ? finder.getAttribute("data-room-ranking") : "null"); } catch (e) {}
  const opts = {baseUrl: base.replace(/pagefind\\/$/, ""), excerptLength: 24};
  if (ranking) { opts.ranking = ranking; }
  await pf.options(opts);
  let urls = null;
  try { const r = await fetch(base + "result-urls.json"); if (r.ok) { urls = await r.json(); } } catch (e) {}
  const terms = ((finder && finder.getAttribute("data-room-terms")) || "").split(" ").map(Number);
  const words = t => !terms[0] ? t : t.toLowerCase().split(/[^a-z0-9]+/).filter(w => w.length >= terms[0])
    .slice(0, terms[1]).join(" ");
  const out = {};
  for (const q0 of queries) {
    const q = q0;
    const w = words(q);
    if (!w) { out[q] = []; continue; }
    if (useBox && window.roomSearchHits) { out[q] = (await window.roomSearchHits(q)).slice(0, n); continue; }
    const res = await pf.search(w);
    const top = res.results.slice(0, n);
    // result-urls.json (id -> record URL, written with the index) avoids loading every fragment.
    if (urls) { out[q] = top.map(r => urls[r.id]).filter(Boolean); continue; }
    const ds = await Promise.all(top.map(r => r.data()));
    out[q] = ds.map(d => d.url);
  }
  return {urls: out, tiers: {}};
}"""


def room_hits(room: Path, queries: list[str], depth: int = DEPTH, box: bool = False,
              max_tier: int | None = None) -> tuple[dict[str, list[str]], dict[str, int]]:
    """Each query's first `depth` result slugs from the built room's own Pagefind, in Chromium,
    and (a room with generous search) the highest tier that listed anything for each query.

    Own thread: Playwright's sync API refuses a thread that already has an event loop.
    """
    use_box, box = box, {}
    t = threading.Thread(target=lambda: _run_in_browser(Path(room), queries, depth, use_box, box, max_tier))
    t.start()
    t.join()
    if "error" in box:
        raise box["error"]
    return {q: [slug_of(u) for u in us] for q, us in box["urls"].items()}, box["tiers"]


def _run_in_browser(room: Path, queries: list[str], depth: int, use_box: bool, box: dict,
                    max_tier: int | None = None) -> None:
    try:
        from playwright.sync_api import sync_playwright
        mount = read_lock(room)["mount"]
        handler = functools.partial(type("H", (_Mounted,), {"mount": mount}), directory=str(room))
        srv = _Server(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                b = pw.chromium.launch()
                page = b.new_page()
                page.goto(f"http://127.0.0.1:{srv.server_address[1]}{mount}")
                got = page.evaluate(_SEARCH, [f"{mount}pagefind/", queries, depth, use_box, max_tier])
                box["urls"], box["tiers"] = got["urls"], got["tiers"]
                b.close()
        finally:
            srv.shutdown()
    except Exception as exc:  # noqa: BLE001 - re-raised in the caller's thread
        box["error"] = exc


def run(room: Path, set_paths: list, depth: int = DEPTH, box: bool = False, max_tier: int | None = None) -> dict:
    """Score each query set against the room. The whole report, JSON-ready and deterministic."""
    lock = read_lock(room)
    sets = [load_set(p) for p in set_paths]
    asked = sorted({q["query"] for s in sets for q in s["queries"]})
    got, tiers = room_hits(room, asked, depth, box, max_tier)
    in_room = room_slugs(lock)
    return {"room": str(room), "index_input": lock["search"].get("input"), "mode": "room-box" if box else "index",
            "depth": depth, "max_tier": max_tier, "sets": [score(s, got, in_room, tiers) for s in sets]}


# --- the report ----------------------------------------------------------------------


def _pct(x):
    return "-" if x is None else f"{x:.1%}"


def markdown(rep: dict) -> str:
    lines = [
        (f"Search eval: room `{rep['room']}`, mode {rep['mode']}, depth {rep['depth']}, "
         f"index input `{rep['index_input']}`"),
        "",
    ]
    for s in rep["sets"]:
        has_excl = any(r.get("excluded_scored") for r in s["rows"])
        hdr = "| slice | queries | scored | hit@1 | hit@5 | hit@10 | recall@10 | MRR | median rank | no result |"
        sep = "|---|---|---|---|---|---|---|---|---|---|"
        if has_excl:
            hdr += " excluded@10 |"
            sep += "---|"
        lines += [f"### {s['name']}", "", hdr, sep]
        for label, a in [("all", s["overall"])] + list(s["by_type"].items()) + list(s.get("by_tier", {}).items()):
            mrr = "-" if a["mrr"] is None else f"{a['mrr']:.3f}"
            med = "-" if a["median_rank"] is None else f"{a['median_rank']:g}"
            row = (f"| {label} | {a['queries']} | {a['scored']} | {_pct(a['hit@1'])} | {_pct(a['hit@5'])} | "
                   f"{_pct(a['hit@10'])} | {_pct(a['recall@10'])} | {mrr} | {med} | {_pct(a['no_result'])} |")
            if has_excl:
                row += f" {_pct(a.get('excluded@10'))} |"
            lines.append(row)
        missed = [r for r in s["rows"] if r["scored"] and not r["best_rank"]]
        skipped = [r for r in s["rows"] if not r["scored"] and r["expected"]]
        offending = [r for r in s["rows"] if r.get("excluded_hits")]
        if missed:
            lines += ["", "Not found at all:"] + [f"- `{r['id']}` {r['query']!r}" for r in missed]
        if skipped:
            lines += ["", "Skipped (no expected record in this room):"] \
                + [f"- `{r['id']}` {r['query']!r}" for r in skipped]
        if offending:
            lines += ["", "Excluded in top 10:"] \
                + [f"- `{r['id']}` {r['query']!r}: {', '.join(r['excluded_hits'])} (best rank {r['excluded_rank']})"
                   for r in offending]
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="search_eval", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="score query sets against a built room")
    r.add_argument("--room", required=True, type=Path)
    r.add_argument("--queries", required=True, nargs="+")
    r.add_argument("--depth", type=int, default=DEPTH)
    r.add_argument("--room-box", action="store_true", dest="box",
                   help="the finder's own window.roomSearchHits (slow: loads every result's fragment)")
    r.add_argument("--max-tier", type=int, choices=(0, 1, 2, 3), default=None, dest="max_tier",
                   help="generous-search rooms only: stop the fallback tiers after this one (0 = strict only)")
    r.add_argument("--json", type=Path, dest="json_out")
    r.add_argument("--md", type=Path, dest="md_out")
    c = sub.add_parser("convert-parity", help="live-search result JSON files -> a query set")
    c.add_argument("files", nargs="+")
    c.add_argument("--name", required=True)
    c.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "convert-parity":
            a.out.write_text(yaml.safe_dump(convert_parity(a.files, a.name), sort_keys=False, allow_unicode=True,
                                            width=120), encoding="utf-8")
            return 0
        rep = run(a.room, a.queries, a.depth, a.box, a.max_tier)
    except EvalError as exc:
        print("\n".join(exc.problems), file=sys.stderr)
        return 2
    if a.json_out:
        a.json_out.write_text(json.dumps(rep, indent=1, sort_keys=True, ensure_ascii=False) + "\n",
                              encoding="utf-8")
    md = markdown(rep)
    if a.md_out:
        a.md_out.write_text(md + "\n", encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
