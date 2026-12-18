"""The room's output, pinned byte for byte, one golden file per case.

A golden file is the whole rendered tree, every file under an `=== path ===` header, lock
included. The engine is a stand-in (`golden/engine/`), so an engine release does not move
these files; only the template, the shipped packs and the build do.

A difference here is a change to every page a site serves. Never regenerate a golden file
to make this pass; when a change is meant to alter the output, say which and why in the
commit that replaces it, and add a line here.

    plain           packs/default, more than 12 groups (the jump list folds)
    example         packs/example: cards, empty groups shown, the light/dark toggle
    example-folded  packs/example with more than 12 groups, under another mount, noindex

plain.txt was pinned on roomkit 0.3.0's string template before the Jinja port and has
moved on purpose since.
example.txt and example-folded.txt were pinned on 2026-11-13.

2026-11-17, all six moved: the MLA/Chicago/APA citation tabs and their CSS, and text-only
records' read-aloud with its pages.json. The `max(12px, ...)` font floors that were in the
working tree were removed before these were written, because the owner rejected the 12px rule.

2026-11-24, generous search: room-search.js gained the tier hooks, so its bytes, fingerprinted
name and the hashes that name it moved in `example` and `example-folded` (corpus search on).
The packs set no search_generous, so nothing else in them changed. `plain` has no search.

2026-11-25, all three moved (the owner's Reading Room follow-up: SEO, display, duplicates): a
group's count in index.html is read to screen readers as "(2)" (room__sr parentheses, unchanged
on screen), so the section headings and index.html's hash in the lock moved. Nothing else did.

2026-11-26, optional pack labels notes_heading and notes_hint: room.css gained one rule
(#room-content .room__notes-hint), moving its fingerprinted name in every page and the lock.
Default/example packs set neither label, so no page HTML changed.

2026-12-01, site A frontend antipattern fixes Milestone 1: room.css and search.css replaced
border-left >1px stripes with 1px rules/surface tints, flattened [data-room-compact]
desktop finder rows and unclipped Sort, and raised .room__field label to 0.85rem. Only
room.css's content, fingerprinted name in every page, and the lock moved; no page HTML
changed.

2026-12-05, summaries are tidied at manifest load (manifest.tidy_summary, the app's rule): the
fixture's "A  summary<TAB>with   odd<LF>whitespace ..." now reads "A summary with odd
whitespace ...". Meta descriptions, the lede, the card and the pagefind input moved, and the
hashes of the pages and files that carry them. Nothing else did.

2026-12-05, Task 3 (offline page for search navigations): offline/index.html gained one
sentence ("Search needs a connection.") and sw.js gained the excluded-navigation fallback;
the worker's cache version now also hashes the worker source. Only offline/index.html, sw.js,
the lock and the hashes that name them moved (in the packs with the PWA on, and the offline
page where it is built); no other page changed.

2026-12-05, Task 4 (record page at the largest text step on phones): room.css lets the record
jump tabs wrap whole words (never break inside one) and wraps the topline so the theme pill
drops below the breadcrumb with a gap. Only room.css's content, its fingerprinted name in
every page, and the lock moved; no page HTML changed.

2026-12-06, PWA parity follow-up: chrome.css drops nowrap / lets .room-chrome__home wrap
cleanly at 200% font size (plain, example, example-folded), and room-search.js splits
multi-word strict hits into tight before loose (example, example-folded). Only asset contents,
their fingerprinted names across pages, and lock hashes moved.

2026-12-09, lazy rendering: room.css gives .room__section content-visibility:auto with
contain-intrinsic-size:auto 640px, so an index's off-screen groups skip style and layout (site A's
489-card index spent 1.6 s there on Lighthouse mobile). Only room.css's content, its
fingerprinted name and the lock moved; no page HTML changed.

2026-12-13, search box at 200% text: room.css gives .room__field one column,
minmax(0,1fr), so a wide font no longer pushes the search box off a phone screen. Only
room.css's content, its fingerprinted name and the lock moved; no page HTML changed.

2026-12-13, Clear button at 200% text: room.css lets the finder's Search and Clear wrap, so Clear
stays on a 320px screen. Only room.css's content, its fingerprinted name and the lock moved; no
page HTML changed.

2026-12-13, header dropdown exclusivity (Desktop Safari review): chrome-header.html adds
name="room-chrome-nav" to each .room-chrome__group <details> (moving example and
example-folded HTML), and room.js adds toggle/outside-click/Escape dismiss handling (moving
room.js's fingerprinted name across all three, and the lock hashes).

2026-12-15, R030680 record page (all six moved): the share handler and its CSS moved from
room-collections.js/collections.css into room.js/room.css (record pages share too, pack
features.share-records, plus copy-link and native modes), and room.css gained the full-width,
folding attachment list. Only room.css and room.js, their fingerprinted names in every page,
the worker's cache version, site A's mobile catalog (it names the assets) and the lock moved; the
fixtures carry no attachments, no "About these records" note and no record header, so no record
markup changed (tests/roomkit/sites/test_record_notice_and_share.py, tests/roomkit/test_attachment_links.py).

2026-12-15, the site A favicon (one pack): theme/icon.png is now the rounded-handle logo on
its cream tile, rendered from pwa/any.svg (owner: the new logo, with a background so it does not
vanish in dark mode). Only the icon's fingerprinted name in every page, its asset entry, the
pack hash, the mobile catalog's name and the lock moved.

2026-12-15, all moved (owner, the reader focused on the document): the attachments section sits
under the reader with each file listed once, the header's share buttons fold into one Share
button, PDF mounts carry data-downloads (and data-share-url / data-chapters where set), and
room.css and room.js changed with them. No record text changed.
Same day, room.css again: the top of a record page is cut to a few lines (one-line breadcrumb,
summary and long notice) so the document starts higher.

2026-12-16, reader 0.14.1 and the wide reader (owner: empty space beside the document, Enlarge
drew it smaller): the reader's PDF module and loader, and room.css's rule from 1240px, moved,
with their fingerprinted names in every page and the lock. site A's golden also gains the dark logo
and the dark header, menu and footer colors (identity.logo.src_dark); no other pack sets one.

2026-12-16, the document up the page on a phone: the record page's jump links come before its
notice in the source, and room.css draws the phone header as a title, one row of links and the
notice. room.css's name moved in every page and the lock.

2026-12-16, one frame around the document: the rules that drop the reader's inner frames, and run
it edge to edge on a phone, moved from site A's theme to room.css, with a side inset for the status
line on phones. room.css, its name in every page and the lock moved; no page HTML changed.

2026-12-16, what a record is: a record that is not a PDF names its format beside a symbol on its
card (room__media), and room.css keeps a video inside the page. The index, room.css and the lock moved.

2026-12-17, pdf.js 6.5.438: pdf.js is an ES module now, which the reader loads itself, so a PDF
record's page drops the pdf.min.js script tag. Only that line and the page hashes moved.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from roomkit import build as B
from roomkit import search as S
from roomkit.manifest import parse

GOLDEN = Path(__file__).resolve().parent / "golden"
ENGINE = GOLDEN / "engine"


def _base() -> dict:
    return json.loads((GOLDEN / "manifest.json").read_text(encoding="utf-8"))


def _plain():
    m = _base()
    filler = m["documents"][1]
    m["documents"] += [dict(copy.deepcopy(filler), slug=f"filler-{i}", title=f"Filler {i}",
                            index={"group": f"Group {i}", "facets": {"year": str(2010 + i)}}) for i in range(10)]
    return parse(m), {}


def _example():
    m = _base()
    m["site"]["template"] = "example"
    return parse(m), {}


def _example_folded():
    m = _base()
    filler = m["documents"][1]
    m["documents"] += [dict(copy.deepcopy(filler), slug=f"filler-{i}", title=f"Filler {i}",
                            index={"group": f"Group {i}", "facets": {"year": str(2010 + i)}}) for i in range(10)]
    m["site"]["template"] = "example"
    return parse(m), {"mount": "/records/", "noindex": True}


CASES = {"plain": _plain, "example": _example, "example-folded": _example_folded}
CORE_CASES = tuple(CASES)


def golden_file(case: str) -> Path:
    return GOLDEN / f"{case}.txt"


def golden_bytes(files: dict[str, bytes]) -> bytes:
    """A rendered tree as a golden file: every file under an `=== path ===` header. A mapped
    theme's fonts and images, and a PWA pack's icons (assets/pwa/), are pinned by hash and
    size, not as bytes in a text file."""
    return b"".join(f"=== {p} ===\n".encode()
                    + (f"sha256 {B.sha256(files[p])} {len(files[p])}".encode()
                       if p.startswith((B.THEME_DIR, "assets/pwa/")) else files[p])
                    + b"\n" for p in sorted(files))


def render_golden(case: str, cases: dict | None = None) -> bytes:
    m, kw = (cases or CASES)[case]()
    assert not m.refusals, m.refusals
    return golden_bytes(B.render(m, engine=ENGINE, indexer=S.stand_in, **kw))


@pytest.mark.parametrize("case", CORE_CASES)
def test_output_is_byte_identical_to_the_golden_file(case):
    want = golden_file(case).read_bytes()
    got = render_golden(case)
    if got != want:
        at = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
        pytest.fail(f"{case}: output differs from {golden_file(case).relative_to(GOLDEN.parent)} at byte {at}: "
                    f"got {got[max(0, at - 60):at + 60]!r}, want {want[max(0, at - 60):at + 60]!r}")


def test_the_core_golden_cases_cover_both_layouts_the_toggle_and_the_folded_jump_list():
    plain, ex, folded = (render_golden(c).decode() for c in CORE_CASES)
    assert "room__groups--rows" in plain and "<details><summary>Jump to group (14)" in plain
    assert "room__groups--cards" in ex and "room__groups--cards" in folded
    assert 'data-room-theme-key="riverbend-scheme"' in ex and "data-room-theme-key=" not in plain
    assert "room__toggle\" data-room-toggle" in ex and "room__toggle\" data-room-toggle" not in plain
    assert "<details><summary>Go to a department" not in ex and "<details><summary>Go to a department (14)" in folded
    assert "No records have been released for this agency yet." in ex  # the pack shows empty groups
    assert 'name="robots" content="noindex, nofollow"' in folded and '"/records/' in folded
    for out in (plain, ex, folded):
        assert '<header class="room-chrome room-chrome--head">' in out and "=== assets/theme/" not in out
        assert "room__download" in out and "data-poster=" in out and 'data-ext="txt"' in out
    assert 'class="room-chrome__group"' in ex  # the pack's nav group
