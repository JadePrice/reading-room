"""Progressive Web App support for roomkit reading rooms (pack feature ``features.pwa``).

Produces deterministic, content-fingerprinted PWA assets without importing or
modifying ``pack.py`` (which belongs to ``vendor.CORE_MODULES``):

- ``manifest.webmanifest``: Web App Manifest with resolved hex colors from
  ``tokens`` / ``identity.theme_color`` and fingerprinted icon URLs.
- ``sw.js``: Scoped Service Worker (or kill-switch worker when
  ``features.pwa == "unregister"``). Never emits wall-clock timestamps so
  ``roomkit check`` remains deterministic.
- ``sw-revoked.json``: Sorted list of excluded slugs and moved redirect sources
  used by the Service Worker to purge retracted/moved entries from client caches.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
from pathlib import Path
from typing import Any

from . import color as C
from .manifest import Manifest

FEATURE = "pwa"

_MIME_OVERRIDES = {
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
}


def enabled(pack: dict) -> bool:
    """Return True when the pack enables ``features.pwa`` (strict ``True``)."""
    return pack.get("features", {}).get(FEATURE) is True


def unregister(pack: dict) -> bool:
    """Return True when the pack sets ``features.pwa == "unregister"``."""
    return pack.get("features", {}).get(FEATURE) == "unregister"


def active(pack: dict) -> bool:
    """Return True when the pack emits PWA assets or the unregister kill-switch."""
    return enabled(pack) or unregister(pack)


def _norm_mount(at: str) -> str:
    s = at or "/"
    if not s.startswith("/"):
        s = "/" + s
    if not s.endswith("/"):
        s += "/"
    return s


def _guess_mime(src: str) -> str:
    ext = Path(src).suffix.lower()
    if ext in _MIME_OVERRIDES:
        return _MIME_OVERRIDES[ext]
    guessed, _ = mimetypes.guess_type(src)
    return guessed or "application/octet-stream"


def _rgb_to_hex(rgb: C.RGB) -> str:
    r, g, b = (min(255, max(0, round(c * 255))) for c in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def _resolve_color(value: str, backdrop: str = "") -> str:
    """Resolve a pack CSS color (hex, rgb, oklch, or transparent) to ``#rrggbb``."""
    raw = (value or "").strip()
    if not raw or raw.lower() == "transparent":
        raw = (backdrop or "").strip() or "#ffffff"
    parsed = C.parse(raw)
    if parsed is None:
        return raw
    rgb, alpha = parsed
    if alpha < 1.0:
        bg_parsed = C.parse(backdrop) if backdrop else None
        bg_rgb = bg_parsed[0] if bg_parsed else (1.0, 1.0, 1.0)
        rgb = C.over((rgb, alpha), bg_rgb)
    return _rgb_to_hex(rgb)


def validate_pwa(pack: dict, root: Path | None) -> list[str]:
    """Validate ``pack["pwa"]`` configuration and icon files when ``enabled(pack)``."""
    if not enabled(pack):
        return []
    problems: list[str] = []
    pwa = pack.get("pwa")
    if not isinstance(pwa, dict):
        return ["pwa: required object when features.pwa is true"]

    for field in ("name", "short_name"):
        val = pwa.get(field)
        if not isinstance(val, str) or not val.strip():
            problems.append(f"pwa.{field}: must be a non-empty string")

    icons = pwa.get("icons")
    if not isinstance(icons, list) or not icons:
        problems.append("pwa.icons: must be a non-empty list")
        return problems

    has_192 = False
    has_512 = False
    has_maskable = False
    for idx, icon in enumerate(icons):
        if not isinstance(icon, dict):
            problems.append(f"pwa.icons[{idx}]: must be an object")
            continue
        src = icon.get("src")
        if not isinstance(src, str) or not src.strip():
            problems.append(f"pwa.icons[{idx}].src: must be a non-empty string")
        else:
            p = Path(src)
            if p.is_absolute() or ".." in p.parts:
                problems.append(f"pwa.icons[{idx}].src: path {src!r} must stay inside the pack")
            elif root is not None and not (root / p).is_file():
                problems.append(f"pwa.icons[{idx}]: {src} is not a file in the pack")

        sizes = icon.get("sizes")
        if not isinstance(sizes, str) or not sizes.strip():
            problems.append(f"pwa.icons[{idx}].sizes: must be a non-empty string")
        else:
            size_tokens = sizes.split()
            if "192x192" in size_tokens:
                has_192 = True
            if "512x512" in size_tokens:
                has_512 = True

        purpose = icon.get("purpose", "any")
        if not isinstance(purpose, str) or not purpose.strip():
            problems.append(f"pwa.icons[{idx}].purpose: must be a non-empty string")
        else:
            tokens = purpose.split()
            if len(tokens) > 1:
                problems.append(
                    f"pwa.icons[{idx}].purpose: combined {purpose!r} is not allowed; "
                    "use separate 'any' and 'maskable' icon entries"
                )
            elif tokens[0] == "maskable":
                has_maskable = True
            elif tokens[0] != "any":
                problems.append(f"pwa.icons[{idx}].purpose: unsupported purpose {purpose!r}")

    apple = pwa.get("apple_touch_icon")
    if apple is not None:
        if not isinstance(apple, str) or not apple.strip():
            problems.append("pwa.apple_touch_icon: must be a non-empty string")
        elif root is not None:
            resolved = (root / apple).resolve()
            if not resolved.is_relative_to(root.resolve()):
                problems.append(f"pwa.apple_touch_icon: path {apple!r} must stay inside the pack")
            elif not resolved.is_file():
                problems.append(f"pwa.apple_touch_icon: {apple} is not a file in the pack")

    if not has_192:
        problems.append("pwa.icons: must include a 192x192 icon")
    if not has_512:
        problems.append("pwa.icons: must include a 512x512 icon")
    if not has_maskable:
        problems.append("pwa.icons: must include a maskable icon")
    return problems


def icon_files(pack: dict, root: Path) -> dict[str, bytes]:
    """Map pack PWA icon files into ``assets/pwa/<filename>`` for fingerprinting."""
    if not enabled(pack):
        return {}
    out: dict[str, bytes] = {}
    srcs = [icon["src"] for icon in pack.get("pwa", {}).get("icons", [])]
    if pack.get("pwa", {}).get("apple_touch_icon"):
        srcs.append(pack["pwa"]["apple_touch_icon"])
    for src in srcs:
        dest = f"assets/pwa/{Path(src).name}"
        data = (root / src).read_bytes()
        if dest in out and out[dest] != data:
            raise ValueError(f"pwa icon filename collision at {dest} from {src}")
        out[dest] = data
    return out


def apple_touch_icon(pack: dict, at: str) -> str:
    """The page's apple-touch-icon URL (unfingerprinted; the build rewrites it) when the
    pack turns the PWA on and names ``pwa.apple_touch_icon``; else "" (the site icon)."""
    src = (pack.get("pwa") or {}).get("apple_touch_icon")
    if not (enabled(pack) and src):
        return ""
    return f"{at}assets/pwa/{Path(src).name}"


def manifest_bytes(pack: dict, at: str, assets: dict[str, str] | None = None) -> bytes:
    """Emit ``manifest.webmanifest`` bytes for ``pack`` mounted at ``at``."""
    mount = _norm_mount(at)
    asset_map = assets or {}
    pwa_cfg = pack.get("pwa") or {}
    tokens = pack.get("tokens") or {}
    ident = pack.get("identity") or {}
    backdrop = ident.get("backdrop", "")

    bg_color = _resolve_color(tokens.get("page-bg", "#ffffff"), backdrop)
    theme_raw = ident.get("theme_color") or tokens.get("accent", "#000000")
    theme_color = _resolve_color(theme_raw, backdrop)

    icons: list[dict[str, str]] = []
    for icon in pwa_cfg.get("icons", []):
        src = icon["src"]
        asset_rel = f"assets/pwa/{Path(src).name}"
        hashed_rel = asset_map.get(asset_rel, asset_rel)
        url = f"{mount}{hashed_rel}"
        mime = icon.get("type") or _guess_mime(src)
        purposes = (icon.get("purpose") or "any").split()
        for purpose in dict.fromkeys(purposes):
            icons.append({
                "src": url,
                "sizes": icon["sizes"],
                "type": mime,
                "purpose": purpose,
            })

    manifest: dict[str, Any] = {
        "id": mount,
        "name": pwa_cfg.get("name") or ident.get("name", "Reading Room"),
        "short_name": pwa_cfg.get("short_name") or ident.get("name", "Reading Room"),
        "start_url": mount,
        "scope": mount,
        "display": "standalone",
        "background_color": bg_color,
        "theme_color": theme_color,
        "icons": icons,
    }
    desc = pwa_cfg.get("description") or ident.get("description", "")
    if desc:
        manifest["description"] = desc

    return (json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")


def revoked_bytes(m: Manifest, moved: list[tuple[str, str]] | tuple = ()) -> bytes:
    """Emit deterministic ``sw-revoked.json`` combining excluded slugs and moved sources."""
    items: set[str] = set()
    for entry in getattr(m, "excluded", ()) or ():
        if isinstance(entry, dict):
            slug = str(entry.get("slug", ""))
        elif isinstance(entry, (tuple, list)):
            slug = str(entry[0]) if entry else ""
        else:
            slug = str(entry)
        slug = slug.strip("/")
        if slug:
            items.add(slug)

    for pair in moved or ():
        src = str(pair[0]) if isinstance(pair, (tuple, list)) else str(pair)
        src = src.strip("/")
        if src:
            items.add(src)

    payload = {"schema_version": 1, "revoked": sorted(items)}
    return (json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")


def sw_bytes(at: str, version_hash: str, unregister: bool = False, search_params: tuple[str, ...] | list[str] = ()) -> bytes:
    """Emit scoped ``sw.js`` (or kill-switch worker when ``unregister=True``)."""
    mount = _norm_mount(at)
    if unregister:
        js = (
            "// Reading Room PWA unregister kill-switch.\n"
            "self.addEventListener(\"install\", (event) => {\n"
            "  event.waitUntil(self.skipWaiting());\n"
            "});\n\n"
            "self.addEventListener(\"activate\", (event) => {\n"
            "  event.waitUntil(\n"
            "    caches.keys()\n"
            "      .then((keys) => Promise.all(keys.map((key) => caches.delete(key))))\n"
            "      .then(() => self.registration.unregister())\n"
            "  );\n"
            "});\n"
        )
        return js.encode("utf-8")

    ver12 = (version_hash or "000000000000")[:12]
    cache_version = f"roomkit-pwa-{ver12}"
    mount_js = json.dumps(mount)
    cache_js = json.dumps(cache_version)
    search_params_js = json.dumps(
        sorted({"q", "rr_search", "s", *(str(p).strip() for p in search_params if str(p).strip())})
    )

    js = f"""// Service Worker for roomkit reading room (scoped to {mount}).
const SCOPE_PATH = {mount_js};
const CACHE_VERSION = {cache_js};
const SHELL_CACHE = CACHE_VERSION;
const PAGES_CACHE = CACHE_VERSION + "-pages";
const OFFLINE_URL = SCOPE_PATH + "offline/";
const REVOKED_URL = SCOPE_PATH + "sw-revoked.json";
const MAX_PAGES_ENTRIES = 50;
const PAGES_TTL_MS = 7 * 24 * 60 * 60 * 1000;
const PAGES_JSON_RE = /\\/pages\\.[0-9a-f]{{12}}\\.json$/i;
const SEARCH_PARAMS = {search_params_js};

function isImmutableAsset(pathname) {{
  return pathname.startsWith(SCOPE_PATH + "assets/") || PAGES_JSON_RE.test(pathname);
}}

function isFilePath(url) {{
  return url.pathname.includes("/file/") || url.pathname.endsWith("/file");
}}

async function offlineResponse() {{
  const shellCache = await caches.open(SHELL_CACHE);
  const offline = await shellCache.match(OFFLINE_URL);
  return offline || new Response("You're offline. Pages you've opened before are still here.", {{
    status: 503,
    headers: {{ "Content-Type": "text/plain; charset=utf-8" }},
  }});
}}

function isSearchUrl(url) {{
  return SEARCH_PARAMS.some((p) => url.searchParams.has(p));
}}

function isExcludedPath(url) {{
  if (isFilePath(url)) return true;
  if (isSearchUrl(url)) return true;
  if (url.pathname === SCOPE_PATH + "sw.js") return true;
  if (url.pathname === REVOKED_URL) return true;
  return false;
}}

function isHtmlRequest(req, url) {{
  if (req.mode === "navigate") return true;
  const accept = req.headers.get("Accept") || "";
  if (accept.includes("text/html")) return true;
  return url.pathname.endsWith("/") || url.pathname.endsWith(".html");
}}

async function purgeRevoked() {{
  try {{
    const resp = await fetch(REVOKED_URL, {{ cache: "no-store" }});
    if (!resp.ok) return;
    const data = await resp.json();
    const list = Array.isArray(data && data.revoked) ? data.revoked : [];
    const norms = list.map((s) => String(s || "").replace(/^\\/+|\\/+$/g, "")).filter(Boolean);
    if (!norms.length) return;

    for (const cacheName of [PAGES_CACHE, SHELL_CACHE]) {{
      const cache = await caches.open(cacheName);
      const reqs = await cache.keys();
      for (const r of reqs) {{
        const u = new URL(r.url);
        if (!u.pathname.startsWith(SCOPE_PATH)) continue;
        const rel = u.pathname.slice(SCOPE_PATH.length);
        if (norms.some((slug) => rel === slug || rel.startsWith(slug + "/"))) {{
          await cache.delete(r);
        }}
      }}
    }}
  }} catch (_) {{
    // Offline or unreadable revocation manifest; skip quietly.
  }}
}}

async function putPageCache(req, resp) {{
  try {{
    const cache = await caches.open(PAGES_CACHE);
    const clone = resp.clone();
    const headers = new Headers(clone.headers);
    const now = Date.now();
    headers.set("X-Roomkit-Cached-At", String(now));
    const stamped = new Response(clone.body, {{
      status: clone.status,
      statusText: clone.statusText,
      headers,
    }});
    await cache.delete(req);
    await cache.put(req, stamped);

    const keys = await cache.keys();
    const remaining = [];
    for (let i = 0; i < keys.length; i++) {{
      const k = keys[i];
      const entry = await cache.match(k);
      const cachedAt = entry ? Number(entry.headers.get("X-Roomkit-Cached-At") || 0) : 0;
      if (cachedAt && now - cachedAt > PAGES_TTL_MS) {{
        await cache.delete(k);
      }} else {{
        remaining.push({{ key: k, cachedAt: cachedAt || 0, idx: i }});
      }}
    }}
    if (remaining.length > MAX_PAGES_ENTRIES) {{
      remaining.sort((a, b) => (a.cachedAt - b.cachedAt) || (a.idx - b.idx));
      const excess = remaining.length - MAX_PAGES_ENTRIES;
      for (let i = 0; i < excess; i++) {{
        await cache.delete(remaining[i].key);
      }}
    }}
  }} catch (_) {{
    // Ignore storage quota errors.
  }}
}}

async function matchPageCache(req) {{
  try {{
    const cache = await caches.open(PAGES_CACHE);
    const cached = await cache.match(req);
    if (!cached) return null;
    const cachedAt = Number(cached.headers.get("X-Roomkit-Cached-At") || 0);
    if (cachedAt && Date.now() - cachedAt > PAGES_TTL_MS) {{
      await cache.delete(req);
      return null;
    }}
    return cached;
  }} catch (_) {{
    return null;
  }}
}}

async function deleteFromCaches(req) {{
  await Promise.all([
    caches.open(PAGES_CACHE).then((c) => c.delete(req)).catch(() => {{}}),
    caches.open(SHELL_CACHE).then((c) => c.delete(req)).catch(() => {{}}),
  ]);
}}

self.addEventListener("install", (event) => {{
  event.waitUntil(
    caches.open(SHELL_CACHE)
      .then((cache) => cache.add(OFFLINE_URL).catch(() => {{}}))
      .then(() => self.skipWaiting())
  );
}});

self.addEventListener("activate", (event) => {{
  event.waitUntil(
    caches.keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k !== SHELL_CACHE && k !== PAGES_CACHE)
            .map((k) => caches.delete(k))
        )
      )
      .then(() => purgeRevoked())
      .then(() => self.clients.claim())
  );
}});

self.addEventListener("fetch", (event) => {{
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (typeof self.location !== "undefined" && url.origin !== self.location.origin) return;
  if (!url.pathname.startsWith(SCOPE_PATH)) return;
  if (isExcludedPath(url)) {{
    // Excluded navigations (searches) go to the network and are never cached.
    // Only when the network fails do they get the offline page. Downloads,
    // sw.js and sw-revoked.json are left to the browser untouched.
    if (req.mode === "navigate" && !isFilePath(url) && isSearchUrl(url)) {{
      event.respondWith(fetch(req).catch(() => offlineResponse()));
    }}
    return;
  }}

  if (isImmutableAsset(url.pathname)) {{
    event.respondWith(
      caches.open(SHELL_CACHE).then(async (cache) => {{
        const cached = await cache.match(req);
        if (cached) return cached;
        const resp = await fetch(req);
        if (resp.status === 404 || resp.status === 410) {{
          await cache.delete(req).catch(() => {{}});
        }} else if (resp.ok) {{
          await cache.put(req, resp.clone()).catch(() => {{}});
        }}
        return resp;
      }})
    );
    return;
  }}

  if (isHtmlRequest(req, url)) {{
    event.respondWith(
      fetch(req).then(async (resp) => {{
        if (resp.status === 404 || resp.status === 410) {{
          await deleteFromCaches(req);
          return resp;
        }}
        if (resp.ok) {{
          await putPageCache(req, resp);
          if (typeof event.waitUntil === "function") {{
            event.waitUntil(purgeRevoked());
          }} else {{
            purgeRevoked();
          }}
        }}
        return resp;
      }}).catch(async () => {{
        const cached = await matchPageCache(req);
        if (cached) return cached;
        return offlineResponse();
      }})
    );
  }}
}});
"""
    # The cache version also tracks the worker source, so a logic change
    # retires old caches even when the room content is identical.
    src_hash = hashlib.sha256(js.encode("utf-8")).hexdigest()
    ver12 = hashlib.sha256(f"{ver12}:{src_hash}".encode()).hexdigest()[:12]
    js = js.replace(cache_js, json.dumps(f"roomkit-pwa-{ver12}"), 1)
    return js.encode("utf-8")
