"""
Unified Episode Directory Adapter (v2 Clean 4-Part Layout + Legacy Tap_01..Tap_22 Compatibility).

Clean v2 4-part layout (Tap_23+):
  episode_dir/
    episode.json
    assets/
    voice/
      en/
      vi/
    output/

Legacy layout (Tap_01..Tap_22):
  episode_dir/
    manifest.json (and/or code/manifest.json, or remaster_config.json)
    images/
    code/assets/, code/voice_en/, code/voice_vi/, code/foley/, code/bgm/
    github_factory/render_episode.py, code/render_factory.py
    output/
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Optional

PACKAGE_ASSETS_DIR = Path(__file__).resolve().parent / "assets"


@dataclass(frozen=True)
class EpisodeLayout:
    ep_dir: Path
    layout_version: str          # "v2" | "legacy"
    config_kind: Optional[str]   # "manifest" | "remaster" | None
    config_path: Optional[Path]
    asset_dirs: tuple[Path, ...]
    bgm_dirs: tuple[Path, ...]
    sfx_dirs: tuple[Path, ...]
    voice_en_dirs: tuple[Path, ...]
    voice_vi_dirs: tuple[Path, ...]
    lut_dirs: tuple[Path, ...]
    output_dir: Path
    cache_dir: Path

    @property
    def is_v2(self) -> bool:
        return self.layout_version == "v2"

    def load_config(self) -> Optional[dict[str, Any]]:
        if not self.config_path or not self.config_path.is_file():
            return None
        return json.loads(self.config_path.read_text(encoding="utf-8"))


def detect_episode_layout(ep_dir: Path, share_core_dir: Optional[Path] = None) -> EpisodeLayout:
    """Detect whether an episode uses v2 (4-part) or legacy layout and return canonical search paths."""
    ep = ep_dir.resolve()
    sc = share_core_dir.resolve() if share_core_dir else None
    sc_v7 = (sc / "00_TLabtool_Cinema_Factory_v7") if sc else None

    v2_cfg = ep / "episode.json"
    legacy_candidates: list[tuple[str, Path]] = [
        ("manifest", ep / "manifest.json"),
        ("manifest", ep / "code" / "manifest.json"),
        ("remaster", ep / "remaster_config.json"),
        ("remaster", ep / "code" / "remaster_config.json"),
    ]

    if v2_cfg.is_file():
        layout_version = "v2"
        config_kind: Optional[str] = "manifest"
        config_path: Optional[Path] = v2_cfg
    else:
        layout_version = "legacy"
        config_kind = None
        config_path = None
        for kind, cand in legacy_candidates:
            if cand.is_file():
                config_kind = kind
                config_path = cand
                break

    asset_dirs: list[Path] = [
        ep / "assets",
        ep / "assets" / "images",
        ep / "assets" / "video",
        ep / "assets" / "archival",
        ep / "images",
        ep / "code" / "assets",
        ep / "code" / "assets" / "archival",
        ep / "code",
        ep / "source_video",
        ep / "03_Preview_Chuyen_Dong_24fps",
        ep / "02_Mo_Phong_Va_Vong_Lap_24fps",
        ep / "01_Tu_Lieu_Lich_Su_Va_Footage",
        PACKAGE_ASSETS_DIR,
    ]
    if sc:
        asset_dirs.extend([
            sc / "05_Shared_Broll_24fps",
            sc / "01_Loops_3D_24fps",
            sc / "Shared_Cinema_Loops",
            sc_v7,
            sc,
        ])
    asset_dirs.extend([ep / "output", ep])

    bgm_dirs: list[Path] = [
        ep / "assets" / "bgm",
        ep / "assets" / "audio",
        ep / "assets",
        ep / "code" / "assets",
        ep / "code" / "bgm",
        ep / "bgm",
    ]
    if sc:
        bgm_dirs.extend([sc / "02_Nhac_Nen_BGM", sc])

    sfx_dirs: list[Path] = [
        ep / "assets" / "sfx",
        ep / "assets" / "foley",
        ep / "assets" / "audio",
        ep / "assets",
        ep / "code" / "assets",
        ep / "code" / "foley",
        ep / "code" / "sfx",
        ep / "sfx",
        ep / "foley",
    ]
    if sc:
        sfx_dirs.extend([
            sc / "03_Hieu_Ung_Am_Thanh_SFX",
            sc / "04_Ambient_Foley_Library",
            sc,
        ])

    voice_en_dirs: list[Path] = [
        ep / "voice" / "en",
        ep / "voice_en",
        ep / "code" / "voice_en",
        ep / "audio_en",
        ep / "audio_en_studio",
    ]
    voice_vi_dirs: list[Path] = [
        ep / "voice" / "vi",
        ep / "voice_vi",
        ep / "code" / "voice_vi",
        ep / "audio_vi",
        ep / "audio_vi_studio",
    ]

    lut_dirs: list[Path] = [
        ep / "assets",
        ep / "code" / "assets",
        PACKAGE_ASSETS_DIR,
    ]
    if sc_v7:
        lut_dirs.append(sc_v7)
    if sc:
        lut_dirs.append(sc)
    lut_dirs.extend([ep / "code", ep])

    return EpisodeLayout(
        ep_dir=ep,
        layout_version=layout_version,
        config_kind=config_kind,
        config_path=config_path,
        asset_dirs=tuple(d for d in asset_dirs if d is not None),
        bgm_dirs=tuple(d for d in bgm_dirs if d is not None),
        sfx_dirs=tuple(d for d in sfx_dirs if d is not None),
        voice_en_dirs=tuple(voice_en_dirs),
        voice_vi_dirs=tuple(voice_vi_dirs),
        lut_dirs=tuple(d for d in lut_dirs if d is not None),
        output_dir=ep / "output",
        cache_dir=ep / "cache_clips",
    )


def index_files(root: Optional[Path]) -> dict[str, list[Path]]:
    """Build a basename -> list[Path] index under a directory tree."""
    idx: dict[str, list[Path]] = {}
    if not root or not root.exists():
        return idx
    for path in root.rglob("*"):
        if path.is_file() and not path.name.startswith("."):
            idx.setdefault(path.name, []).append(path)
    return idx


def resolve_file_in_dirs(dirs: tuple[Path, ...] | list[Path], filename: str) -> Optional[Path]:
    """Resolve filename across ordered candidate directories (direct path, basename, or recursive fallback)."""
    if not filename:
        return None
    cand = Path(filename)
    if cand.is_absolute() and cand.is_file():
        return cand
    base = cand.name
    for d in dirs:
        if not d or not d.is_dir():
            continue
        direct = d / filename
        if direct.is_file():
            return direct
        flat = d / base
        if flat.is_file():
            return flat
    for d in dirs:
        if not d or not d.is_dir():
            continue
        hits = list(d.rglob(base))
        for h in hits:
            if h.is_file():
                return h
    return None


def resolve_asset_indexed(
    filename: str,
    ep_dir: Path,
    ep_index: dict[str, list[Path]],
    shared_index: dict[str, list[Path]],
    preferred_subdirs: tuple[str, ...] = (),
    extra_dirs: tuple[Path, ...] = (),
) -> Optional[Path]:
    """Fast indexed asset resolver supporting v2 (assets/, voice/{en,vi}/), legacy, package assets, and Share_Core."""
    if not filename:
        return None
    candidate_path = Path(filename)
    if candidate_path.is_absolute() and candidate_path.is_file():
        return candidate_path

    clean_name = candidate_path.name
    search_dirs: list[Path] = [ep_dir / sub for sub in preferred_subdirs] + list(extra_dirs) + [
        ep_dir / "assets",
        ep_dir / "assets" / "images",
        ep_dir / "assets" / "video",
        ep_dir / "assets" / "audio",
        ep_dir / "assets" / "bgm",
        ep_dir / "assets" / "sfx",
        ep_dir / "assets" / "foley",
        ep_dir / "voice" / "en",
        ep_dir / "voice" / "vi",
        ep_dir / "code" / "assets",
        ep_dir / "code" / "assets" / "archival",
        ep_dir / "code",
        ep_dir / "images",
        ep_dir / "voice_en",
        ep_dir / "voice_vi",
        ep_dir / "code" / "voice_en",
        ep_dir / "code" / "voice_vi",
        ep_dir / "audio_en",
        ep_dir / "audio_vi",
        ep_dir / "audio_en_studio",
        ep_dir / "audio_vi_studio",
        ep_dir / "sfx",
        ep_dir / "foley",
        ep_dir / "code" / "foley",
        ep_dir / "code" / "bgm",
        ep_dir / "source_video",
        ep_dir / "output",
        PACKAGE_ASSETS_DIR,
        ep_dir,
    ]
    for base in search_dirs:
        direct = base / filename
        if direct.is_file():
            return direct
        by_name = base / clean_name
        if by_name.is_file():
            return by_name

    if clean_name in ep_index:
        return ep_index[clean_name][0]
    if clean_name in shared_index:
        return shared_index[clean_name][0]
    return None
