"""roomkit head meta (pack features.head-meta): each page's <title> and meta tags as the
site prints them (roomkit/head_meta.py), the exporter's slices joined, and
parity.head_meta (`roomkit parity --head`)."""

from __future__ import annotations

from pathlib import Path

from roomkit import head_meta as HM

HERE = Path(__file__).resolve().parent


def test_read_head_takes_the_first_title_in_head_only():
    h = HM.read_head("<html><head><title>A &amp; B</title></head><body><title>Toggle Menu</title></body></html>")
    assert h["title"] == "A & B"


def test_a_page_with_its_own_picture_puts_it_ahead_of_the_sites():
    block = {"pages": {"memo/": {"title": "Memo – Example Archive", "meta": [
        ("property", "og:title", "Memo – Example Archive"),
        ("property", "og:image", "https://example.org/logo.png"),
        ("property", "og:image:width", "500"),
        ("property", "og:image:height", "500"),
        ("property", "og:image:type", "image/png"),
        ("name", "twitter:card", "summary_large_image")]}}, "site": {}}
    img = "https://example.org/library/assets/thumbs/memo.0123456789ab.webp"
    meta = HM.head(block, "memo/", {}, img, "image/webp")["wp"]["meta"]
    assert meta == [("property", "og:title", "Memo – Example Archive"),
                    ("property", "og:image", img), ("property", "og:image:type", "image/webp"),
                    *block["pages"]["memo/"]["meta"][1:]]
    # Without a picture of its own the page keeps the site's, untouched.
    assert HM.head(block, "memo/", {})["wp"]["meta"] == block["pages"]["memo/"]["meta"]
