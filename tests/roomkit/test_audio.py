"""Tests for roomkit audio support (manifest, view, build, mobile feed)."""

from __future__ import annotations

import copy
import json

from roomkit import build as B
from roomkit import manifest as M
from roomkit import search as S
from roomkit import view as V


def _audio_manifest(file_overrides: dict | None = None) -> dict:
    f = {
        "url": "https://example.org/library/call-1/file/",
        "download_url": "https://example.org/library/call-1/file/?download=1",
        "sha256": "a" * 64,
        "bytes": 123456,
        "ext": "wav",
        "mime": "audio/wav",
        "view_url": "https://example.org/library/view/aaaa.mp3",
        "view_sha256": "b" * 64,
        "view_mime": "audio/mpeg",
        "duration_secs": 180.5,
        "transcript_url": "https://example.org/library/view/aaaa.transcript.json",
    }
    if file_overrides:
        f.update(file_overrides)
    return {
        "schema_version": "1.0",
        "site": {
            "name": "example",
            "title": "Example Room",
            "base_url": "https://example.org",
            "room_path": "/library/",
        },
        "documents": [
            {
                "slug": "call-1",
                "title": "911 Call Recording 1",
                "visibility": "public",
                "citation": "Example County Communications, 2026-07-22",
                "file": f,
                "search_text": "Dispatcher: 911 what is the address of the emergency?",
            }
        ],
    }


def test_audio_manifest_accepts_wav_with_mp3_view_copy_and_transcript():
    m = M.parse(_audio_manifest())
    assert m.refusals == []
    assert len(m.documents) == 1
    doc = m.documents[0]
    assert doc.ext == "wav"
    assert doc.mime == "audio/wav"
    assert doc.view_url.endswith(".mp3")
    assert doc.view_mime == "audio/mpeg"
    assert doc.duration_secs == 180.5
    assert doc.transcript_url.endswith(".transcript.json")


def test_audio_manifest_rejects_mismatched_mime_and_invalid_fields():
    m1 = M.parse(_audio_manifest({"mime": "application/pdf"}))
    assert not m1.documents and any("does not fit file.ext" in reason for _, reason in m1.refusals)

    m2 = M.parse(_audio_manifest({"duration_secs": -5}))
    assert not m2.documents and any("duration_secs" in reason for _, reason in m2.refusals)

    m3 = M.parse(_audio_manifest({"ext": "pdf", "mime": "application/pdf", "view_mime": "application/pdf"}))
    assert not m3.documents and any("transcript_url is only for audio" in reason for _, reason in m3.refusals)

    m4 = M.parse(_audio_manifest({"ext": "png", "mime": "image/png", "transcript_url": ""}))
    assert not m4.documents and any("file.view_url is only for PDFs, audio and video" in reason for _, reason in m4.refusals)


def test_audio_build_wires_audio_reader_suppresses_read_aloud_and_emits_noscript():
    m = M.parse(_audio_manifest())
    pack = copy.deepcopy(B.pack_for_site("default"))
    pack.setdefault("features", {})["read-aloud"] = True
    doc = m.documents[0]

    assert V.read_aloud_on(doc, pack) is False
    files = B.render(m, pack=pack, indexer=S.stand_in)
    html = files["call-1/index.html"].decode("utf-8")

    assert "rr-reader-audio." in html
    assert "rr-read-aloud" not in html
    assert 'data-view-mime="audio/mpeg"' in html
    assert 'data-transcript-url="https://example.org/library/view/aaaa.transcript.json"' in html
    assert '<audio class="rr-reader__audio" controls preload="metadata"' in html
    assert "compressed web copy of this recording" in html


def test_mobile_feed_includes_audio_duration_and_view_url():
    m = M.parse(_audio_manifest())
    pack = copy.deepcopy(B.pack_for_site("default"))
    pack.setdefault("features", {})["mobile-feed"] = True
    files = B.render(m, pack=pack, indexer=S.stand_in)
    feed_key = next(k for k in files if "catalog" in k and k.endswith(".json"))
    feed = json.loads(files[feed_key].decode("utf-8"))
    row = feed["documents"][0]
    assert row["file"]["ext"] == "wav"
    assert row["file"]["view_url"].endswith(".mp3")
    assert row["file"]["duration_secs"] == 180.5


def test_audio_peaks_validation_and_rejection():
    m_ok = M.parse(_audio_manifest({"peaks": [0, 25, 100, 40]}))
    assert m_ok.refusals == []
    assert m_ok.documents[0].peaks == (0, 25, 100, 40)

    m_bad = M.parse(_audio_manifest({"peaks": [0, 101]}))
    assert not m_bad.documents and any("file.peaks" in r for _, r in m_bad.refusals)

    m_pdf = M.parse(_audio_manifest({"ext": "pdf", "mime": "application/pdf", "view_mime": "application/pdf", "transcript_url": "", "peaks": [10, 20]}))
    assert not m_pdf.documents and any("file.peaks is only for audio" in r for _, r in m_pdf.refusals)

