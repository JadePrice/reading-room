"""Generous search (pack search_generous): the vocabulary the room ships, the tiers the finder
falls back through, and the notice it shows (templates/room/room-search-tiers.js,
room-search.js, search.py).

The pure parts (edit distance, filler words, coordination ranking, the tier flow over a fake
index) run in Node and skip without it. The browser tests build a tiny real Pagefind room and
need the pinned binary and Playwright Chromium; they skip without them.
"""

from __future__ import annotations

import copy
import functools
import json
import re
import shutil
import subprocess
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from roomkit import build as B
from roomkit import pack as K
from roomkit import room as R
from roomkit import search as S
from roomkit.manifest import parse
from tests.roomkit import test_golden as G
from tests.roomkit.test_search import ONLY, WORD, _manifest, _open, _pack, _type, pagefind  # noqa: F401

TIERS = Path(R.__file__).parent / "templates" / "room" / "room-search-tiers.js"
NODE = shutil.which("node")


def _gmanifest() -> dict:
    """The search tests' manifest plus a filler word ("show") that one record holds. Pagefind
    ignores a query word the index has never seen, so a filler only blocks a strict search when
    it is a word of the room."""
    m = _manifest()
    next(d for d in m["documents"] if d["slug"] == "memo-text")["summary"] = "Show notes memo."
    return m


def _gpack(value=True) -> dict:
    p = _pack()
    p["search_generous"] = value
    return p


# --- the switch -----------------------------------------------------------------------------


def test_generous_is_off_unless_the_pack_says_so_and_corpus_search_is_on():
    assert S.generous(_pack()) == 0
    assert S.generous(_gpack(False)) == 0
    assert S.generous(_gpack(True)) == S.DEFAULT_MIN_STRICT == 5
    assert S.generous(_gpack({"min_strict": 2})) == 2
    off = _gpack()
    off["features"][S.FEATURE] = False
    assert S.generous(off) == 0  # nothing to be generous about without the index


@pytest.mark.parametrize("ok", [True, False, {"min_strict": 1}, {"min_strict": 50}, {}])
def test_the_schema_takes_a_flag_or_a_min_strict(ok):
    assert not [x for x in K.validate(_gpack(ok)) if "search_generous" in x]


@pytest.mark.parametrize("bad", ["yes", 1, {"min_strict": 0}, {"min_strict": 51}, {"min_strict": "5"}, {"loose": 1}])
def test_the_schema_refuses_anything_else(bad):
    assert any("search_generous" in x for x in K.validate(_gpack(bad))), bad


def _render(pack, **kw):
    return B.render(parse(_manifest()), engine=G.ENGINE, pack=pack, indexer=S.stand_in, mount="/rr/", **kw)


def test_on_ships_the_tiers_the_vocabulary_and_the_attributes_and_records_them_in_the_lock():
    files = _render(_gpack({"min_strict": 3}))
    index = files["index.html"].decode()
    vocab = B.published(files, S.VOCAB)
    assert re.fullmatch(r"assets/search-vocab\.[0-9a-f]{12}\.json", vocab)
    assert f'data-room-generous="3" data-room-vocab="/rr/{vocab}"' in index
    tiers = B.published(files, "assets/room-search-tiers.js")
    assert re.fullmatch(r"assets/room-search-tiers\.[0-9a-f]{12}\.js", tiers)
    # The tiers load before the finder, which looks for them when it starts.
    assert index.index(f'src="/rr/{tiers}"') < index.index(f'src="/rr/{B.published(files, "assets/room-search.js")}"')
    assert R.SEARCH_GENEROUS_CSS in files[B.published(files, "assets/room.css")].decode()
    lock = json.loads(files[B.LOCK])
    assert vocab in lock["files"] and tiers in lock["files"]
    assert lock["assets"][S.VOCAB] == vocab


def test_off_ships_none_of_it_and_the_page_is_what_it_was():
    files = _render(_pack())
    assert not [p for p in files if "search-vocab" in p or "room-search-tiers" in p]
    index = files["index.html"].decode()
    assert "data-room-generous" not in index and "data-room-vocab" not in index
    assert R.SEARCH_GENEROUS_CSS not in files[B.published(files, "assets/room.css")].decode()


def test_the_tiers_script_reaches_nothing_itself_stores_nothing_and_logs_nothing():
    """It is pure logic over functions the finder hands it: no request, no storage, no beacon."""
    js = R.ROOM_SEARCH_TIERS_JS
    assert not re.search(r"console\.|document\.|navigator\.", js)
    assert not re.search(r"fetch\(|XMLHttpRequest|sendBeacon|WebSocket|localStorage|import\(", js)


def test_the_generous_css_paints_with_tokens_only():
    css = re.sub(r"/\*.*?\*/", "", R.SEARCH_GENEROUS_CSS, flags=re.DOTALL)
    assert all(sel.startswith("#room-content") for sel in re.findall(r"(?:^|})\s*([^{}@]+)\{", css))
    assert re.findall(r"#[0-9a-fA-F]{3,8}\b|\brgb\(|\boklch\(", css) == []


def test_the_notice_and_the_tiers_use_plain_american_english_with_no_em_dash():
    for text in (R.ROOM_SEARCH_TIERS_JS, R.SEARCH_GENEROUS_CSS):
        assert "—" not in text and "–" not in text


# --- the vocabulary ---------------------------------------------------------------------------


def _rec(**kw) -> dict:
    base = {"slug": "x", "title": "", "summary": "", "citation": "", "agency": "", "group": "", "notes": "",
            "facets": {}, "multi": {}, "pages": [], "text": ""}
    return base | kw


def test_vocabulary_holds_whole_alphabetic_words_only():
    assert S._words("Flock-Safety PO 17864, p045321 wi-doa 9 Captain's Ünïcode abc1 ab") == \
        {"flock", "safety", "doa", "captain", "ünïcode"}


def test_record_fields_come_first_and_body_words_need_two_records():
    recs = [_rec(slug="a", title="Flock Contract", agency="County Sheriff", text="zephyrine quillwort zephyrine"),
            _rec(slug="b", title="Other", pages=[{"n": 1, "anchor": "", "text": "zephyrine"}], multi={"vendor": ["Axon"]})]
    got = dict(S.vocab_terms(recs))
    assert {"flock", "contract", "county", "sheriff", "other", "axon"} <= set(got)  # fields: any count
    assert got["zephyrine"] == 2 and "quillwort" not in got  # one record only, body text
    ordered = S.vocab_terms(recs)
    assert [n for _, n in ordered] == sorted((n for _, n in ordered), reverse=True)
    assert ordered == S.vocab_terms(recs)  # stable


def test_the_size_cap_keeps_fields_first_then_the_most_frequent_body_words():
    recs = [_rec(slug=f"r{i}", title=f"alpha{chr(97 + i % 3)}{'q' * (i % 5)} common",
                 text=" ".join(["shared", "twice"] if i < 2 else [])) for i in range(30)]
    recs += [_rec(slug="m1", title="Fieldword Another"), _rec(slug="m2", text="body", pages=[])]
    full = S.vocab_terms(recs, max_terms=1000)
    capped = S.vocab_terms(recs, max_terms=4)
    assert len(capped) == 4 and len(full) > 4
    assert set(capped) <= set(full)
    # Fields beat body text under the cap: "shared" and "twice" (body, 2 records) lose to field words.
    assert "shared" not in dict(capped) and "common" in dict(capped)
    assert len(S.vocab_terms(recs, max_terms=1)) == 1


def test_the_shipped_vocabulary_is_capped_at_the_constant(monkeypatch):
    data = _manifest()
    docs = {d["slug"]: d for d in data["documents"]}
    docs["camera-contract"]["pages"][0]["text"] = " ".join(f"word{chr(97 + i // 26)}{chr(97 + i % 26)}x" for i in range(900))
    docs["big-report"]["pages"][0]["text"] = docs["camera-contract"]["pages"][0]["text"]
    m = parse(data)
    monkeypatch.setattr(S, "VOCAB_MAX_TERMS", 40)
    v = json.loads(S.vocab_json(m, "/rr/", 40))
    assert len(v["terms"]) == len(v["freq"]) == 40
    assert S.VOCAB_MAX_TERMS == 40 and len(json.loads(S.vocab_json(m, "/rr/", S.VOCAB_MAX_TERMS))["terms"]) == 40


def test_the_vocabulary_file_carries_the_civic_table_and_parallel_arrays():
    v = json.loads(S.vocab_json(parse(_manifest()), "/rr/"))
    assert v["v"] == 1 and len(v["terms"]) == len(v["freq"]) and v["civic"] == S.CIVIC_ACRONYM_SYNONYMS
    assert WORD in v["terms"] and "contract" in v["terms"]
    assert ONLY not in v["terms"]  # a word in one record's search_text only


def test_no_social_security_number_or_digit_token_can_reach_the_vocabulary():
    data = _manifest()
    docs = {d["slug"]: d for d in data["documents"]}
    docs["data-dump"]["search_text"] = f"{ONLY} SSAN: 123-45-6789 and 987 65 4321 born 1939; file 105-3458; {ONLY}"
    docs["camera-contract"]["pages"][0]["text"] = "Social Security No.:987-65-4321. Master agreement"
    docs["camera-contract"]["title"] = "Contract 123-45-6789 P045321"
    m = parse(data)
    raw = S.vocab_json(m, "/rr/")
    v = json.loads(raw)
    assert v["terms"] and not [t for t in v["terms"] if re.search(r"\d", t)]
    for needle in ("123", "6789", "4321", "987", "105", "3458", "p045321", "redacted"):
        assert needle not in " ".join(v["terms"]).lower(), needle
    # The same through a whole build, in the file that ships.
    files = B.render(m, engine=G.ENGINE, pack=_gpack(), indexer=S.stand_in)
    shipped = json.loads(files[B.published(files, S.VOCAB)])
    assert shipped == v and not [t for t in shipped["terms"] if re.search(r"\d", t)]


# --- the tiers, in Node -----------------------------------------------------------------------


def _js(expr: str):
    """Evaluate a JS expression against the tiers module; its (awaited) value as JSON."""
    if not NODE:
        pytest.skip("node is not installed")
    code = (f"const T=require({json.dumps(str(TIERS))});"
            f"Promise.resolve((async()=>({expr}))()).then(v=>console.log(JSON.stringify(v)),e=>{{console.error(e);process.exit(1)}})")
    out = subprocess.run([NODE, "-e", code], capture_output=True, text=True, check=False, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_edit_distance_counts_a_swap_as_one_edit():
    assert _js('[T.distance("flock","flock"),T.distance("flock","flcok"),T.distance("flock","flok"),'
               'T.distance("health","helth"),T.distance("abc","xyz"),T.distance("","abc"),T.distance("ca","abc")]') \
        == [0, 1, 1, 1, 3, 3, 3]


def test_the_edits_allowed_depend_on_the_word_length():
    assert _js("[3,4,7,8,12].map(T.maxEdits)") == [0, 1, 1, 2, 2]


def test_correction_follows_the_length_rule_and_prefers_the_nearer_then_the_commoner_term():
    v = '{terms:["flock","folk","agreement","surveillance","cat","health","heath"],freq:[90,50,40,30,20,10,9]}'
    got = _js(f"(()=>{{const v={v};return {{"
              'a:T.correct("flok",v),b:T.correct("agrement",v),c:T.correct("survelance",v),d:T.correct("cta",v),'
              'e:T.correct("flock",v),f:T.correct("zzzzzzzz",v),g:T.correct("helth",v),h:T.correct("xyzzy",v)}})()')
    assert got == {"a": "flock",           # 4 letters: 1 edit; flock and folk both 1 away (swap): the commoner
                   "b": "agreement",       # 8 letters
                   "c": "surveillance",    # 10 letters, 2 edits
                   "d": None,              # under 4 letters: never corrected
                   "e": None,              # a word the vocabulary holds is not wrong
                   "f": None,              # nothing near
                   "g": "health",          # 1 edit; heath is 1 edit too, health is the commoner
                   "h": None}
    assert _js('T.correct("abcd",{terms:["abxx"],freq:[1]})') is None  # 2 edits is too far for 4 letters


def test_a_two_edit_word_of_eight_letters_is_corrected_and_one_of_seven_is_not():
    assert _js('[T.correct("survelance",{terms:["surveillance"],freq:[1]}),'
               'T.correct("recrods",{terms:["records"],freq:[1]}),T.correct("rcords",{terms:["records"],freq:[1]})]') \
        == ["surveillance", "records", "records"]
    assert _js('T.correct("contrcat",{terms:["contract"],freq:[1]})') == "contract"
    assert _js('T.correct("contrxxt",{terms:["contract"],freq:[1]})') == "contract"  # 8 letters, 2 edits
    assert _js('T.correct("agrxxnt",{terms:["agreement"],freq:[1]})') is None  # 7 letters, 3 edits away


def test_filler_words_go_and_civic_nouns_stay():
    assert _js('T.stripFiller(["how","much","did","the","city","pay","for","flock"])') == ["city", "pay", "flock"]
    assert _js('T.stripFiller(["show","me","the","police","emails","about","clearview"])') \
        == ["police", "emails", "clearview"]
    # Nothing but filler: keep it, there is nothing better to search.
    assert _js('T.stripFiller(["what","is","the"])') == ["what", "is", "the"]
    civic = ["city", "state", "county", "police", "pay", "cost", "contract", "email", "emails", "agreement", "camera", "cameras", "flock", "report", "policy", "records", "budget", "vendor", "surveillance", "council", "sheriff", "data"]
    assert _js(f"T.FILLER.filter(w => {json.dumps(civic)}.includes(w))") == []


def test_coordination_ranks_by_words_matched_then_best_score_then_first_seen():
    got = _js('T.coordinate([[{key:"a",score:5},{key:"b",score:9},{key:"c",score:1}],'
              '[{key:"c",score:2},{key:"a",score:1}],[{key:"c",score:3},{key:"d",score:8}]]).map(x=>[x.e.key,x.words,x.best])')
    assert got == [["c", 3, 3], ["a", 2, 5], ["b", 1, 9], ["d", 1, 8]]
    # The same record twice in one word's list counts that word once.
    assert _js('T.coordinate([[{key:"a",score:1},{key:"a",score:2}],[{key:"b",score:1}]]).map(x=>[x.e.key,x.words])') \
        == [["a", 1], ["b", 1]]


FAKE = """
const IDX = {flock:["a","b","c"], contract:["a","d"], pay:[], city:["e"], health:["h1","h2"], helth:["z"],
             "automated license plate reader":["p"], "flock safety":["f"], flocks:["a"]};
const SCORE = {a:9,b:7,c:5,d:6,e:4,f:3,p:8,z:1,h1:2,h2:1};
let calls = [];
const search = async q => { calls.push(q); const ws = q.split(" "); let ids = null;
  for (const w of ws) { const s = IDX[w] || (IDX[q] && ws.length > 1 ? IDX[q] : []); ids = ids ? ids.filter(x => s.includes(x)) : s.slice(); }
  if (IDX[q]) { ids = IDX[q]; }
  return ids.map(k => ({key:k, score:SCORE[k]||0, r:k})); };
const base = (extra) => Object.assign({ minStrict: 5, hasFilters: false, strict: async () => [], search,
  exists: async w => !!(IDX[w] && IDX[w].length), vocab: async () => VOCAB, tokens: s => s.split(" ") }, extra);
const VOCAB = {terms:["flock","contract","health"], freq:[9,5,3], civic:{alpr:["automated license plate reader","flock safety"]}};
const keys = r => r.entries.map(e => e.key);
"""


def _run(words: str, extra: str = "{}") -> dict:
    return _js(f"(async()=>{{{FAKE}\ncalls=[];const r=await T.run(base(Object.assign({{words:{words}}},{extra})));"
               "return {keys: keys(r), info: r.info, calls}})()")


def test_enough_strict_hits_stop_the_search_at_tier_zero_with_no_other_search():
    got = _run('["flock"]', '{strict: async () => ["s1","s2","s3","s4","s5"].map(k=>({key:k,score:1,r:k}))}')
    assert got["keys"] == ["s1", "s2", "s3", "s4", "s5"] and got["info"]["tier"] == 0 and got["calls"] == []


def test_tier_one_drops_filler_and_runs_strict_again():
    got = _run('["how","much","flock"]', "{minStrict: 3}")
    assert got["keys"] == ["a", "b", "c"] and got["info"]["tier"] == 1 and got["info"]["shown"] == ["flock"]
    assert got["calls"] == ["flock"]


def test_tier_two_ranks_by_words_matched_and_never_above_a_strict_hit():
    got = _run('["flock","contract","pay"]', '{strict: async () => [{key:"s",score:0,r:"s"}]}')
    # s is strict and stays first; a matches flock and contract, so it leads the partial hits.
    assert got["keys"][:2] == ["s", "a"] and set(got["keys"]) == {"s", "a", "b", "c", "d"}
    assert got["keys"][2:] == ["b", "d", "c"] or got["keys"][2:] == ["d", "b", "c"] or got["keys"][2] in ("b", "d")
    assert got["info"]["tier"] == 2 and got["info"]["strict"] == 1
    # Best score among the one-word records: d (6, contract) and b (7, flock) before c (5).
    assert got["keys"][2:] == ["b", "d", "c"]


def test_a_civic_synonym_phrase_counts_as_the_word_that_asked_for_it():
    got = _run('["alpr","contract"]')
    # alpr itself finds nothing; its synonym phrases find p and f. a and d hold "contract".
    assert set(got["keys"]) == {"p", "f", "a", "d"} and got["info"]["tier"] == 2
    assert "automated license plate reader" in got["calls"] and "flock safety" in got["calls"]


def test_tier_three_corrects_a_word_with_no_hits_and_offers_the_corrected_query():
    got = _run('["flok","contract"]', "{minStrict: 2}")
    assert got["info"]["tier"] == 3 and got["info"]["corrections"] == [{"from": "flok", "to": "flock"}]
    assert got["info"]["shown"] == ["flock", "contract"]
    assert got["keys"][0] == "a"  # flock AND contract, strict again with the corrected word
    assert _js('T.respell("What is the FLOK contract?", [{from:"flok",to:"flock"}])') == "What is the flock contract?"


def test_tier_three_also_corrects_a_word_with_a_few_loose_hits_when_its_correction_finds_far_more():
    # helth finds one record; health finds two, which is not three times as many: left alone.
    got = _run('["helth"]')
    assert got["info"]["corrections"] == [] and got["keys"] == ["z"]
    # With a correction that finds many more, it is taken: its strict hits (6, enough) stand alone.
    far = ("(async()=>{" + FAKE + 'IDX.health=["h1","h2","h3","h4","h5","h6"];calls=[];'
           'const r=await T.run(base({words:["helth"]}));return {k:keys(r),c:r.info.corrections}})()')
    got = _js(far)
    assert got["c"] == [{"from": "helth", "to": "health"}] and got["k"] == ["h1", "h2", "h3", "h4", "h5", "h6"]


def test_a_word_the_vocabulary_holds_is_never_corrected_and_a_filtered_miss_is_not_a_typo():
    got = _run('["pay"]')  # in no record, but corrections only come from the vocabulary: pay has none near
    assert got["info"]["corrections"] == [] and got["keys"] == []
    got = _run('["flok"]', '{hasFilters: true, exists: async () => true, minStrict: 1}')
    assert got["info"]["corrections"] == []  # the word exists once filters are ignored


def test_max_tier_stops_the_fallback_where_asked():
    base = '["how","flok","contract"]'
    assert _run(base, "{maxTier: 0}")["keys"] == [] and _run(base, "{maxTier: 0}")["calls"] == []
    assert _run(base, "{maxTier: 1}")["info"]["tier"] == 0
    assert _run(base, "{maxTier: 2}")["info"]["tier"] == 2 and _run(base, "{maxTier: 2}")["info"]["corrections"] == []
    assert _run(base, "{maxTier: 3}")["info"]["tier"] == 3


def test_the_notice_says_what_happened_in_plain_words():
    def msg(info, text="q"):
        return _js(f"T.message({json.dumps(info)}, {json.dumps(text)})")
    assert msg({"tier": 0, "strict": 3, "shown": [], "corrections": []}) == []
    assert msg({"tier": 0, "strict": 10, "tight": 4, "loose": 6, "shown": [], "corrections": []}) == \
        ["6 more records mention these words, far apart in the text."]
    assert msg({"tier": 0, "strict": 5, "tight": 4, "loose": 1, "shown": [], "corrections": []}) == \
        ["1 more record mentions these words, far apart in the text."]
    assert msg({"tier": 0, "strict": 2, "tight": 0, "loose": 2, "shown": [], "corrections": []}) == \
        ["2 records mention these words, far apart in the text."]
    got_split = _run('["axon","body"]', '{strict: async () => ['
                     '{key:"t1",score:5,loose:false,r:"t1"},'
                     '{key:"l1",score:4,loose:true,r:"l1"},'
                     '{key:"l2",score:3,loose:true,r:"l2"}], minStrict: 2}')
    assert got_split["info"]["tier"] == 0 and got_split["info"]["tight"] == 1 and got_split["info"]["loose"] == 2
    assert msg({"tier": 1, "strict": 0, "shown": ["flock", "contract"], "corrections": []}) == \
        ["No exact matches.", " Showing close matches for: flock contract."]
    assert msg({"tier": 2, "strict": 1, "shown": ["flock", "pay"], "corrections": []}) == \
        ["Only 1 exact match, listed first.",
         " Showing records with some of: flock pay, most matching words first."]
    assert msg({"tier": 1, "strict": 2, "shown": ["a"], "corrections": []})[0] == "Only 2 exact matches, listed first."
    fuzzy = msg({"tier": 3, "strict": 0, "shown": ["flock", "contract"],
                 "corrections": [{"from": "flok", "to": "flock"}]}, "Flok contract")
    assert fuzzy[:2] == ["No exact matches.", " Showing close matches for: flock contract."]
    assert fuzzy[2:] == [" Did you mean ", {"q": "flock contract", "text": "flock contract"}, "?"]
    for part in fuzzy:
        assert "—" not in json.dumps(part, ensure_ascii=False)


# --- the finder, in a browser, over a tiny real index ----------------------------------------


@pytest.fixture(scope="module")
def groom(pagefind, tmp_path_factory):  # noqa: F811
    sync_api = pytest.importorskip("playwright.sync_api")
    root = tmp_path_factory.mktemp("generous-room")
    p = copy.deepcopy(_gpack({"min_strict": 2}))
    B.write(B.render(parse(_gmanifest()), engine=G.ENGINE, pack=p, indexer=None, mount="/reading-room/"),
            root / "reading-room")
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a: None
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch()
        except Exception as e:  # noqa: BLE001
            srv.shutdown()
            pytest.skip(f"Playwright Chromium not installed: {e}")
        yield b, base, root / "reading-room"
        b.close()
    srv.shutdown()


def _hrefs(page):
    return page.locator(".room__result-title a").evaluate_all(
        "els => els.map(a => a.getAttribute('href').split('/').filter(Boolean).pop())")


def _search(page, text, wait=1):
    _type(page, text)
    page.wait_for_function(f"() => document.querySelectorAll('.room__result').length >= {wait}")
    page.wait_for_timeout(200)  # the run after the last key has landed


def test_tier_zero_is_the_strict_search_and_shows_no_notice(groom):
    b, base, _ = groom
    page, requests = _open(b, base)
    _search(page, WORD, 2)
    assert sorted(_hrefs(page)) == ["big-report", "camera-contract"]
    assert page.locator("[data-room-notice]").count() == 0
    assert page.get_by_role("status").inner_text() == "2 of 5 records match"
    # Everything came from the room: its index and, if needed, its vocabulary. No other host.
    assert all(u.startswith(base) for u in requests), [u for u in requests if not u.startswith(base)]
    assert not any("search-vocab" in u for u in requests)  # not even fetched until a search needs it
    page.close()


def test_tier_one_drops_filler_and_says_so(groom):
    b, base, _ = groom
    page, _ = _open(b, base)
    _search(page, f"show {WORD}", 2)
    assert sorted(_hrefs(page)) == ["big-report", "camera-contract"]
    note = page.locator("[data-room-notice]")
    assert note.inner_text() == f"No exact matches. Showing close matches for: {WORD}."
    page.close()


def test_tier_two_lists_records_with_some_of_the_words_most_matching_first(groom):
    b, base, _ = groom
    page, _ = _open(b, base)
    _search(page, f"{WORD} {ONLY}", 3)
    assert sorted(_hrefs(page)) == ["big-report", "camera-contract", "data-dump"]
    assert page.locator("[data-room-notice]").inner_text() == \
        f"No exact matches. Showing records with some of: {WORD} {ONLY}, most matching words first."
    page.close()


def test_tier_three_corrects_a_typo_and_offers_the_corrected_search(groom):
    b, base, _ = groom
    page, requests = _open(b, base)
    typo = WORD[:6] + WORD[7] + WORD[6] + WORD[8:]  # a swapped pair of letters
    assert typo != WORD
    _search(page, typo, 2)
    assert sorted(_hrefs(page)) == ["big-report", "camera-contract"]
    note = page.locator("[data-room-notice]")
    assert note.inner_text() == (f"No exact matches. Showing close matches for: {WORD}. Did you mean {WORD}?")
    assert any("search-vocab" in u for u in requests) and all(u.startswith(base) for u in requests)
    link = note.get_by_role("link", name=WORD)
    assert link.get_attribute("href") == f"?q={WORD}"
    link.click()
    page.wait_for_function("() => !document.querySelector('[data-room-notice]')")
    assert page.get_by_role("combobox", name="Search records").input_value() == WORD
    assert sorted(_hrefs(page)) == ["big-report", "camera-contract"]
    page.close()


def test_the_notice_sits_in_the_live_region_and_is_plain_text_and_a_link(groom):
    b, base, _ = groom
    page, _ = _open(b, base)
    typo = WORD[:6] + WORD[7] + WORD[6] + WORD[8:]
    _search(page, typo, 2)
    status = page.get_by_role("status")
    assert status.get_attribute("aria-live") == "polite"
    assert status.locator("[data-room-notice]").count() == 1  # announced with the count
    text = status.inner_text()
    assert "—" not in text and text.startswith("2 of 5 records match")
    # Legible: the notice takes the page's ink on its surface, 95% of body size or more.
    size = page.locator("[data-room-notice]").evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
    assert size >= 14
    page.close()


def test_a_new_search_clears_the_notice(groom):
    b, base, _ = groom
    page, _ = _open(b, base)
    _search(page, f"show {WORD}", 2)
    assert page.locator("[data-room-notice]").count() == 1
    q = page.get_by_role("combobox", name="Search records")
    q.fill("")
    page.wait_for_function("() => !document.querySelector('[data-room-notice]')")
    page.close()


def test_the_eval_hooks_report_the_tier_and_stop_where_asked(groom):
    b, base, _ = groom
    page, _ = _open(b, base)
    got = page.evaluate("""async () => ({
      full: await window.roomSearchSlugs("show zephyrine quillwort"),
      strict: await window.roomSearchSlugs("show zephyrine quillwort", {maxTier: 0}),
      one: await window.roomSearchSlugs("show zephyrine", {maxTier: 1}),
      urls: await window.roomSearchHits("zephyrine")})""")
    assert got["strict"] == {"slugs": [], "tier": 0, "strict": 0}
    assert got["one"]["tier"] == 1 and sorted(got["one"]["slugs"]) == ["big-report", "camera-contract"]
    assert got["full"]["tier"] == 2 and set(got["full"]["slugs"]) == {"big-report", "camera-contract", "data-dump"}
    assert sorted(u.rstrip("/").split("/")[-1] for u in got["urls"]) == ["big-report", "camera-contract"]
    page.close()


def test_the_eval_scores_a_generous_room_by_tier(groom, tmp_path):
    from roomkit.evals import search_eval as E
    _, _, room = groom
    qs = tmp_path / "q.yaml"
    qs.write_text("name: g\nqueries:\n"
                  f"  - {{id: a, query: {WORD}, type: strict, expected: [big-report]}}\n"
                  f"  - {{id: b, query: 'show {WORD}', type: filler, expected: [big-report]}}\n"
                  f"  - {{id: c, query: '{WORD} {ONLY}', type: partial, expected: [data-dump]}}\n", encoding="utf-8")
    full = E.run(room, [qs])["sets"][0]
    assert {r["id"]: r["tier"] for r in full["rows"]} == {"a": 0, "b": 1, "c": 2}
    assert set(full["by_tier"]) == {"tier 0", "tier 1", "tier 2"} and full["overall"]["hit@10"] == 1.0
    cut = E.run(room, [qs], max_tier=0)["sets"][0]
    assert cut["overall"]["hit@10"] == pytest.approx(1 / 3, abs=1e-3) and cut["overall"]["no_result"] == pytest.approx(2 / 3, abs=1e-3)


def test_multiword_strict_splits_tight_before_loose_and_counts_them_apart(groom, tmp_path):
    b, _, _ = groom
    m = _manifest()
    base_doc = copy.deepcopy(m["documents"][0])
    m["documents"] = [
        dict(copy.deepcopy(base_doc), slug="tight-card", title="Camera Contract Overview",
             summary="County camera contract summary.", pages=[{"n": 1, "text": "Intro.", "provenance": "ocr"}]),
        dict(copy.deepcopy(base_doc), slug="tight-passage", title="Annual Policy Review",
             citation="Annual Policy Review (2026).", summary="Routine operational review.",
             pages=[{"n": i, "text": f"Page {i} camera and contract terms together." if i == 10 else f"Page {i} routine notes.",
                     "provenance": "ocr"} for i in range(1, 41)]),
        dict(copy.deepcopy(base_doc), slug="loose-far", title="Long Archival Scan",
             citation="Long Archival Scan (2026).", summary="Miscellaneous correspondence.",
             pages=[{"n": i,
                     "text": (f"Page {i} mentions camera." if i == 3 else
                              f"Page {i} mentions contract." if i == 38 else
                              f"Page {i} unrelated filler words."),
                     "provenance": "ocr"} for i in range(1, 41)]),
    ]
    root = tmp_path / "split-room"
    p = copy.deepcopy(_gpack({"min_strict": 2}))
    B.write(B.render(parse(m), engine=G.ENGINE, pack=p, indexer=None, mount="/reading-room/"), root / "reading-room")
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a: None
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        page, _ = _open(b, base)
        _search(page, "camera contract", 3)
        slugs = _hrefs(page)
        assert set(slugs[:2]) == {"tight-card", "tight-passage"} and slugs[2] == "loose-far"
        tight_dom = page.locator(".room__result:not([data-room-loose]) .room__result-title a").evaluate_all(
            "els => els.map(a => a.getAttribute('href').split('/').filter(Boolean).pop())")
        loose_dom = page.locator(".room__result[data-room-loose] .room__result-title a").evaluate_all(
            "els => els.map(a => a.getAttribute('href').split('/').filter(Boolean).pop())")
        assert set(tight_dom) == {"tight-card", "tight-passage"}
        assert loose_dom == ["loose-far"]
        status_text = page.get_by_role("status").inner_text()
        assert status_text.startswith("2 of 3 records match")
        assert page.locator("[data-room-notice]").inner_text() == "1 more record mentions these words, far apart in the text."
        assert "—" not in status_text
        detail = page.evaluate('() => window.roomSearchSlugs("camera contract", {detail: true})')
        assert detail["tier"] == 0 and detail["tight"] == 2 and detail["loose"] == 1
        assert detail["slugs"][-1] == "loose-far"
        page.close()
    finally:
        srv.shutdown()
