"""Tests for roomkit Reading Room PWA support (roomkit/pwa.py & build.py)."""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from roomkit import build as B
from roomkit import pack as K
from roomkit import pages_headers as PH
from roomkit import pwa as PWA
from roomkit import search as S
from roomkit.manifest import parse

FIXTURE = Path(__file__).resolve().parent / "golden" / "manifest.json"
NODE = shutil.which("node") or "/opt/homebrew/bin/node"
PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00"
    b"\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _manifest(*, excluded=None, redirects=None):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["site"].pop("template", None)
    if excluded is not None:
        data["excluded"] = excluded
    if redirects is not None:
        data["redirects"] = redirects
    return parse(data)


def _make_pwa_pack(tmp_path: Path, *, site: str = "example", host: str | None = None,
                   nginx_root: str | None = None, csp: str | None = None,
                   theme_color: str | None = None) -> dict:
    pack = copy.deepcopy(B.pack_for_site(site))
    pack.pop(K.ROOT_KEY, None)
    pwa_dir = tmp_path / "pwa"
    pwa_dir.mkdir(parents=True, exist_ok=True)
    (pwa_dir / "icon-192.png").write_bytes(PNG_1X1 + b"192")
    (pwa_dir / "icon-512.png").write_bytes(PNG_1X1 + b"512")
    (pwa_dir / "icon-512-maskable.png").write_bytes(PNG_1X1 + b"mask")
    pack["features"] = {**pack.get("features", {}), "pwa": True}
    if csp == "strict":
        pack["features"]["csp-strict"] = True
    elif csp == "plain":
        pack["features"]["csp"] = True
    if host:
        pack["host"] = host
    if nginx_root:
        pack["nginx"] = {"root": nginx_root}
    if theme_color is None:
        pack["identity"].pop("theme_color", None)
    else:
        pack["identity"]["theme_color"] = theme_color
    pack["pwa"] = {
        "name": "Example Reading Room",
        "short_name": "Example Room",
        "icons": [
            {"src": "pwa/icon-192.png", "sizes": "192x192", "purpose": "any"},
            {"src": "pwa/icon-512.png", "sizes": "512x512", "purpose": "any"},
            {"src": "pwa/icon-512-maskable.png", "sizes": "512x512", "purpose": "maskable"},
        ],
    }
    (tmp_path / "pack.json").write_text(json.dumps(pack), encoding="utf-8")
    return K.load(tmp_path / "pack.json")


def test_flag_off_leaves_default_and_example_unchanged():
    m = _manifest()
    for site in ("default", "example"):
        files = B.render(m, pack=B.pack_for_site(site), indexer=S.stand_in)
        assert "manifest.webmanifest" not in files
        assert "sw.js" not in files
        assert "sw-revoked.json" not in files
        assert "offline/index.html" not in files
        assert not any("rr-sw-register" in p for p in files)
        index_html = files["index.html"].decode("utf-8")
        assert 'rel="manifest"' not in index_html
        assert 'name="room-sw"' not in index_html


def test_flag_on_emits_pwa_files_head_tags_and_fingerprinted_assets(tmp_path):
    pack = _make_pwa_pack(tmp_path, theme_color=None)
    m = _manifest(excluded=[{"slug": "retracted-doc", "problem": "withdrawn"}])
    # Point a redirect from a non-existent path to an existing document
    doc_slug = m.documents[0].slug
    m_with_redir = _manifest(
        excluded=[{"slug": "retracted-doc", "problem": "withdrawn"}],
        redirects=[{"from": "moved-doc/", "to": f"{doc_slug}/"}],
    )

    files = B.render(m_with_redir, pack=pack, indexer=S.stand_in)
    assert "manifest.webmanifest" in files
    assert "sw.js" in files
    assert "sw-revoked.json" in files
    assert "offline/index.html" in files

    reg_path = B.published(files, "assets/rr-sw-register.js")
    assert re.match(r"^assets/rr-sw-register\.[0-9a-f]{12}\.js$", reg_path)
    assert reg_path in files

    manifest = json.loads(files["manifest.webmanifest"].decode("utf-8"))
    at = m_with_redir.site.room_path
    assert manifest["id"] == at
    assert manifest["start_url"] == at
    assert manifest["scope"] == at
    assert manifest["display"] == "standalone"
    assert re.match(r"^#[0-9a-f]{6}$", manifest["background_color"])
    assert re.match(r"^#[0-9a-f]{6}$", manifest["theme_color"])
    assert len(manifest["icons"]) == 3
    for ic in manifest["icons"]:
        assert ic["src"].startswith(f"{at}assets/pwa/")
        assert re.search(r"\.[0-9a-f]{12}\.png$", ic["src"])
        assert ic["purpose"] in ("any", "maskable")

    revoked = json.loads(files["sw-revoked.json"].decode("utf-8"))
    assert revoked == {"schema_version": 1, "revoked": ["moved-doc", "retracted-doc"]}

    offline_html = files["offline/index.html"].decode("utf-8")
    assert "You're offline. Pages you've opened before are still here." in offline_html
    assert 'rel="manifest"' in offline_html
    assert 'name="room-sw"' in offline_html

    index_html = files["index.html"].decode("utf-8")
    assert f'<link rel="manifest" href="{at}manifest.webmanifest">' in index_html
    assert f'<meta name="room-sw" content="{at}sw.js">' in index_html
    assert f'<script src="{at}{reg_path}"></script>' in index_html

    # Deterministic re-render produces identical bytes
    files_again = B.render(m_with_redir, pack=pack, indexer=S.stand_in)
    assert files_again["sw.js"] == files["sw.js"]
    assert files_again["sw-revoked.json"] == files["sw-revoked.json"]
    assert files_again["manifest.webmanifest"] == files["manifest.webmanifest"]


def test_pack_validate_and_load_refuse_invalid_pwa_configs(tmp_path):
    base = copy.deepcopy(B.pack_for_site("default"))
    base.pop(K.ROOT_KEY, None)

    # Missing pwa block
    no_pwa = copy.deepcopy(base)
    no_pwa["features"] = {"pwa": True}
    assert any("pwa" in p for p in K.validate(no_pwa))

    # Missing icon files on disk
    missing_files = copy.deepcopy(base)
    missing_files["features"] = {"pwa": True}
    missing_files["pwa"] = {
        "name": "Room",
        "short_name": "Room",
        "icons": [
            {"src": "pwa/icon-192.png", "sizes": "192x192", "purpose": "any"},
            {"src": "pwa/icon-512.png", "sizes": "512x512", "purpose": "maskable"},
        ],
    }
    problems = K.validate(missing_files, root=tmp_path)
    assert any("pwa/icon-192.png: not a file in the pack" in p for p in problems)
    assert any("pwa/icon-512.png: not a file in the pack" in p for p in problems)

    # Missing maskable or 512 icon
    no_maskable = copy.deepcopy(missing_files)
    no_maskable["pwa"]["icons"] = [
        {"src": "pwa/icon-192.png", "sizes": "192x192", "purpose": "any"},
        {"src": "pwa/icon-512.png", "sizes": "512x512", "purpose": "any"},
    ]
    assert any("maskable" in p for p in K.validate(no_maskable))

    # Combined "any maskable" rejected by schema/validate
    combined = copy.deepcopy(missing_files)
    combined["pwa"]["icons"][0]["purpose"] = "any maskable"
    assert K.validate(combined)

    # K.load raises PackError
    (tmp_path / "pack.json").write_text(json.dumps(missing_files), encoding="utf-8")
    with pytest.raises(K.PackError):
        K.load(tmp_path / "pack.json")


def test_server_headers_for_pwa_and_csp_no_inline_scripts(tmp_path):
    pack_cf = _make_pwa_pack(tmp_path / "cf", host="cloudflare-pages", csp="strict")
    pack_ng = _make_pwa_pack(tmp_path / "ng", nginx_root="/srv/roomkit/example", csp="plain")
    m = _manifest()
    at = m.site.room_path

    files_cf = B.render(m, pack=pack_cf, indexer=S.stand_in)
    headers_room = files_cf[B.HEADERS_ROOM].decode("utf-8")
    assert f"{at}sw.js\n  ! Cache-Control\n  Cache-Control: no-cache" in headers_room
    assert f"{at}sw-revoked.json\n  ! Cache-Control\n  Cache-Control: no-cache" in headers_room
    assert f"{at}manifest.webmanifest\n  Content-Type: application/manifest+json" in headers_room
    assert len(PH.rules(headers_room)) < PH.MAX_RULES
    assert PH.check(headers_room) == []

    htaccess_cf = files_cf[B.HTACCESS].decode("utf-8")
    assert "AddType application/manifest+json .webmanifest" in htaccess_cf
    assert 'FilesMatch "^(sw\\.js|sw-revoked\\.json)$"' in htaccess_cf
    assert 'Header set Cache-Control "no-cache"' in htaccess_cf
    assert "object-src 'none'" in htaccess_cf

    # Verify zero inline executable <script> tags across every emitted HTML page
    data_block_re = re.compile(r'<script\s+type="application/(?:ld\+)?json"[^>]*>.*?</script>', re.IGNORECASE | re.DOTALL)
    for path, raw in files_cf.items():
        if path.endswith(".html"):
            html = data_block_re.sub("", raw.decode("utf-8"))
            for tag in re.findall(r"<script\b[^>]*>", html, re.IGNORECASE):
                assert 'src="' in tag, (path, tag)

    files_ng = B.render(m, pack=pack_ng, indexer=S.stand_in)
    nginx_conf = files_ng[B.NGINX].decode("utf-8")
    assert f"location = {at}sw.js" in nginx_conf
    assert f"location = {at}sw-revoked.json" in nginx_conf
    assert f"location = {at}manifest.webmanifest" in nginx_conf
    assert 'add_header Cache-Control "no-cache";' in nginx_conf
    assert "application/manifest+json" in nginx_conf


def test_unregister_kill_switch_emits_self_unregistering_worker(tmp_path):
    pack = copy.deepcopy(B.pack_for_site("default"))
    pack.pop(K.ROOT_KEY, None)
    pack["features"] = {"pwa": "unregister"}
    (tmp_path / "pack.json").write_text(json.dumps(pack), encoding="utf-8")
    loaded = K.load(tmp_path / "pack.json")
    m = _manifest()

    files = B.render(m, pack=loaded, indexer=S.stand_in)
    assert "sw.js" in files
    sw = files["sw.js"].decode("utf-8")
    assert "self.registration.unregister()" in sw
    assert "caches.delete" in sw
    assert "manifest.webmanifest" not in files
    assert "sw-revoked.json" not in files
    assert "offline/index.html" not in files
    assert 'name="room-sw"' in files["index.html"].decode("utf-8")
    assert 'rel="manifest"' not in files["index.html"].decode("utf-8")


def test_roomkit_sw_behavior_in_node_harness(tmp_path):
    pack = _make_pwa_pack(tmp_path)
    m = _manifest()
    files = B.render(m, pack=pack, indexer=S.stand_in)
    sw_path = tmp_path / "sw.js"
    sw_path.write_bytes(files["sw.js"])

    node_script = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");

const swSource = fs.readFileSync(process.argv[1], "utf-8");
const AT = process.argv[2];
const ORIGIN = "https://example.org";

function createCaches() {
  const stores = new Map();
  function keyFor(req) {
    return typeof req === "string"
      ? new URL(req, ORIGIN).href
      : new URL(req.url, ORIGIN).href;
  }
  function getStore(name) {
    if (!stores.has(name)) stores.set(name, new Map());
    return stores.get(name);
  }
  function makeCache(name) {
    const map = getStore(name);
    return {
      async add(url) {
        const resp = await fetchHandler(new Request(new URL(url, ORIGIN).href));
        if (resp.ok) await this.put(url, resp);
      },
      async put(req, resp) {
        const buf = await resp.arrayBuffer();
        map.set(keyFor(req), {
          buf,
          status: resp.status,
          statusText: resp.statusText,
          headers: Array.from(resp.headers.entries()),
        });
      },
      async match(req) {
        const frozen = map.get(keyFor(req));
        if (!frozen) return undefined;
        return new Response(frozen.buf.slice(0), {
          status: frozen.status,
          statusText: frozen.statusText,
          headers: frozen.headers,
        });
      },
      async delete(req) { return map.delete(keyFor(req)); },
      async keys() { return Array.from(map.keys()).map((u) => new Request(u)); },
    };
  }
  return {
    _stores: stores,
    async open(name) { return makeCache(name); },
    async keys() { return Array.from(stores.keys()); },
    async delete(name) { return stores.delete(name); },
  };
}

let nowMs = 1_700_000_000_000;
const RealDate = Date;
class MockDate extends RealDate {
  static now() { return nowMs; }
}

const listeners = {};
let fetchHandler = async () => { throw new Error("fetch not mocked"); };
const caches = createCaches();
const context = {
  self: {
    location: new URL(ORIGIN + AT + "sw.js"),
    skipWaiting: async () => {},
    clients: { claim: async () => {} },
    addEventListener(type, fn) { listeners[type] = fn; },
  },
  caches,
  fetch: (req, init) => fetchHandler(typeof req === "string" ? new Request(new URL(req, ORIGIN).href, init) : req, init),
  Request,
  Response,
  Headers,
  URL,
  Date: MockDate,
  Promise,
  Error,
  Number,
  String,
  JSON,
  console,
};
context.globalThis = context;
vm.runInNewContext(swSource, context);

async function dispatchLifecycle(type) {
  const waits = [];
  listeners[type]({ waitUntil(p) { waits.push(Promise.resolve(p)); } });
  await Promise.all(waits);
}

async function dispatchFetch(req) {
  let promise = null;
  const waits = [];
  listeners.fetch({
    request: req,
    respondWith(p) { promise = Promise.resolve(p); },
    waitUntil(p) { waits.push(Promise.resolve(p)); },
  });
  if (!promise) return { intercepted: false, resp: null };
  const resp = await promise;
  await Promise.all(waits);
  return { intercepted: true, resp };
}

(async () => {
  // Install precaches offline page
  fetchHandler = async (req) => {
    if (new URL(req.url).pathname === AT + "offline/") {
      return new Response("<h1>Offline Fallback</h1>", { status: 200, headers: { "Content-Type": "text/html" } });
    }
    throw new Error("unexpected install fetch: " + req.url);
  };
  await dispatchLifecycle("install");

  // Activate fetches sw-revoked.json with cache: "no-store"
  let revokedFetchInit = null;
  fetchHandler = async (req, init) => {
    if (new URL(req.url).pathname === AT + "sw-revoked.json") {
      revokedFetchInit = init;
      return new Response(JSON.stringify({ schema_version: 1, revoked: [] }), { status: 200 });
    }
    return new Response("", { status: 404 });
  };
  await dispatchLifecycle("activate");
  assert.equal(revokedFetchInit && revokedFetchInit.cache, "no-store");

  const shellKey = Array.from(caches._stores.keys()).find((k) => !k.endsWith("-pages"));
  const pagesKey = shellKey + "-pages";

  // Never intercepts /file/, ?q=, ?s=, non-GET, or cross-origin
  assert.equal((await dispatchFetch(new Request(ORIGIN + AT + "doc-1/file/record.pdf"))).intercepted, false);
  assert.equal((await dispatchFetch(new Request(ORIGIN + AT + "?q=test"))).intercepted, false);
  assert.equal((await dispatchFetch(new Request(ORIGIN + AT + "topics/foo/?s=bar"))).intercepted, false);
  assert.equal((await dispatchFetch(new Request(ORIGIN + AT, { method: "POST" }))).intercepted, false);
  assert.equal((await dispatchFetch(new Request("https://other.example" + AT))).intercepted, false);

  // Excluded NAVIGATIONS (searches) hit the network, are never cached, and
  // fall back to the offline page. Non-navigation excluded requests bypass.
  const navReq = (u) => { const r = new Request(ORIGIN + u); Object.defineProperty(r, "mode", { value: "navigate" }); return r; };
  const sizeOf = (k) => (caches._stores.get(k) ? caches._stores.get(k).size : 0);
  const pagesBefore = sizeOf(pagesKey);
  const shellBefore = sizeOf(shellKey);
  fetchHandler = async () => new Response("<h1>Results</h1>", { status: 200, headers: { "Content-Type": "text/html" } });
  let nav = await dispatchFetch(navReq(AT + "?q=axon+body"));
  assert.equal(nav.intercepted, true);
  assert.equal(await nav.resp.text(), "<h1>Results</h1>");
  fetchHandler = async () => { throw new Error("offline"); };
  nav = await dispatchFetch(navReq(AT + "?q=axon+body"));
  assert.equal(nav.intercepted, true);
  assert.equal(await nav.resp.text(), "<h1>Offline Fallback</h1>");
  nav = await dispatchFetch(navReq(AT + "topics/foo/?s=bar"));
  assert.equal(await nav.resp.text(), "<h1>Offline Fallback</h1>");
  nav = await dispatchFetch(navReq(AT + "?rr_search=flock"));
  assert.equal(nav.intercepted, true);
  assert.equal(await nav.resp.text(), "<h1>Offline Fallback</h1>");
  assert.equal(sizeOf(pagesKey), pagesBefore);
  assert.equal(sizeOf(shellKey), shellBefore);
  // File navigations, sw.js and sw-revoked.json still bypass entirely.
  assert.equal((await dispatchFetch(navReq(AT + "doc-1/file/record.pdf"))).intercepted, false);
  assert.equal((await dispatchFetch(navReq(AT + "sw.js"))).intercepted, false);
  assert.equal((await dispatchFetch(navReq(AT + "sw-revoked.json"))).intercepted, false);

  // Cache-first assets/ and pages.<12-hex>.json
  let assetFetchCount = 0;
  fetchHandler = async () => {
    assetFetchCount += 1;
    return new Response("body{}", { status: 200, headers: { "Content-Type": "text/css" } });
  };
  await dispatchFetch(new Request(ORIGIN + AT + "assets/room.0123456789ab.css"));
  await dispatchFetch(new Request(ORIGIN + AT + "assets/room.0123456789ab.css"));
  assert.equal(assetFetchCount, 1);

  let pagesJsonFetchCount = 0;
  fetchHandler = async () => {
    pagesJsonFetchCount += 1;
    return new Response(JSON.stringify({ pages: [] }), { status: 200, headers: { "Content-Type": "application/json" } });
  };
  await dispatchFetch(new Request(ORIGIN + AT + "doc-1/pages.0123456789ab.json"));
  await dispatchFetch(new Request(ORIGIN + AT + "doc-1/pages.0123456789ab.json"));
  assert.equal(pagesJsonFetchCount, 1);

  // Network-first HTML + offline fallback to cached page or offline/
  fetchHandler = async (req) => {
    if (new URL(req.url).pathname === AT + "sw-revoked.json") {
      return new Response(JSON.stringify({ schema_version: 1, revoked: [] }), { status: 200 });
    }
    return new Response("<h1>Doc 1</h1>", { status: 200, headers: { "Content-Type": "text/html" } });
  };
  let res = await dispatchFetch(new Request(ORIGIN + AT + "doc-1/", { headers: { Accept: "text/html" } }));
  assert.equal(res.resp.status, 200);
  assert.equal(caches._stores.get(pagesKey).has(ORIGIN + AT + "doc-1/"), true);

  fetchHandler = async () => { throw new Error("offline"); };
  res = await dispatchFetch(new Request(ORIGIN + AT + "doc-1/", { headers: { Accept: "text/html" } }));
  assert.equal(await res.resp.text(), "<h1>Doc 1</h1>");

  res = await dispatchFetch(new Request(ORIGIN + AT + "uncached-doc/", { headers: { Accept: "text/html" } }));
  assert.equal(await res.resp.text(), "<h1>Offline Fallback</h1>");

  // Online 404 and 410 delete cached entry
  fetchHandler = async () => new Response("Not Found", { status: 404 });
  res = await dispatchFetch(new Request(ORIGIN + AT + "doc-1/", { headers: { Accept: "text/html" } }));
  assert.equal(res.resp.status, 404);
  assert.equal(caches._stores.get(pagesKey).has(ORIGIN + AT + "doc-1/"), false);

  // Repopulate doc-1 and test sw-revoked.json purge on online navigation
  fetchHandler = async (req) => {
    if (new URL(req.url).pathname === AT + "sw-revoked.json") {
      return new Response(JSON.stringify({ schema_version: 1, revoked: [] }), { status: 200 });
    }
    return new Response("<h1>Doc 1</h1>", { status: 200, headers: { "Content-Type": "text/html" } });
  };
  await dispatchFetch(new Request(ORIGIN + AT + "doc-1/", { headers: { Accept: "text/html" } }));
  assert.equal(caches._stores.get(pagesKey).has(ORIGIN + AT + "doc-1/"), true);

  // Now navigation to index fetches sw-revoked.json listing doc-1 -> purges both HTML and pages.json!
  fetchHandler = async (req) => {
    if (new URL(req.url).pathname === AT + "sw-revoked.json") {
      return new Response(JSON.stringify({ schema_version: 1, revoked: ["doc-1"] }), { status: 200 });
    }
    return new Response("<h1>Home</h1>", { status: 200, headers: { "Content-Type": "text/html" } });
  };
  await dispatchFetch(new Request(ORIGIN + AT, { headers: { Accept: "text/html" } }));
  assert.equal(caches._stores.get(pagesKey).has(ORIGIN + AT + "doc-1/"), false);
  assert.equal(caches._stores.get(shellKey).has(ORIGIN + AT + "doc-1/pages.0123456789ab.json"), false);

  // 50-entry cap on visited pages cache
  fetchHandler = async (req) => {
    if (new URL(req.url).pathname === AT + "sw-revoked.json") {
      return new Response(JSON.stringify({ schema_version: 1, revoked: [] }), { status: 200 });
    }
    return new Response("<h1>Page</h1>", { status: 200, headers: { "Content-Type": "text/html" } });
  };
  for (let i = 0; i < 55; i++) {
    nowMs += 1000;
    await dispatchFetch(new Request(ORIGIN + AT + `p-${i}/`, { headers: { Accept: "text/html" } }));
  }
  assert.equal(caches._stores.get(pagesKey).size, 50);
  for (let i = 0; i < 5; i++) {
    assert.equal(caches._stores.get(pagesKey).has(ORIGIN + AT + `p-${i}/`), false);
  }
  for (let i = 5; i < 55; i++) {
    assert.equal(caches._stores.get(pagesKey).has(ORIGIN + AT + `p-${i}/`), true);
  }
})();
"""
    proc = subprocess.run(
        [NODE, "-e", node_script, str(sw_path), m.site.room_path],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Node SW test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_withdrawing_doc_without_ocr_changes_cache_version_and_stays_deterministic(tmp_path):
    pack = _make_pwa_pack(tmp_path)
    base_data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    base_data["site"].pop("template", None)
    with_extra = copy.deepcopy(base_data)
    with_extra["documents"].append({
        "slug": "withdrawn-no-ocr",
        "title": "Withdrawn Document Without OCR",
        "visibility": "public",
        "citation": "Example Agency, Withdrawn Record (2026).",
        "file": {
            "url": "https://example.test/files/withdrawn.pdf",
            "download_url": "https://example.test/files/withdrawn.pdf?download=1",
            "sha256": "e" * 64,
            "bytes": 512,
            "ext": "pdf",
            "mime": "application/pdf",
        },
    })

    m_before = parse(with_extra)
    m_after = parse(base_data)
    files_before = B.render(m_before, pack=pack, indexer=S.stand_in)
    files_after = B.render(m_after, pack=pack, indexer=S.stand_in)

    # Removing a doc without OCR pages or thumbnails does not change the fingerprinted assets map.
    assert json.loads(files_before[B.LOCK])["assets"] == json.loads(files_after[B.LOCK])["assets"]

    ver_re = re.compile(r'const CACHE_VERSION = "([^"]+)";')
    m1 = ver_re.search(files_before["sw.js"].decode("utf-8"))
    m2 = ver_re.search(files_after["sw.js"].decode("utf-8"))
    assert m1 and m2
    assert m1.group(1) != m2.group(1)

    # Unchanged input gives byte-identical sw.js and clean compare().
    files_repeat = B.render(parse(base_data), pack=pack, indexer=S.stand_in)
    assert files_repeat["sw.js"] == files_after["sw.js"]
    B.write(files_after, tmp_path / "out")
    assert B.compare(B.render(parse(base_data), pack=pack, indexer=S.stand_in), tmp_path / "out") == {
        "missing": [],
        "stale": [],
        "extra": [],
    }


def test_flag_off_explicit_false_matches_omitted_byte_for_byte():
    m = _manifest()
    pack_omitted = copy.deepcopy(B.pack_for_site("default"))
    pack_omitted["features"] = {k: v for k, v in pack_omitted.get("features", {}).items() if k != "pwa"}
    pack_false = copy.deepcopy(pack_omitted)
    pack_false["features"]["pwa"] = False

    files_omitted = B.render(m, pack=pack_omitted, indexer=S.stand_in)
    files_false = B.render(m, pack=pack_false, indexer=S.stand_in)

    for files in (files_omitted, files_false):
        assert "sw.js" not in files
        assert "sw-revoked.json" not in files
        assert "manifest.webmanifest" not in files
        assert "offline/index.html" not in files
    assert {k: v for k, v in files_omitted.items() if k != B.LOCK} == {
        k: v for k, v in files_false.items() if k != B.LOCK
    }


def test_apple_touch_icon_replaces_the_site_icon_for_ios_only_when_the_pwa_is_on(tmp_path):
    # iOS Add to Home Screen ignores the manifest icons and reads apple-touch-icon; the pack's
    # pwa.apple_touch_icon (an opaque 180x180) takes that tag. rel=icon stays the site icon.
    pack = _make_pwa_pack(tmp_path)
    (tmp_path / "pwa" / "icon-apple-180.png").write_bytes(PNG_1X1 + b"apple")
    raw = json.loads((tmp_path / "pack.json").read_text())
    raw["pwa"]["apple_touch_icon"] = "pwa/icon-apple-180.png"
    (tmp_path / "pack.json").write_text(json.dumps(raw), encoding="utf-8")
    pack = K.load(tmp_path / "pack.json")
    files = B.render(_manifest(), pack=pack, indexer=S.stand_in)
    apple = B.published(files, "assets/pwa/icon-apple-180.png")
    assert files[apple] == PNG_1X1 + b"apple"
    for page in ("index.html", "offline/index.html"):
        html = files[page].decode()
        assert html.count('rel="apple-touch-icon"') == 1
        assert f'<link rel="apple-touch-icon" href="/reading-room/{apple}">' in html, page
    # Not in the install manifest: Android and desktop keep their own icons.
    assert "icon-apple-180" not in files["manifest.webmanifest"].decode()

    # A missing file is refused; the kill switch drops the tag back to the site icon.
    raw["pwa"]["apple_touch_icon"] = "pwa/nope.png"
    assert any("apple_touch_icon" in p for p in PWA.validate_pwa(raw, tmp_path))
    raw["pwa"]["apple_touch_icon"] = "pwa/icon-apple-180.png"
    raw["features"]["pwa"] = "unregister"
    (tmp_path / "pack.json").write_text(json.dumps(raw), encoding="utf-8")
    off = B.render(_manifest(), pack=K.load(tmp_path / "pack.json"), indexer=S.stand_in)
    assert "icon-apple-180" not in off["index.html"].decode()
    assert not [p for p in off if "icon-apple-180" in p]


def test_sw_cache_version_tracks_worker_source_and_offline_says_search_needs_connection():
    a = PWA.sw_bytes("/library/", "a" * 64).decode()
    b = PWA.sw_bytes("/library/", "a" * 64).decode()
    assert a == b
    assert "offlineResponse()" in a and 'req.mode === "navigate" && !isFilePath(url) && isSearchUrl(url)' in a
    assert 'const SEARCH_PARAMS = ["q", "rr_search", "s"];' in a
    ver = a.split('const CACHE_VERSION = "')[1].split('"')[0]
    assert ver != "roomkit-pwa-" + "a" * 12  # folded with the worker source hash
    assert "Search needs a connection." in (
        Path(__file__).resolve().parents[2] / "roomkit/templates/room/offline.html"
    ).read_text()


def test_sw_excludes_manifest_server_and_topic_search_params(tmp_path):
    pack = _make_pwa_pack(tmp_path)
    pack["features"] = {**pack.get("features", {}), "topics": True, "server-search": True}
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["site"].pop("template", None)
    room_url = data["site"]["base_url"].rstrip("/") + data["site"]["room_path"]
    doc = data["documents"][0]
    data["site"].setdefault("index", {})["server_search"] = {
        "action": room_url,
        "param": "custom_search",
        "label": "Search",
        "placeholder": "Search",
        "button": "Go",
    }
    data["topics"] = {
        "index": {
            "url": f"{room_url}topics/",
            "head_title": "Topics - Example",
            "title": "Topics",
            "subtitle": "Browse by topic",
            "empty_text": "No topics.",
            "topics": [
                {
                    "slug": "contracts",
                    "label": "Contracts",
                    "count": "1 record",
                    "url": f"{room_url}topics/contracts/",
                }
            ],
        },
        "pages": [
            {
                "slug": "contracts",
                "page": 1,
                "url": f"{room_url}topics/contracts/",
                "head_title": "Contracts - Example",
                "title": "Contracts",
                "subtitle": "Contract records",
                "empty_text": "No documents.",
                "search": {
                    "param": "topic_q",
                    "label": "Search contracts",
                    "placeholder": "Search",
                },
                "documents": [
                    {
                        "slug": doc["slug"],
                        "title": doc["title"],
                        "url": f"{room_url}{doc['slug']}/",
                    }
                ],
            }
        ],
    }
    m = parse(data)
    assert not m.refusals, m.refusals
    files = B.render(m, pack=pack, indexer=S.stand_in)
    sw_text = files["sw.js"].decode("utf-8")
    assert 'const SEARCH_PARAMS = ["custom_search", "q", "rr_search", "s", "topic_q"];' in sw_text
