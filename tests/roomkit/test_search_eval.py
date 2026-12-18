"""The search eval (roomkit/evals/search_eval.py): query sets, metrics and a run against a tiny
real Pagefind index. No network. The metric tests are pure; the room test needs the pinned Pagefind
binary and Playwright Chromium and skips without them."""

from __future__ import annotations

import json

import pytest
import yaml

from roomkit import build as B
from roomkit import search as S
from roomkit.evals import search_eval as E
from roomkit.manifest import parse
from tests.roomkit import test_golden as G
from tests.roomkit.test_search import ONLY, WORD, _manifest, _pack


def _set(*qs, name="t"):
    return {"name": name, "queries": [{"id": f"q{i}", "type": t, "query": q, "expected": e}
                                      for i, (q, t, e) in enumerate(qs, 1)]}


# --- the query set ------------------------------------------------------------------------


def test_slug_of_takes_a_slug_or_any_record_url():
    assert E.slug_of("a-b") == "a-b"
    assert E.slug_of("https://x.org/library/a-b/#page-3") == "a-b"
    assert E.slug_of("/reading-room/a-b/") == "a-b"


def test_a_good_set_parses_and_every_problem_in_a_bad_one_is_listed():
    ok = {"name": "n", "queries": [{"id": "a", "query": "q", "type": "natural", "expected": ["s"], "excluded": ["x"]}]}
    assert E.parse_set(ok) is ok
    bad = {"name": "n", "extra": 1, "queries": [
        {"id": "a", "query": "q", "type": "t", "expected": ["s/x"], "excluded": "not-a-list"},
        {"id": "a", "query": " ", "type": "", "expected": "s", "excluded": ["bad/slug"], "oops": 1}]}
    with pytest.raises(E.EvalError) as ei:
        E.parse_set(bad)
    msg = "; ".join(ei.value.problems)
    for want in ("unknown key 'extra'", "expected is not a list of slugs", "excluded is not a list of slugs",
                 "duplicate id 'a'", "query is not text", "type is not text", "unknown key 'oops'"):
        assert want in msg


def test_convert_parity_keeps_live_order_dedupes_and_first_file_wins(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps({"fetched": "d1", "queries": {"flock": ["x", "https://s/library/y/", "x"]}}))
    b.write_text(json.dumps({"fetched": "d2", "queries": {"flock": ["z"], "axon": ["w"]}}))
    s = E.convert_parity([a, b], "p")
    assert [(q["query"], q["expected"], q["type"]) for q in s["queries"]] == [
        ("flock", ["x", "y"], "parity"), ("axon", ["w"], "parity")]
    assert "d1" in s["source"] and "d2" in s["source"]


# --- the metrics, with known answers -------------------------------------------------------


def test_metrics_known_answers():
    qs = _set(("one", "natural", ["a"]),                # rank 1
              ("two", "natural", ["b", "c"]),           # best rank 2, only b in top 10
              ("three", "identifier", ["d"]),           # rank 12: outside top 10
              ("four", "identifier", ["e"]),            # not found
              ("five", "natural", ["ghost"]),           # not indexed: left out of the metrics
              ("six", "out_of_scope", []))              # no results at all
    hits = {"one": ["a", "z"], "two": ["z", "b"] + [f"p{i}" for i in range(20)] + ["c"],
            "three": [f"p{i}" for i in range(11)] + ["d"], "four": ["z"], "five": ["z"], "six": []}
    r = E.score(qs, hits, {"a", "b", "c", "d", "e"})
    o = r["overall"]
    assert (o["queries"], o["scored"]) == (6, 4)
    assert (o["hit@1"], o["hit@5"], o["hit@10"]) == (0.25, 0.5, 0.5)
    assert o["recall@10"] == round((1 + 0.5 + 0 + 0) / 4, 4)
    assert o["mrr"] == round((1 + 1 / 2 + 1 / 12 + 0) / 4, 4)
    assert o["median_rank"] == 2
    assert o["no_result"] == round(1 / 6, 4)
    assert r["by_type"]["natural"]["scored"] == 2 and r["by_type"]["identifier"]["hit@10"] == 0.0
    five = next(x for x in r["rows"] if x["id"] == "q5")
    assert five["not_indexed"] == ["ghost"] and not five["scored"]
    assert r["by_type"]["out_of_scope"]["scored"] == 0 and r["by_type"]["out_of_scope"]["mrr"] is None


def test_excluded_metrics_known_answers():
    qs = {
        "name": "excl",
        "queries": [
            {"id": "e1", "query": "q1", "type": "precision", "expected": ["a"], "excluded": ["bad1"]},
            {"id": "e2", "query": "q2", "type": "precision", "expected": ["b"], "excluded": ["bad2"]},
            {"id": "e3", "query": "q3", "type": "precision", "expected": ["c"], "excluded": ["bad3"]},
        ],
    }
    hits = {
        "q1": ["a", "bad1"],                              # excluded at rank 2 (counts in top 10)
        "q2": ["b"] + [f"p{i}" for i in range(10)] + ["bad2"],  # excluded at rank 12 (outside top 10)
        "q3": ["c"],                                      # excluded absent
    }
    in_room = {"a", "b", "c", "bad1", "bad2", "bad3"}
    r = E.score(qs, hits, in_room)
    rows = {row["id"]: row for row in r["rows"]}
    assert rows["e1"]["excluded_rank"] == 2 and rows["e1"]["excluded_hits"] == ["bad1"]
    assert rows["e2"]["excluded_rank"] == 12 and rows["e2"]["excluded_hits"] == []
    assert rows["e3"]["excluded_rank"] is None and rows["e3"]["excluded_hits"] == []
    assert r["overall"]["excluded@10"] == round(1 / 3, 4)
    md = E.markdown({"room": "R", "mode": "index", "depth": 50, "index_input": "h", "sets": [r]})
    assert "excluded@10" in md and "Excluded in top 10:" in md and "bad1" in md


def test_the_markdown_lists_misses_and_skips():
    qs = _set(("four", "identifier", ["e"]), ("five", "natural", ["ghost"]))
    rep = {"room": "R", "mode": "room-box", "depth": 5, "index_input": "h",
           "sets": [E.score(qs, {"four": ["z"]}, {"e"})]}
    md = E.markdown(rep)
    assert "| all | 2 | 1 |" in md and "Not found at all:" in md and "'four'" in md
    assert "Skipped" in md and "'five'" in md


def test_a_room_built_without_search_or_not_built_is_refused(tmp_path):
    with pytest.raises(E.EvalError, match="not a built room"):
        E.read_lock(tmp_path)
    (tmp_path / "room.lock.json").write_text(json.dumps({"files": {}}))
    with pytest.raises(E.EvalError, match="without corpus search"):
        E.read_lock(tmp_path)


def test_room_slugs_reads_record_pages_from_the_lock():
    lock = {"files": {"index.html": "x", "a/index.html": "x", "a/pages.json": "x", "b/index.html": "x",
                      "pagefind/x/index.html": "x"}}
    assert E.room_slugs(lock) == {"a", "b"}


# --- a tiny real index, in a browser --------------------------------------------------------


@pytest.fixture(scope="module")
def room(tmp_path_factory):
    pytest.importorskip("playwright.sync_api")
    try:
        S.binary()
    except S.SearchError as exc:
        pytest.skip(str(exc))
    out = tmp_path_factory.mktemp("eval-room")
    B.write(B.render(parse(_manifest()), engine=G.ENGINE, pack=_pack(), mount="/reading-room/"), out)
    return out


@pytest.fixture()
def qfile(tmp_path):
    p = tmp_path / "q.yaml"
    p.write_text(yaml.safe_dump(_set(
        (WORD, "phrase", ["camera-contract", "big-report"]),
        (ONLY, "phrase", ["data-dump"]),
        ("zzzznothingmatches", "out_of_scope", []),
        (WORD, "natural", ["not-a-record-in-this-room"]),
    )))
    return p


@pytest.mark.browser
def test_a_run_against_a_real_index_ranks_the_expected_records(room, qfile):
    rep = E.run(room, [qfile], depth=50)
    rows = {r["id"]: r for r in rep["sets"][0]["rows"]}
    assert rows["q1"]["best_rank"] in (1, 2) and all(rows["q1"]["ranks"].values())
    assert rows["q2"]["best_rank"] == 1
    assert rows["q3"]["results"] == 0
    assert rows["q4"]["not_indexed"] == ["not-a-record-in-this-room"] and not rows["q4"]["scored"]
    assert rep["sets"][0]["overall"]["hit@10"] == 1.0


@pytest.mark.browser
def test_two_runs_give_the_same_report_and_bare_mode_runs(room, qfile):
    assert E.run(room, [qfile], depth=50) == E.run(room, [qfile], depth=50)
    bare = E.run(room, [qfile], depth=50, box=True)
    assert bare["mode"] == "room-box" and bare["sets"][0]["overall"]["scored"] == 2


@pytest.mark.browser
def test_the_cli_writes_json_and_markdown(room, qfile, tmp_path, capsys):
    j, m = tmp_path / "r.json", tmp_path / "r.md"
    assert E.main(["run", "--room", str(room), "--queries", str(qfile), "--json", str(j), "--md", str(m)]) == 0
    assert json.loads(j.read_text())["sets"][0]["name"] == "t"
    assert "| all |" in m.read_text() and "| all |" in capsys.readouterr().out


def test_the_cli_exits_2_on_a_bad_room(tmp_path, qfile, capsys):
    assert E.main(["run", "--room", str(tmp_path), "--queries", str(qfile)]) == 2
    assert "not a built room" in capsys.readouterr().err


@pytest.mark.browser
def test_eval_excluded_against_a_real_generous_room(tmp_path):
    pytest.importorskip("playwright.sync_api")
    try:
        S.binary()
    except S.SearchError as exc:
        pytest.skip(str(exc))
    import copy
    m = _manifest()
    base_doc = copy.deepcopy(m["documents"][0])
    m["documents"] = [
        dict(copy.deepcopy(base_doc), slug="tight-card", title="Camera Contract",
             summary="Camera contract record.", pages=[{"n": 1, "text": "Intro.", "provenance": "ocr"}]),
        dict(copy.deepcopy(base_doc), slug="tight-passage", title="Routine Memo",
             citation="Routine Memo (2026).", summary="Ordinary notes.",
             pages=[{"n": i, "text": f"Page {i} camera and contract together." if i == 8 else f"Page {i} filler.",
                     "provenance": "ocr"} for i in range(1, 41)]),
        dict(copy.deepcopy(base_doc), slug="loose-far", title="Long Scan",
             citation="Long Scan (2026).", summary="Unrelated title.",
             pages=[{"n": i,
                     "text": (f"Page {i} camera only." if i == 3 else
                              f"Page {i} contract only." if i == 38 else
                              f"Page {i} padding text."),
                     "provenance": "ocr"} for i in range(1, 41)]),
    ]
    pack = _pack()
    pack["search_generous"] = {"min_strict": 2}
    room_dir = tmp_path / "room"
    B.write(B.render(parse(m), engine=G.ENGINE, pack=pack, mount="/reading-room/"), room_dir)
    qs = tmp_path / "q.yaml"
    qs.write_text(yaml.safe_dump({
        "name": "precision",
        "queries": [{
            "id": "p1",
            "query": "camera contract",
            "type": "precision",
            "expected": ["tight-card", "tight-passage"],
            "excluded": ["loose-far"],
        }],
    }), encoding="utf-8")
    rep = E.run(room_dir, [qs], depth=50)
    row = rep["sets"][0]["rows"][0]
    assert {k for k, v in row["ranks"].items() if v and v <= 2} == {"tight-card", "tight-passage"}
    assert row["excluded_rank"] == 3
