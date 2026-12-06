"""Unit & integration tests for Post-Render Auditor and Multi-Platform Packager."""

from __future__ import annotations

from pathlib import Path
import pytest

from conftest import make_test_audio, make_test_image, make_test_video
from factory.auditor import run_audit
from factory.packager import ensure_full_vi, ensure_shorts


def test_auditor_catches_av_drift_over_2s_and_missing_qc(tmp_path: Path):
    out = tmp_path / "output"
    out.mkdir()
    make_test_video(out / "Tap_23_Full_EN.mp4", duration_s=8.0, width=1280, height=720, fps=24)
    make_test_video(out / "Tap_23_Full_VI.mp4", duration_s=11.0, width=1280, height=720, fps=24)

    rc = run_audit(out, "Tap_23", draft=True, expect_langs={"en", "vi"})
    assert rc == 1
    md = (out / "AUDIT_REPORT_v11.md").read_text(encoding="utf-8")
    assert "FAIL" in md
    assert "duration drift" in md
    assert "QC_Contact_Sheet.jpg" in md


def test_auditor_passes_clean_draft_outputs(tmp_path: Path):
    out = tmp_path / "output"
    out.mkdir()
    make_test_video(out / "Tap_23_Full_EN.mp4", duration_s=8.0, width=1280, height=720, fps=24)
    make_test_video(out / "Tap_23_Full_VI.mp4", duration_s=8.2, width=1280, height=720, fps=24)
    make_test_image(out / "QC_Contact_Sheet.jpg", size=(640, 360))

    rc = run_audit(out, "Tap_23", draft=True, expect_langs={"en", "vi"})
    assert rc == 0
    md = (out / "AUDIT_REPORT_v11.md").read_text(encoding="utf-8")
    assert "**PASS**" in md


def test_packager_refuses_mismatched_vi_audio_and_muxes_matched_pair(tmp_path: Path):
    ep = tmp_path / "Tap_23_Pack"
    out = ep / "output"
    out.mkdir(parents=True)
    make_test_video(out / "Tap_23_Full_EN.mp4", duration_s=12.0, width=1280, height=720, fps=24)
    make_test_audio(out / "Full_Audio_VI.mp3", duration_s=16.0)

    with pytest.raises(RuntimeError, match="Cannot safely mux Full VI"):
        ensure_full_vi(ep, out, draft=True)

    # Replace with duration-matched VI audio -> stream-copy mux succeeds
    make_test_audio(out / "Full_Audio_VI.mp3", duration_s=12.3)
    created: dict = {"created_full_vi": "", "created_shorts": []}
    vi_mp4 = ensure_full_vi(ep, out, draft=True, created=created)
    assert vi_mp4 is not None and vi_mp4.is_file()
    assert created["created_full_vi"] == "Tap_23_Full_VI.mp4"

    # Marathon skips shorts
    ensure_shorts(ep, out, {"episode_id": "Season3_Marathon_Full"}, "full_en_vi_shorts", 2, 58.0, draft=True, created=created)
    assert created["created_shorts"] == []
