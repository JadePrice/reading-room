"""The shared reader engine, driven in real Chromium against a local site.

The reader shipped for three months with no test at all, and the one saved
browser check (the 2026-09-27 audit's keyboard pass) read the "/ 22" page
total before and after pressing Next, so it passed whether or not the page
moved. Every navigation assertion here reads the page that is actually shown.

Skipped, loudly, when Playwright's Chromium is not installed.
"""

from __future__ import annotations

import json

import pytest

from tests.reading_room_reader.conftest import PASSAGE, axe_source, page_html

sync_api = pytest.importorskip("playwright.sync_api")
pytest.importorskip("fitz")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch()
        except Exception as e:  # noqa: BLE001 — any launch failure is "no browser"
            pytest.skip(f"Playwright Chromium not installed: {e}")
        yield b
        b.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context(viewport={"width": 1024, "height": 900})
    pg = ctx.new_page()
    # Since 0.9.0 a wide viewport opens in the two-page spread. These tests
    # page one leaf at a time, so they start as a visitor who chose single
    # view; the default itself is tested below (test_view_*).
    pg.add_init_script(
        "try { if (!localStorage.getItem('rrReaderView')) localStorage.setItem('rrReaderView', 'single'); } catch (e) {}"
    )
    pg.set_default_timeout(15000)
    yield pg
    ctx.close()


def status(page) -> str:
    return page.locator(".rr-reader [data-reader-status]").inner_text()


def wait_status(page, text: str) -> None:
    page.wait_for_function(
        "t => { const s = document.querySelector('.rr-reader [data-reader-status]');"
        " return !!s && s.textContent.indexOf(t) !== -1; }",
        arg=text,
    )


def open_pdf(page, reader_site, name="pdf", file="text.pdf", ready="Page 1 of 3.", fragment="", **kw):
    page.goto(reader_site.page(name, page_html(file, "pdf", **kw)) + fragment)
    wait_status(page, ready)


def open_panel(page, name="Search in document"):
    """The drawer that holds search and chapters; it starts closed (0.14.0)."""
    page.get_by_role("button", name=name, exact=True).click()


# ---- rendering and navigation -------------------------------------------------

def test_pdf_renders_with_a_text_layer(page, reader_site):
    open_pdf(page, reader_site)
    assert page.locator(".rr-reader__canvas").count() == 1
    page.wait_for_function("document.querySelectorAll('.rr-reader__textlayer span').length > 0")
    assert "camera contract" in page.locator(".rr-reader__textlayer").inner_text().lower()


def test_next_button_actually_changes_the_page(page, reader_site):
    open_pdf(page, reader_site)
    page.get_by_role("button", name="Next page").click()
    wait_status(page, "Page 2 of 3.")
    assert page.locator("input.rr-reader__page-input").input_value() == "2"


def test_hash_deep_link_opens_that_page(page, reader_site):
    page.goto(reader_site.page("deep", page_html("text.pdf", "pdf")) + "#page-3")
    wait_status(page, "Page 3 of 3.")


def test_keyboard_only_paging(page, reader_site):
    open_pdf(page, reader_site)
    page.locator(".rr-reader__stage").focus()
    page.keyboard.press("ArrowRight")
    wait_status(page, "Page 2 of 3.")
    page.keyboard.press("ArrowLeft")
    wait_status(page, "Page 1 of 3.")


def _drag(page, x0, y0, x1, y1):
    page.mouse.move(x0, y0)
    page.mouse.down()
    page.mouse.move(x1, y1, steps=12)
    page.mouse.up()
    return page.evaluate("() => String(getSelection())")


def _text_ready(page, reader_site):
    open_pdf(page, reader_site)
    page.wait_for_function("document.querySelector('.rr-reader__textlayer-end')")
    return page.locator(".rr-reader__pagebox").first.bounding_box()


def _line(page, needle):
    return page.evaluate(
        """n => { const s = [...document.querySelectorAll('.rr-reader__textlayer span')]
               .find(e => e.textContent.indexOf(n) !== -1);
               const b = s.getBoundingClientRect();
               return {x: b.left, y: b.top + b.height / 2, r: b.right}; }""", needle)


def test_a_drag_selects_text_across_lines(page, reader_site):
    """0.12.0: text on a born-digital page can be selected (and so copied or read aloud)."""
    _text_ready(page, reader_site)
    a, b = _line(page, "camera contract"), _line(page, "retention")
    got = _drag(page, a["x"] + 1, a["y"], b["r"] - 1, b["y"])
    assert "camera contract" in got and "retention" in got, repr(got)


def test_a_drag_that_starts_in_the_margin_still_selects(page, reader_site):
    box = _text_ready(page, reader_site)
    a, b = _line(page, "camera contract"), _line(page, "retention")
    got = _drag(page, box["x"] + 4, a["y"], b["r"] - 1, b["y"])
    assert "retention" in got, repr(got)


def test_a_drag_that_ends_in_blank_space_keeps_what_was_crossed(page, reader_site):
    box = _text_ready(page, reader_site)
    a = _line(page, "camera contract")
    got = _drag(page, a["x"] + 1, a["y"], box["x"] + box["width"] * 0.6, box["y"] + box["height"] * 0.6)
    assert "camera contract" in got, repr(got)
    # The block behind the spans is back at rest once the button is up.
    assert page.evaluate(
        "() => !document.querySelector('.rr-reader__textlayer-end.is-active')")


def test_image_only_scan_renders_without_a_text_layer(page, reader_site):
    open_pdf(page, reader_site, name="scan", file="scan.pdf")
    assert page.locator(".rr-reader__canvas").count() == 1
    assert page.locator(".rr-reader__textlayer span").count() == 0


def test_pagechange_event_reports_the_shown_page(page, reader_site):
    page.add_init_script(
        "window.__rr = []; document.addEventListener('rr-reader:pagechange',"
        " e => window.__rr.push(e.detail.pages[0]));"
    )
    open_pdf(page, reader_site)
    page.get_by_role("button", name="Next page").click()
    wait_status(page, "Page 2 of 3.")
    assert page.evaluate("window.__rr") == [1, 2]


# ---- search ------------------------------------------------------------------

def test_search_highlights_terms_without_mangling_entities(page, reader_site):
    open_pdf(page, reader_site)
    open_panel(page)
    page.get_by_role("searchbox", name="Search within this document").fill("amp")
    page.wait_for_selector(".rr-reader__find-hit")
    first = page.locator(".rr-reader__find-hit").first
    # The literal ampersand survives as text, and only the real word is marked.
    assert first.inner_text().replace("\n", " ") == "Page 2 Flock & ALPR camera amp contract"
    assert first.locator("mark").all_inner_texts() == ["amp"]


def test_search_hit_jumps_to_its_page(page, reader_site):
    open_pdf(page, reader_site)
    open_panel(page)
    page.get_by_role("searchbox", name="Search within this document").fill("amp")
    page.locator(".rr-reader__find-hit").nth(1).click()
    wait_status(page, "Page 3 of 3.")


# ---- static mode: pages.json searched in the browser ---------------------------

STATIC = {"config": {"docSearchUrl": "", "passageUrl": ""}, "pages_url": "/api/pages.json"}


def _search(page, q):
    return page.evaluate(
        "([q]) => fetch('/api/pages.json').then(r => r.json()).then(j => RRReader.searchPages(j.pages, q))", [q])


def test_static_search_needs_no_search_route(page, reader_site):
    open_pdf(page, reader_site, name="static", **STATIC)
    open_panel(page)
    page.get_by_role("searchbox", name="Search within this document").fill("renewal")
    page.wait_for_selector(".rr-reader__find-hit")
    hits = page.locator(".rr-reader__find-hit").all_inner_texts()
    assert [h.split("\n")[0] for h in hits] == ["Page 2", "Page 3"]
    page.locator(".rr-reader__find-hit").nth(1).click()
    wait_status(page, "Page 3 of 3.")
    # No passage route, no citations: the same as a site that wired none.
    assert page.get_by_role("button", name="Cite the current page").count() == 0


def _text_boxes(page):
    return page.evaluate("""() => ['.rr-reader__stage', '.rr-reader__text-pane', '.rr-reader__bar'].map(s => {
        const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })""")


def test_page_text_sits_beside_the_page_and_names_its_source(page, reader_site):
    page.set_viewport_size({"width": 1280, "height": 800})
    open_pdf(page, reader_site, name="text-view", features="spread,search,lightbox", **STATIC)
    page.get_by_role("button", name="Two-page view").click()
    wait_status(page, "Pages 1 and 2 of 3.")
    btn, pane = page.get_by_role("button", name="Page text"), page.get_by_role("region", name="Page text")
    assert btn.get_attribute("aria-pressed") == "false" and pane.count() == 0
    btn.click()
    wait_status(page, "Page 1 of 3.")                      # one page, so both sides match
    page.wait_for_function("/Flock Safety/.test(document.querySelector('.rr-reader__text-body').textContent)")
    assert "Text stored in the PDF file" in pane.inner_text()
    (sl, st, sw, sh), (tl, tt, tw, th), (_, bt, _, _) = _text_boxes(page)
    assert bt >= st + sh                                   # the controls stay under the page
    assert tl >= sl + sw and abs(tt - st) <= 1 and abs(th - sh) <= 1 and abs(tw - sw) <= 2
    page.get_by_role("button", name="Next page").click()
    page.wait_for_function("/thirty days/.test(document.querySelector('.rr-reader__text-body').textContent)")
    assert "Source: not recorded" in pane.inner_text()     # no source in pages.json: say so, never guess
    page.get_by_role("button", name="Next page").click()
    page.wait_for_function("/Apple Vision/.test(document.querySelector('.rr-reader__text-from').textContent)")
    open_panel(page)
    page.get_by_role("searchbox", name="Search within this document").fill("renewal")
    page.wait_for_selector(".rr-reader__text-body mark")
    (sl, st, sw, sh), (tl, tt, tw, th), (_, bt, _, _) = _text_boxes(page)
    assert bt >= st + sh                                   # the controls stay under the page
    assert tl >= sl + sw and abs(tt - st) <= 1             # still side by side with the drawer open
    page.get_by_role("button", name="Enlarge reader").click()
    page.wait_for_function("document.querySelector('.rr-reader--lightbox') !== null")
    (sl, st, sw, sh), (tl, tt, tw, th), (_, bt, _, _) = _text_boxes(page)
    assert bt >= st + sh                                   # the controls stay under the page
    assert tl >= sl + sw and tt + th <= 800 and th > 300
    page.keyboard.press("Escape")
    btn.click()
    wait_status(page, "Page 3 of 3.")
    assert not pane.is_visible()


def test_page_text_takes_the_pages_place_on_a_phone(browser, reader_site):
    phone = browser.new_page(viewport={"width": 390, "height": 844})
    open_pdf(phone, reader_site, name="text-phone", **STATIC)
    phone.get_by_role("button", name="Page text").click()
    phone.wait_for_function("/Flock Safety/.test(document.querySelector('.rr-reader__text-body').textContent)")
    assert not phone.locator(".rr-reader__stage").is_visible()
    phone.get_by_role("button", name="Next page").click()
    phone.wait_for_function("/thirty days/.test(document.querySelector('.rr-reader__text-body').textContent)")
    assert phone.evaluate("document.documentElement.scrollWidth <= innerWidth")
    phone.get_by_role("button", name="Page text").click()
    wait_status(phone, "Page 2 of 3.")
    assert phone.locator(".rr-reader__canvas").bounding_box()["width"] > 250
    phone.close()


def test_no_page_text_button_without_page_texts_or_when_opted_out(page, reader_site):
    open_pdf(page, reader_site, name="text-none")
    assert page.get_by_role("button", name="Page text").count() == 0
    open_pdf(page, reader_site, name="text-off", features="spread,search,no-text-view", **STATIC)
    assert page.get_by_role("button", name="Page text").count() == 0


def test_static_search_matches_like_the_site_route(page, reader_site):
    open_pdf(page, reader_site, name="static2", **STATIC)
    def pages(q):
        return [h["page_number"] for h in _search(page, q)]

    assert pages("flock alpr") == [1, 2]           # every word, any order
    assert pages("flock thirty") == [2]            # all words must be on the page
    assert pages("flo") == [1, 2]                  # a word prefix matches
    assert pages("lock") == [1, 2, 3]              # no word starts "lock", so plain text, as the site falls back
    assert pages("lock renewal") == []             # mid-word "lock" fails every-word, and the phrase is absent
    assert pages("flock renewal") == [2]           # a word start satisfies it
    assert pages("ALPR re") == [1, 2]              # short words are ignored, as on the site
    assert pages("e 2: t") == [2]                  # no 3+ letter word: the phrase as plain text
    assert pages("") == [] and pages("zz") == []


def test_static_snippet_is_the_site_snippet(page, reader_site):
    open_pdf(page, reader_site, name="static3", **STATIC)
    long = ("word " * 60) + "needle " + ("tail " * 60)
    hit = page.evaluate("([t]) => RRReader.searchPages([{n: 7, text: t}], 'needle')", [long])[0]
    flat = " ".join(long.split())
    at = flat.index("needle")
    assert hit["page_number"] == 7 and hit["snippet"] == "\u2026" + flat[at - 90: at + 90] + "\u2026"
    short = page.evaluate("([t]) => RRReader.searchPages([{n: 1, text: t}], 'flock')", ["  Flock\n\n camera  "])
    assert [(h["page_number"], h["snippet"]) for h in short] == [(1, "Flock camera")]


def test_static_search_survives_a_missing_pages_file(page, reader_site):
    open_pdf(page, reader_site, name="static4", config=STATIC["config"], pages_url="/api/missing.json")
    open_panel(page)
    box = page.get_by_role("searchbox", name="Search within this document")
    box.fill("renewal")
    page.wait_for_timeout(600)
    assert page.locator(".rr-reader__find-hit").count() == 0
    assert page.locator("[data-reader-fallback]").is_hidden()  # the document itself is untouched
    wait_status(page, "Page 1 of 3.")


# ---- citations ---------------------------------------------------------------

def test_cite_page_shows_the_server_citation(page, reader_site):
    open_pdf(page, reader_site)
    page.get_by_role("button", name="Cite the current page").click()
    panel = page.locator(".rr-reader__cite")
    panel.locator(".rr-reader__cite-ref").filter(has_text="Test Agency").wait_for()
    assert PASSAGE["reference"] in panel.inner_text()
    assert PASSAGE["passage"]["text"] in panel.locator("blockquote").inner_text()
    assert page.evaluate("document.activeElement.classList.contains('rr-reader__cite')")


def test_cite_is_on_for_an_existing_feature_list_without_the_token(page, reader_site):
    # site-a.example's template says data-features="spread,lightbox,fullscreen,search".
    open_pdf(page, reader_site, name="ggfeat", features="spread,lightbox,fullscreen,search")
    assert page.get_by_role("button", name="Cite the current page").count() == 1


def test_no_cite_without_a_passage_route(page, reader_site):
    open_pdf(page, reader_site, name="nocite", config={"passageUrl": ""})
    assert page.get_by_role("button", name="Cite the current page").count() == 0


def test_failed_copy_is_announced_not_silent(page, reader_site):
    page.add_init_script(
        "navigator.clipboard.writeText = () => Promise.reject(new Error('denied'));"
        " document.execCommand = () => false;"
    )
    open_pdf(page, reader_site)
    page.get_by_role("button", name="Cite the current page").click()
    panel = page.locator(".rr-reader__cite")
    panel.locator(".rr-reader__cite-ref").filter(has_text="Test Agency").wait_for()
    panel.get_by_role("button", name="Copy citation").click()
    page.wait_for_function(
        "document.querySelector('.rr-reader__cite .rr-reader__sr-only').textContent.indexOf('Copy failed') === 0"
    )


def test_rr_cite_copies_through_the_legacy_path_when_clipboard_refuses(page, reader_site):
    page.add_init_script(
        "navigator.clipboard.writeText = () => Promise.reject(new Error('denied'));"
        " window.__copied = false; const orig = document.execCommand.bind(document);"
        " document.execCommand = (c) => { if (c === 'copy') { window.__copied = true; return true; } return orig(c); };"
    )
    open_pdf(page, reader_site)
    btn = page.locator("p.cite [data-rr-cite-copy]")
    btn.click()
    page.wait_for_function("window.__copied === true")
    assert btn.inner_text() == "Copied"


def test_slow_load_offers_the_links_then_the_reader_takes_the_page_back(page, reader_site):
    # site-b.example, 2026-10-07: a 1.8 MB PDF took 50 s; the links appeared
    # at 20 s as promised, but stayed beside the reader after it arrived.
    page.goto(reader_site.page("slow", page_html("text.pdf", "pdf", file_dir="slow",
                                                 config={"slowLoadMs": 300})))
    page.wait_for_selector(".rr-reader[data-reader-failed='1'] [data-reader-fallback] a.fb-open")
    wait_status(page, "Page 1 of 3.")
    assert page.locator(".rr-reader [data-reader-fallback]").count() == 0
    assert page.locator(".rr-reader").get_attribute("data-reader-failed") is None


def test_poster_shows_page_one_at_once_and_gives_way_to_the_real_page(page, reader_site):
    # pdf.js reads every page entry before it can draw page 1; on a slow link
    # that is most of the file. The site's own page-1 image fills the wait.
    page.goto(reader_site.page("poster", page_html("text.pdf", "pdf", file_dir="slow", poster="/files/page.png")))
    poster = page.locator(".rr-reader__stage img.rr-reader__poster")
    poster.wait_for()
    assert poster.get_attribute("alt") == "Page 1 of Camera Contract, a preview image while the reader loads"
    assert page.locator(".rr-reader__canvas").count() == 0 or not page.locator(".rr-reader__pagebox").first.is_visible()
    wait_status(page, "Page 1 of 3.")
    assert poster.count() == 0
    assert page.locator(".rr-reader__canvas").first.is_visible()


def test_no_poster_for_a_deep_link_to_another_page(page, reader_site):
    page.goto(reader_site.page("poster-deep", page_html("text.pdf", "pdf", file_dir="slow", poster="/files/page.png")) + "#page-2")
    page.wait_for_selector(".rr-reader__stage")
    assert page.locator("img.rr-reader__poster").count() == 0
    wait_status(page, "Page 2 of 3.")


def test_a_broken_poster_is_dropped_and_the_reader_still_loads(page, reader_site):
    page.goto(reader_site.page("poster-bad", page_html("text.pdf", "pdf", file_dir="slow", poster="/files/missing.png")))
    page.wait_for_function("!document.querySelector('img.rr-reader__poster')")
    wait_status(page, "Page 1 of 3.")


# ---- lightbox ----------------------------------------------------------------

def test_lightbox_traps_focus_and_returns_it(page, reader_site):
    open_pdf(page, reader_site, name="lb", features="spread,search,lightbox,fullscreen")
    enlarge = page.get_by_role("button", name="Enlarge reader")
    enlarge.click()
    assert page.locator(".rr-reader").get_attribute("aria-modal") == "true"
    for _ in range(25):
        page.keyboard.press("Tab")
        assert page.evaluate("document.querySelector('.rr-reader').contains(document.activeElement)")
    page.keyboard.press("Escape")
    assert page.evaluate("document.activeElement.classList.contains('rr-reader__btn--enlarge')")


# ---- failure paths: the reader may only add to the page ------------------------

def _fallback_restored(page) -> None:
    page.wait_for_selector(".rr-reader[data-reader-failed='1']")
    assert page.locator(".rr-reader [data-reader-fallback] a.fb-open").is_visible()
    assert page.locator(".rr-reader [data-reader-fallback] a.fb-text").is_visible()


def test_missing_pdfjs_restores_the_fallback_links(page, reader_site):
    page.goto(reader_site.page("nopdfjs", page_html("text.pdf", "pdf", config={"pdfJsUrl": "/nowhere/missing.js"})))
    _fallback_restored(page)


def test_corrupt_pdf_restores_the_fallback_links(page, reader_site):
    page.goto(reader_site.page("corrupt", page_html("corrupt.pdf", "pdf")))
    _fallback_restored(page)


def test_unsupported_type_leaves_the_fallback_in_place(page, reader_site):
    page.goto(reader_site.page("docx", page_html("thing.docx", "docx")))
    wait_status(page, "Inline preview is not available")
    assert page.locator("[data-reader-fallback] a.fb-open").is_visible()


def test_without_javascript_the_fallback_links_are_there(browser, reader_site):
    ctx = browser.new_context(java_script_enabled=False)
    pg = ctx.new_page()
    pg.goto(reader_site.page("nojs", page_html("text.pdf", "pdf")))
    assert pg.locator("[data-reader-fallback] a.fb-open").is_visible()
    ctx.close()


# ---- image and text modules ---------------------------------------------------

def test_image_module_uses_the_title_for_alt_text(page, reader_site):
    page.goto(reader_site.page("img", page_html("page.png", "png")))
    img = page.locator("img.rr-reader__image")
    img.wait_for()
    page.wait_for_function("document.querySelector('img.rr-reader__image').complete")
    assert img.get_attribute("alt") == "Scan of Camera Contract"


def test_broken_image_restores_the_fallback_links(page, reader_site):
    page.goto(reader_site.page("imgbad", page_html("nope.png", "png")))
    _fallback_restored(page)


def test_text_module_shows_markup_as_source(page, reader_site):
    page.goto(reader_site.page("txt", page_html("notes.txt", "txt")))
    pre = page.locator("pre.rr-reader__text")
    pre.wait_for()
    assert "<b>shown as source, not bold</b>" in pre.inner_text()
    assert pre.locator("b").count() == 0
    assert pre.get_attribute("tabindex") == "0"


def test_table_module_renders_grid_and_cites_row(page, reader_site):
    page.goto(reader_site.page("tbl", page_html("data.csv", "csv", modules=("rr-reader-table",))))
    tbl = page.locator("table.rr-reader__grid")
    tbl.wait_for()
    headers = [th.inner_text().strip() for th in page.locator("table.rr-reader__grid th").all()]
    assert headers == ["#", "Year", "Agency", "Amount"]
    assert "Showing 1–2 of 2 rows" in page.locator(".rr-reader__table-count").inner_text()
    # Click row 1
    page.locator("td.rr-reader__grid-row-num").first.click()
    cite_bar = page.locator(".rr-reader__table-citation")
    cite_bar.wait_for()
    assert "Row 1" in cite_bar.inner_text()


# ---- hostile input (roadmap T3): text stays text, never markup or a formula -----

PWN = '<img src=x onerror="window.__pwned=1">'


def test_hostile_csv_cells_render_as_text(page, reader_site):
    # Formula leads (= + - @), markup, a quoted field with a comma and a doubled quote,
    # a ragged row and an unclosed quote at the end of the file.
    (reader_site.dir / "files" / "hostile.csv").write_text(
        'Name,Value\n"=HYPERLINK(""http://x.test"",""click"")",+1+1\n-2+3,@SUM(A1)\n'
        '"<img src=x onerror=""window.__pwned=1"">","a, ""b"""\nonly-one\n"never closed,x\n', encoding="utf-8")
    page.goto(reader_site.page("tbl-hostile", page_html("hostile.csv", "csv", modules=("rr-reader-table",))))
    page.locator("table.rr-reader__grid").wait_for()
    cells = [c.inner_text() for c in page.locator("table.rr-reader__grid tbody td:not(.rr-reader__grid-row-num)").all()]
    for literal in ('=HYPERLINK("http://x.test","click")', "+1+1", "-2+3", "@SUM(A1)", PWN, 'a, "b"'):
        assert literal in cells, literal
    assert page.locator("table.rr-reader__grid img").count() == 0
    assert page.evaluate("window.__pwned") is None
    # A copied row citation starts with the record's title, never with a cell's formula.
    page.locator("td.rr-reader__grid-row-num").first.click()
    assert page.locator(".rr-reader__table-citation-text").inner_text().startswith("Camera Contract, Row 1")


def test_a_csv_over_the_cap_falls_back_to_the_links(page, reader_site):
    (reader_site.dir / "files" / "huge.csv").write_text("a,b\n" + "1,2\n" * 1_400_000, encoding="utf-8")  # 5.6 MB
    page.goto(reader_site.page("tbl-huge", page_html("huge.csv", "csv", modules=("rr-reader-table",))))
    wait_status(page, "too large")
    assert page.locator(".rr-reader table, .rr-reader__table-filter, .rr-reader__table-pager").count() == 0
    assert page.locator("[data-reader-fallback] .fb-open").is_visible()


def test_a_text_file_over_the_cap_falls_back_to_the_links(page, reader_site):
    (reader_site.dir / "files" / "huge.txt").write_text("x" * (1024 * 1024 + 10), encoding="utf-8")
    page.goto(reader_site.page("txt-huge", page_html("huge.txt", "txt")))
    wait_status(page, "too large")
    assert page.locator("pre.rr-reader__text").count() == 0
    assert page.locator("[data-reader-fallback] .fb-open").is_visible()


def test_hostile_ocr_box_text_renders_as_text(page, reader_site):
    (reader_site.dir / "files" / "hostile-pages.json").write_text(json.dumps({
        "slug": "test-doc", "total": 1,
        "pages": [{"n": 1, "provenance": "<i>ocr</i>", "text": PWN,
                   "boxes": [{"box": [0.1, 0.1, 0.2, 0.3], "text": PWN, "confidence": 0.9}]}]}), encoding="utf-8")
    page.goto(reader_site.page("img-hostile", page_html("page.png", "png", pages_url="/files/hostile-pages.json")))
    page.locator(".rr-reader__transcript-token").first.wait_for(state="attached")
    assert page.locator(".rr-reader__transcript-token").first.text_content().strip() == PWN
    assert page.locator(".rr-reader__box").first.get_attribute("title") == PWN
    assert page.locator(".rr-reader__transcript-badge").first.text_content() == "<i>ocr</i>"
    assert page.locator(".rr-reader__transcript-pane img, .rr-reader__transcript-pane i, .rr-reader__box-overlay img").count() == 0
    assert page.evaluate("window.__pwned") is None


# ---- accessibility -------------------------------------------------------------

def test_axe_finds_no_violations_in_the_reader(page, reader_site):
    open_pdf(page, reader_site, name="axe", features="spread,search,lightbox,fullscreen")
    open_panel(page)
    page.get_by_role("searchbox", name="Search within this document").fill("amp")
    page.wait_for_selector(".rr-reader__find-hit")
    page.get_by_role("button", name="Cite the current page").click()
    page.locator(".rr-reader__cite-ref").filter(has_text="Test Agency").wait_for()

    page.evaluate(axe_source())
    result = page.evaluate(
        """() => axe.run('.rr-reader', {
             runOnly: { type: 'tag', values: ['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa'] }
           }).then(r => r.violations.map(v => v.id + ': ' + v.nodes.map(n => n.target.join(' ')).join(', ')))"""
    )
    assert result == []


# site-b.example's bridge (site-b-reading-room.css). 0.4.0's translucent
# search mark passed axe on the light defaults and failed live on this one.
DARK_BRIDGE = """<style>body{background:#0b0e14;color:#dce3ed}
.rr-reader{--rr-paper:#10131a;--rr-paper-raised:#181d26;--rr-ink:#dce3ed;--rr-ink-soft:#94a3b8;
--rr-ink-faint:#7a8799;--rr-rule:#3a4455;--rr-accent:#046bd2;--rr-focus:#cbd5e1;background:var(--rr-paper);color:var(--rr-ink)}</style>"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_axe_search_hits_pass_on_light_and_dark_consumers(page, reader_site, theme):
    head = DARK_BRIDGE if theme == "dark" else ""
    open_pdf(page, reader_site, name=f"axe-{theme}", head=head)
    open_panel(page)
    page.get_by_role("searchbox", name="Search within this document").fill("amp")
    page.wait_for_selector(".rr-reader__find-hit mark")
    page.evaluate(axe_source())
    result = page.evaluate(
        """() => axe.run('.rr-reader__find-results', { runOnly: { type: 'rule', values: ['color-contrast'] } })
             .then(r => r.violations.map(v => v.nodes.map(n => n.target.join(' ')).join(', ')))"""
    )
    assert result == []


def test_controls_meet_the_44px_target(page, reader_site):
    open_pdf(page, reader_site, name="targets", features="spread,search,lightbox,fullscreen")
    small = page.evaluate(
        """() => Array.from(document.querySelectorAll('.rr-reader button, .rr-reader input'))
             .filter(e => e.offsetParent !== null)
             .map(e => [e.getAttribute('aria-label') || e.textContent, e.getBoundingClientRect()])
             .filter(([, r]) => r.height < 44 || r.width < 44)
             .map(([n, r]) => n + ' ' + Math.round(r.width) + 'x' + Math.round(r.height))"""
    )
    assert small == []


# ---- 0.7.0: spans in static search, a page's own citation, the fallback -------

def _py_locate(text: str, query: str):
    """SiteA_Search::locate over SiteA_Search::terms, in code points (the reference)."""
    import re
    terms = [t for t in re.split(r"[^a-z0-9]+", query.lower()) if len(t) >= 3]
    low = "".join(c.lower() if len(c.lower()) == 1 else c for c in text)
    found = [(low.find(t), len(t)) for t in terms if low.find(t) >= 0]
    if not found:
        return None, None
    at, n = min(found)
    return at, at + n


def test_static_hits_carry_the_span_the_site_route_gives(page, reader_site):
    open_pdf(page, reader_site, name="span", **STATIC)
    cases = [
        ("Ünïcode Café, CAMERA then flock", "flock camera"),   # the earliest term wins, case-insensitive
        ("\U0001F693 police flock", "flock"),                     # an astral character counts as one, as mb_* counts
        ("Flock & ALPR renewal", "renewal"),
        ("Page 2: the thing", "e 2: t"),                          # no 3+ letter term: plain-text hit, no span
    ]
    for text, q in cases:
        hit = page.evaluate("([t, q]) => RRReader.searchPages([{n: 1, text: t}], q)[0]", [text, q])
        want = _py_locate(text, q)
        assert (hit["offset_start"], hit["offset_end"]) == want, (text, q, hit)
        if want[0] is not None:
            assert text[want[0]:want[1]].lower() in q.lower()


def _cited_pages(reader_site) -> str:
    from tests.reading_room_reader.conftest import STATIC_PAGES
    pages = json.loads(json.dumps(STATIC_PAGES))
    for p in pages["pages"]:
        p["cite"] = {"reference": f"Test Agency. \"Camera Contract.\" 2026, p. {p['n']}. Test Room, "
                                  f"https://example.test/library/test-doc/#page-{p['n']}.",
                     "provenance_level": "page", "ocr_confidence": None}
    (reader_site.dir / "api" / "pages-cite.json").write_text(json.dumps(pages))
    return "/api/pages-cite.json"


def _passage_requests(page) -> list:
    seen = []
    page.on("request", lambda r: seen.append(r.url) if "/api/passage" in r.url else None)
    return seen


def test_cite_page_shows_the_page_cite_with_no_request(page, reader_site):
    seen = _passage_requests(page)
    open_pdf(page, reader_site, name="citepage", pages_url=_cited_pages(reader_site))
    page.get_by_role("button", name="Cite the current page").click()
    panel = page.locator(".rr-reader__cite")
    panel.locator(".rr-reader__cite-ref").filter(has_text="p. 1.").wait_for()
    assert "#page-1" in panel.locator(".rr-reader__cite-ref").inner_text()
    assert panel.locator("blockquote").is_hidden() and panel.locator(".rr-reader__cite-note").is_hidden()
    assert "Provenance: page" in panel.locator(".rr-reader__cite-prov").inner_text()
    assert panel.get_by_role("button", name="Copy citation").is_visible()
    assert page.evaluate("document.activeElement.classList.contains('rr-reader__cite')")
    assert seen == []


def test_a_hit_cite_sends_its_span_to_the_route(page, reader_site):
    seen = _passage_requests(page)
    open_pdf(page, reader_site, name="citehit", pages_url=_cited_pages(reader_site))
    open_panel(page)
    page.get_by_role("searchbox", name="Search within this document").fill("renewal")
    page.wait_for_selector(".rr-reader__find-hit")
    page.get_by_role("button", name="Cite this passage on page 2").click()
    page.locator(".rr-reader__cite blockquote").filter(has_text="retain").wait_for()
    text = STATIC_PAGES_TEXT(2)
    at = text.lower().index("renewal")
    assert len(seen) == 1 and f"page=2&start={at}&end={at + 7}" in seen[0]


def STATIC_PAGES_TEXT(n: int) -> str:
    from tests.reading_room_reader.conftest import STATIC_PAGES
    return next(p["text"] for p in STATIC_PAGES["pages"] if p["n"] == n)


@pytest.mark.parametrize("failure", ["500", "unreachable", "not-found", "timeout"])
def test_a_failed_passage_falls_back_to_the_page_citation(page, reader_site, failure):
    if failure == "500":
        page.route("**/api/passage*", lambda r: r.fulfill(status=500, body="no"))
    elif failure == "not-found":
        page.route("**/api/passage*", lambda r: r.fulfill(status=200, content_type="application/json",
                                                         body=json.dumps({"found": False, "error": "not_found"})))
    elif failure == "timeout":
        page.route("**/api/passage*", lambda r: None)   # never answered
    config = {"citeTimeoutMs": 700}
    if failure == "unreachable":
        config["passageUrl"] = "http://127.0.0.1:9/passage"
    open_pdf(page, reader_site, name=f"citefail-{failure}", pages_url=_cited_pages(reader_site), config=config)
    open_panel(page)
    page.get_by_role("searchbox", name="Search within this document").fill("renewal")
    page.wait_for_selector(".rr-reader__find-hit")
    page.get_by_role("button", name="Cite this passage on page 3").click()
    panel = page.locator(".rr-reader__cite")
    panel.locator(".rr-reader__cite-note").filter(has_text="could not be resolved here").wait_for(timeout=5000)
    assert "p. 3." in panel.locator(".rr-reader__cite-ref").inner_text()
    assert panel.locator("blockquote").is_hidden()
    assert panel.get_by_role("button", name="Copy quote").count() == 0
    assert panel.get_by_role("button", name="Copy citation").is_visible()
    assert "Durable key" not in panel.inner_text()
    page.wait_for_function("() => /citing page 3/.test(document.querySelector('.rr-reader__cite [role=status]').textContent)")


def test_without_a_page_cite_a_failure_still_says_so(page, reader_site):
    page.route("**/api/passage*", lambda r: r.fulfill(status=500, body="no"))
    open_pdf(page, reader_site, name="citefail-nocite", **STATIC | {"config": {"docSearchUrl": ""}})
    open_panel(page)
    page.get_by_role("searchbox", name="Search within this document").fill("renewal")
    page.wait_for_selector(".rr-reader__find-hit")
    page.get_by_role("button", name="Cite this passage on page 2").click()
    page.locator(".rr-reader__cite-ref").filter(has_text="no citation is offered").wait_for()
    assert page.locator(".rr-reader__cite-note").is_hidden()


def _half_black(page):
    """The scan fixtures: left half black, right half white."""
    page.wait_for_function("""() => { const c = document.querySelector('.rr-reader__canvas'), x = c.getContext('2d');
        const at = f => x.getImageData(Math.floor(c.width * f), Math.floor(c.height / 2), 1, 1).data;
        const l = at(.25), r = at(.75);
        return l[3] === 255 && l[0] < 40 && r[0] > 215; }""")


def _words_sit_right(page, reader_site):
    import fitz
    doc = fitz.open(reader_site.dir / "files" / "text.pdf")
    x0, y0, x1, y1 = doc[0].search_for("Flock Safety ALPR retention terms")[0]
    page.wait_for_function("document.querySelectorAll('.rr-reader__textlayer span').length > 1")
    got = page.evaluate("""() => { const p = document.querySelector('.rr-reader__canvas').getBoundingClientRect();
        const s = [...document.querySelectorAll('.rr-reader__textlayer span')].find(e => /Flock Safety/.test(e.textContent)).getBoundingClientRect();
        const k = 612 / p.width; return [(s.left - p.left) * k, (s.top - p.top) * k, (s.right - p.left) * k, (s.bottom - p.top) * k]; }""")
    assert abs(got[0] - x0) < 2 and abs(got[2] - x1) < 3, (got, (x0, y0, x1, y1))
    assert got[1] < (y0 + y1) / 2 < got[3] and 10 < got[3] - got[1] < 22, (got, (x0, y0, x1, y1))


def _old_browser(pg):
    """As a browser from before Safari 18 and Chrome 126: no URL.parse."""
    pg.add_init_script("delete URL.parse")


def test_an_older_browser_gets_the_older_pdfjs(page, reader_site):
    """pdf.js 6 needs Safari 18 or Chrome 125. Older phones keep a working reader on the last 3.x:
    pages, selectable words in the right place, search marks, Rotate, and no eval (CVE-2024-4367)."""
    asked = []
    page.on("request", lambda r: asked.append(r.url) if "/pdfjs/" in r.url else None)
    _old_browser(page)
    page.add_init_script("""{ let lib; Object.defineProperty(window, 'pdfjsLib', { configurable: true, get: () => lib,
        set: v => { lib = Object.create(v, { getDocument: { value: o => { window.__opened = o; return v.getDocument(o); } } }); } }); }""")
    open_pdf(page, reader_site, name="older")
    assert asked and all("/pdfjs/fallback-3.11.174/" in u for u in asked), asked
    assert page.evaluate("window.pdfjsLib.version") == "3.11.174"
    assert page.evaluate("window.__opened.isEvalSupported") is False
    _words_sit_right(page, reader_site)
    page.get_by_role("button", name="Rotate page").click()
    wait_status(page, "turned 90 degrees")


@pytest.mark.parametrize("file", ["jpx.pdf", "jbig2.pdf"])
def test_an_older_browser_draws_old_scans_too(page, reader_site, file):
    _old_browser(page)
    open_pdf(page, reader_site, name="older" + file[:-4], file=file, ready="Page 1 of 1.")
    _half_black(page)


@pytest.mark.parametrize("body", ["let x = ;", "throw new TypeError('old browser');"])
def test_when_the_new_pdfjs_fails_the_older_one_steps_in_and_then_the_links(page, reader_site, body):
    broken = lambda r: r.fulfill(body=body, content_type="text/javascript")
    page.route("**/pdfjs/pdf.min.js", broken)
    open_pdf(page, reader_site, name="newfails")
    assert page.evaluate("window.pdfjsLib.version") == "3.11.174"
    page.route("**/pdfjs/fallback-*/pdf.min.js", broken)
    page.reload()
    page.locator(".fb-open").wait_for(state="visible", timeout=8000)
    assert page.locator(".fb-text").is_visible()


@pytest.mark.parametrize("file", ["jpx.pdf", "jbig2.pdf"])
def test_old_scan_formats_are_drawn(page, reader_site, file):
    """pdf.js 6 decodes JPEG 2000 and JBIG2 in wasm it loads from a folder of its own.
    Without it the page is blank and nothing says so."""
    asked = []
    page.on("response", lambda r: asked.append((r.url.rsplit("/", 1)[-1], r.status)) if "/wasm-" in r.url else None)
    open_pdf(page, reader_site, name=file[:-4], file=file, ready="Page 1 of 1.")
    _half_black(page)
    assert asked and all(status == 200 for _, status in asked), asked


def test_the_words_sit_on_the_page_where_they_are_printed(page, reader_site):
    """pdf.js 6 leaves each word's size and stretch to the page's CSS: too small, and a
    selection or a search mark covers the wrong words."""
    open_pdf(page, reader_site)
    _words_sit_right(page, reader_site)


# ---- default view (0.9.0: the spread, as archive.org BookReader opens a book) ----

def _fresh(browser, width, height=900, stored=None):
    ctx = browser.new_context(viewport={"width": width, "height": height})
    pg = ctx.new_page()
    pg.set_default_timeout(15000)
    if stored:
        pg.add_init_script(f"localStorage.setItem('rrReaderView', '{stored}')")
    return ctx, pg


def _shown(pg):
    return pg.evaluate("[...document.querySelectorAll('.rr-reader__pagebox')]"
                       ".filter(b => b.style.display !== 'none' && b.style.visibility !== 'hidden').length")


def _boxes(pg):
    """Each leaf's state: shown, held empty (invisible but taking room), or gone."""
    return pg.evaluate("""() => [...document.querySelectorAll('.rr-reader__pagebox')].map(b =>
        b.style.display === 'none' ? 'gone' : (b.style.visibility === 'hidden' ? 'held' : 'shown'))""")


def test_view_defaults_to_the_spread_on_a_wide_screen(browser, reader_site):
    # Records pair (1,2)(3,4); the last page of an odd record sits alone.
    ctx, pg = _fresh(browser, 1280, 800)
    try:
        open_pdf(pg, reader_site, name="dflt", ready="Pages 1 and 2 of 3.")
        assert pg.locator(".rr-reader__stage.is-spread").count() == 1
        assert pg.get_by_role("button", name="Two-page view").get_attribute("aria-pressed") == "true"
        assert _boxes(pg) == ["shown", "shown"]
        pg.get_by_role("button", name="Next page").click()
        wait_status(pg, "Page 3 of 3.")
        # (3, empty): page 3 on the left, the right half held at the same size.
        assert _boxes(pg) == ["shown", "held"]
        assert pg.get_by_role("button", name="Next page").is_disabled()
        pg.get_by_role("button", name="Previous page").click()
        wait_status(pg, "Pages 1 and 2 of 3.")
        # Nothing is saved until the visitor chooses.
        assert pg.evaluate("localStorage.getItem('rrReaderView')") is None
    finally:
        ctx.close()


def test_view_a_one_page_record_is_centered_with_no_empty_slot(browser, reader_site):
    ctx, pg = _fresh(browser, 1280, 800)
    try:
        open_pdf(pg, reader_site, name="one", file="one.pdf", ready="Page 1 of 1.")
        assert _boxes(pg) == ["shown", "gone"]
        # The visible part: where scrollbars take up space (Linux, Windows) the stage
        # keeps a strip for one, and the page is centered in what is left.
        c = pg.evaluate("""() => { const st = document.querySelector('.rr-reader__stage');
            const left = st.getBoundingClientRect().left + st.clientLeft;
            const b = document.querySelector('.rr-reader__pagebox--left').getBoundingClientRect();
            return [(b.left + b.right) / 2, left + st.clientWidth / 2]; }""")
        assert abs(c[0] - c[1]) <= 6
    finally:
        ctx.close()


def test_view_a_two_page_record_shows_both_pages_and_no_blank_half(browser, reader_site):
    ctx, pg = _fresh(browser, 1280, 800)
    try:
        open_pdf(pg, reader_site, name="two", file="two.pdf", ready="Pages 1 and 2 of 2.")
        assert _boxes(pg) == ["shown", "shown"]
        assert pg.get_by_role("button", name="Next page").is_disabled()
    finally:
        ctx.close()


def test_view_deep_link_to_page_three_shows_it_with_an_empty_right_half(browser, reader_site):
    ctx, pg = _fresh(browser, 1280, 800)
    try:
        open_pdf(pg, reader_site, name="deep", ready="Page 3 of 3.", fragment="#page-3")
        assert _boxes(pg) == ["shown", "held"]
        assert pg.locator("input.rr-reader__page-input").input_value() == "3"
    finally:
        ctx.close()


def test_view_book_pairing_option_keeps_the_cover_alone(browser, reader_site):
    # data-features "spread-pairing=book": page 1 alone on the right, then (2,3).
    ctx, pg = _fresh(browser, 1280, 800)
    try:
        open_pdf(pg, reader_site, name="book", features="spread,search,spread-pairing=book")
        assert pg.locator(".rr-reader__stage.is-spread").count() == 1
        assert _shown(pg) == 1
        # The cover sits on the right half, as BookReader shows it, at the size
        # of the spreads after it.
        # Measured in the visible part, without any scrollbar strip.
        cover = pg.evaluate("""() => { const st = document.querySelector('.rr-reader__stage');
            const c = document.querySelector('.rr-reader__pagebox--right').getBoundingClientRect();
            return [c.left - st.getBoundingClientRect().left - st.clientLeft, st.clientWidth, c.width]; }""")
        assert cover[0] >= cover[1] / 2 - 4
        pg.get_by_role("button", name="Next page").click()
        wait_status(pg, "Pages 2 and 3 of 3.")
        assert _shown(pg) == 2
        assert abs(pg.evaluate("document.querySelector('.rr-reader__pagebox--right').getBoundingClientRect().width") - cover[2]) <= 1
        assert pg.evaluate("localStorage.getItem('rrReaderView')") is None
    finally:
        ctx.close()


def test_view_stored_single_wins_over_record_pairing_default(browser, reader_site):
    ctx, pg = _fresh(browser, 1280, 800, stored="single")
    try:
        open_pdf(pg, reader_site, name="storedsingle")
        assert pg.locator(".rr-reader__stage.is-spread").count() == 0
    finally:
        ctx.close()


def test_view_stored_spread_applies_record_pairing(browser, reader_site):
    ctx, pg = _fresh(browser, 1280, 800, stored="spread")
    try:
        open_pdf(pg, reader_site, name="storedspread", ready="Pages 1 and 2 of 3.")
        assert _boxes(pg) == ["shown", "shown"]
    finally:
        ctx.close()


_PAGE_W = "document.querySelector('.rr-reader__canvas').getBoundingClientRect().width"


@pytest.mark.parametrize("size", [(1280, 720), (1470, 800), (1920, 1000)])
def test_view_the_spread_fills_the_width_and_enlarge_is_never_smaller(browser, reader_site, size):
    """Owner, 2026-12-16: the document left empty space at its sides on a laptop, and
    Enlarge drew it smaller than before."""
    ctx, pg = _fresh(browser, *size)
    try:
        open_pdf(pg, reader_site, name="tall", ready="Pages 1 and 2 of 3.",
                 features="spread,search,lightbox,fullscreen")
        inner, page_w, over = pg.evaluate("""() => { const s = document.querySelector('.rr-reader__stage');
            const c = document.querySelector('.rr-reader__canvas').getBoundingClientRect().width;
            return [s.clientWidth - 16, c, s.scrollWidth - s.clientWidth]; }""")
        assert page_w * 2 >= min(inner * 0.97, 2 * 1.6 * 595 - 4) and over <= 0
        shown_h = "document.querySelector('.rr-reader__stage').clientHeight"
        was_h = pg.evaluate(shown_h)
        pg.get_by_role("button", name="Enlarge reader").click()
        pg.wait_for_function(f"w => {_PAGE_W} > w", arg=page_w)
        assert pg.evaluate(shown_h) > was_h
        # Closing puts the page back to the size it had.
        pg.get_by_role("button", name="Close enlarged reader").click()
        pg.wait_for_function(f"w => Math.abs({_PAGE_W} - w) <= 1", arg=page_w)
    finally:
        ctx.close()


def test_view_turning_the_page_starts_at_its_top(browser, reader_site):
    ctx, pg = _fresh(browser, 1280, 720)
    top = "document.querySelector('.rr-reader__stage').scrollTop"
    try:
        open_pdf(pg, reader_site, name="top", ready="Pages 1 and 2 of 3.")
        pg.evaluate(f"{top} = 150")
        assert pg.evaluate(top) > 0
        pg.get_by_role("button", name="Next page").click()
        wait_status(pg, "Page 3 of 3.")
        assert pg.evaluate(top) == 0
    finally:
        ctx.close()


def test_view_a_stored_single_choice_wins(browser, reader_site):
    ctx, pg = _fresh(browser, 1280, 800, stored="single")
    try:
        open_pdf(pg, reader_site, name="single")
        assert pg.locator(".rr-reader__stage.is-spread").count() == 0
        assert pg.get_by_role("button", name="Two-page view").get_attribute("aria-pressed") == "false"
        pg.get_by_role("button", name="Next page").click()
        wait_status(pg, "Page 2 of 3.")
    finally:
        ctx.close()


def test_view_toggle_saves_the_choice(browser, reader_site):
    ctx, pg = _fresh(browser, 1280, 800)
    try:
        open_pdf(pg, reader_site, name="toggle", ready="Pages 1 and 2 of 3.")
        pg.get_by_role("button", name="Two-page view").click()
        pg.wait_for_function("!document.querySelector('.rr-reader__stage.is-spread')")
        assert pg.evaluate("localStorage.getItem('rrReaderView')") == "single"
        pg.get_by_role("button", name="Two-page view").click()
        pg.wait_for_function("!!document.querySelector('.rr-reader__stage.is-spread')")
        assert pg.evaluate("localStorage.getItem('rrReaderView')") == "spread"
    finally:
        ctx.close()


def test_view_is_single_on_a_narrow_screen_even_with_spread_stored(browser, reader_site):
    ctx, pg = _fresh(browser, 390, 844, stored="spread")
    try:
        open_pdf(pg, reader_site, name="narrow")
        assert pg.locator(".rr-reader__stage.is-spread").count() == 0
        assert not pg.locator(".rr-reader__btn--view").is_visible()
        pg.get_by_role("button", name="Next page").click()
        wait_status(pg, "Page 2 of 3.")
    finally:
        ctx.close()


# ---- phones: the page fits its frame (0.11.0) ----------------------------------

_FIT_JS = """() => {
    const st = document.querySelector('.rr-reader__stage');
    const boxes = [...document.querySelectorAll('.rr-reader__pagebox')]
        .filter(b => b.style.display !== 'none' && b.style.visibility !== 'hidden');
    const cs = getComputedStyle(st);
    const inner = st.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    const cv = document.querySelector('.rr-reader__canvas');
    return {stage: st.clientWidth, inner: inner,
            boxes: boxes.map(b => b.getBoundingClientRect().width),
            canvasCss: cv.getBoundingClientRect().width, canvasPx: cv.width};
}"""


@pytest.mark.parametrize("file", ["text.pdf", "wide.pdf"])
@pytest.mark.parametrize("width", [320, 375])
def test_page_fits_its_frame_on_phones(browser, reader_site, width, file):
    ctx, pg = _fresh(browser, width, 812)
    try:
        open_pdf(pg, reader_site, name=f"fit{width}{file[:4]}", file=file)
        m = pg.evaluate(_FIT_JS)
        print(f"PHONE-FIT width={width} stage={m['stage']} inner={m['inner']} pagebox={m['boxes']}")
        assert m["boxes"], "no visible pagebox"
        assert all(w <= m["stage"] for w in m["boxes"]), m
        # Fit to the stage's inner width, not just its outer edge.
        assert all(w <= m["inner"] + 1 for w in m["boxes"]), m
        # Not CSS-scaled below 0.3 of the canvas's own pixels (text stays renderable).
        assert m["canvasCss"] >= 0.3 * m["canvasPx"], m
        # Zoom still works from the new base.
        before = m["boxes"][0]
        pg.get_by_role("button", name="Zoom in").click()
        pg.wait_for_function("w => { const b = document.querySelector('.rr-reader__pagebox');"
                             " return b.getBoundingClientRect().width > w + 2; }", arg=before)
    finally:
        ctx.close()


# ---- phones: a short toolbar (0.11.0) ------------------------------------------

_ROWS_JS = """() => {
    const tb = document.querySelector('.rr-reader__toolbar');
    const kids = [...tb.children].filter(e => e.offsetParent !== null);
    const tops = [];
    kids.forEach(e => { const t = Math.round(e.getBoundingClientRect().top);
        if (!tops.some(x => Math.abs(x - t) < 6)) tops.push(t); });
    const ctl = [...tb.querySelectorAll('button,input')].filter(e => e.offsetParent !== null);
    const rowOf = e => tops.findIndex(x => Math.abs(x - Math.round(e.getBoundingClientRect().top)) < 6) + 1;
    return {rows: tops.length,
            small: ctl.filter(e => { const r = e.getBoundingClientRect(); return r.width < 44 || r.height < 44; })
                      .map(e => e.getAttribute('aria-label')),
            nameless: ctl.filter(e => !e.getAttribute('aria-label')).map(e => e.textContent),
            order: ctl.map(e => e.getAttribute('aria-label')),
            layout: ctl.map(e => rowOf(e) + ':' + e.getAttribute('aria-label')),
            top: document.querySelector('.rr-reader__stage').getBoundingClientRect().top};
}"""
_PHONE_FEATURES = "search,lightbox,fullscreen"


@pytest.mark.parametrize("width", [320, 375])
def test_toolbar_is_at_most_two_rows_on_phones(browser, reader_site, width):
    ctx, pg = _fresh(browser, width, 812)
    try:
        open_pdf(pg, reader_site, name=f"rows{width}", features=_PHONE_FEATURES)
        m = pg.evaluate(_ROWS_JS)
        print(f"PHONE-ROWS width={width} rows={m['rows']} layout={m['layout']} stage_top={m['top']}")
        assert m["rows"] <= 2, m
        assert m["small"] == [], m
        assert m["nameless"] == [], m
        # The original controls keep their relative order.
        base = ["Previous page", "Go to page", "Next page", "Zoom out", "Zoom in"]
        assert [o for o in m["order"] if o in base] == base, m
    finally:
        ctx.close()


def test_phone_more_menu_and_search_toggle(browser, reader_site):
    ctx, pg = _fresh(browser, 375, 812)
    try:
        open_pdf(pg, reader_site, name="more", features=_PHONE_FEATURES)
        more = pg.get_by_role("button", name="More controls")
        assert more.get_attribute("aria-expanded") == "false"
        assert not pg.get_by_role("button", name="Enlarge reader").is_visible()
        more.click()
        assert more.get_attribute("aria-expanded") == "true"
        assert pg.get_by_role("button", name="Enlarge reader").is_visible()
        pg.keyboard.press("Escape")
        assert more.get_attribute("aria-expanded") == "false"
        assert pg.evaluate("document.activeElement.getAttribute('aria-label')") == "More controls"
        assert not pg.get_by_role("button", name="Enlarge reader").is_visible()
        # Search sits in a drawer that starts closed, on a phone and a desktop alike.
        for size in (375, 1024):
            pg.set_viewport_size({"width": size, "height": 812})
            field = pg.locator(".rr-reader__find-input")
            assert not field.is_visible()
            sb = pg.get_by_role("button", name="Search in document")
            assert sb.get_attribute("aria-expanded") == "false"
            sb.click()
            assert sb.get_attribute("aria-expanded") == "true"
            assert field.is_visible()
            assert "find-input" in pg.evaluate("document.activeElement.className")
            pg.keyboard.press("Escape")
            assert not field.is_visible()
            assert pg.evaluate("document.activeElement.getAttribute('aria-label')") == "Search in document"
        assert not pg.get_by_role("button", name="More controls").is_visible()
        assert pg.get_by_role("button", name="Enlarge reader").is_visible()
    finally:
        ctx.close()


# ---- page slider (0.14.0, owner ask 2026-12-15: "scrolling through pages like archive.org") ----

def test_page_slider_jumps_to_the_page_it_is_let_go_on(page, reader_site):
    open_pdf(page, reader_site)
    slider = page.get_by_role("slider", name="Page slider")
    assert slider.is_visible()
    assert slider.get_attribute("max") == "3"
    slider.fill("3")  # sets the value and fires input + change, as a release does
    wait_status(page, "Page 3 of 3.")
    assert page.locator(".rr-reader__scrub-out").inner_text() == "Page 3 of 3"
    assert slider.get_attribute("aria-valuetext") == "Page 3 of 3"


def test_page_slider_follows_the_other_controls(page, reader_site):
    open_pdf(page, reader_site)
    page.get_by_role("button", name="Next page").click()
    wait_status(page, "Page 2 of 3.")
    assert page.get_by_role("slider", name="Page slider").input_value() == "2"


def test_page_slider_dragging_draws_nothing_until_release(page, reader_site):
    open_pdf(page, reader_site)
    page.evaluate("""() => { const r = document.querySelector('.rr-reader__scrub-range');
        r.value = '3'; r.dispatchEvent(new Event('input', { bubbles: true })); }""")
    assert page.locator(".rr-reader__scrub-out").inner_text() == "Page 3 of 3"
    assert "Page 1 of 3." in status(page)


def test_page_slider_keyboard_steps_one_page(page, reader_site):
    open_pdf(page, reader_site)
    page.get_by_role("slider", name="Page slider").focus()
    page.keyboard.press("ArrowRight")
    wait_status(page, "Page 2 of 3.")


def test_no_page_slider_on_a_two_page_record_or_when_opted_out(page, reader_site):
    open_pdf(page, reader_site, name="two", file="two.pdf", ready="Page 1 of 2.")
    assert page.locator(".rr-reader__scrub").is_hidden()
    open_pdf(page, reader_site, name="off", features="spread,search,no-scrubber")
    assert page.locator(".rr-reader__scrub").count() == 0


# ---- chapters and on-demand loading (0.14.0, owner ask 2026-12-15) ----

CHAPTERS = '[{"page":1,"title":"Cover"},{"page":3,"title":"Terms"}]'


def test_chapter_menu_jumps_and_follows_the_page(page, reader_site):
    open_pdf(page, reader_site, name="chap", chapters=CHAPTERS)
    open_panel(page, "Chapters")
    assert page.locator(".rr-reader__tick").count() == 2
    items = page.locator(".rr-reader__chapter")
    assert items.all_inner_texts() == ["Cover\np. 1", "Terms\np. 3"]
    assert "Cover" in page.evaluate("document.activeElement.textContent")
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    wait_status(page, "Page 3 of 3.")
    assert items.nth(1).get_attribute("aria-current") == "true"
    page.get_by_role("button", name="Previous page").click()
    wait_status(page, "Page 2 of 3.")
    assert items.nth(0).get_attribute("aria-current") == "true"


def test_no_chapter_menu_without_chapters_or_with_broken_ones(page, reader_site):
    open_pdf(page, reader_site)
    assert page.locator(".rr-reader__chapters").count() == 0
    open_pdf(page, reader_site, name="badchap", chapters="[oops")
    assert page.locator(".rr-reader__chapters").count() == 0



# ---- scroll view, keys, swipe, slider preview (0.14.0, owner asks 2026-12-15) ----


def test_scroll_view_follows_the_scroll_and_goes_back(page, reader_site):
    open_pdf(page, reader_site)
    page.get_by_role("button", name="Scroll view").click()
    assert page.locator(".rr-reader__leaf").count() == 3
    page.wait_for_function("document.querySelectorAll('.rr-reader__leaf canvas').length >= 2")
    page.locator(".rr-reader__stage").evaluate("s => { s.scrollTop = s.scrollHeight; }")
    wait_status(page, "Page 3 of 3.")
    assert page.locator("input.rr-reader__page-input").input_value() == "3"
    page.wait_for_function("document.querySelectorAll('.rr-reader__leaf')[2].querySelector('.rr-reader__textlayer span')")
    page.get_by_role("button", name="Previous page").click()
    wait_status(page, "Page 2 of 3.")
    page.get_by_role("button", name="Scroll view").click()
    wait_status(page, "of 3.")
    assert page.locator(".rr-reader__leaf").count() == 0


def test_scroll_view_is_remembered_and_opens_a_deep_link(page, reader_site):
    open_pdf(page, reader_site)
    page.get_by_role("button", name="Scroll view").click()
    open_pdf(page, reader_site, name="deepscroll", fragment="#page-2", ready="Page 2 of 3.")
    assert page.get_by_role("button", name="Scroll view").get_attribute("aria-pressed") == "true"
    page.wait_for_function("document.querySelectorAll('.rr-reader__leaf')[1].querySelector('canvas')")


def test_scroll_phone_opens_phones_in_the_scroll_view_until_they_choose(browser, reader_site):
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    phone = ctx.new_page()
    phone.set_default_timeout(15000)
    feats = "spread,search,scroll-phone"
    button = phone.get_by_role("button", name="Scroll view")
    open_pdf(phone, reader_site, name="sp-off", features="spread,search")
    assert phone.locator(".rr-reader__leaf").count() == 0          # only where the site asks
    open_pdf(phone, reader_site, name="sp", features=feats)
    assert phone.locator(".rr-reader__leaf").count() == 3
    assert button.get_attribute("aria-pressed") == "true"
    assert phone.evaluate("localStorage.getItem('rrReaderView')") is None   # a default is not a choice
    open_pdf(phone, reader_site, name="sp-deep", features=feats, fragment="#page-2", ready="Page 2 of 3.")
    button.click()
    phone.wait_for_function("!document.querySelector('.rr-reader__leaf')")
    wait_status(phone, "Page 2 of 3.")
    open_pdf(phone, reader_site, name="sp-kept", features=feats)
    assert phone.locator(".rr-reader__leaf").count() == 0          # the choice is kept
    phone.evaluate("localStorage.clear()")
    open_pdf(phone, reader_site, name="sp-one", file="one.pdf", features=feats, ready="Page 1 of 1.")
    assert phone.locator(".rr-reader__leaf").count() == 0          # nothing to scroll to
    ctx.close()
    wide = browser.new_page(viewport={"width": 1280, "height": 800})
    open_pdf(wide, reader_site, name="sp-wide", features=feats, ready="Pages 1 and 2 of 3.")
    assert wide.locator(".rr-reader__leaf").count() == 0
    wide.close()


def test_scroll_view_names_its_pages_and_speaks_once_the_scroll_rests(page, reader_site):
    open_pdf(page, reader_site, name="flowsay")
    page.get_by_role("button", name="Scroll view").click()
    page.get_by_role("group", name="Page 2", exact=True).wait_for()
    page.wait_for_function("document.querySelectorAll('.rr-reader__leaf canvas').length === 3 && !document.querySelector('[data-wait]')")
    page.evaluate("""() => { window.__said = [];
        const s = document.querySelector('[data-reader-status]');
        new MutationObserver(() => window.__said.push(s.textContent)).observe(s, { childList: true, characterData: true, subtree: true }); }""")
    page.evaluate("""async () => { const s = document.querySelector('.rr-reader__stage');
        for (let i = 1; i <= 20; i++) { s.scrollTop = s.scrollHeight * i / 20; await new Promise(r => setTimeout(r, 40)); } }""")
    wait_status(page, "Page 3 of 3.")
    assert page.evaluate("window.__said") == ["Page 3 of 3."]


def test_scroll_view_draws_the_page_asked_for_before_a_slow_one(page, reader_site):
    # Page 1's data never comes: page 3 must not wait behind it, and page 1 says it is loading.
    # The reader loads pdf.js late, so the stand-in goes on as pdf.js arrives.
    page.add_init_script("""{ let lib;
        const slow = d => { const get = d.getPage.bind(d); let asked = 0;
            d.getPage = p => { if (p === 1 && asked++) { window.__held = true; return new Promise(() => {}); } return get(p); };
            return d; };
        Object.defineProperty(window, 'pdfjsLib', { configurable: true, get: () => lib, set: v => {
            lib = Object.create(v, { getDocument: { value: o => ({ promise: v.getDocument(o).promise.then(slow) }) } }); } }); }""")
    page.add_init_script("localStorage.setItem('rrReaderView', 'scroll')")
    open_pdf(page, reader_site, name="flowslow")
    page.wait_for_function("window.__held === true")
    page.wait_for_selector(".rr-reader__leaf[data-wait='Page 1, loading']")
    page.evaluate("location.hash = '#page-3'")
    page.wait_for_function("document.querySelectorAll('.rr-reader__leaf')[2].querySelector('.rr-reader__textlayer span')")


def test_keys_work_from_a_button_but_not_from_the_page_field(page, reader_site):
    open_pdf(page, reader_site)
    page.get_by_role("button", name="Zoom in").focus()
    page.keyboard.press("End")
    wait_status(page, "Page 3 of 3.")
    page.keyboard.press("Home")
    wait_status(page, "Page 1 of 3.")
    page.locator("input.rr-reader__page-input").focus()
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(200)
    assert "Page 1 of 3." in status(page)


def _swipe(pg, dx, dy=0):
    pg.evaluate("""([dx, dy]) => { const s = document.querySelector('.rr-reader__stage');
        const at = (x, y) => new Touch({ identifier: 1, target: s, clientX: x, clientY: y });
        s.dispatchEvent(new TouchEvent('touchstart', { touches: [at(180, 300)], bubbles: true }));
        s.dispatchEvent(new TouchEvent('touchend', { touches: [], changedTouches: [at(180 + dx, 300 + dy)], bubbles: true })); }""", [dx, dy])


def test_phone_swipe_turns_pages(browser, reader_site):
    ctx, pg = _fresh(browser, 375, 812)
    try:
        open_pdf(pg, reader_site, name="swipe")
        _swipe(pg, -120)
        wait_status(pg, "Page 2 of 3.")
        _swipe(pg, -60, 200)   # mostly down: the page scrolls, nothing turns
        pg.wait_for_timeout(200)
        assert "Page 2 of 3." in status(pg)
        _swipe(pg, 120)
        wait_status(pg, "Page 1 of 3.")
    finally:
        ctx.close()


def test_slider_preview_draws_the_page_under_the_thumb(page, reader_site):
    open_pdf(page, reader_site, name="peek", chapters=CHAPTERS)
    page.evaluate("""() => { const r = document.querySelector('.rr-reader__scrub-range');
        r.value = '3'; r.dispatchEvent(new Event('input', { bubbles: true })); }""")
    peek = page.locator(".rr-reader__peek")
    assert peek.is_visible() and peek.inner_text().strip() == "Page 3: Terms"
    page.wait_for_function("document.querySelector('.rr-reader__peek canvas').width > 50")
    page.evaluate("document.querySelector('.rr-reader__scrub-range').dispatchEvent(new Event('change', { bubbles: true }))")
    wait_status(page, "Page 3 of 3.")
    assert peek.is_hidden()


# ---- the bar's menus (0.14.0): share, visual adjustments, downloads ----

SITE_SHARE = ('<details id="hdr" data-rr-share-home><summary>Share</summary>'
              '<div data-rr-share-options><a href="mailto:?body=x">Email</a></div></details>')


def test_share_menu_takes_in_the_site_options_and_copies_the_page_link(page, reader_site):
    page.add_init_script("Object.defineProperty(navigator, 'clipboard', { value: { writeText: t => { window.__copied = t; return Promise.resolve(); } } });")
    open_pdf(page, reader_site, name="share", head_extra=SITE_SHARE)
    assert not page.locator("#hdr").is_visible()
    share = page.locator(".rr-reader__btn--share")
    share.click()
    assert page.get_by_role("link", name="Email").is_visible()
    page.get_by_role("button", name="Copy link to page 1").click()
    page.wait_for_function("window.__copied && window.__copied.endsWith('#page-1')")
    page.keyboard.press("Escape")
    assert not page.get_by_role("link", name="Email").is_visible()
    assert share.get_attribute("aria-expanded") == "false"


def test_visual_adjustments_filter_the_page_and_reset(page, reader_site):
    open_pdf(page, reader_site)
    open_panel(page, "Visual adjustments")
    look = "getComputedStyle(document.querySelector('.rr-reader__canvas')).filter"
    assert page.evaluate(look) == "none"
    page.get_by_label("Invert colors").check()
    page.get_by_label("Contrast").fill("150")
    assert "invert(1)" in page.evaluate(look) and "contrast(1.5)" in page.evaluate(look)
    assert page.locator(".rr-reader__adjust legend").inner_text() == "Visual adjustments (2 active)"
    page.get_by_role("button", name="Reset").click()
    assert page.evaluate(look) == "none"


def test_download_menu_lists_the_file_and_saves_the_page(page, reader_site):
    open_pdf(page, reader_site, name="dl",
             downloads='[{"label":"Original PDF","url":"/files/text.pdf","note":"41 MB"},{"label":"Bad","url":"javascript:alert(1)"}]')
    open_panel(page, "Download")
    menu = page.locator(".rr-reader__downloads")
    assert "Original PDF" in menu.inner_text() and "41 MB" in menu.inner_text()
    assert "Bad" not in menu.inner_text()
    with page.expect_download() as d:
        menu.get_by_role("button", name="The page you are on").click()
    assert d.value.suggested_filename == "test-doc-page-1.png"


def test_the_drawer_shows_one_section_at_a_time(page, reader_site):
    open_pdf(page, reader_site, name="one", chapters=CHAPTERS)
    open_panel(page, "Chapters")
    open_panel(page)
    assert page.locator(".rr-reader__find-input").is_visible()
    assert not page.locator(".rr-reader__chapters").is_visible()
    open_panel(page)
    assert not page.locator(".rr-reader__panel").is_visible()


def test_menus_that_need_no_data_are_on_by_default_and_each_has_an_opt_out(page, reader_site):
    names = {"Share": "no-share", "Visual adjustments": "no-adjust", "Scroll view": "no-scroll"}
    open_pdf(page, reader_site, name="plainsite")
    for n in names:
        assert page.get_by_role("button", name=n, exact=True).count() == 1, n
    assert page.locator(".rr-reader__scrub-range").is_visible()
    for n in ("Download", "Chapters"):
        assert page.get_by_role("button", name=n, exact=True).count() == 0, n
    open_pdf(page, reader_site, name="optout", features="spread,search,no-scrubber," + ",".join(names.values()))
    for n in names:
        assert page.get_by_role("button", name=n, exact=True).count() == 0, n
    assert page.locator(".rr-reader__scrub-range").count() == 0 or not page.locator(".rr-reader__scrub-range").is_visible()


def test_a_page_link_below_the_reader_turns_it_and_brings_it_into_view_every_time(page, reader_site):
    open_pdf(page, reader_site, name="links", head_extra='<a id="start" data-rr-page="2" href="/files/text.pdf#page=2">Start</a>')
    assert page.locator("#start").get_attribute("href") == "#page-2"
    page.evaluate("""() => { const d = document.createElement('div'); d.style.paddingTop = '3000px';
        d.innerHTML = '<a id="far" href="#page-3">3</a>'; document.querySelector('main').appendChild(d); }""")
    seen = "() => { const r = document.querySelector('.rr-reader__stage').getBoundingClientRect(); return r.top >= -1 && r.top < innerHeight * 0.7; }"
    for _ in range(2):  # the second click leaves the address as it was
        page.locator("#far").click()
        wait_status(page, "Page 3 of 3.")
        page.wait_for_function(seen)
        page.get_by_role("button", name="Previous page").click()
        wait_status(page, "Page 2 of 3.")


def test_a_start_link_stays_a_file_link_when_the_reader_fails(page, reader_site):
    page.goto(reader_site.page("deadstart", page_html("missing.pdf", "pdf",
              head_extra='<a id="start" data-rr-page="2" href="/files/text.pdf#page=2">Start</a>')))
    page.locator(".fb-open").wait_for()
    page.wait_for_timeout(500)
    assert page.locator("#start").get_attribute("href") == "/files/text.pdf#page=2"


def test_keys_on_a_chapter_button_do_not_turn_pages(page, reader_site):
    open_pdf(page, reader_site, name="chapkeys", chapters=CHAPTERS)
    open_panel(page, "Chapters")
    page.keyboard.press("End")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(400)
    assert page.locator(".rr-reader__page-input").input_value() == "1"


def test_scroll_view_keeps_the_page_asked_for_and_survives_a_height_only_resize(page, reader_site):
    page.set_viewport_size({"width": 1000, "height": 900})
    open_pdf(page, reader_site, name="flowhold")
    page.get_by_role("button", name="Scroll view").click()
    wait_status(page, "Page 1 of 3.")
    for _ in range(6):
        page.get_by_role("button", name="Zoom out").click()
    page.evaluate("location.hash = '#page-2'")
    wait_status(page, "Page 2 of 3.")
    page.wait_for_timeout(500)
    assert page.locator(".rr-reader__page-input").input_value() == "2"
    page.evaluate("document.querySelector('.rr-reader__leaf canvas').dataset.kept = '1'")
    page.set_viewport_size({"width": 1000, "height": 840})
    page.wait_for_timeout(500)
    assert page.locator(".rr-reader__leaf canvas[data-kept]").count() == 1


def test_a_download_address_that_leaves_the_site_by_two_slashes_is_dropped(page, reader_site):
    open_pdf(page, reader_site, name="dlslash",
             downloads='[{"label":"Good","url":"/files/text.pdf"},{"label":"Sly","url":"//evil.test/x.pdf"}]')
    open_panel(page, "Download")
    assert "Good" in page.locator(".rr-reader__downloads").inner_text()
    assert "Sly" not in page.locator(".rr-reader__downloads").inner_text()


@pytest.mark.parametrize("width", [320, 390])
def test_enlarge_on_a_phone_is_not_narrower_than_a_page_that_runs_edge_to_edge(browser, reader_site, width):
    # The rooms give a phone's whole width to the page; the enlarged reader kept its padding and was 17px narrower.
    ctx, pg = _fresh(browser, width, 844)
    try:
        open_pdf(pg, reader_site, name="phonewide", features="spread,search,lightbox")
        pg.add_style_tag(content="body{margin:0!important;padding:0!important}"
                         ".rr-reader:not(.rr-reader--lightbox){padding-inline:0!important;border-inline:0!important;margin-inline:0!important}"
                         ".rr-reader:not(.rr-reader--lightbox) .rr-reader__stage{padding:0!important;border-inline:0!important}")
        avail = pg.evaluate("document.documentElement.clientWidth")
        pg.locator(".rr-reader__btn--enlarge").evaluate("b => b.click()")     # it may sit behind More
        pg.wait_for_timeout(600)
        stage = pg.evaluate("""() => { const s = document.querySelector('.rr-reader__stage'), c = getComputedStyle(s);
            return s.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight); }""")
        assert stage >= avail - 1
    finally:
        ctx.close()


# ---- rotate (0.16.0) -----------------------------------------------------------

_TURN = """() => { const b = [...document.querySelectorAll('.rr-reader__pagebox')].find(x => x.offsetWidth && x.querySelector('.rr-reader__textlayer span'));
    if (!b) return null;
    const p = b.getBoundingClientRect(), c = b.querySelector('canvas').getBoundingClientRect();
    const t = [...b.querySelectorAll('.rr-reader__textlayer span')].find(x => /camera contract/.test(x.textContent));
    if (!t) return null;
    const r = t.getBoundingClientRect(), st = document.querySelector('.rr-reader__stage');
    return {w: c.width, h: c.height, over: st.scrollWidth - st.clientWidth,
            x: (r.left + r.width / 2 - p.left) / p.width, y: (r.top + r.height / 2 - p.top) / p.height, tall: r.height > r.width}; }"""


def _turned(pg, wide):
    pg.wait_for_function(f"w => {{ const m = ({_TURN})(); return m && (m.w > m.h) === w; }}", arg=wide)
    return pg.evaluate(_TURN)


@pytest.mark.parametrize("size", [(1280, 800), (390, 844)])
def test_rotate_turns_the_page_and_its_words_and_four_turns_bring_it_back(browser, reader_site, size):
    ctx, pg = _fresh(browser, *size, stored="single")
    try:
        open_pdf(pg, reader_site, name="turn")
        was = _turned(pg, False)
        turn = pg.locator(".rr-reader__btn--rotate")
        turn.click()
        wait_status(pg, "Page 1 of 3, turned 90 degrees.")
        m = _turned(pg, True)
        # Clockwise: what was y down the page is now y in from the right edge.
        assert m["tall"] and abs(m["x"] - (1 - was["y"])) < 0.02 and abs(m["y"] - was["x"]) < 0.02
        assert m["over"] <= 0
        pg.locator(".rr-reader__stage").focus()
        pg.keyboard.press("r")
        wait_status(pg, "Page 1 of 3, turned 180 degrees.")
        m = _turned(pg, False)
        assert abs(m["x"] - (1 - was["x"])) < 0.02 and abs(m["y"] - (1 - was["y"])) < 0.02
        turn.click()
        wait_status(pg, "Page 1 of 3, turned 270 degrees.")
        m = _turned(pg, True)
        assert m["tall"] and abs(m["x"] - was["y"]) < 0.02 and abs(m["y"] - (1 - was["x"])) < 0.02
        turn.click()
        wait_status(pg, "Page 1 of 3.")
        m = _turned(pg, False)
        assert abs(m["w"] - was["w"]) <= 1 and abs(m["x"] - was["x"]) < 0.01
    finally:
        ctx.close()


def test_a_turn_stays_with_its_page(browser, reader_site):
    ctx, pg = _fresh(browser, 1280, 800, stored="single")
    try:
        open_pdf(pg, reader_site, name="turnkeep")
        pg.get_by_role("button", name="Rotate page").click()
        wait_status(pg, "Page 1 of 3, turned 90 degrees.")
        pg.get_by_role("button", name="Next page").click()
        wait_status(pg, "Page 2 of 3.")
        _turned(pg, False)
        pg.get_by_role("button", name="Previous page").click()
        wait_status(pg, "Page 1 of 3, turned 90 degrees.")
        _turned(pg, True)
    finally:
        ctx.close()


def test_rotate_turns_both_pages_of_a_spread(browser, reader_site):
    ctx, pg = _fresh(browser, 1280, 800)
    try:
        open_pdf(pg, reader_site, name="turntwo", ready="Pages 1 and 2 of 3.")
        pg.get_by_role("button", name="Rotate page").click()
        wait_status(pg, "Pages 1 and 2 of 3, turned 90 degrees.")
        sizes = pg.evaluate("[...document.querySelectorAll('.rr-reader__canvas')].map(c => [c.offsetWidth, c.offsetHeight])")
        assert len(sizes) == 2 and all(w > h for w, h in sizes)
        assert _turned(pg, True)["over"] <= 0
    finally:
        ctx.close()


@pytest.mark.parametrize("width", [1280, 390])
def test_rotate_in_the_scroll_view_turns_the_page_being_read(browser, reader_site, width):
    ctx, pg = _fresh(browser, width, 800, stored="scroll")
    try:
        open_pdf(pg, reader_site, name="turnflow")
        pg.locator(".rr-reader__btn--rotate").click()
        wait_status(pg, "Page 1 of 3, turned 90 degrees.")
        _turned(pg, True)
        leaves = pg.evaluate("[...document.querySelectorAll('.rr-reader__leaf')].map(l => [l.offsetWidth, l.offsetHeight])")
        assert leaves[0][0] > leaves[0][1] and all(w < h for w, h in leaves[1:])
        assert pg.evaluate("(s => s.scrollWidth - s.clientWidth)(document.querySelector('.rr-reader__stage'))") <= 0
    finally:
        ctx.close()


def test_rotate_can_be_turned_off(page, reader_site):
    open_pdf(page, reader_site, name="noturn", features="spread,search,no-rotate")
    assert page.locator(".rr-reader__btn--rotate").count() == 0
    page.locator(".rr-reader__stage").focus()
    page.keyboard.press("r")
    page.wait_for_timeout(200)
    assert status(page) == "Page 1 of 3."


# ---- the image viewer (0.16.0) -------------------------------------------------

def _open_picture(pg, reader_site, file, name):
    pg.goto(reader_site.page(name, page_html(file, "png")))
    pg.wait_for_function("() => { const i = document.querySelector('.rr-reader__image');"
                         " return i && i.naturalWidth && i.parentElement.style.width; }")


_PICTURE = """() => { const R = s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.width, r.height]; },
  s = document.querySelector('.rr-reader__image-stage'), i = document.querySelector('.rr-reader__image').getBoundingClientRect(), f = s.getBoundingClientRect();
  return { pic: [i.width, i.height], frame: R('.rr-reader__image-stage'), over: [s.scrollWidth - s.clientWidth, s.scrollHeight - s.clientHeight],
    left: i.left - f.left + s.scrollLeft, top: i.top - f.top + s.scrollTop, page: document.documentElement.scrollWidth - innerWidth }; }"""


@pytest.mark.parametrize("width,height", [(1280, 720), (390, 844)])
@pytest.mark.parametrize("file", ["photo.png", "tall.png"])
def test_a_picture_shows_whole_and_turns_whole(browser, reader_site, width, height, file):
    ctx, pg = _fresh(browser, width, height)
    try:
        _open_picture(pg, reader_site, file, f"pic-{width}-{file[:4]}")
        up = pg.evaluate(_PICTURE)
        assert up["over"] == [0, 0] and up["pic"][1] <= height * 0.8
        pg.get_by_role("button", name="Rotate picture").click()
        on = pg.evaluate(_PICTURE)
        assert on["over"] == [0, 0] and on["page"] <= 0   # nothing cut off, the page no wider
        assert (on["pic"][0] > on["pic"][1]) != (up["pic"][0] > up["pic"][1])
        assert status(pg) == "Picture turned 90 degrees."
    finally:
        ctx.close()


@pytest.mark.parametrize("width,height", [(1280, 720), (390, 844)])
def test_a_zoomed_picture_scrolls_to_every_edge_in_a_frame_that_stays_put(browser, reader_site, width, height):
    ctx, pg = _fresh(browser, width, height)
    try:
        _open_picture(pg, reader_site, "photo.png", f"zoom-{width}")
        before = pg.evaluate(_PICTURE)
        for _ in range(8):
            pg.get_by_role("button", name="Zoom in").click()
        m = pg.evaluate(_PICTURE)
        assert m["pic"][0] > m["frame"][0] and m["over"][0] > 0
        assert m["left"] >= 0 and m["top"] >= 0                    # the near edges can be reached
        assert abs(m["frame"][0] - before["frame"][0]) < 1 and m["page"] <= 0
    finally:
        ctx.close()


def test_one_picture_has_no_page_buttons_and_the_frame_takes_the_keyboard(page, reader_site):
    _open_picture(page, reader_site, "photo.png", "pic-keys")
    assert not page.get_by_role("button", name="Next page").is_visible()
    page.locator(".rr-reader__image-stage").focus()
    page.keyboard.press("r")
    assert status(page) == "Picture turned 90 degrees."


@pytest.mark.parametrize("width", [360, 390])
def test_rotate_adds_no_row_of_buttons_on_a_phone(browser, reader_site, width):
    ctx, pg = _fresh(browser, width, 800)
    rows = ("() => new Set([...document.querySelectorAll('.rr-reader__toolbar button')].filter(b => b.offsetWidth)"
            ".map(b => Math.round(b.getBoundingClientRect().top))).size")
    try:
        open_pdf(pg, reader_site, name=f"rows-{width}", features="spread,search,lightbox")
        with_it = pg.evaluate(rows)
        pg.evaluate("document.querySelector('.rr-reader__btn--rotate').style.display = 'none'")
        assert with_it == pg.evaluate(rows)
    finally:
        ctx.close()
