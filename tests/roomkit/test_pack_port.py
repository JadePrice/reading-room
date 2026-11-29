"""`roomkit pack port`: what porting one pack's options to another takes (pack_port.py)."""

from __future__ import annotations

import json

from roomkit import cli
from roomkit import pack_port as PP


def _pack(tmp_path, name, features=None, layout=None):
    d = tmp_path / name
    d.mkdir()
    (d / "pack.json").write_text(json.dumps({"features": features or {}, "layout": layout or {}}))
    return d


def _doc(slug, **more):
    return {"slug": slug, "title": slug, "index": more.pop("index", {}), **more}


def test_an_option_is_ready_when_the_targets_export_has_what_it_reads(tmp_path):
    src = _pack(tmp_path, "a", layout={"thumbs": "all", "newest": 8})
    dst = _pack(tmp_path, "b")
    src_m = {"documents": [_doc(f"s{i}", date="2026-01-01", index={"thumb": {"x": 1}}) for i in range(100)]}
    dst_m = {"documents": [_doc("t1", date="2026-01-01", index={"thumb": {"x": 1}}), _doc("t2")]}
    rep = PP.compare(src, dst, src_m, dst_m)
    by = {r["option"]: r for r in rep["options"]}
    assert by["layout.thumbs"]["status"] == "ready"
    assert by["layout.thumbs"]["needs"] == [{"what": "record index.thumb", "target_has": 1, "target_of": 2,
                                             "source_has": 100}]
    # 8 of 100 is under one record of 2; the hint never suggests a list shorter than MIN_LIST
    assert by["layout.newest"]["hint"] == f"8 of 100 on the source; at 2 records about {PP.MIN_LIST}"


def test_an_option_whose_data_the_target_lacks_needs_data_and_a_block_counts_once(tmp_path):
    src = _pack(tmp_path, "a", features={"topics": True}, layout={"added": 5})
    dst = _pack(tmp_path, "b")
    rep = PP.compare(src, dst, {"topics": [{"slug": "x"}], "documents": [_doc("s", index={"added": "2026-01-01"})]},
                     {"documents": [_doc("t")]})
    by = {r["option"]: r for r in rep["options"]}
    assert by["features.topics"]["status"] == "needs data"
    assert by["features.topics"]["needs"][0] == {"what": "manifest `topics` block", "target_has": 0,
                                                 "target_of": 1, "source_has": 1}
    assert by["layout.added"]["status"] == "needs data"


def test_options_the_target_already_matches_or_the_source_leaves_off_are_not_listed(tmp_path):
    src = _pack(tmp_path, "a", features={"sitemaps": True, "csp": False}, layout={"page_size": 0})
    dst = _pack(tmp_path, "b", features={"sitemaps": True})
    assert PP.compare(src, dst)["options"] == []


def test_a_look_is_listed_apart_and_an_option_waits_for_the_one_it_needs(tmp_path):
    src = _pack(tmp_path, "a", layout={"style": "rows", "gallery": True})
    dst = _pack(tmp_path, "b", layout={"style": "cards"})
    by = {r["option"]: r for r in PP.compare(src, dst)["options"]}
    assert by["layout.style"]["status"] == "look"
    assert by["layout.gallery"]["status"] == "needs option"
    assert by["layout.gallery"]["requires"] == ['layout.style "rows" (target: "cards")']


def test_a_pager_over_fewer_records_than_a_page_says_so(tmp_path):
    src = _pack(tmp_path, "a", layout={"page_size": 50})
    dst = _pack(tmp_path, "b")
    rep = PP.compare(src, dst, {"documents": [_doc(f"s{i}") for i in range(200)]},
                     {"documents": [_doc(f"t{i}") for i in range(20)]})
    assert rep["options"][0]["hint"] == "20 records fit on one page of 50: no pager at this size"


def test_without_manifests_the_data_is_not_counted(tmp_path):
    src = _pack(tmp_path, "a", layout={"thumbs": "all"})
    rep = PP.compare(src, _pack(tmp_path, "b"))
    assert rep["options"][0]["status"] == "unknown"
    assert "no manifests: data not counted" in PP.text(rep)


def test_record_fields_only_the_source_fills_are_listed_as_exporter_work(tmp_path):
    src, dst = _pack(tmp_path, "a"), _pack(tmp_path, "b")
    rep = PP.compare(src, dst, {"documents": [_doc("s", citations={"mla": "x"}, citation="y", summary="z")]},
                     {"documents": [_doc("t", citation="y", summary="z")]})
    assert rep["exporter_fields"] == [{"field": "citations", "source_has": 1, "source_of": 1,
                                       "target_has": 0, "target_of": 1}]


def test_every_option_named_in_needs_is_one_the_schema_has():
    # a renamed or removed option must not leave a stale row here
    assert set(PP.NEEDS) | set(PP.LOOK) | set(PP.REQUIRES) <= set(PP._schema_options())


def test_the_cli_prints_the_checklist_and_writes_nothing(tmp_path, capsys):
    src = _pack(tmp_path, "a", layout={"finder": "compact"})
    dst = _pack(tmp_path, "b")
    before = (dst / "pack.json").read_bytes()
    assert cli.main(["pack", "port", "--from", str(src), "--to", str(dst)]) == 0
    out = capsys.readouterr().out
    assert '[ ] layout.finder: "compact" (target: null)' in out
    assert (dst / "pack.json").read_bytes() == before
    assert cli.main(["pack", "port", "--from", str(tmp_path / "nope"), "--to", str(dst)]) == 2
