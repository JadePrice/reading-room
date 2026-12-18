# reading-room-reader

Canonical, vendored document reader engine (PDF, image, text) shared by site-a.example (`site-a-reading-room`) and site-b.example (`site-b-reading-room`). Single source of truth for the reader; each site keeps its own data layer, collections, branding, and REST.

## Layout

```
src/rr-reader.js                 registry/loader — window.RRReader; mounts .rr-reader[data-file-url]; fallback restore, copy helper, events
src/modules/rr-reader-pdf.js     pdf viewer — single + two-page spread, page-aware search, text layer, cite panel, lightbox/fullscreen
src/modules/rr-reader-image.js   image viewer — jpg/png/gif/webp/svg, alt from data-title, fullscreen button
src/modules/rr-reader-table.js   table viewer — csv/tsv interactive grid with column sorting, filtering, pagination, and cell/row citation
src/modules/rr-reader-text.js    text viewer — txt/md/json/xml/html shown verbatim (never rendered), 1 MB cap
src/modules/rr-reader-audio.js   audio player — mp3/m4a/ogg/opus/wav/flac native <audio>, speed/skip controls, #t= deep links, and optional synced clickable transcript (2 MB cap)
src/modules/rr-reader-archive.js archived web pages — data-archive="html" (sandboxed iframe mirror) or "wacz" (ReplayWeb.page replay from rrReaderConfig.replayBase); opt-in per site
vendor/replaywebpage/            pinned ReplayWeb.page 2.5.3 (ui.js + sw.js, AGPL-3.0, unmodified; SOURCE.md, SHA256SUMS)
src/modules/rr-cite.js           copy-citation control — self-wires [data-rr-cite-copy] buttons
vendor/pdfjs/                    pinned pdf.js 6.5.438 (pdf.min.js + worker + wasm decoders); sync.sh ships it
sync.sh                          copy src/ + pdf.js into a plugin's assets/vendor/, write MANIFEST.sha256
VERSION                          semver, bump on change (must match VERSION in rr-reader.js; tested)
contract/gen_mobile_vectors.js   golden vectors (search, CSV, spread, cite wording) for the mobile app's native port -> contract/mobile-vectors.json
contract/*.schema.json           doc-search and passage (site REST responses), pages (roomkit's pages.json); tests/reading_room_reader/test_contract.py
```

Tests: `tests/reading_room_reader/` at the repo root. `test_engine_contract.py` runs anywhere; `test_reader_browser.py` drives the engine in Playwright Chromium against a generated local site (skips if Chromium is not installed).

No build step: hand-written ES5, served raw (both sites run `js_min` off).

## How a site consumes it

1. `./sync.sh /path/to/<plugin>/assets` → writes `assets/vendor/rr-reader/` (loader, every module, `VERSION`, `MANIFEST.sha256`) and `assets/vendor/pdfjs/`.
2. Enqueue the loader, then the modules the site needs (each depends on the loader handle; the pdf module loads pdf.js itself); cache-bust with `?ver=filemtime`.
3. Localize site-wide config onto the loader handle as `window.rrReaderConfig`:
   `{ pdfJsUrl, pdfWorkerUrl, docSearchUrl, passageUrl, slowLoadMs, messages:{loading,rendering,loadFailed,unsupported,slowLoad,textTooLarge,openFile} }`.
   `docSearchUrl` turns on in-document search; `passageUrl` turns on citations (Cite page, per-hit Cite, Copy quote). Leave either empty if the site has no such route.
4. Emit one mount container per document, with the fallback block inside it:
   ```html
   <div class="rr-reader" data-file-url="…" data-ext="pdf" data-mime="application/pdf"
        data-slug="…" data-title="…" data-features="spread,search"
        data-poster="…/page-1.jpg">                  <!-- optional: server-rendered page 1 -->
     <p class="rr-reader__status" data-reader-status role="status" aria-live="polite">Loading the reader.</p>
     <div data-reader-fallback>
       <a href="…/file/">Open the PDF (38 MB, 212 pages)</a>
       <a href="…/text/">Read the text</a>          <!-- where the site has a text view -->
       <a href="…/file/?download=1">Download</a>
       <noscript>
         <object data="…/file/#page=1" type="application/pdf" width="100%" height="800">
           <p>This browser cannot show the PDF here. Use the links above.</p>
         </object>
       </noscript>
     </div>
   </div>
   ```
5. Map the site palette onto the engine tokens with a `.rr-reader{ … }` bridge. The engine self-injects its full stylesheet with light (site A) fallbacks, so it works unbridged — but a dark-themed consumer **must** bridge or the chrome renders light. Nine tokens: `--rr-paper` (reader/lightbox bg), `--rr-paper-raised` (stage + inputs), `--rr-ink` (button bg + input text), `--rr-ink-soft` (status/pageinfo — keep ≥ 4.5:1 on `--rr-paper`), `--rr-ink-faint` (decorative), `--rr-rule` (borders), `--rr-accent` (button hover / pressed), `--rr-focus` (focus ring — keep ≥ 3:1), `--rr-mono`. Optional: `--rr-mark` / `--rr-mark-ink` (search-hit highlight, opaque yellow with dark ink by default; keep the pair ≥ 4.5:1). See `site-b-reading-room.css` for a worked dark bridge.

The engine's input rules are scoped `.rr-reader input.rr-reader__*` (specificity 0,0,2,1) specifically to win over host-theme input resets such as Astra's `input[type="search"|"text"]{background:…}` (0,0,1,1). If a consumer theme still overrides reader chrome, raise the bridge selector's specificity rather than reaching for `!important`.

## Static mode (no search route)

A site without a search route, such as a static reading room built by `roomkit`, puts `data-pages-url` on the container. It points to the document's page texts, `{"pages": [{"n": 1, "text": "..."}, ...]}`. The engine fetches that file once, on the first search, and searches it in the browser with `RRReader.searchPages(pages, query, limit)`. It returns the same `[{page_number, snippet}]` the routes return, so the search UI is unchanged.

- **Precedence:** `data-pages-url` wins over `docSearchUrl`, because it is set per document.
- **Matching** is site B's `doc-search` route:
  - every query word of 3+ characters (at most 8) must start a word on the page;
  - if no page has them all, the whole query is matched as plain text;
  - results come in page order, at most 50.
- **Snippet:** whitespace collapsed, 90 characters either side of the first word found.
- **Verified 2026-10-08** against the live route on 70 real site B cases (10 documents, 7 queries): page lists and snippets identical, 70/70.
- **Span:** each hit also carries `offset_start`/`offset_end` in the page's own text, as site A's route gives them (`SiteA_Search::locate`): the earliest case-insensitive occurrence of any lowercase `[a-z0-9]` term of 3+ characters, as long as that term, counted in code points as PHP's `mb_*` functions count; `null` when no term occurs. Per-hit "Cite" sends that span to the passage route.
- **Citations** need `passageUrl`; without it there is no Cite button and the page's own citation text is what readers cite. With it (0.7.0+), a page entry may carry `cite`, the site's page-scoped citation `{reference, provenance_level, ocr_confidence}` (what the passage route answers for that page):
  - "Cite page" shows it at once, with no request;
  - per-hit "Cite" still asks the route (an 8 s timeout). When that fails for any reason (offline, blocked origin, an error status, `found: false`, the timeout), the panel shows that page's `cite` with the note "The exact passage could not be resolved here; this cites the page.", and no quote or key. Without a `cite`, the old "could not be resolved" message stands.

## Large files

pdf.js 3.x already loads PDFs by byte range when the server answers `Range` (both sites do). What it cannot skip: before page 1 it reads every page's entry in the file, and in an ordinary PDF those entries sit beside each page's content. On site-b.example's 36-page, 1.8 MB contract that is 26 of 28 64 KB chunks, so most of the file arrives before anything draws, whatever options the reader passes (measured 2026-10-07). On that small file, turning off streaming and auto-fetch changed nothing. On a large one it matters: since 0.14.0 both are off, because the 41 MB, 1,769-page R030680 PDF otherwise kept downloading after page 1 was up (measured 2026-12-15; turning off auto-fetch alone did not stop it).

So the engine offers a **poster**: `data-poster` names an image of page 1 that the site already renders (site-b.example uses WordPress's PDF preview, `…/thumb/?size=large`). It shows at once, with alt text naming the document, and gives way to the real page when that has drawn. Not used for a `#page-N` deep link. A poster that fails to load is dropped silently. Serve file URLs that name their bytes (`?v=<sha256 prefix>`) with a long private cache, so the reader's range requests are paid once per reader.

## Fallback contract

The reader is progressive enhancement over a page that already works. The rule: **the reader may only add to the page; every failure ends in a status line plus working links, never a blank box.**

- **No JS, or the script never arrives:** people get the `[data-reader-fallback]` block as rendered. So it must be real links, not a "Preparing…" line. The `<object>` embed sits in `<noscript>` so JS users never download a large PDF twice; its inner content is what browsers that cannot show PDFs inline (Android Chrome, some iOS) display. Do not use a bare `<iframe>`: it shows a blank box on those browsers and gives screen readers nothing.
- **JS on, reader fails after mounting** (pdf.js missing, corrupt or unreachable file, broken image, text over 1 MB): the loader kept a copy of the fallback block at mount and `RRReader.fail()` puts it back under the status message. A site with no fallback block gets a plain "Open the file" link instead.
- **Slow load:** after 20 s without a parsed PDF the fallback links appear while loading continues; if the PDF arrives, the reader takes over.
- Everything outside the mount (metadata, citation text, open/download buttons) is the site's and is never touched.

## Features and events

`data-features` is a token list (`spread`, `search`, `lightbox`, `fullscreen`, `no-cite`, the 0.14.0 opt-outs `no-scroll`, `no-scrubber`, `no-rotate` (0.16.0), `no-share`, `no-download`, `no-adjust`, `scroll-phone` (0.17.0) to open in the scroll view under 760px, and `spread-pairing=book` to keep page 1 alone; records pair (1,2)(3,4) by default). Search needs `docSearchUrl` or the container's `data-pages-url`. Absent means `spread` + `search` on, `lightbox` + `fullscreen` off. Citations follow `passageUrl`, not the list (templates predating the token keep them); `no-cite` opts out.

The loader dispatches bubbling DOM events on the mount: `rr-reader:ready` (`{total}`) and `rr-reader:pagechange` (`{pages, total, slug}`). Site code can follow the reader without touching the engine; this is the hook for per-page panels (machine translation, read-aloud).

## pdf.js pin

pdf.js is pinned at **6.5.438** (upstream's `legacy` build) in `vendor/pdfjs/`. Upgrading it is an engine change with its own test run, never a drop-in.

- **It is an ES module.** The reader loads it from `rrReaderConfig.pdfJsUrl` and it sets `window.pdfjsLib`. Don't enqueue it as an ordinary script: that only logs a syntax error, and the reader then loads it anyway. The two files keep a `.js` name, because a server without a type for `.mjs` would have the browser refuse them.
- **The decoders.** JPEG 2000 and JBIG2 scans and ICC color are decoded by the files in `wasm-<version>/`, which must sit beside `pdf.min.js` under their own names. They load only when a page needs one. A Content-Security-Policy needs `'wasm-unsafe-eval'` in `script-src`; without it pdf.js uses the slower `_nowasm_fallback.js` files for scans.
- **Browsers.** Upstream's legacy build supports Chrome 125, Safari 18 and Firefox ESR or newer. Older browsers (no `URL.parse`), and any browser the new one fails to load in, get pdf.js 3.11.174 from `fallback-3.11.174/`, the last version with their support; if that fails too, the page's open, download and text links come back. The fallback has an unpatched hole (CVE-2024-4367), which `isEvalSupported: false` closes: never remove it.
- **The text layer** uses `pdfjsLib.TextLayer`, or `renderTextLayer` in the fallback; under a pdf.js with neither the pages still render but the mount gets `data-text-layer="unavailable"` (selection and in-page highlight are gone, server search still works).

The vendored files are upstream's, byte for byte, renamed from `.min.mjs`: `pdfjs-dist@6.5.438` `legacy/build/` and `wasm/`, from the npm package, whose sha512 matched the registry's on 2026-12-17. The PDF-scripting sandbox (`quickjs-eval`) is left out: the reader never runs scripts in a PDF. `tests/reading_room_reader/test_engine_contract.py` fails if a file changes without this table changing with it.

| File | sha256 |
|---|---|
| `fallback-3.11.174/pdf.min.js` | `5b5799e6f8c680663207ac5b42ee14eed2a406fa7af48f50c154f0c0b1566946` |
| `fallback-3.11.174/pdf.worker.min.js` | `feabdf309770ed24bba31a5467836cdc8cf639c705af27d52b585b041bb8527b` |
| `pdf.min.js` | `522ad2c83bc8a0010e7f0cc60d0892b77c8d2bf2c9702dc12288311d94270f42` |
| `pdf.worker.min.js` | `b4c8353ded0d88d2e2009574a29eb4e0c3ff7e942ecdf51ef5f71566a9667f31` |
| `wasm-6.5.438/jbig2.wasm` | `466f45c2a61a698152fb5400c27e56ff2ceb73dcb71fde3fc366a502308eaab0` |
| `wasm-6.5.438/jbig2_nowasm_fallback.js` | `70150223396487e1ccfef7eac61fc780074ad7fcc9e843b702a8a3bc23107494` |
| `wasm-6.5.438/openjpeg.wasm` | `7ea4b2b04613370ad4e9c1162da750cc88b4b176eac0d0c164b3caff23fc0a46` |
| `wasm-6.5.438/openjpeg_nowasm_fallback.js` | `2855f1590e7fd7abbbf204cd13a5c09d30c92fe2c9313fb72b64aa763fe8b4f3` |
| `wasm-6.5.438/qcms_bg.wasm` | `663d86126d5f5fcb1c61490f94353e2a8375660b8c5498ab3ebab5a34b08800e` |

## Features

Single + two-page spread (record pairing (1,2)(3,4) by default, or book pairing with the cover alone on the right half via `spread-pairing=book`, shared-height leaves, the default at 760px and wider until the visitor picks a view with the toggle, mobile-forced-single < 760px, a viewport-tall stage where the spread fits), page-aware in-document search + `#page-N` deep-link + selectable/highlighted text layer, zoom, keyboard nav, plus opt-in lightbox + fullscreen. Each capability is gated by the container's `data-features` attribute (`spread`, `search`, `lightbox`, `fullscreen`); `spread` and `search` default on, `lightbox` and `fullscreen` default off.

## Accessibility

Verified WCAG 2.2 AA on both consumers (light site A + dark site B), desktop and 375px mobile:

- **Contrast** — toolbar text/icons, status line, page total and page/search inputs clear 4.5:1 against their own surface in both palettes (text uses `--rr-ink-soft`, never the faint token). Control borders (page input, search input, Cite buttons) use `--rr-control-border`, defaulting to `--rr-ink-soft`, so they clear the 3:1 non-text minimum (the 2026-09-27 audit measured the old `--rr-rule` borders at 1.49:1). A dark bridge must keep `--rr-ink-soft` light enough to pass.
- **Touch targets** — every button and input is ≥ 44×44 (base button has `min-width:44px` so single-glyph match-nav buttons qualify).
- **Keyboard** — stage is focusable (`role="document"`); Arrow/PageUp/PageDown page, `+`/`-` zoom, Enter in search jumps to next match, Esc closes the lightbox.
- **Lightbox** — opens as `role="dialog"` `aria-modal="true"`, moves focus into the stage, traps Tab / Shift+Tab within the reader's controls while open, and returns focus to the trigger on close.
- **Reduced motion / reflow** — button transitions, the image module's zoom and box transitions and its transcript scroll drop under `prefers-reduced-motion` (`test_engine_contract.py` holds every module that moves to it); toolbar wraps and spread forces single below 760px with no horizontal scroll.

**Re-verify per release:** `tests/reading_room_reader/test_reader_browser.py` runs axe (WCAG 2.0–2.2 A/AA) over the mounted reader with search results and the cite panel open, checks every visible control is ≥ 44×44, and drives keyboard paging and the lightbox focus trap. The claims above hold for the engine's own palette; each site's bridge still needs a live audit.

## Releasing the engine

1. Change `src/`, then bump `VERSION` and `var VERSION` in `src/rr-reader.js` together (`test_engine_contract.py` checks they match).
2. Run `PYTHONPATH=. pytest tests/reading_room_reader tests/roomkit -q` from the repo root (browser tests need Playwright Chromium).
3. Regenerate the mobile app's reader vectors: `node reading-room-reader/contract/gen_mobile_vectors.js` (`tests/reading_room_reader/test_mobile_vectors.py` fails until you do). If `contract/mobile-vectors.json` changed, the glass-government-mobile app now reports contract drift: run its `tools/refresh-contract.sh`, which copies the vectors into its fixtures, and fix its native port until its tests pass.
4. Re-vendor into each site with `./sync.sh <plugin>/assets`, which writes `MANIFEST.sha256`; a drift check then reports the site copy against this engine. Deploying the plugin is the site's own release.
5. Re-vendoring pdf.js: replace the files in `vendor/pdfjs/` with the upstream `pdfjs-dist` legacy build and name the `wasm-` folder for the new version, compare them with the published package, update the table under "pdf.js pin", and run the tests. A different major needs the text-layer work described there.

The roomkit room ships `src/` and `vendor/pdfjs/` as they are in this repo, under fingerprinted names; a rebuild picks up a change with no sync step.

## Provenance

Lifted verbatim (behavior-identical) from site-a-reading-room's `site-a-reader.js` + `site-a-reader-pdf.js`, neutral-namespaced (engine v0.1.0). v0.2.0 folds in the site B reader's lightbox + fullscreen behind `data-features` flags. v0.2.1–0.2.2 add the a11y/mobile polish above (tokenized search input, AA status contrast, 44px targets, lightbox dialog semantics, input specificity over theme resets). v0.2.3 traps focus inside the open lightbox. v0.3.0 adds `rr-cite.js`.

v0.4.0 (2026-10-07) reunifies the engine after site-a.example forked it on 2026-06-28 (an in-place edit of the vendored copy on the site A host; site A has since run its own `assets/js/site-a-reader*.js`). It takes from the site A fork the image and text modules and the passage-backed citation panel (Cite page, per-hit Cite, Copy quote), and keeps the site B lineage's lightbox, fullscreen and 44px inputs. Also: the fallback contract and restore-on-fail, search snippets highlighted as text nodes (0.3.0 escaped then highlighted, so a query of "amp" broke `&amp;`), copy with an execCommand fallback that announces failure, 3:1 control borders, the pinned pdf.js shipped by `sync.sh`, `MANIFEST.sha256`, lifecycle events, and the first tests.

Do not edit the vendored copies in a plugin; edit here and re-sync. The 06-28 fork is what happens otherwise; a drift check compares each site repo's vendored copy with this engine (`engine-behind` / `engine-forked`), and its files check holds the served copy to the site repo. A document-page probe on each site checks the no-JS contract.

v0.4.1 (2026-10-07), from the first live check of 0.4.0 on site-b.example: search-hit marks are opaque with their own ink (the translucent 0.4.0 mark inherited site B's light text and failed contrast; the axe test now runs a dark bridge too), and when a slow PDF arrives after the fallback links were restored, the reader removes them and clears `data-reader-failed`. `slowLoadMs` (default 20000) sets when those links appear.

v0.5.0 (2026-10-07): `data-poster`, a server-rendered page-1 image shown while pdf.js loads (see Large files).

v0.7.0 (2026-10-15): static search hits carry the hit's span (site A `locate` semantics) so per-hit Cite works in static mode; a page's `cite` in pages.json serves "Cite page" with no request and is the fallback when the passage route fails or times out (8 s). Sites on 0.6.0 lose nothing: without `cite` and without static mode the panel behaves as before. For roomkit's passage citations.

v0.8.0 (2026-10-21): the image module shows multi-page scans with page images and OCR boxes from pages.json (a transcript pane beside the image, box and token linked); `rr-reader-table.js` shows CSV/TSV as a sortable, filterable, paged grid with row and cell citations and a 5 MB cap; pdf.js opens with `isEvalSupported: false` (CVE-2024-4367); the image module's motion stops under `prefers-reduced-motion`; a table that fails to load removes its controls before the fallback links; the text module stops reading at its 1 MB cap as the file streams in (from the standalone repo), so a response with no content-length is capped too. Sites on 0.7.0 lose nothing by staying; re-sync to get the security fix.

v0.11.0 (2026-11-10): on screens under 760px the toolbar sits on two rows at most (three at 320px before). Prev, the page field, Next and zoom stay on the first row; the find field folds behind a "Search" button (`aria-expanded`, reveals the same input and focuses it) and Cite page, Enlarge and Fullscreen fold behind a "More" button (`aria-expanded`, Escape closes it and returns focus to it). Every control keeps its 44px target and its accessible name, and the original Tab order. The desktop toolbar is unchanged and shows neither new button. The enlarged reader shows its controls directly. Also in 0.11.0: a page now fits the phone frame (scale floor 0.3). Also in 0.11.0: records open as page pairs on desktop, (1,2)(3,4), so a two- or three-page letter never opens on a half-empty spread (a lone last page sits on the left; a one-page record is centered). Book pairing (page 1 alone on the right, then (2,3)) stays as an option: add `spread-pairing=book` to `data-features`. The visitor's saved view choice (`rrReaderView`) still wins; phones are unchanged. Sites on 0.10.0 lose nothing by staying; re-sync to get the shorter phone toolbar.

v0.18.0 (2026-12-17): **pdf.js 6.5.438**, from 3.11.174, whose one known hole (CVE-2024-4367) had no upstream fix and was closed by an option. What a visitor sees should not change. Browsers older than Safari 18 or Chrome 125 keep 3.11.174. A site that syncs this must ship the `wasm-` and `fallback-` folders and stop enqueueing `pdf.min.js`.

v0.17.0 (2026-12-17): `scroll-phone` in `data-features` opens PDFs of two or more pages in the scroll view on screens under 760px, until the visitor picks a view; a saved choice still wins, and the Scroll button goes back to one page at a time. Off unless a site asks for it (site-a.example does, through its room pack). The scroll view draws three pages ahead of the screen and one behind, so a flick does not land on a blank page; the page being read is drawn first, a page still loading says so in its place, drawn pages are named ("Page 12") for screen readers, and the status line speaks when the scrolling rests, not for every page passed.

v0.15.0 (2026-12-16): **Page text**, a button that puts the page's text beside the page (under 760px it takes the page's place; tap again to go back). Needs `data-pages-url`; starts closed, shows one page at a time (or the scroll view), marks search words, works in the enlarged reader; `no-text-view` opts out. Above the text it says how the text was made, from the page's `source` in pages.json: `pdf-text` (stored in the PDF), `apple-vision`, `tesseract` or `doctr`. A page without a `source` says "not recorded"; the reader never guesses.

v0.15.1 (2026-12-16): on a phone the enlarged reader is no longer narrower than a page that already runs edge to edge.

v0.16.0 (2026-12-16): **Rotate page**, a button (and the R key) that turns the page on screen a quarter turn clockwise, for sideways scans and photos published as PDFs. In the two-page view both pages turn. Each page keeps its turn until the visitor leaves; nothing is stored and the file is untouched. Selection and search marks turn with the page, as they now do on a PDF whose pages carry their own rotation. `no-rotate` opts out. The **image viewer** was repaired with it: a picture opens whole, turning or zooming it no longer cuts it off or puts an edge out of reach, its frame takes the keyboard (R, plus, minus), and a single picture shows no page buttons.

v0.14.1 (2026-12-16): upright pages fill the frame's width and the frame scrolls down them (before, a whole page was fitted to the window's height, so a letter page on a laptop was 480px wide beside empty space); pages wider than tall still show whole; zooming out gets the whole page back. Turning the page starts at its top, and a search result scrolls to its first hit. Enlarge now always draws at least as large as the page view: less padding, the slider and buttons on one row from 1100px, the status line kept for screen readers only, and a higher size limit.

v0.14.0 (2026-12-15), for the 1,769-page R030680 record and modeled on how archive.org's BookReader is laid out (no code from it):
- **Loading:** `disableStream` + `disableAutoFetch`, so only the shown pages' byte ranges are fetched. On that 41 MB record: 2.4 MB of PDF instead of 24 MB (and still going) eight seconds after page 1.
- **Layout:** the page comes first; the slider and controls sit in one bar under it, as symbols (aria-label and title carry the names). Search, chapters, visual adjustments and downloads open in a drawer that starts closed, one section at a time.
- **Scroll view** (`no-scroll` opts out): pages one under another; only those near the screen are drawn.
- **Slider** (`no-scrubber`): chapter marks, and a small picture of the page when a drag rests.
- **Chapters:** `data-chapters='[{"page":78,"title":"..."}]'`, in page order.
- **Share** (`no-share`): copies a link to the page; takes in the site's `[data-rr-share-options]` from its `[data-rr-share-home]`. `data-share-url` is the address it copies.
- **Downloads** (`no-download`): shown when the site lists files in `data-downloads='[{"label","url","note","external"}]'`; adds the page texts as .txt and the current page as PNG.
- **Visual adjustments** (`no-adjust`): brightness, contrast, invert, grayscale, on screen only, never saved.
- **Keys** work anywhere in the reader except its fields (Left/Right, PageUp/PageDown, Home/End, +/-, R to rotate) and leave Ctrl, Alt and Cmd shortcuts alone. **Swipe** turns pages on touch screens.

v0.12.3 (2026-11-25): on a phone the reader draws no "More" menu that would hold one button. With citing off, Enlarge was the menu's only item and sat behind a tap; it now shows in the toolbar itself. With both Cite page and Enlarge the menu is as before.

v0.12.2 (2026-11-14): a drag that starts on a word and ends in blank space keeps the text it crossed in Chromium 156 and later. That browser stopped extending a selection while the pointer is over the unselectable block behind the text, so the selection came back empty; over blank space the reader now extends the selection to the nearest text itself.

v0.12.1 (2026-11-11): a page is never drawn wider than its frame. The 0.3 scale floor had made a wide scan (an FBI Vault page, 840pt) 252px in a 320px phone's 241px stage, so it scrolled sideways; the width fit now wins over the floor. Two shown pages read "Pages 1 and 2 of 3" (was "Page 1 and 2"), here and in read-aloud. Tests: `test_page_fits_its_frame_on_phones[wide.pdf]` in `tests/reading_room_reader/test_reader_browser.py`.

v0.12.0 (2026-11-11): selecting text on a born-digital page works like a PDF viewer. Before, the transparent words sat apart on the text layer, so a drag that started in a margin or between lines selected nothing. Now a press in blank space anchors at the nearest word and the drag extends from there, and the pdf.js "end of content" block behind the words keeps a drag from jumping to the end of the page. Scanned pages still have no text layer (their text is OCR in `pages.json`, not in the PDF); the read-aloud panel's "Show page text" is where that text can be selected. Tests: the three `test_a_drag_*` cases in `tests/reading_room_reader/test_reader_browser.py`.

v0.9.0 (2026-10-28): the PDF module opens like archive.org BookReader's book view. At 760px and wider it shows the two-page spread unless the visitor chose single view (the toggle still saves `rrReaderView`; nothing is saved until they use it). The cover sits alone on the right half and every spread is drawn at one size. Where a spread fits, the stage is as tall as the viewport less `--rr-stage-chrome` (default 10rem; a site may set it), so pages fit a known height. Before, the stage had only a max-height and the fit read whatever height the last render left, so a small first page kept every page small (0.5x at 1280x800 in roomkit's site A room). A page zoomed wider than the stage now scrolls from its left edge (`justify-content: safe center`). Behavior is taken from BookReader, not code: BookReader is AGPL-3.0. Sites on 0.8.0 lose nothing by staying; re-syncing changes what their visitors see first, so check the site's layout gives the reader room.

v0.6.0 (2026-10-08): static mode. `data-pages-url` and `RRReader.searchPages` give in-document search without a route (see Static mode). A slow search answer can no longer overwrite a newer one. Sites on 0.5.0 lose nothing by staying there; no re-sync is needed unless a site wants static search.

2026-10-07: site-a.example runs the engine again (site A's plugin 0.8.0, release 20261007_221512), vendored by `sync.sh` into `site-a-reading-room/assets/vendor/rr-reader/`. site A keeps its own look by scoping its button and stage rules under `.site-a-rr`, because the engine's stylesheet loads last and wins a tie between single classes. Both sites now vendor the same engine, and a drift check reports no drift for either. The fork's `assets/js/site-a-reader*.js` stays for one release, unreferenced, for pages the edge still holds.
