"""A site pack: the one place a site customizes the shared reading room.

    packs/<site>/pack.json    validated against packs/pack.schema.json (the
                              structure; the host application validates tenant packs against
                              the same file), then by the checks below.

The schema says what a pack may contain. This module adds what a schema cannot:

- contrast. For each foreground/background pair the template actually paints,
  light and dark: 4.5:1 for text, 3:1 for focus rings and button fills
  (`color.py` parses hex and oklch() with alpha, composites, measures). A
  `page-bg` of `transparent` (the room sits on the site's own page) is measured
  against `identity.backdrop`, which must then be given. This check would have
  stopped the 1.29:1 site B panels of 2026-10-12 at build time;
- every `extra_css` rule scoped under `#room-content` (or the plain page's own
  `body.room-plain`), the rule `room.css` already keeps;
- no feature turned on whose matrix rows are all `dropped`
  (the sites layer's parity matrix, roomkit/sites/parity-matrix.yaml,
  where it is present);
- fonts and logos are files inside the pack (no CDN), and they exist.

Every problem is listed; nothing is guessed. A pack that fails is refused whole.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path

from . import color as C
from . import css

PACKS = Path(__file__).resolve().parent / "packs"
SCHEMA = PACKS / "pack.schema.json"

COLOR_TOKENS = ("page-bg", "page-ink", "page-ink-soft", "page-link", "surface", "surface-sunk", "ink", "ink-soft",
                "rule", "link", "accent", "on-accent", "focus")
# Selectors extra_css may style: the room's content element, and the plain page
# that the room owns whole (a pack may paint its own body).
SCOPES = ("#room-content", ".room__skip", "body.room-plain")
# A mapped theme (theme_map.py) styles what the site's theme styles: the page, and
# also the header and footer the room draws for it and the a11y toolbar.
THEME_SCOPES = SCOPES + (".room-chrome", ".room-a11y")
# Where load() leaves the pack's directory, for the build to read its files. Not
# part of the pack: build.render() takes it off before hashing the pack into the lock.
ROOT_KEY = "_root"
# What the template paints on what. (foreground, background, minimum, why)
PAIRS = (
    ("page-ink", "page-bg", 4.5, "title and lede on the page"),
    ("page-ink-soft", "page-bg", 4.5, "eyebrow, stats and counts on the page"),
    ("page-link", "page-bg", 4.5, "links on the page"),
    ("ink", "surface", 4.5, "panel text"),
    ("ink-soft", "surface", 4.5, "panel labels and notes"),
    ("link", "surface", 4.5, "panel links"),
    ("ink", "surface-sunk", 4.5, "citation and chip text"),
    ("ink-soft", "surface-sunk", 4.5, "chip kind and quote"),
    ("link", "surface-sunk", 4.5, "linked chip labels"),
    ("on-accent", "accent", 4.5, "button text"),
    ("focus", "page-bg", 3.0, "focus ring on the page"),
    ("focus", "surface", 3.0, "focus ring on a panel"),
    ("accent", "surface", 3.0, "button fill on a panel"),
)
# Feature switch -> the matrix rows it stands for.
FEATURE_ROWS = {
    "collections": ("collections-index", "collection-page", "index-collections-grid"),
    "topics": ("topics",),
    "entities": ("entities-index", "entity-page"),
    "power-maps": ("power-maps",),
    "records-requests": ("records-requests",),
    "translation": ("translation",),
    "read-aloud": ("read-aloud",),
    "page-text": ("page-text",),
    "passage-cite": ("passage-citations",),
    "corpus-search": ("index-fulltext-search", "index-suggest"),
    "facet-pages": ("index-facet-pages",),
    "sitemaps": ("sitemaps",),
    "server-search": ("server-search",),
    "machine-text": ("machine-text",),
    "head-meta": ("head-meta",),
    "csp": (),  # a header the room sends, not a surface WordPress had; no matrix row
    "csp-strict": (),  # the same header, tighter (build.CSP_STRICT); no matrix row
    "web-archive": (),  # optional HTML/WACZ records; no parity row until a site enables it
    "share-cards": (),  # build-time 1200x630 PNG share cards; no matrix row
    "share-facebook": (),  # plain sharer.php link on collection pages; no matrix row
    "share-records": (),  # Share button on record pages (2026-12-15); no matrix row
    "scroll-phone": (),  # the reader's view on phones (2026-12-16); no matrix row
    "mobile-feed": (),  # static mobile JSON feeds (mobile/manifest.v1.json, mobile/catalog.<hash>.json)
    "pwa": (),  # Progressive Web App manifest, service worker, revocation list, and offline fallback
}


class PackError(ValueError):
    """The pack cannot be used as written. Every problem is listed."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


# --- the checks, one per concern; validate() runs them all ----------------------

def _page_bg(tokens: dict, backdrop: str, scheme: str) -> tuple[C.RGB | None, list[str]]:
    """The opaque color the page really is, or why it cannot be known."""
    base = C.parse(backdrop) if backdrop else None
    page = tokens["page-bg"].strip()
    if page == "transparent":
        if not base:
            return None, [f"{scheme}: page-bg is transparent, so identity.backdrop must name the color behind it"]
        return base[0], []
    p = C.parse(page)
    if not p:
        return None, [f"{scheme}: page-bg {page!r} is not a hex or oklch() color, so contrast cannot be checked"]
    if p[1] < 1:
        if not base:
            return None, [f"{scheme}: page-bg is translucent, so identity.backdrop must name the color behind it"]
        return C.over(p, base[0]), []
    return p[0], []


def contrast_problems(tokens: dict, backdrop: str, scheme: str) -> list[str]:
    """Every PAIRS pair below its minimum, with the ratio and what it paints."""
    page, out = _page_bg(tokens, backdrop, scheme)
    if page is None:
        return out
    solid = {"page-bg": page}
    for name in ("surface", "surface-sunk", "accent"):
        c = C.parse(tokens[name])
        if c:
            solid[name] = C.over(c, page)
    for name in COLOR_TOKENS[1:]:
        if not C.parse(tokens[name]):
            out.append(f"{scheme}: {name} {tokens[name]!r} is not a hex or oklch() color")
    for fg, bg, need, why in PAIRS:
        c = C.parse(tokens[fg])
        if not c or bg not in solid:
            continue
        ratio = C.contrast(C.over(c, solid[bg]), solid[bg])
        if ratio < need:
            out.append(f"{scheme}: {fg} on {bg} is {ratio:.2f}:1, needs {need}:1 ({why})")
    return out


def schema_problems(pack: object) -> list[str]:
    import jsonschema
    validator = jsonschema.Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))
    return [f"{'/'.join(map(str, e.absolute_path)) or '(pack)'}: {e.message}"
            for e in sorted(validator.iter_errors(pack), key=lambda e: list(map(str, e.absolute_path)))]


def token_problems(pack: dict) -> list[str]:
    out = [f"tokens: missing {t!r}" for t in COLOR_TOKENS if t not in pack["tokens"]]
    if pack.get("tokens_dark") is not None:
        out += [f"tokens_dark: missing {t!r}" for t in COLOR_TOKENS if t not in pack["tokens_dark"]]
    return out


def scope_problems(pack: dict) -> list[str]:
    out = [f"extra_css: rule {sel!r} is not scoped under {' or '.join(SCOPES)}"
           for sel in css.css_selectors(pack.get("extra_css", "")) if not sel.startswith(SCOPES)]
    out += [f"theme.css: rule {sel!r} is not scoped under {' or '.join(THEME_SCOPES)}"
            for sel in css.css_selectors((pack.get("theme") or {}).get("css", ""))
            if not sel.startswith(THEME_SCOPES)]
    return out


def file_problems(pack: dict, root: Path) -> list[str]:
    ident = pack["identity"]
    files = [f["src"] for f in pack.get("fonts", [])]
    files += [ident["logo"][k] for k in ("src", "src_dark") if ident["logo"].get(k)] if ident.get("logo") else []
    files += [ident["card_logo"]] if ident.get("card_logo") else []
    files += [ident["favicon"]] if ident.get("favicon") else []
    a11y = pack.get("a11y_toolbar")
    files += [a11y[k] for k in ("css", "icons_css", "icon_font", "contrast_css")] if a11y else []
    if pack.get("features", {}).get("pwa") is True:
        pwa = pack.get("pwa") or {}
        files += [ic["src"] for ic in pwa.get("icons", []) if isinstance(ic, dict) and isinstance(ic.get("src"), str)]
    return [f"{f}: not a file in the pack" for f in files if not (root / f).is_file()]


def chapter_problems(pack: dict) -> list[str]:
    """Chapters run in page order, and the start link opens one of them."""
    out = []
    for slug, c in (pack.get("chapters") or {}).items():
        pages = [x["page"] for x in c["list"]]
        if any(b <= a for a, b in itertools.pairwise(pages)):
            out.append(f"chapters.{slug}: pages must go up")
        if ("start" in c) != ("note" in c):
            out.append(f"chapters.{slug}: start and note go together")
        elif "start" in c and c["start"] not in pages:
            out.append(f"chapters.{slug}: start {c['start']} is not a chapter's page")
    return out


def pwa_problems(pack: dict) -> list[str]:
    """Check semantic PWA requirements when ``features.pwa`` is ``True``."""
    if pack.get("features", {}).get("pwa") is not True:
        return []
    pwa = pack.get("pwa")
    if not isinstance(pwa, dict):
        return ["pwa: required object when features.pwa is true"]
    out: list[str] = []
    for field in ("name", "short_name"):
        val = pwa.get(field)
        if not isinstance(val, str) or not val.strip():
            out.append(f"pwa.{field}: must be a non-empty string")
    icons = pwa.get("icons")
    if not isinstance(icons, list) or not icons:
        return out + ["pwa.icons: must be a non-empty list"]
    has_192 = any("192x192" in str(ic.get("sizes", "")).split() for ic in icons if isinstance(ic, dict))
    has_512 = any("512x512" in str(ic.get("sizes", "")).split() for ic in icons if isinstance(ic, dict))
    has_maskable = any(ic.get("purpose") == "maskable" for ic in icons if isinstance(ic, dict))
    for idx, ic in enumerate(icons):
        if isinstance(ic, dict) and len(str(ic.get("purpose", "any")).split()) > 1:
            out.append(f"pwa.icons[{idx}].purpose: combined purpose is not allowed; split into 'any' and 'maskable'")
    if not has_192:
        out.append("pwa.icons: must include a 192x192 icon")
    if not has_512:
        out.append("pwa.icons: must include a 512x512 icon")
    if not has_maskable:
        out.append("pwa.icons: must include a maskable icon")
    return out


def feature_problems(pack: dict, matrix: list[dict]) -> list[str]:
    dropped = {r["id"] for r in matrix if r["disposition"] == "dropped"}
    return [f"features.{feat}: on, but the parity matrix drops {', '.join(FEATURE_ROWS[feat])}"
            for feat, on in sorted(pack.get("features", {}).items()) if on and FEATURE_ROWS[feat] and set(FEATURE_ROWS[feat]) <= dropped]


def validate(pack: object, root: Path | None = None, matrix: list[dict] | None = None) -> list[str]:
    """Every problem with `pack`. `root` is the pack directory (for its files);
    `matrix` the parity matrix rows (for dropped features)."""
    if isinstance(pack, dict):
        pack = {k: v for k, v in pack.items() if k != ROOT_KEY}
    out = schema_problems(pack)
    if out:
        return out
    out = token_problems(pack)
    if not out:
        backdrop, dark = pack["identity"].get("backdrop", ""), pack.get("tokens_dark")
        out += contrast_problems(pack["tokens"], backdrop, "light" if dark else "tokens")
        out += contrast_problems(dark, backdrop, "dark") if dark else []
    out += scope_problems(pack)
    out += pwa_problems(pack)
    out += chapter_problems(pack)
    out += file_problems(pack, root) if root is not None else []
    out += feature_problems(pack, matrix) if matrix is not None else []
    return out


def load(path: Path | str, matrix: list[dict] | None = None) -> dict:
    """A validated pack from a pack directory (or its pack.json). Raises PackError."""
    p = Path(path)
    root, file = (p, p / "pack.json") if p.is_dir() else (p.parent, p)
    try:
        pack = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PackError([f"cannot read {file}: {exc}"]) from exc
    problems = validate(pack, root, matrix)
    if problems:
        raise PackError([f"{file}: {x}" for x in problems])
    return {**pack, ROOT_KEY: str(root.resolve())}


def for_site(site: str) -> dict:
    """The pack shipped with roomkit for `site` (packs/<site>/)."""
    return load(PACKS / site)
