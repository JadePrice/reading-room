# roomkit

A reading room as static files, built from a site's manifest of its public documents.

roomkit renders a document archive into plain files: an index, one page per record with the shared reader mounted on it and a no-JS fallback, the site's own citation text, the original's sha256, and a `pages.json` of page texts. It reads a manifest and writes only its output directory. It has no publish step of its own: publishing is a separate, human decision.

This is the public part of roomkit. The sites roomkit publishes for in the source repository (their exporters, parity checks against their live WordPress rooms, publish, cutover and rollback scripts, and their packs) are the sites layer, `sites/` ([sites/README.md](sites/README.md)), which the public mirror leaves out.

## Commands

```bash
PY=python3   # with Jinja2, jsonschema and PyYAML installed
$PY -m roomkit.exporters.folder DIR > M.json                     # a folder of PDFs + documents.json -> a manifest
$PY -m roomkit.cli build  --manifest M.json --out DIR [--json]   # validate, then write the room
$PY -m roomkit.cli check  --manifest M.json --out DIR [--json]   # rebuild in memory, compare; changes nothing
$PY -m roomkit.cli status --manifest M.json --out DIR --json     # unbuilt | stale | current | refused, and the next command
$PY -m roomkit.cli diff --old OLD/room.lock.json --new NEW/room.lock.json [--json]  # purge + remove lists
$PY -m roomkit.cli gate --out DIR [--max-bytes N] [--json]       # links into the mount land on a file; no file over 25 MiB
$PY -m roomkit.cli pack import --map PACK/tokens.map.json [--write]  # pack tokens from a design-tokens file
$PY -m roomkit.cli pack port --from PACK_A --to PACK_B [--from-manifest M] [--to-manifest M]  # porting A's options to B: a checklist; changes nothing
$PY -m roomkit.cli vendor write --to /path/to/app/room     # copy the core into the host application, pinned
$PY -m roomkit.cli vendor check --to /path/to/app/room [--json]  # its drift; changes nothing
```

`build`, `check` and `status` take `--site-pack DIR` (the site pack, below). Without it, the manifest's site's pack (`site.template`), else `packs/default/`. `build` also takes `--mount /staging-path/ --noindex` for a staging copy served at another path, whose canonicals stay on the live URLs.

Exit codes: 0 ok; 1 refused rows (build) or a difference (check, gate); 2 the manifest cannot be read at all.

`roomkit --help` lists every subcommand present. With the sites layer in place it also has `parity`, `pack theme` and `status --matrix`, which the public copy does not.

## Chapters for a long record

A site pack's `chapters` maps a record's slug to `{note, start, list: [{page, title}]}`, with pages in order. The reader lists them, marks them on its slider, and the page shows the note with a "Start at page N" link above the document. Titles are editorial text: check each start page against the PDF. `pack.py` refuses pages out of order; site A's R030680 record is the example.

## Folding a long notice

A pack's `notice_leads` maps a record's slug to the one line that stays in view (120 characters at most). With it, a notice of more than two paragraphs folds to its heading, that line and "Read the full note". Without it the notice is never folded, so no warning is hidden by default.

## A folder of PDFs, start to finish

`exporters/folder.py` is the exporter that needs no particular website. Put the PDFs in a folder with a `documents.json` beside them (the shape is in the module's docstring: a `site` block, then one row per PDF with `file`, `title` and `sha256`, and optionally `date`, `group`, `source_url` and `summary`):

```bash
$PY -m roomkit.exporters.folder ~/records > manifest.json
$PY -m roomkit.cli build --manifest manifest.json --out room --site-pack roomkit/packs/example
$PY -m roomkit.cli gate --out room
```

It runs pdftotext and pdfinfo (poppler) for the page texts, and refuses a PDF whose bytes do not hash to its `sha256`, a page-count disagreement between the two tools, a file outside the folder, a `source_url` that is not `https://`, and two files that make the same slug. The room links to each PDF at the site's `files_path` (default `/files/`) and never copies one.

## The site pack

Every room uses one page template (`templates/room/`). Anything a site can change is in its **pack** (`pack.json`: identity, tokens light and dark, labels, layout, features, chrome); anything not in a pack is the same for every site. roomkit ships two: `packs/default` (the plain room, rows) and `packs/example` (an invented site with cards, a light/dark toggle, a nav group and footer columns). What a pack may hold and every check it must pass: [packs/README.md](packs/README.md).

A pack's tokens must pass WCAG contrast, light and dark, at build time. `extra_css` must be scoped under `#room-content`. A template that branched on which site it renders would fail `tests/roomkit/test_generic.py`: give one pack another's layout, labels, features and chrome, and every page is byte-identical to the other's.

Features a pack can turn on are listed under `features` in `packs/pack.schema.json`, all off unless the pack says so: among them `corpus-search` (a Pagefind index, `search.py`), `facet-pages` and `sitemaps` (`browse.py`), `entities`, `collections`, `topics`, `passage-cite` and `read-aloud`. A feature that needs data reads its own optional manifest block, documented in the module that owns it.

### Porting features from one site to another

When one site has grown a feature another should get, start from `pack port`, not from memory. Give it both packs and both sites' exported manifests (a publish dry run leaves `manifest.json` in its folder). It lists every `features` switch and `layout` key the source sets and the target does not, in four groups:

- **ready**: the target's export already has the data the option reads, so the change is to the pack only;
- **needs another option first**, such as the gallery, which works only with the rows layout;
- **needs data**: the target's exporter does not write what the option reads yet, so turning it on alone draws nothing;
- **the site's own look** (`style`, `toggle`): listed so nothing is missed, never something to port.

It also lists record fields the source's exporter fills and the target's does not, such as citation styles, which no switch names and roomkit never composes, and size hints for a smaller corpus. Option names and meanings come from `packs/pack.schema.json`. What each option reads is `pack_port.NEEDS`, and a test fails if that names an option the schema no longer has. Read the checklist, decide what fits the target, then change its pack and exporter.

## What a build writes

```
index.html                   the list of documents
404.html                     what a missing path gets
<slug>/index.html            one page per document
<facet>/<value>/index.html   one page per facet value (features.facet-pages)
sitemap.xml                  every served page by its live URL (features.sitemaps)
<slug>/pages.<hash>.json     page texts, when the manifest carries them
assets/room.<hash>.css       the shared template's styles, the room's chrome, the pack's tokens
assets/room.<hash>.js        the index finder and the light/dark toggle
assets/room-search.<hash>.js the corpus-search finder and suggestions (features.corpus-search)
pagefind/                    the Pagefind index (features.corpus-search)
assets/room-search-tiers.<hash>.js   generous search's fallback tiers (pack search_generous)
assets/search-vocab.<hash>.json      the vocabulary the fuzzy tier corrects against, and the civic synonym table (same switch)
assets/vendor/rr-reader/     the reader engine (reading-room-reader/src), verbatim
assets/vendor/pdfjs/         pdf.js as the engine pins it
.htaccess                    cache headers and the 404 page (Apache/LiteSpeed)
room.lock.json               sha256 of every served file, logical -> published names, versions, the pack's hash
```

The tree is written into a sibling copy (`.<out>.new`) and swapped in with two renames, so a build that fails part-way leaves the previous room whole. Files no longer in the room stay and are listed (`not in room`); removing them is the publish step's job.

## Caching

- **Assets and page texts carry a content hash in their names** and are served `Cache-Control: public, max-age=31536000, immutable`.
- **HTML is the only thing that changes in place.** It is served `public, max-age=0, s-maxage=3600, must-revalidate`.
- **`roomkit diff`** compares the served lock with the new one and says what a publish must do: `purge` (changed or removed HTML), `remove_now` (pages and page texts of records that left the room, so a retraction is not left behind at a hashed URL) and `remove_later` (old assets, kept one more generation).

## The manifest

A JSON object with `site` (`name`, `title`, `base_url` with no trailing slash, `room_path` like `/reading-room/`) and `documents`. The full shape is in the `manifest.py` docstring. Each document needs:

- `slug`, `title`, `visibility: "public"`;
- `citation`, exported verbatim from the site's own formatter. roomkit never composes a citation;
- `file.url`, `file.download_url`, `file.sha256`, `file.ext`, `file.mime`.

Optional per record: `agency`, `date`, `summary`, `archive_url`, `file.bytes`, `pages` (`[{n, text, provenance}]`), `search_text`, `lang`, source-backed `provenance`, and in-room `relations`. A text-only record has `"file": null` and must carry `search_text` or `pages`.

## What it refuses to guess at

Any refused row fails the whole build, and nothing is written. A reading room quietly missing a record is the failure this kit exists to prevent. Refused:

- a row that is not `visibility: public`;
- a slug that is not lowercase letters, digits and single hyphens, and duplicate slugs;
- a missing title or citation;
- a `sha256` that is not 64 hex characters;
- a file URL that is not `https://` or a same-host path;
- an extension that is neither a reader type nor a known download-only type, or an empty mime;
- a date that is not `YYYY`, `YYYY-MM` or `YYYY-MM-DD`;
- page numbers that are not 1..N in order.

Everything from the manifest is HTML-escaped.

## The core, vendored

The part that renders the room is a **core** with nothing roomkit-only in it: `manifest.py`, `entities.py`, `site_collections.py`, `machine_text.py`, `topics.py`, `passages.py`, `head_meta.py`, `page_text.py`, `text_clean.py`, `redirects.py`, `view.py`, `room.py`, `css.py`, `color.py`, `pack.py`, `search.py`, `browse.py`, plus `templates/room/` and `packs/pack.schema.json` (`vendor.CORE_MODULES`). The core imports only itself, the standard library, Jinja and jsonschema. Around it are the roomkit-only parts: `build.py`, `cli.py`, `gate.py`, `pages_headers.py`, `vendor.py`, the pack importer (`tokens_css.py`, `pack_import.py`), the port checklist (`pack_port.py`) and `exporters/folder.py`.

**The host application carries a verbatim copy, pinned.** `vendor write` copies the core into a package directory and records `VENDORED.json` (source commit, sha256 per file); it refuses while a core file has uncommitted changes. `vendor check` is read-only and names files `modified` in the copy (fix upstream, never in the copy), `missing`, or `behind` the source; exit 1 on any. The host application must render through the copy's own `room.ENV`, so its pages match roomkit's byte for byte (`tests/roomkit/test_vendor.py`). On the host application's `/admin/kits`, roomkit is listed under "no standing census": it builds from a manifest per run and keeps no state between builds.

## Tests

```bash
PYTHONPATH=. pytest tests/roomkit --ignore=tests/roomkit/sites
```

- `test_golden.py`: the whole rendered tree for each shipped pack (`plain` on default; `example` and `example-folded` on example), byte for byte against `golden/*.txt`;
- `test_generic.py`: every pair of shipped packs differs only through layout, labels, features and chrome;
- `test_pack.py`, `test_pack_import.py`: the pack schema and every refusal, contrast light and dark;
- `test_chrome.py`: the room's own header, nav and footer on every page of every pack;
- `test_exporter_folder.py`: the folder exporter, on PDFs written by the test, built with each shipped pack;
- `test_vendor.py`: the vendored core pinned, its drift named, a copy rendering roomkit's bytes;
- `test_core_is_site_free.py`: nothing outside the sites layer names a site or imports it.

Tests that open a browser need Playwright and Chromium; Pagefind is pinned in `requirements-dev.txt`.

## Generous search (pack `search_generous`)

Pagefind requires every query word it knows, so one extra word ("pay", "city", "emails") can empty a result list. With the pack key `search_generous: true` (or `{"min_strict": N}`, default 5; needs `features.corpus-search`; off in the core and in `default`/`example`) the finder falls back in tiers, entirely in the browser, and says so above the results:

0. **Strict**: the search as it always was, ranking unchanged. At `min_strict` hits or more, stop.
1. **Filler-tolerant**: drop question and filler words and search strict again. The list is `FILLER` in `templates/room/room-search-tiers.js`: how much many what whats which who whom whose when where why did does do is are was were be been has have had can could would should will the a an of for about any all show find me my to in on at by with from there that this these those and or tell get give list please i we you it its our us. No civic nouns (city, state, police, pay, contract, email...), and a query of nothing but filler keeps its words.
2. **Partial**: one search per remaining word, plus one per civic synonym phrase of it (`CIVIC_ACRONYM_SYNONYMS`, shipped in the vocabulary file); records rank by how many distinct query words they match, then by best Pagefind score. A partial hit is never listed above a strict one.
3. **Fuzzy**: a query word that finds nothing, or a few loose hits where its correction finds three times as many, is corrected against `assets/search-vocab.json` by Damerau-Levenshtein distance (optimal string alignment: a swap is one edit): none under 4 letters, 1 edit for 4 to 7, 2 for 8 or more, the nearer then the more frequent term. Tiers 1 and 2 then run with the corrected word.

The notice is a line inside the count's live region ("No exact matches. Showing close matches for: flock contract. Did you mean ...?"), so a screen reader hears it with the count. The vocabulary (`search.py` `vocab_terms`) is whole alphabetic words of 3 to 24 letters from the record fields (always) and the most frequent full-text words held by two records or more, capped at 12,000; it is built from the already-masked index text, so a Social Security number or any digit-bearing token cannot be in it. Nothing is fetched except the vocabulary file, and only when a search reaches tier 2. `window.roomSearchHits` follows the tiers; `window.roomSearchSlugs(text, {maxTier})` is the same with no fragment loaded, for the eval.

## Search eval

`python -m roomkit.evals.search_eval run --room DIR --queries SET.yaml` scores a built room's own Pagefind against a query set (rank of each expected record, hit@k, recall@10, MRR) in headless Chromium. It reads the room and the set only; it never fetches and writes nothing unless given `--json`/`--md`. Set format, metrics and baseline: `wiki/reading-room-search-eval.md`.

## Mobile feeds and anti-drift contract (`features.mobile-feed`)

When a pack sets `features.mobile-feed: true` (off by default), `mobile_feed.py` runs after `_fingerprint()` and writes two non-core files under `mobile/`:

- `mobile/manifest.v1.json` (served `Cache-Control: no-cache`, no wall-clock timestamp so `roomkit check` stays deterministic): points to the current catalog URL, SHA-256, `assets/search-vocab.<hash>.json`, `search.DEFAULT_WEIGHTS`, active `redirects`, and `excluded_slugs`.
- `mobile/catalog.<12-hex>.json` (immutable hashed asset): normalized metadata, the citation plus `citations` (the whole-document MLA/Chicago/APA texts the site exported, `{}` when it exported none), facets, file metadata (or `null` for text-only records), `view_sha256` derivatives, `display.gate`, and fingerprinted `pages_url`/`thumb_url`, with text fields masked through `search.mask_sensitive()`.

Anti-drift tooling (non-core):
- `python -m roomkit.sites.mobile_tokens [--out-json ... --out-ts ... --check]` compiles pack + CSS tokens via `color.py` and checks light/dark WCAG AA contrast.
- `python -m roomkit.sites.mobile_contract validate-matrix` checks `mobile-parity-matrix.yaml` coverage across `pack.FEATURE_ROWS`, enabled pack features, and `legiskit` jurisdictions; `write` / `check --app-dir DIR` maintains `CONTRACT_LOCK.json`.

## Progressive Web App (`features.pwa`)

When a pack sets `features.pwa: true` (off by default; no WordPress parity row), `pwa.py` emits:
- `manifest.webmanifest` (`id`/`start_url`/`scope` set to `<room_path>`, fingerprinted 192/512 and separate `any`/`maskable` icons — missing icons are refused at validation time in `pack.py`);
- `offline/index.html` and fingerprinted `assets/rr-sw-register.<hash>.js` (external script, `csp-strict` compatible);
- `sw-revoked.json` and `sw.js` (both served `Cache-Control: no-cache`; network-first HTML, cache-first hashed `assets/` and `pages.<hash>.json`, never caches `/file/` downloads or `?q=`/`?s=` queries, bounds visited pages to 50 entries / 7 days, and purges `404`/`410` and `sw-revoked.json` slugs).

Setting `features.pwa: "unregister"` emits a kill-switch worker that clears all caches and unregisters itself.

