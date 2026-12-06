"""Unit tests for unified v2 (4-part) and legacy episode directory adapter."""

from __future__ import annotations

import json
from pathlib import Path

from factory.constants import DEFAULT_LUT_FILE
from factory.episode_adapter import (
    detect_episode_layout,
    index_files,
    resolve_asset_indexed,
    resolve_file_in_dirs,
)


def test_detect_v2_4part_layout(tmp_path: Path):
    ep = tmp_path / "Tap_23_Clean"
    (ep / "assets").mkdir(parents=True)
    (ep / "voice" / "en").mkdir(parents=True)
    (ep / "voice" / "vi").mkdir(parents=True)
    (ep / "output").mkdir(parents=True)
    (ep / "episode.json").write_text(json.dumps({"episode_id": "Tap_23_Clean", "scenes": []}), encoding="utf-8")
    (ep / "assets" / "portrait.jpg").write_bytes(b"img")
    (ep / "voice" / "en" / "s01_en.mp3").write_bytes(b"mp3")

    layout = detect_episode_layout(ep)
    assert layout.is_v2
    assert layout.layout_version == "v2"
    assert layout.config_kind == "manifest"
    assert layout.config_path == ep / "episode.json"
    assert resolve_file_in_dirs(layout.asset_dirs, "portrait.jpg") == ep / "assets" / "portrait.jpg"
    assert resolve_file_in_dirs(layout.voice_en_dirs, "s01_en.mp3") == ep / "voice" / "en" / "s01_en.mp3"
    # Git-pinned LUT must resolve even without Share_Core on disk
    lut = resolve_file_in_dirs(layout.lut_dirs, DEFAULT_LUT_FILE)
    assert lut is not None and lut.name == DEFAULT_LUT_FILE


def test_detect_legacy_manifest_layout(tmp_path: Path):
    ep = tmp_path / "Tap_21_Legacy"
    (ep / "images").mkdir(parents=True)
    (ep / "code" / "assets").mkdir(parents=True)
    (ep / "code" / "voice_vi").mkdir(parents=True)
    (ep / "code" / "manifest.json").write_text(json.dumps({"episode_id": "Tap_21_Legacy", "scenes": []}), encoding="utf-8")
    (ep / "images" / "morgan.jpg").write_bytes(b"jpg")
    (ep / "code" / "voice_vi" / "s01_vi.mp3").write_bytes(b"vi")

    layout = detect_episode_layout(ep)
    assert not layout.is_v2
    assert layout.layout_version == "legacy"
    assert layout.config_kind == "manifest"
    assert layout.config_path == ep / "code" / "manifest.json"
    assert resolve_file_in_dirs(layout.asset_dirs, "morgan.jpg") == ep / "images" / "morgan.jpg"
    assert resolve_file_in_dirs(layout.voice_vi_dirs, "s01_vi.mp3") == ep / "code" / "voice_vi" / "s01_vi.mp3"

    ep_idx = index_files(ep)
    assert resolve_asset_indexed("morgan.jpg", ep, ep_idx, {}) == ep / "images" / "morgan.jpg"
    assert resolve_asset_indexed(DEFAULT_LUT_FILE, ep, ep_idx, {}) is not None


def test_detect_remaster_layout_and_missing(tmp_path: Path):
    ep_r = tmp_path / "Tap_06_Remaster"
    ep_r.mkdir()
    (ep_r / "remaster_config.json").write_text(json.dumps({"episode_dir": "Tap_06"}), encoding="utf-8")
    layout_r = detect_episode_layout(ep_r)
    assert layout_r.config_kind == "remaster"
    assert not layout_r.is_v2

    empty = tmp_path / "Empty_Ep"
    empty.mkdir()
    layout_e = detect_episode_layout(empty)
    assert layout_e.config_kind is None
    assert layout_e.load_config() is None
