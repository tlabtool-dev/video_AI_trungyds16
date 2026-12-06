#!/usr/bin/env python3
"""
TLabtool Cinema Factory v13.0 — Selective Share_Core Media Syncer.

Parses episode.json (v2), manifest.json (legacy), or remaster_config.json and pulls ONLY
the missing shared binary media assets (B-roll, BGM, SFX, Foley, Universal Outro) via rclone
using `--drive-root-folder-id` (NEVER combined with `--drive-shared-with-me`).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from factory.constants import (
    DEFAULT_LUT_FILE,
    DEFAULT_OUTRO_BGM,
    DEFAULT_OUTRO_VIDEO,
    DEFAULT_QUILL_SFX,
    FACTORY_VERSION,
    OUTRO_FOLDER_ID,
    SHARE_CORE_FOLDER_ID,
    SHARED_LOOPS_FOLDER_ID,
)
from factory.episode_adapter import PACKAGE_ASSETS_DIR


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


def load_configs(ep_dir: Path) -> list[dict[str, Any]]:
    """Load episode.json, manifest.json, or remaster_config.json present in ep_dir."""
    configs: list[dict[str, Any]] = []
    for rel in (
        "episode.json",
        "manifest.json",
        "code/manifest.json",
        "remaster_config.json",
        "code/remaster_config.json",
    ):
        p = ep_dir / rel
        if p.is_file():
            with p.open("r", encoding="utf-8") as f:
                configs.append(json.load(f))
    return configs


def extract_needed_filenames(configs: list[dict[str, Any]]) -> tuple[list[str], list[tuple[str, str]]]:
    needed: list[str] = []
    seen: set[str] = set()
    extra_folder_files: list[tuple[str, str]] = []
    seen_extra: set[tuple[str, str]] = set()

    def add(val: Any) -> None:
        if isinstance(val, str) and val.strip():
            name = Path(val.strip()).name
            if name not in seen:
                seen.add(name)
                needed.append(name)

    def add_extra(folder_id: Any, val: Any) -> None:
        if isinstance(folder_id, str) and folder_id.strip() and isinstance(val, str) and val.strip():
            pair = (folder_id.strip(), Path(val.strip()).name)
            if pair not in seen_extra:
                seen_extra.add(pair)
                extra_folder_files.append(pair)

    for cfg in configs:
        add(cfg.get("lut_file"))
        add(cfg.get("lut"))

        outro = cfg.get("outro")
        if isinstance(outro, dict):
            add(outro.get("video_file"))
            add(outro.get("bgm_file"))

        is_remaster = bool(cfg.get("broll_inserts") or cfg.get("audio_acts"))
        if is_remaster:
            add(DEFAULT_LUT_FILE)
            add("sfx_cinema_boom_subdrop.mp3")
            if not cfg.get("is_short_or_trailer"):
                add(DEFAULT_OUTRO_VIDEO)
                add(DEFAULT_OUTRO_BGM)

        for act in cfg.get("audio_acts") or []:
            add(act.get("bgm"))
            add(act.get("foley"))

        for scene in cfg.get("scenes") or []:
            if scene.get("is_prebuilt_intro"):
                add(scene.get("bgm"))
                continue
            add(scene.get("bgm"))
            add(scene.get("ambient_foley"))
            for beat in scene.get("visual_beats") or []:
                btype = beat.get("type")
                if btype in ("video", "archival_callout", "image", "portrait_25d", "manuscript_25d", None, ""):
                    add(beat.get("file"))
                    add(beat.get("file_en"))
                    add(beat.get("file_vi"))
                bf_any = str(beat.get("file") or beat.get("file_en") or "").lower()
                if bool(beat.get("doc_macro", False)) or ("_doc_" in bf_any and "highlight" in bf_any):
                    if beat.get("auto_quill_sfx", True):
                        add(DEFAULT_QUILL_SFX)
                add(beat.get("backdrop_video"))
                add(beat.get("bg_image"))
                for cue in beat.get("sfx_cues") or []:
                    add(cue.get("file"))

        ep_assets_fid = cfg.get("episode_assets_folder_id", "")
        for ins in cfg.get("broll_inserts") or []:
            fname = ins.get("file")
            fid = ins.get("folder_id") or (ep_assets_fid if ins.get("subfolder") == "episode_assets" else "")
            if fid:
                add_extra(fid, fname)
            else:
                add(fname)

    return needed, extra_folder_files


def index_existing(paths: list[Path]) -> dict[str, Path]:
    existing: dict[str, Path] = {}
    for root in paths:
        if not root.exists():
            continue
        for item in root.rglob("*"):
            if item.is_file() and not item.name.startswith("."):
                existing.setdefault(item.name, item)
    return existing


def stage_flat_copy(src: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / src.name
    if target.exists():
        return
    try:
        os.link(src, target)
    except OSError:
        shutil.copy2(src, target)


def _rclone_pull_from_folder(
    remote: str,
    folder_id: str,
    filenames: list[str],
    staging_dir: Path,
    dry_run: bool,
) -> None:
    if not folder_id or not filenames:
        return

    fetched = index_existing([staging_dir])
    still_missing = [n for n in filenames if n not in fetched]
    if not still_missing:
        return

    include_flags: list[str] = []
    for name in still_missing:
        include_flags.extend(["--include", f"**/{name}", "--include", name])

    cmd = [
        "rclone",
        "copy",
        f"{remote}:",
        str(staging_dir),
        f"--drive-root-folder-id={folder_id}",
        *include_flags,
        "--transfers=6",
        "--fast-list",
        "--retries=5",
        "--low-level-retries=10",
        "--retries-sleep=5s",
        "--stats=60s",
        "--stats-one-line",
    ]
    if dry_run:
        print(f"[DRY RUN | RootID | {folder_id}] " + " ".join(cmd))
        return
    staging_dir.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(cmd, encoding="utf-8", errors="replace")
    print(f"[SYNC] Pulled from folder {folder_id} -> {staging_dir} (rc={res.returncode})")


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description=f"TLabtool v{FACTORY_VERSION} Selective Share_Core Syncer")
    parser.add_argument("--episode_dir", "--episode-dir", dest="episode_dir", required=True)
    parser.add_argument("--dest_dir", "--dest-dir", dest="dest_dir", default="")
    parser.add_argument("--staging_dir", "--staging-dir", dest="staging_dir", default="")
    parser.add_argument("--remote", default="gdrive")
    parser.add_argument("--share_core_id", "--share-core-id", dest="share_core_id", default=SHARE_CORE_FOLDER_ID)
    parser.add_argument("--dry_run", "--dry-run", dest="dry_run", action="store_true")
    args = parser.parse_args(argv)

    ep_dir = Path(args.episode_dir).resolve()
    if args.dest_dir:
        dest_dir = Path(args.dest_dir).resolve()
    else:
        dest_dir = (ep_dir / "assets") if (ep_dir / "episode.json").is_file() else (ep_dir / "code" / "assets")
    staging_dir = Path(args.staging_dir).resolve() if args.staging_dir else dest_dir.parent / "_share_core_cache"

    configs = load_configs(ep_dir)
    if not configs:
        print(f"[WARN] No episode.json, manifest.json, or remaster_config.json found in {ep_dir}; nothing to sync.")
        return 0

    needed, extra_folder_files = extract_needed_filenames(configs)
    existing = index_existing([ep_dir, dest_dir, staging_dir, PACKAGE_ASSETS_DIR])

    to_fetch: list[str] = []
    for name in needed:
        if name in existing:
            if existing[name].parent != dest_dir and not (dest_dir / name).exists() and not args.dry_run:
                stage_flat_copy(existing[name], dest_dir)
        else:
            to_fetch.append(name)

    extra_to_fetch: dict[str, list[str]] = {}
    for fid, fname in extra_folder_files:
        if fname in existing:
            if existing[fname].parent != dest_dir and not (dest_dir / fname).exists() and not args.dry_run:
                stage_flat_copy(existing[fname], dest_dir)
        else:
            extra_to_fetch.setdefault(fid, []).append(fname)

    print(
        f"=== Share_Core Selective Sync v{FACTORY_VERSION}: {len(needed)} core + {len(extra_folder_files)} custom folder ref(s) | "
        f"{len(to_fetch) + sum(len(v) for v in extra_to_fetch.values())} to fetch ==="
    )
    for name in to_fetch:
        print(f"  + [Core] {name}")
    for fid, names in extra_to_fetch.items():
        for n in names:
            print(f"  + [Folder {fid}] {n}")

    if not to_fetch and not extra_to_fetch:
        print("All referenced Share_Core & episode assets are already present locally/in cache.")
        return 0

    _rclone_pull_from_folder(args.remote, args.share_core_id, to_fetch, staging_dir, args.dry_run)

    if not args.dry_run:
        fetched = index_existing([staging_dir])
        remaining = [n for n in to_fetch if n not in fetched]
    else:
        remaining = to_fetch

    if remaining:
        _rclone_pull_from_folder(args.remote, OUTRO_FOLDER_ID, remaining, staging_dir, args.dry_run)
        if not args.dry_run:
            fetched = index_existing([staging_dir])
            remaining = [n for n in to_fetch if n not in fetched]
        if remaining:
            _rclone_pull_from_folder(args.remote, SHARED_LOOPS_FOLDER_ID, remaining, staging_dir, args.dry_run)

    for fid, names in extra_to_fetch.items():
        _rclone_pull_from_folder(args.remote, fid, names, staging_dir, args.dry_run)

    if args.dry_run:
        return 0

    fetched_index = index_existing([staging_dir])
    all_requested = to_fetch + [n for names in extra_to_fetch.values() for n in names]
    missing_after: list[str] = []
    staged_count = 0
    for name in all_requested:
        if name in fetched_index:
            stage_flat_copy(fetched_index[name], dest_dir)
            staged_count += 1
        else:
            missing_after.append(name)

    if missing_after:
        print(f"[WARN] Assets not found across Share_Core/Outro/SharedLoops: {', '.join(missing_after)}")
    else:
        print(f"Synced and staged {staged_count} asset(s) into {dest_dir}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
