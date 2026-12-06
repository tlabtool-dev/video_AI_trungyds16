"""
Real FFmpeg End-to-End Smoke Test (~15-30s).

Exercises the complete industrial assembly line:
  factory.validator -> factory.renderer -> factory.packager -> factory.auditor
on BOTH:
  1. Clean v2 4-part layout (`episode.json`, `assets/`, `voice/{en,vi}/`, `output/`)
     with deliberate 0.7s intro drift + 0.8s scene voice drift to prove Zero-Drift auto-lock!
  2. Legacy layout (`manifest.json`, `code/manifest.json`, `images/`, `code/assets/`,
     `code/voice_en/`, `code/voice_vi/`) invoked via the legacy `scripts/render_episode_v7_template.py` shim!
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from conftest import make_test_audio, make_test_image, make_test_video
from factory.auditor import probe_media_streams, run_audit
from factory.constants import DEFAULT_LUT_FILE, DEFAULT_OUTRO_BGM, DEFAULT_OUTRO_VIDEO, FINAL_AV_DRIFT_MAX_S
from factory.episode_adapter import detect_episode_layout
from factory.packager import main as packager_main
from factory.renderer import build_scene_audio, main as renderer_main, make_video_clip_no_loop, resolve_file
from factory.validator import run_validation

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_e2e_v2_4part_pipeline_with_zero_drift_lock(tmp_path: Path, monkeypatch):
    ep = tmp_path / "Tap_99_Smoke_V2"
    assets = ep / "assets"
    v_en = ep / "voice" / "en"
    v_vi = ep / "voice" / "vi"
    out = ep / "output"
    for d in (assets, v_en, v_vi, out):
        d.mkdir(parents=True, exist_ok=True)

    # Deliberate 0.7s EN/VI intro drift + 0.8s EN/VI scene voice drift (total raw drift 1.5s)
    # Renderer auto-locks both intro AND scene -> final drift MUST be < 0.5s!
    make_test_video(assets / "ep99_intro_en.mp4", duration_s=4.0, width=1280, height=720, color="0x26384d")
    make_test_video(assets / "ep99_intro_vi.mp4", duration_s=4.7, width=1280, height=720, color="0x26384d")
    make_test_video(assets / DEFAULT_OUTRO_VIDEO, duration_s=3.5, width=1280, height=720, with_audio=False, color="0x1d2530")
    make_test_audio(assets / DEFAULT_OUTRO_BGM, duration_s=4.0, freq_hz=260)
    make_test_audio(assets / "bgm_smoke.mp3", duration_s=12.0, freq_hz=220)
    make_test_image(assets / "ep99_portrait.jpg", size=(1200, 900), color=(140, 110, 80))
    make_test_video(assets / "ai_ep99_lab_nologo.mp4", duration_s=5.0, width=1280, height=720, with_audio=False, color="0x4a3b2c")
    make_test_audio(v_en / "s01_en.mp3", duration_s=6.0, freq_hz=330)
    make_test_audio(v_vi / "s01_vi.mp3", duration_s=6.8, freq_hz=360)

    episode_cfg = {
        "episode_id": "Tap_99_Smoke_V2",
        "season": 3,
        "version": "13.0-git-first",
        "title_en": "Smoke Test Documentary",
        "title_vi": "Phim Tài Liệu Kiểm Thử",
        "lut_file": DEFAULT_LUT_FILE,
        "enable_whisper_align": False,
        "export_srt": False,
        "act_xfade_s": 0.4,
        "show_chapter_titles": True,
        "outro": {"video_file": DEFAULT_OUTRO_VIDEO, "bgm_file": DEFAULT_OUTRO_BGM, "duration_s": 3.5},
        "scenes": [
            {
                "id": "s00",
                "is_prebuilt_intro": True,
                "file_en": "ep99_intro_en.mp4",
                "file_vi": "ep99_intro_vi.mp4",
            },
            {
                "id": "s01",
                "chapter_en": "Act I — Zero Drift",
                "chapter_vi": "Hồi I — Đồng Bộ Tuyệt Đối",
                "bgm": "bgm_smoke.mp3",
                "bgm_vol": 0.28,
                "lead_in_s": 0.4,
                "breathe_s": 0.6,
                "visual_beats": [
                    {
                        "type": "portrait_25d",
                        "is_portrait": True,
                        "file": "ep99_portrait.jpg",
                        "start_s_en": 0.0,
                        "start_s_vi": 0.0,
                        "credit": "Smoke Archive · Public Domain",
                        "transition": "dissolve",
                    },
                    {
                        "type": "video",
                        "file": "ai_ep99_lab_nologo.mp4",
                        "start_s_en": 3.0,
                        "start_s_vi": 3.0,
                        "transition": "ink_bloom",
                    },
                ],
            },
        ],
    }
    (ep / "episode.json").write_text(json.dumps(episode_cfg, indent=2), encoding="utf-8")

    # Step 1: Pre-Flight (non-strict passes with intro drift warning; strict catches 0.7s intro drift)
    rc_val, rep_val = run_validation(ep, fix=True, strict=False)
    assert rc_val == 0, f"Pre-flight failed: {rep_val.errors}"
    assert any("Prebuilt intro 's00'" in w for w in rep_val.warnings)

    # Step 2: Render EN + VI + auto-Shorts in draft mode
    monkeypatch.setenv("TLABTOOL_LANGS", "en,vi")
    monkeypatch.setenv("TLABTOOL_SHORTS_LANGS", "en,vi")
    monkeypatch.setenv("TLABTOOL_AUTO_SHORTS_COUNT", "1")
    rc_ren = renderer_main(["--episode_dir", str(ep), "--draft"])
    assert rc_ren == 0

    full_en = out / "Tap_99_Smoke_V2_Full_EN.mp4"
    full_vi = out / "Tap_99_Smoke_V2_Full_VI.mp4"
    assert full_en.is_file() and full_en.stat().st_size > 10_000
    assert full_vi.is_file() and full_vi.stat().st_size > 10_000
    assert (out / "Full_Audio_VI.mp3").is_file()

    # Verify Zero-Drift auto-lock kept EN and VI tightly synchronized natively (without silent freeze-pad re-encode)
    m_en = probe_media_streams(full_en)
    m_vi = probe_media_streams(full_vi)
    drift = abs(m_en["duration"] - m_vi["duration"])
    assert drift <= 0.5, f"Expected Zero-Drift lock <= 0.5s, got {drift:.2f}s (EN={m_en['duration']:.2f}s, VI={m_vi['duration']:.2f}s)"
    assert drift <= FINAL_AV_DRIFT_MAX_S
    assert not (ep / "cache_clips" / "s01_full_en_locked.mp4").exists()
    assert not (ep / "cache_clips" / "s01_full_vi_locked.mp4").exists()

    # Step 3: Multi-platform packager (verifies existing Full VI + Shorts cleanly)
    rc_pkg = packager_main(["--episode_dir", str(ep), "--mode", "full_en_vi_shorts", "--shorts_count", "1", "--draft"])
    assert rc_pkg == 0

    # Step 4: Create QC sheet and run Post-Render Audit
    make_test_image(out / "QC_Contact_Sheet.jpg", size=(640, 360))
    rc_aud = run_audit(
        out_dir=out,
        episode_name="Tap_99_Smoke_V2",
        draft=True,
        expect_langs={"en", "vi"},
        expect_shorts_langs={"en", "vi"},
    )
    assert rc_aud == 0
    audit_md = (out / "AUDIT_REPORT_v11.md").read_text(encoding="utf-8")
    assert "**PASS**" in audit_md


def test_e2e_legacy_layout_via_v7_shim(tmp_path: Path):
    ep = tmp_path / "Tap_21_Legacy_Smoke"
    (ep / "images").mkdir(parents=True)
    (ep / "code" / "assets").mkdir(parents=True)
    (ep / "code" / "voice_en").mkdir(parents=True)
    (ep / "code" / "voice_vi").mkdir(parents=True)
    (ep / "github_factory").mkdir(parents=True)
    (ep / "output").mkdir(parents=True)

    make_test_video(ep / "code" / "assets" / "intro_en.mp4", duration_s=3.5, width=1280, height=720)
    make_test_video(ep / "code" / "assets" / "intro_vi.mp4", duration_s=3.5, width=1280, height=720)
    make_test_video(ep / "code" / "assets" / DEFAULT_OUTRO_VIDEO, duration_s=3.0, width=1280, height=720, with_audio=False)
    make_test_audio(ep / "code" / "assets" / DEFAULT_OUTRO_BGM, duration_s=3.5, freq_hz=250)
    make_test_audio(ep / "code" / "assets" / "bgm_leg.mp3", duration_s=8.0, freq_hz=200)
    make_test_image(ep / "images" / "legacy_plate.jpg", size=(1000, 750), color=(110, 95, 70))
    make_test_audio(ep / "code" / "voice_en" / "s01_en.mp3", duration_s=5.0, freq_hz=320)
    make_test_audio(ep / "code" / "voice_vi" / "s01_vi.mp3", duration_s=5.0, freq_hz=340)
    (ep / "github_factory" / "render_episode.py").write_text("#!/usr/bin/env python3\n" + "# legacy shim\n" * 6, encoding="utf-8")

    manifest = {
        "episode_id": "Tap_21_Legacy_Smoke",
        "title_en": "Legacy Compat",
        "title_vi": "Tương Thích Cũ",
        "lut_file": DEFAULT_LUT_FILE,
        "enable_whisper_align": False,
        "export_srt": False,
        "act_xfade_s": 0.4,
        "outro": {"video_file": DEFAULT_OUTRO_VIDEO, "bgm_file": DEFAULT_OUTRO_BGM, "duration_s": 3.0},
        "scenes": [
            {"id": "s00", "is_prebuilt_intro": True, "file_en": "intro_en.mp4", "file_vi": "intro_vi.mp4"},
            {
                "id": "s01",
                "chapter_en": "Act I — Legacy",
                "chapter_vi": "Hồi I — Tương Thích",
                "bgm": "bgm_leg.mp3",
                "lead_in_s": 0.3,
                "breathe_s": 0.5,
                "visual_beats": [
                    {"type": "image", "file": "legacy_plate.jpg", "skip_lut": True, "credit": "Legacy Plate"}
                ],
            },
        ],
    }
    raw = json.dumps(manifest, indent=2)
    (ep / "manifest.json").write_text(raw, encoding="utf-8")
    (ep / "code" / "manifest.json").write_text(raw, encoding="utf-8")

    rc_val, rep_val = run_validation(ep, fix=True, strict=True)
    assert rc_val == 0, f"Legacy pre-flight failed: errors={rep_val.errors} warnings={rep_val.warnings}"

    env = os.environ.copy()
    env["TLABTOOL_REPO_ROOT"] = str(REPO_ROOT)
    env["TLABTOOL_LANGS"] = "en,vi"
    env["TLABTOOL_SHORTS_LANGS"] = ""
    env["TLABTOOL_AUTO_SHORTS_COUNT"] = "0"
    res = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "render_episode_v7_template.py"), "--episode_dir", str(ep), "--draft"],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert res.returncode == 0, f"Legacy shim render failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert (ep / "output" / "Tap_21_Legacy_Smoke_Full_EN.mp4").is_file()
    assert (ep / "output" / "Tap_21_Legacy_Smoke_Full_VI.mp4").is_file()


def test_renderer_credit_drawtext_and_subdir_asset_resolution(tmp_path: Path):
    ep = tmp_path / "Tap_24_CreditSubdir"
    (ep / "assets" / "maps").mkdir(parents=True)
    clip = ep / "assets" / "maps" / "ep24_map_europe.mp4"
    make_test_video(clip, duration_s=3.0, width=1280, height=720, with_audio=False)

    layout = detect_episode_layout(ep)
    found = resolve_file(list(layout.asset_dirs), "ep24_map_europe.mp4")
    assert found == clip

    out_clip = tmp_path / "out_with_credit.mp4"
    make_video_clip_no_loop(clip, 2.5, out_clip, credit="Wikimedia Archive · 1915", draft=True, skip_lut=True)
    assert out_clip.is_file() and out_clip.stat().st_size > 1_000
    meta = probe_media_streams(out_clip)
    assert meta["has_video"] and meta["width"] == 1280 and meta["height"] == 720


def test_renderer_max_slow_and_bgm_swell(tmp_path: Path):
    ai_clip = tmp_path / "ai_ep24_test_nologo.mp4"
    make_test_video(ai_clip, duration_s=3.0, width=1280, height=720, with_audio=False)
    out_slow = tmp_path / "out_slow.mp4"
    make_video_clip_no_loop(ai_clip, 5.5, out_slow, draft=True, skip_lut=True, max_slow=2.05)
    assert out_slow.is_file()
    assert abs(probe_media_streams(out_slow)["duration"] - 5.5) < 0.2

    voice = tmp_path / "voice.mp3"
    bgm = tmp_path / "bgm.mp3"
    out_m4a = tmp_path / "mix.m4a"
    make_test_audio(voice, duration_s=6.0, freq_hz=320)
    make_test_audio(bgm, duration_s=12.0, freq_hz=220)
    build_scene_audio(
        voice,
        bgm,
        total_dur=10.0,
        lead_in=0.0,
        bgm_vol=0.32,
        out_m4a=out_m4a,
        bgm_swell={"start_s": 5.0, "peak_s": 6.2, "hold_end_s": 7.5, "end_s": 9.0, "gain": 1.9},
    )
    assert out_m4a.is_file() and out_m4a.stat().st_size > 1_000
    m = probe_media_streams(out_m4a)
    assert m["has_audio"] and abs(m["duration"] - 10.0) < 0.25


def test_build_scene_audio_sfx_exact_timestamp(tmp_path: Path):
    """Ensure delayed SFX cues land at the exact target timestamp rather than collapsing to t=0."""
    import re

    voice = tmp_path / "silent_voice.mp3"
    bgm = tmp_path / "silent_bgm.mp3"
    sfx = tmp_path / "tone_sfx.mp3"
    out_m4a = tmp_path / "sfx_timing_mix.m4a"

    for p in (voice, bgm):
        subprocess.run(
            ["ffmpeg", "-y", "-nostdin", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "8.0", "-ar", "44100", "-ac", "2", "-b:a", "128k", str(p)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    make_test_audio(sfx, duration_s=2.5, freq_hz=1000)

    build_scene_audio(
        voice, bgm, total_dur=8.0, lead_in=0.5, bgm_vol=0.0, out_m4a=out_m4a,
        sfx_events=[(sfx, 4.0, -3.0, 2.0, 0.0)],
    )

    def _mean_db(ss: float, dur: float) -> float:
        res = subprocess.run(
            ["ffmpeg", "-nostdin", "-ss", f"{ss:.2f}", "-t", f"{dur:.2f}", "-i", str(out_m4a), "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        m_db = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", res.stderr)
        assert m_db, f"volumedetect missing in:\n{res.stderr}"
        return float(m_db.group(1))

    assert _mean_db(0.0, 3.0) < -60.0
    assert _mean_db(4.2, 1.6) > -30.0
    assert _mean_db(6.5, 1.5) < -60.0


