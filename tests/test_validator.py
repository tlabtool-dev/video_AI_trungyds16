"""Unit & integration tests for Pre-Flight Validator (v2 + legacy + all guardrails)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from conftest import make_test_audio, make_test_image, make_test_video
from factory.constants import DEFAULT_LUT_FILE, DEFAULT_OUTRO_BGM, DEFAULT_OUTRO_VIDEO
from factory.validator import run_validation


def _build_valid_v2_episode(
    root: Path,
    intro_en_dur: float = 4.0,
    intro_vi_dur: float = 4.0,
    voice_en_dur: float = 6.0,
    voice_vi_dur: float = 6.0,
) -> Path:
    ep = root / "Tap_23_Synthetic"
    assets = ep / "assets"
    v_en = ep / "voice" / "en"
    v_vi = ep / "voice" / "vi"
    out = ep / "output"
    for d in (assets, v_en, v_vi, out):
        d.mkdir(parents=True, exist_ok=True)

    make_test_video(assets / "ep23_intro_en.mp4", duration_s=intro_en_dur, with_audio=True)
    make_test_video(assets / "ep23_intro_vi.mp4", duration_s=intro_vi_dur, with_audio=True)
    make_test_video(assets / DEFAULT_OUTRO_VIDEO, duration_s=4.0, with_audio=False)
    make_test_audio(assets / DEFAULT_OUTRO_BGM, duration_s=4.0, freq_hz=260)
    make_test_audio(assets / "bgm_act1.mp3", duration_s=10.0, freq_hz=220)
    make_test_image(assets / "ep23_portrait.jpg", size=(1200, 900))
    make_test_video(assets / "ai_ep23_lab_nologo.mp4", duration_s=4.0, with_audio=False)
    make_test_audio(v_en / "s01_en.mp3", duration_s=voice_en_dur, freq_hz=330)
    make_test_audio(v_vi / "s01_vi.mp3", duration_s=voice_vi_dur, freq_hz=360)

    manifest = {
        "episode_id": "Tap_23_Synthetic",
        "season": 3,
        "version": "13.0-git-first",
        "title_en": "Synthetic Test",
        "title_vi": "Thử Nghiệm Tổng Hợp",
        "lut_file": DEFAULT_LUT_FILE,
        "enable_whisper_align": False,
        "export_srt": False,
        "act_xfade_s": 0.5,
        "outro": {"video_file": DEFAULT_OUTRO_VIDEO, "bgm_file": DEFAULT_OUTRO_BGM, "duration_s": 4.0},
        "scenes": [
            {
                "id": "s00",
                "is_prebuilt_intro": True,
                "file_en": "ep23_intro_en.mp4",
                "file_vi": "ep23_intro_vi.mp4",
            },
            {
                "id": "s01",
                "chapter_en": "Act I — Discovery",
                "chapter_vi": "Hồi I — Khám Phá",
                "bgm": "bgm_act1.mp3",
                "bgm_vol": 0.28,
                "lead_in_s": 0.4,
                "breathe_s": 0.6,
                "visual_beats": [
                    {
                        "type": "portrait_25d",
                        "is_portrait": True,
                        "file": "ep23_portrait.jpg",
                        "start_s_en": 0.0,
                        "start_s_vi": 0.0,
                        "credit": "Test Subject · Archive",
                        "transition": "dissolve",
                    },
                    {
                        "type": "video",
                        "file": "ai_ep23_lab_nologo.mp4",
                        "start_s_en": 3.0,
                        "start_s_vi": 3.0,
                        "transition": "ink_bloom",
                    },
                ],
            },
        ],
    }
    (ep / "episode.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return ep


def test_v2_episode_passes_strict_with_zero_shims(tmp_path: Path):
    ep = _build_valid_v2_episode(tmp_path)
    rc, rep = run_validation(ep, fix=True, strict=True)
    assert rc == 0, f"errors={rep.errors} warnings={rep.warnings}"
    assert rep.errors == []
    assert rep.warnings == []


def test_prebuilt_intro_drift_fails_fast_over_1_5s(tmp_path: Path):
    # Reproduces Tap_21 bug (EN vs VI intro drift = 3.0s > 1.5s limit)
    ep = _build_valid_v2_episode(tmp_path, intro_en_dur=4.0, intro_vi_dur=7.0)
    rc, rep = run_validation(ep, fix=False, strict=False)
    assert rc == 1
    assert any("Prebuilt intro 's00'" in e and "hard limit" in e for e in rep.errors)


def test_prebuilt_intro_moderate_drift_warns_not_hard_fails(tmp_path: Path):
    ep = _build_valid_v2_episode(tmp_path, intro_en_dur=4.0, intro_vi_dur=4.8)
    rc_non_strict, rep = run_validation(ep, fix=False, strict=False)
    assert rc_non_strict == 0
    assert any("Prebuilt intro 's00'" in w for w in rep.warnings)
    rc_strict, _ = run_validation(ep, fix=False, strict=True)
    assert rc_strict == 1


def test_validator_catches_blacklist_skip_lut_uncropped_ai_and_duplicate_beats(tmp_path: Path):
    ep = _build_valid_v2_episode(tmp_path)
    make_test_video(ep / "assets" / "broll_forge_fire.mp4", duration_s=3.0, with_audio=False)
    make_test_video(ep / "assets" / "ep23_map_europe.mp4", duration_s=3.0, with_audio=False)
    make_test_video(ep / "assets" / "ai_ep23_raw_clip.mp4", duration_s=3.0, with_audio=False)

    cfg = json.loads((ep / "episode.json").read_text(encoding="utf-8"))
    cfg["scenes"][1]["visual_beats"] = [
        {"type": "video", "file": "broll_forge_fire.mp4", "transition": "dissolve"},
        {"type": "video", "file": "ep23_map_europe.mp4", "skip_lut": False, "transition": "ink_bloom"},
        {"type": "video", "file": "ai_ep23_raw_clip.mp4", "transition": "dissolve"},
        {"type": "video", "file": "ai_ep23_raw_clip.mp4", "transition": "dissolve"},
    ]
    (ep / "episode.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    rc, rep = run_validation(ep, fix=False, strict=True)
    assert rc == 1
    assert any("Blacklisted asset 'broll_forge_fire.mp4'" in e for e in rep.errors)
    assert any("Antique map 'ep23_map_europe.mp4'" in e and "skip_lut: true" in e for e in rep.errors)
    assert any("Consecutive duplicate beat file 'ai_ep23_raw_clip.mp4'" in e for e in rep.errors)
    assert any("AI Hero clip 'ai_ep23_raw_clip.mp4'" in w for w in rep.warnings)


def test_validator_catches_voice_drift_and_zero_byte_asset(tmp_path: Path):
    ep = _build_valid_v2_episode(tmp_path, voice_en_dur=4.0, voice_vi_dur=10.0)
    (ep / "assets" / "ai_ep23_lab_nologo.mp4").write_bytes(b"")

    rc, rep = run_validation(ep, fix=False, strict=False)
    assert rc == 1
    assert any("voice drift" in e and "hard limit" in e for e in rep.errors)
    assert any("Zero-byte (0 KB)" in e and "ai_ep23_lab_nologo.mp4" in e for e in rep.errors)


def test_legacy_dual_manifest_sync_fix(tmp_path: Path):
    ep = tmp_path / "Tap_21_LegacySync"
    (ep / "images").mkdir(parents=True)
    (ep / "code" / "assets").mkdir(parents=True)
    (ep / "code" / "voice_en").mkdir(parents=True)
    (ep / "code" / "voice_vi").mkdir(parents=True)
    (ep / "github_factory").mkdir(parents=True)

    make_test_image(ep / "images" / "p.jpg", size=(800, 800))
    make_test_video(ep / "code" / "assets" / "intro_en.mp4", duration_s=3.0)
    make_test_video(ep / "code" / "assets" / "intro_vi.mp4", duration_s=3.0)
    make_test_video(ep / "code" / "assets" / DEFAULT_OUTRO_VIDEO, duration_s=3.0, with_audio=False)
    make_test_audio(ep / "code" / "assets" / DEFAULT_OUTRO_BGM, duration_s=3.0)
    make_test_audio(ep / "code" / "assets" / "bgm.mp3", duration_s=6.0)
    make_test_audio(ep / "code" / "voice_en" / "s01_en.mp3", duration_s=4.0)
    make_test_audio(ep / "code" / "voice_vi" / "s01_vi.mp3", duration_s=4.0)
    (ep / "github_factory" / "render_episode.py").write_text("#!/usr/bin/env python3\n" + "x = 1\n" * 15, encoding="utf-8")

    m_old = {
        "episode_id": "Tap_21_LegacySync",
        "title_en": "Old",
        "title_vi": "Cũ",
        "outro": {"video_file": DEFAULT_OUTRO_VIDEO, "bgm_file": DEFAULT_OUTRO_BGM},
        "scenes": [
            {"id": "s00", "is_prebuilt_intro": True, "file_en": "intro_en.mp4", "file_vi": "intro_vi.mp4"},
            {"id": "s01", "bgm": "bgm.mp3", "visual_beats": [{"type": "image", "file": "p.jpg", "credit": "Ok"}]},
        ],
    }
    m_new = dict(m_old, title_en="New", title_vi="Mới")
    root_m = ep / "manifest.json"
    code_m = ep / "code" / "manifest.json"
    root_m.write_text(json.dumps(m_old), encoding="utf-8")
    code_m.write_text(json.dumps(m_new), encoding="utf-8")
    now = time.time()
    os.utime(root_m, (now - 10, now - 10))
    os.utime(code_m, (now, now))

    rc_fail, rep_fail = run_validation(ep, fix=False, strict=False)
    assert rc_fail == 1
    assert any("Dual-manifest desync" in e for e in rep_fail.errors)

    rc_ok, rep_ok = run_validation(ep, fix=True, strict=True)
    assert rc_ok == 0, f"errors={rep_ok.errors} warnings={rep_ok.warnings}"
    assert json.loads(root_m.read_text(encoding="utf-8"))["title_en"] == "New"


def test_validator_no_false_positive_map_on_maple_filename(tmp_path: Path):
    ep = _build_valid_v2_episode(tmp_path)
    (ep / "assets" / "ai_ep23_lab_nologo.mp4").unlink()
    make_test_video(ep / "assets" / "broll_maple_leaf.mp4", duration_s=10.0, with_audio=False)
    cfg = json.loads((ep / "episode.json").read_text(encoding="utf-8"))
    cfg["scenes"][1]["visual_beats"] = [
        {"type": "video", "file": "broll_maple_leaf.mp4", "transition": "dissolve"},
    ]
    (ep / "episode.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    rc, rep = run_validation(ep, fix=False, strict=True)
    assert rc == 0, f"errors={rep.errors} warnings={rep.warnings}"


def test_validator_checks_vi_voice_overflow_on_pure_video_scene(tmp_path: Path):
    ep = _build_valid_v2_episode(tmp_path, voice_en_dur=4.5, voice_vi_dur=8.5)
    make_test_video(ep / "assets" / "broll_lab.mp4", duration_s=8.0, with_audio=False)
    cfg = json.loads((ep / "episode.json").read_text(encoding="utf-8"))
    cfg["scenes"][1]["visual_beats"] = [
        {"type": "video", "file": "broll_lab.mp4", "transition": "dissolve"},
    ]
    (ep / "episode.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    rc, rep = run_validation(ep, fix=False, strict=False)
    assert rc == 1
    assert any("available video beat duration" in e and "max_voice" in e for e in rep.errors)


def test_validator_catches_stale_files_in_code_assets_and_file_vi_quality(tmp_path: Path):
    ep = _build_valid_v2_episode(tmp_path)
    # Put stale file in legacy code/assets/ and tiny broken image in file_vi
    (ep / "code" / "assets").mkdir(parents=True)
    (ep / "code" / "assets" / "_old_broken_map.mp4").write_bytes(b"junk")
    make_test_image(ep / "assets" / "tiny_vi.jpg", size=(100, 100))

    cfg = json.loads((ep / "episode.json").read_text(encoding="utf-8"))
    cfg["scenes"][1]["visual_beats"][0]["file_en"] = "ep23_portrait.jpg"
    cfg["scenes"][1]["visual_beats"][0]["file_vi"] = "tiny_vi.jpg"
    cfg["scenes"][1]["visual_beats"][0].pop("file", None)
    (ep / "episode.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    rc, rep = run_validation(ep, fix=False, strict=True)
    assert rc == 1
    assert any("_old_broken_map.mp4" in w for w in rep.warnings)
    assert any("tiny_vi.jpg" in e and "too tiny/broken" in e for e in rep.errors)


def test_validator_allow_missing_intro_with_s00_passes_strict(tmp_path: Path):
    ep = _build_valid_v2_episode(tmp_path)
    for fn in ("ep23_intro_en.mp4", "ep23_intro_vi.mp4"):
        (ep / "assets" / fn).unlink()
    cfg = json.loads((ep / "episode.json").read_text(encoding="utf-8"))
    cfg["allow_missing_intro"] = True
    cfg["scenes"][0] = {
        "id": "s00",
        "bgm": "bgm_act1.mp3",
        "lead_in_s": 0.4,
        "breathe_s": 0.6,
        "voice_en": "s01_en.mp3",
        "voice_vi": "s01_vi.mp3",
        "visual_beats": [
            {
                "type": "portrait_25d",
                "is_portrait": True,
                "file": "ep23_portrait.jpg",
                "credit": "Test Subject · Archive",
                "transition": "dissolve",
            }
        ],
    }
    (ep / "episode.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    rc, rep = run_validation(ep, fix=True, strict=True)
    assert rc == 0, f"errors={rep.errors} warnings={rep.warnings}"
    assert any("allow_missing_intro: true" in p for p in rep.passes)

