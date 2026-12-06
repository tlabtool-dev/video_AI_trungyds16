#!/usr/bin/env python3
"""
TLabtool Cinema Factory v13.0 — Unified Strict Pre-Flight Validator.

Combines:
1. Strict JSON Schema validation (`factory/schema/episode.schema.json`).
2. Dual-layout awareness: v2 clean 4-part layout (`episode.json`, `assets/`, `voice/{en,vi}/`, `output/`)
   AND legacy layout (`manifest.json`, `images/`, `code/`, `github_factory/`, `remaster_config.json`).
3. Shared thresholds from `factory.constants` (100% parity with `renderer.py` and `auditor.py`),
   including Pre-Flight EN/VI prebuilt intro duration drift (`<= 1.5s` hard gate).
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from factory.constants import (
    BEAT_MIN_GAP_S,
    BEAT_MIN_MAX_DUR_S,
    BEAT_SCENE_END_MARGIN_S,
    BESPOKE_3D_STOCK,
    BLACKLIST_ASSETS,
    BROLL_COOLDOWN_EPISODES,
    DEFAULT_OUTRO_BGM,
    DEFAULT_OUTRO_VIDEO,
    ELASTIC_TYPES,
    FACTORY_VERSION,
    GENERIC_MOOD_KEYWORDS,
    IMAGE_EXTS,
    INTRO_DRIFT_FAIL_S,
    INTRO_DRIFT_WARN_S,
    LOOP_SUBFOLDERS,
    MAX_3D_LOOP_CLIPS,
    MAX_3D_LOOP_DUR_S,
    MAX_GENERIC_BROLL_RATIO,
    MAX_STATIC_IMG_REPEATS_HARD,
    MAX_STATIC_IMG_REPEATS_RECOMMENDED,
    MIN_ENTRYPOINT_BYTES,
    MIN_IMAGE_MAX_SIDE_PX,
    MIN_IMAGE_NARROW_SIDE_PX,
    MIN_TRIM_RULES,
    MIN_VIDEO_HARD_H,
    MIN_VIDEO_HARD_W,
    MIN_VIDEO_HD_H,
    MIN_VIDEO_HD_W,
    PURE_VIDEO_BUFFER_S,
    TRANS_DISSOLVE_S,
    TRANS_INK_BLOOM_S,
    VIDEO_BEAT_MIN_DUR_S,
    VIDEO_EXTS,
    VOICE_DRIFT_FAIL_S,
    VOICE_DRIFT_WARN_S,
)
from factory.episode_adapter import (
    EpisodeLayout,
    detect_episode_layout,
    index_files,
    resolve_asset_indexed,
)
from factory.media_probe import (
    has_media_prober,
    probe_duration,
    probe_has_audio,
    probe_media_meta,
)

try:
    from PIL import Image
except ImportError:
    Image = None  # type: ignore[assignment]

try:
    from jsonschema import Draft202012Validator
except ImportError:
    Draft202012Validator = None  # type: ignore[assignment]

SCHEMA_PATH = Path(__file__).resolve().parent / "schema" / "episode.schema.json"
_MAP_TOKEN_RE = re.compile(r"(?:^|[_\-\s.])maps?(?:[_\-\s.]|$)", re.IGNORECASE)


def _is_map_filename(filename: str) -> bool:
    return bool(_MAP_TOKEN_RE.search(Path(filename).stem))


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


def probe_image_size(file_path: Path) -> tuple[int, int] | None:
    if not file_path.is_file() or Image is None:
        return None
    with Image.open(file_path) as im:
        im.verify()
    with Image.open(file_path) as im:
        return im.size


class PreFlightReport:
    def __init__(self) -> None:
        self.passes: list[str] = []
        self.warnings: list[str] = []
        self.errors: list[str] = []

    def ok(self, msg: str) -> None:
        self.passes.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def err(self, msg: str) -> None:
        self.errors.append(msg)

    def to_dict(self, episode: str, strict: bool, layout_version: str = "legacy") -> dict[str, Any]:
        passed = not self.errors and not (strict and self.warnings)
        return {
            "version": FACTORY_VERSION,
            "episode": episode,
            "layout": layout_version,
            "passed": passed,
            "strict": strict,
            "summary": {
                "pass": len(self.passes),
                "warn": len(self.warnings),
                "fail": len(self.errors),
            },
            "passes": self.passes,
            "warnings": self.warnings,
            "errors": self.errors,
        }


def validate_json_schema(cfg: dict[str, Any], report: PreFlightReport) -> None:
    """Validate episode.json / manifest.json against factory/schema/episode.schema.json."""
    if Draft202012Validator is None:
        report.warn("jsonschema package not installed; skipping JSON Schema validation.")
        return
    if not SCHEMA_PATH.is_file():
        report.err(f"Missing canonical schema file: {SCHEMA_PATH}")
        return
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    schema_errors = sorted(validator.iter_errors(cfg), key=lambda e: list(e.absolute_path))
    if not schema_errors:
        report.ok("JSON Schema validation passed (episode.schema.json).")
        return
    for err in schema_errors[:25]:
        loc = ".".join(str(p) for p in err.absolute_path) or "<root>"
        report.err(f"Schema error at '{loc}': {err.message}")
    if len(schema_errors) > 25:
        report.err(f"... and {len(schema_errors) - 25} more schema validation error(s).")


def sync_dual_manifests(ep_dir: Path, layout: EpisodeLayout, fix: bool, report: PreFlightReport) -> None:
    """For legacy episodes, verify manifest.json and code/manifest.json stay byte-consistent."""
    if layout.is_v2:
        report.ok("v2 4-part layout uses single episode.json (dual-manifest desync eliminated).")
        return

    root_m = ep_dir / "manifest.json"
    code_m = ep_dir / "code" / "manifest.json"
    if not root_m.is_file() and code_m.is_file():
        if fix:
            root_m.write_bytes(code_m.read_bytes())
            report.ok("Mirrored code/manifest.json -> manifest.json (--fix).")
        else:
            report.warn("code/manifest.json exists without root manifest.json mirror (run with --fix).")
        return
    if root_m.is_file() and not code_m.is_file():
        if fix and (ep_dir / "code").is_dir():
            code_m.write_bytes(root_m.read_bytes())
            report.ok("Mirrored manifest.json -> code/manifest.json (--fix).")
        return
    if root_m.is_file() and code_m.is_file():
        try:
            d_root = json.loads(root_m.read_text(encoding="utf-8"))
            d_code = json.loads(code_m.read_text(encoding="utf-8"))
        except Exception as exc:
            report.err(f"Invalid JSON in manifest.json / code/manifest.json: {exc}")
            return
        if d_root != d_code:
            if fix:
                if code_m.stat().st_mtime >= root_m.stat().st_mtime:
                    root_m.write_bytes(code_m.read_bytes())
                    report.ok("Synced newer code/manifest.json -> manifest.json (--fix).")
                else:
                    code_m.write_bytes(root_m.read_bytes())
                    report.ok("Synced newer manifest.json -> code/manifest.json (--fix).")
            else:
                report.err("Dual-manifest desync: manifest.json and code/manifest.json differ (rerun with --fix).")
        else:
            report.ok("Dual-manifest parity verified (manifest.json == code/manifest.json).")


def check_structure_and_stale(ep_dir: Path, layout: EpisodeLayout, fix: bool, report: PreFlightReport) -> None:
    """Validate mandatory folders for v2 (4-part) or legacy (5-part) layout and flag stale backups."""
    output_dir = ep_dir / "output"
    if not output_dir.is_dir():
        if fix:
            output_dir.mkdir(parents=True, exist_ok=True)
            report.ok("Created missing output/ directory (--fix).")
        else:
            report.err("Missing output/ directory (rerun with --fix or create it manually).")
    else:
        report.ok("output/ directory present.")

    if layout.is_v2:
        assets_dir = ep_dir / "assets"
        if not assets_dir.is_dir():
            report.err("Missing mandatory v2 folder: assets/.")
        else:
            asset_files = [p for p in assets_dir.rglob("*") if p.is_file() and not p.name.startswith(".")]
            if not asset_files:
                report.err("Folder assets/ is empty; add episode media files before running CI.")
            else:
                report.ok(f"v2 assets/ present with {len(asset_files)} file(s).")

        voice_dir = ep_dir / "voice"
        if not voice_dir.is_dir():
            report.warn("Missing v2 voice/ directory (expected voice/en/ and voice/vi/).")
        else:
            report.ok("v2 voice/ directory present.")
    else:
        images_dir = ep_dir / "images"
        if not images_dir.is_dir():
            report.err("Missing mandatory legacy folder: images/ (prevents rclone exit code 3).")
        else:
            img_files = [p for p in images_dir.iterdir() if p.is_file() and not p.name.startswith(".")]
            if not img_files:
                report.err("Folder images/ is empty; add at least 1 non-hidden image before running CI.")
            else:
                report.ok(f"images/ present with {len(img_files)} file(s).")

        ep_entry = ep_dir / "github_factory" / "render_episode.py"
        factory_entry = ep_dir / "code" / "render_factory.py"
        present_entries = [p for p in (ep_entry, factory_entry) if p.is_file()]
        if not present_entries:
            report.warn(
                "No legacy per-episode entrypoint found (github_factory/render_episode.py or code/render_factory.py); "
                "Git-first CI v13.0 will run factory.renderer directly."
            )
        else:
            valid_entries = []
            for entry in present_entries:
                sz = entry.stat().st_size
                rel = entry.relative_to(ep_dir)
                if sz < MIN_ENTRYPOINT_BYTES:
                    report.err(f"Entrypoint '{rel}' is corrupted/empty ({sz} bytes < {MIN_ENTRYPOINT_BYTES} bytes).")
                else:
                    valid_entries.append(f"{rel} ({sz} bytes)")
            if valid_entries:
                report.ok(f"Render entrypoint(s) verified: {', '.join(valid_entries)}")

        gen_visuals = ep_dir / "code" / "generate_visuals.py"
        if gen_visuals.is_file():
            sz = gen_visuals.stat().st_size
            if sz < MIN_ENTRYPOINT_BYTES:
                report.warn(f"Compatibility shim code/generate_visuals.py is {sz} bytes (< {MIN_ENTRYPOINT_BYTES} bytes).")
            else:
                report.ok("Compatibility shim present: code/generate_visuals.py")

    stale_hits: list[str] = []
    render_factory_variants: list[str] = []
    for scan_dir in (
        ep_dir,
        ep_dir / "code",
        ep_dir / "code" / "assets",
        ep_dir / "images",
        ep_dir / "github_factory",
        ep_dir / "assets",
    ):
        if not scan_dir.is_dir():
            continue
        for item in scan_dir.iterdir():
            if not item.is_file():
                continue
            name = item.name
            if name.startswith("_old_") or "_bak" in name or "_dup" in name:
                stale_hits.append(str(item.relative_to(ep_dir)))
            if name.startswith("render_factory") and name.endswith(".py"):
                render_factory_variants.append(str(item.relative_to(ep_dir)))

    if stale_hits:
        report.warn(f"Stale/backup files detected (move to _backup_v1/): {', '.join(sorted(stale_hits))}")
    if len(render_factory_variants) > 1:
        report.warn(
            "Multiple render_factory*.py scripts found in active folders: "
            + ", ".join(sorted(render_factory_variants))
        )


def check_blacklist_and_trim(
    asset_name: str,
    trim_start_s: float,
    context: str,
    report: PreFlightReport,
) -> None:
    base = Path(asset_name).name
    if base in BLACKLIST_ASSETS:
        report.err(f"Blacklisted asset '{base}' referenced in {context}.")
    if base in MIN_TRIM_RULES:
        min_trim = MIN_TRIM_RULES[base]
        if trim_start_s < min_trim:
            report.err(
                f"Asset '{base}' in {context} has trim_start_s={trim_start_s:.2f}s; "
                f"must be >= {min_trim:.1f}s to skip intro burn-in."
            )


def check_broll_ledger(
    ep_name: str,
    used_brolls: list[str],
    ledger_path: Path | None,
    report: PreFlightReport,
    cooldown_eps: int = BROLL_COOLDOWN_EPISODES,
) -> None:
    if not ledger_path or not ledger_path.is_file() or not used_brolls:
        return
    try:
        data = json.loads(ledger_path.read_text(encoding="utf-8"))
    except Exception as exc:
        report.warn(f"Could not parse BROLL_USAGE_LEDGER.json ({ledger_path}): {exc}")
        return

    cd = int(data.get("cooldown_episodes", cooldown_eps) or cooldown_eps)
    history = [e for e in (data.get("episodes") or []) if e.get("episode") != ep_name]
    recent = history[-cd:] if cd > 0 else []
    recent_map: dict[str, list[str]] = {}
    for entry in recent:
        ep_label = entry.get("episode", "?")
        for bf in entry.get("broll_files") or []:
            recent_map.setdefault(Path(bf).name, []).append(ep_label)

    repeated = []
    for bf in sorted(set(used_brolls)):
        if bf in recent_map:
            repeated.append(f"{bf} (used in {', '.join(recent_map[bf])})")
    if repeated:
        report.warn(
            f"B-roll {cd}-episode cooldown violation ({len(repeated)} clip(s) repeated too soon): "
            + "; ".join(repeated)
        )
    else:
        report.ok(f"B-roll cooldown ledger clean (0 repeats in last {len(recent)} episode(s)).")


def check_cinema_craft_quotas(
    broll_entries: list[tuple[str, str, float]],
    report: PreFlightReport,
) -> None:
    if not broll_entries:
        return
    loop_count = 0
    loop_dur = 0.0
    generic_count = 0
    for fname, subfolder, dur in broll_entries:
        base = Path(fname).name
        is_loop = (
            subfolder in LOOP_SUBFOLDERS
            or (base.endswith("_3d.mp4") and base not in BESPOKE_3D_STOCK)
        )
        if is_loop:
            loop_count += 1
            loop_dur += max(0.0, dur)
        low = base.lower()
        if any(kw in low for kw in GENERIC_MOOD_KEYWORDS):
            generic_count += 1

    if loop_count > MAX_3D_LOOP_CLIPS or loop_dur > MAX_3D_LOOP_DUR_S:
        report.err(
            f"Overuse of 3D loops detected ({loop_count} clip(s), {loop_dur:.1f}s) — "
            f"never use 3D loops as primary scene backgrounds (max {MAX_3D_LOOP_CLIPS} short accents <= {MAX_3D_LOOP_DUR_S:.0f}s total)."
        )
    else:
        report.ok(f"3D loop usage restrained ({loop_count} clip(s), {loop_dur:.1f}s <= {MAX_3D_LOOP_DUR_S:.0f}s).")

    ratio = generic_count / len(broll_entries)
    if len(broll_entries) >= 4 and ratio > MAX_GENERIC_BROLL_RATIO:
        report.err(
            f"High proportion of generic mood B-roll ({generic_count}/{len(broll_entries)} = {ratio * 100:.0f}% > "
            f"{MAX_GENERIC_BROLL_RATIO * 100:.0f}%) — replace with bespoke 2.5D portraits, manuscript macros, maps, or domain-specific footage."
        )
    else:
        report.ok(f"Generic mood B-roll ratio healthy ({generic_count}/{len(broll_entries)} = {ratio * 100:.0f}%).")


def _has_nonempty(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (list, dict, tuple, set)):
        return len(val) > 0
    return True


def _check_bilingual_pairs(
    obj: dict[str, Any], pairs: tuple[tuple[str, str], ...], context: str, report: PreFlightReport
) -> None:
    for k_en, k_vi in pairs:
        has_en = _has_nonempty(obj.get(k_en))
        has_vi = _has_nonempty(obj.get(k_vi))
        if has_en and not has_vi:
            report.err(f"Missing bilingual counterpart '{k_vi}' in {context} ('{k_en}' is set).")
        elif has_vi and not has_en:
            report.err(f"Missing bilingual counterpart '{k_en}' in {context} ('{k_vi}' is set).")


def _resolve_scene_voices(
    sid: str,
    scene: dict[str, Any],
    ep_dir: Path,
    ep_index: dict[str, list[Path]],
    shared_index: dict[str, list[Path]],
) -> tuple[Path | None, Path | None]:
    en_prefs = ("voice/en", "voice_en", "code/voice_en", "audio_en", "audio_en_studio")
    vi_prefs = ("voice/vi", "voice_vi", "code/voice_vi", "audio_vi", "audio_vi_studio")
    en_explicit = scene.get("voice_en") or scene.get("audio_en")
    vi_explicit = scene.get("voice_vi") or scene.get("audio_vi")
    voice_en = (
        resolve_asset_indexed(en_explicit, ep_dir, ep_index, shared_index, en_prefs)
        if en_explicit
        else (
            resolve_asset_indexed(f"{sid}_en.mp3", ep_dir, ep_index, shared_index, en_prefs)
            or resolve_asset_indexed(f"{sid}.mp3", ep_dir, ep_index, shared_index, en_prefs)
        )
    )
    voice_vi = (
        resolve_asset_indexed(vi_explicit, ep_dir, ep_index, shared_index, vi_prefs)
        if vi_explicit
        else (
            resolve_asset_indexed(f"{sid}_vi.mp3", ep_dir, ep_index, shared_index, vi_prefs)
            or resolve_asset_indexed(f"{sid}.mp3", ep_dir, ep_index, shared_index, vi_prefs)
        )
    )
    return voice_en, voice_vi


def validate_manifest(
    cfg: dict[str, Any],
    ep_dir: Path,
    layout: EpisodeLayout,
    ep_index: dict[str, list[Path]],
    shared_index: dict[str, list[Path]],
    report: PreFlightReport,
    ledger_path: Path | None = None,
) -> None:
    """Validate v2 episode.json or legacy manifest.json."""
    validate_json_schema(cfg, report)

    referenced: list[tuple[str, str, tuple[str, ...]]] = []
    is_short = bool(cfg.get("is_short_or_trailer"))

    _check_bilingual_pairs(cfg, (("title_en", "title_vi"),), "manifest", report)

    lut_file = cfg.get("lut_file") or cfg.get("lut")
    if lut_file:
        referenced.append((lut_file, "lut_file", ("assets", "code", "code/assets")))

    outro = cfg.get("outro") or {}
    if not is_short:
        if not isinstance(outro, dict) or not outro.get("video_file") or not outro.get("bgm_file"):
            report.err(
                "Missing mandatory Season 2+ Universal Outro in manifest "
                f"(requires outro.video_file='{DEFAULT_OUTRO_VIDEO}' and outro.bgm_file='{DEFAULT_OUTRO_BGM}')."
            )
        else:
            referenced.append((outro["video_file"], "outro.video_file", ("assets", "code/assets")))
            referenced.append((outro["bgm_file"], "outro.bgm_file", ("assets", "code/assets", "sfx")))

    scenes = cfg.get("scenes") or []
    seen_sids: set[str] = set()
    for sc in scenes:
        sid = str(sc.get("id", "")).strip()
        if sid:
            if sid in seen_sids:
                report.err(f"Duplicate scene id '{sid}' in scenes[].")
            seen_sids.add(sid)

    has_prebuilt_intro = any(bool(s.get("is_prebuilt_intro")) for s in scenes)
    if not is_short:
        if has_prebuilt_intro:
            report.ok("Mandatory pre-built Intro present (is_prebuilt_intro: true).")
        elif bool(cfg.get("allow_missing_intro")) and any(s.get("id") in ("s00", "s00_intro", "intro") for s in scenes):
            report.ok("In-manifest cold-open scene 's00' explicitly enabled via allow_missing_intro: true.")
        elif any(s.get("id") in ("s00", "s00_intro", "intro") for s in scenes):
            report.warn("No separate is_prebuilt_intro: true; using cold-open scene 's00'.")
        elif bool(cfg.get("allow_missing_intro")):
            report.ok("Pre-built Intro explicitly waived via allow_missing_intro: true.")
        else:
            report.err("Missing mandatory Intro (neither is_prebuilt_intro: true nor s00 cold-open found).")

    ffprobe_available = has_media_prober()
    if not ffprobe_available:
        report.warn("Neither ffprobe nor ffmpeg found on PATH; skipping media metadata and duration checks.")

    prev_scene_brolls: set[str] = set()
    for scene in scenes:
        sid = scene.get("id", "unknown_scene")
        if scene.get("is_prebuilt_intro"):
            _check_bilingual_pairs(scene, (("file_en", "file_vi"),), sid, report)
            intro_durs: dict[str, float] = {}
            intro_prefs = ("assets", "source_video", "output", "code/assets")
            for key, ltag in (("file_en", "EN"), ("file_vi", "VI")):
                if scene.get(key):
                    referenced.append((scene[key], f"{sid}.{key}", intro_prefs))
                    if ffprobe_available:
                        intro_p = resolve_asset_indexed(scene[key], ep_dir, ep_index, shared_index, intro_prefs)
                        if intro_p:
                            meta = probe_media_meta(intro_p)
                            if meta:
                                if meta["has_audio"] is False:
                                    report.warn(
                                        f"Prebuilt intro '{scene[key]}' ({sid}.{key}) has no audio stream; "
                                        "renderer will auto-mux stereo audio."
                                    )
                                if meta["duration"] is not None:
                                    intro_durs[ltag] = meta["duration"]
            if "EN" in intro_durs and "VI" in intro_durs:
                intro_drift = abs(intro_durs["EN"] - intro_durs["VI"])
                if intro_drift > INTRO_DRIFT_FAIL_S:
                    report.err(
                        f"Prebuilt intro '{sid}' EN ({intro_durs['EN']:.2f}s) vs VI ({intro_durs['VI']:.2f}s) "
                        f"duration drift = {intro_drift:.2f}s (> {INTRO_DRIFT_FAIL_S:.1f}s hard limit). "
                        "Re-export synced EN/VI intros before CI."
                    )
                elif intro_drift > INTRO_DRIFT_WARN_S:
                    report.warn(
                        f"Prebuilt intro '{sid}' EN ({intro_durs['EN']:.2f}s) vs VI ({intro_durs['VI']:.2f}s) "
                        f"duration drift = {intro_drift:.2f}s (> {INTRO_DRIFT_WARN_S:.1f}s; renderer will pad shorter track)."
                    )
                else:
                    report.ok(
                        f"Prebuilt intro '{sid}' EN/VI duration parity verified (drift {intro_drift:.2f}s <= {INTRO_DRIFT_WARN_S:.1f}s)."
                    )
            continue

        _check_bilingual_pairs(scene, (("bgm_drop_en", "bgm_drop_vi"), ("chapter_en", "chapter_vi")), sid, report)

        if scene.get("bgm"):
            referenced.append((scene["bgm"], f"{sid}.bgm", ("assets/bgm", "assets", "code/assets", "code/bgm", "foley")))
        if scene.get("ambient_foley"):
            referenced.append(
                (scene["ambient_foley"], f"{sid}.ambient_foley", ("assets/foley", "assets", "foley", "code/foley", "code/assets"))
            )

        beats = scene.get("visual_beats") or []
        video_dur_sum = 0.0
        video_beats_checked = 0
        all_video_beats_resolved = True
        has_elastic_beat = False
        cur_scene_brolls: set[str] = set()

        prev_beat_file: str | None = None
        prev_focus: tuple[Any, Any] = (None, None)

        for idx, beat in enumerate(beats):
            bctx = f"{sid}.beat[{idx}]"
            btype = beat.get("type", "")
            trim_s = float(beat.get("trim_start_s", 0.0) or 0.0)

            _check_bilingual_pairs(
                beat,
                (
                    ("quote_en", "quote_vi"),
                    ("author_en", "author_vi"),
                    ("card_title_en", "card_title_vi"),
                    ("card_lines_en", "card_lines_vi"),
                    ("track_a_en", "track_a_vi"),
                    ("track_b_en", "track_b_vi"),
                    ("file_en", "file_vi"),
                    ("start_s_en", "start_s_vi"),
                ),
                bctx,
                report,
            )

            if beat.get("max_dur_s") is not None:
                try:
                    if float(beat["max_dur_s"]) < BEAT_MIN_MAX_DUR_S:
                        report.err(f"{bctx} has max_dur_s={beat['max_dur_s']} (< {BEAT_MIN_MAX_DUR_S:.1f}s minimum).")
                except (TypeError, ValueError):
                    report.err(f"{bctx} has non-numeric max_dur_s={beat['max_dur_s']!r}.")

            if btype in ("portrait_25d", "manuscript_25d"):
                credit_keys = ("credit", "card_title_en", "card_title", "caption_title", "citation_title", "title_en", "title")
                has_credit = any(_has_nonempty(beat.get(k)) for k in credit_keys)
                if not has_credit:
                    report.warn(f"{btype} in {bctx} is missing archival credit or title.")

            beat_files: list[str] = []
            for fk in ("file", "file_en", "file_vi"):
                fv = beat.get(fk, "")
                if isinstance(fv, str) and fv.strip() and fv.strip() not in beat_files:
                    beat_files.append(fv.strip())

            for bf in beat_files:
                bname = Path(bf).name
                blow = bname.lower()
                check_blacklist_and_trim(bf, trim_s, bctx, report)

                is_map = _is_map_filename(bname)
                is_doc_macro = bool(beat.get("doc_macro", False)) or ("_doc_" in blow and "highlight" in blow)
                if (is_map or is_doc_macro) and not bool(beat.get("skip_lut", False)):
                    kind_lbl = "Antique map" if is_map else "Primary scan (doc_macro)"
                    report.err(
                        f"{kind_lbl} '{bname}' in {bctx} MUST set skip_lut: true to preserve authentic tones."
                    )

                if (blow.startswith("ai_") or blow.startswith("hero_")) and Path(bf).suffix.lower() in VIDEO_EXTS:
                    if not any(tok in blow for tok in ("nologo", "clean", "cropped")) and beat.get("logo_verified") is not True:
                        report.warn(
                            f"AI Hero clip '{bname}' in {bctx} has no '_nologo'/'_clean' suffix or logo_verified: true — "
                            "ensure Gemini sparkle logo is cropped."
                        )

                referenced.append((bf, f"{bctx}.file", ("assets", "images", "code/assets", "cache_clips")))

            primary_file = (beat.get("file") or beat.get("file_en") or "").strip()
            cur_focus = (beat.get("focus_x"), beat.get("focus_y"))
            if primary_file and prev_beat_file == primary_file:
                distinct_macro = (
                    cur_focus != (None, None) and prev_focus != (None, None) and cur_focus != prev_focus
                )
                if not distinct_macro:
                    report.err(f"Consecutive duplicate beat file '{primary_file}' at {bctx} in {sid}.")
            if primary_file:
                prev_beat_file = primary_file
                prev_focus = cur_focus
            else:
                prev_beat_file = None
                prev_focus = (None, None)

            bdrop = beat.get("backdrop_video", "")
            if bdrop:
                check_blacklist_and_trim(bdrop, trim_s, f"{bctx}.backdrop_video", report)
                referenced.append((bdrop, f"{bctx}.backdrop_video", ("assets", "code/assets")))

            bg_img = beat.get("bg_image", "")
            if bg_img:
                referenced.append((bg_img, f"{bctx}.bg_image", ("assets", "images", "code/assets")))

            for cidx, cue in enumerate(beat.get("sfx_cues") or []):
                cfile = cue.get("file", "")
                if cfile:
                    check_blacklist_and_trim(cfile, 0.0, f"{bctx}.sfx_cues[{cidx}]", report)
                    referenced.append(
                        (cfile, f"{bctx}.sfx_cues[{cidx}]", ("assets/sfx", "assets", "sfx", "foley", "code/foley", "code/assets"))
                    )

            is_elastic_type = btype in ELASTIC_TYPES
            is_video_beat = (not is_elastic_type) and (
                btype == "video" or (not btype and primary_file and Path(primary_file).suffix.lower() in VIDEO_EXTS)
            )
            if is_video_beat and beat_files:
                for bf in beat_files:
                    p_name = Path(bf).name
                    if bf == primary_file:
                        cur_scene_brolls.add(p_name)
                    resolved_vid = resolve_asset_indexed(bf, ep_dir, ep_index, shared_index, ("assets", "code/assets"))
                    if resolved_vid and ffprobe_available:
                        meta = probe_media_meta(resolved_vid)
                        if meta and meta["duration"] is not None:
                            dur = meta["duration"]
                            w_px, h_px = meta["width"], meta["height"]
                            if dur < VIDEO_BEAT_MIN_DUR_S:
                                report.err(f"Video beat '{p_name}' in {bctx} is too short ({dur:.2f}s < {VIDEO_BEAT_MIN_DUR_S:.1f}s).")
                            if not is_short and w_px is not None and h_px is not None:
                                if w_px < h_px or w_px < MIN_VIDEO_HARD_W or h_px < MIN_VIDEO_HARD_H:
                                    report.err(
                                        f"Video beat '{p_name}' in {bctx} has invalid 16:9 dimensions "
                                        f"({w_px}x{h_px}; require landscape >= {MIN_VIDEO_HARD_W}x{MIN_VIDEO_HARD_H})."
                                    )
                                elif w_px < MIN_VIDEO_HD_W or h_px < MIN_VIDEO_HD_H:
                                    report.warn(
                                        f"Video beat '{p_name}' in {bctx} is below 720p HD ({w_px}x{h_px}; "
                                        f"recommended >= {MIN_VIDEO_HD_W}x{MIN_VIDEO_HD_H})."
                                    )
                            if bf == primary_file:
                                video_dur_sum += max(0.0, dur - trim_s)
                                video_beats_checked += 1
                        elif bf == primary_file:
                            all_video_beats_resolved = False
                    elif bf == primary_file:
                        all_video_beats_resolved = False
            elif is_elastic_type or beat_files:
                has_elastic_beat = True
                for bf in beat_files:
                    if Path(bf).suffix.lower() in IMAGE_EXTS:
                        resolved_img = resolve_asset_indexed(
                            bf, ep_dir, ep_index, shared_index, ("assets", "images", "code/assets")
                        )
                        if resolved_img and resolved_img.stat().st_size > 0:
                            try:
                                dims = probe_image_size(resolved_img)
                                if dims and max(dims) < MIN_IMAGE_MAX_SIDE_PX:
                                    report.err(
                                        f"Image '{Path(bf).name}' in {bctx} is too tiny/broken "
                                        f"({dims[0]}x{dims[1]}; max side < {MIN_IMAGE_MAX_SIDE_PX}px)."
                                    )
                                elif dims and min(dims) < MIN_IMAGE_NARROW_SIDE_PX:
                                    report.warn(
                                        f"Archival image '{Path(bf).name}' in {bctx} has a narrow side "
                                        f"({dims[0]}x{dims[1]} < {MIN_IMAGE_NARROW_SIDE_PX}px; acceptable for rare scans/maps)."
                                    )
                            except Exception as exc:
                                report.err(f"Corrupted image '{Path(bf).name}' in {bctx}: {exc}")

        if prev_scene_brolls and cur_scene_brolls:
            adj_dups = sorted(prev_scene_brolls & cur_scene_brolls)
            if adj_dups:
                report.warn(f"Adjacent-scene duplicate video B-roll entering {sid}: {', '.join(adj_dups)}")
        prev_scene_brolls = cur_scene_brolls

        # Voice parity & duration check
        voice_en_p, voice_vi_p = _resolve_scene_voices(sid, scene, ep_dir, ep_index, shared_index)
        voice_dur_en: float | None = None
        voice_dur_vi: float | None = None
        if voice_en_p is None:
            report.warn(f"Scene '{sid}': EN voice track not found locally (skipping voice parity/duration check).")
        elif voice_en_p.stat().st_size == 0:
            report.err(f"Scene '{sid}': EN voice track '{voice_en_p.name}' is 0 bytes.")
        elif ffprobe_available:
            meta_en = probe_media_meta(voice_en_p)
            if not meta_en or not meta_en["has_audio"] or meta_en["duration"] is None:
                report.err(f"Scene '{sid}': EN voice track '{voice_en_p.name}' has no valid audio stream.")
            else:
                voice_dur_en = meta_en["duration"]

        if voice_vi_p is None:
            if not is_short:
                report.warn(f"Scene '{sid}': VI voice track not found locally.")
        elif voice_vi_p.stat().st_size == 0:
            report.err(f"Scene '{sid}': VI voice track '{voice_vi_p.name}' is 0 bytes.")
        elif ffprobe_available:
            meta_vi = probe_media_meta(voice_vi_p)
            if not meta_vi or not meta_vi["has_audio"] or meta_vi["duration"] is None:
                report.err(f"Scene '{sid}': VI voice track '{voice_vi_p.name}' has no valid audio stream.")
            else:
                voice_dur_vi = meta_vi["duration"]

        if voice_dur_en is not None and voice_dur_vi is not None:
            v_drift = abs(voice_dur_en - voice_dur_vi)
            if v_drift > VOICE_DRIFT_FAIL_S:
                report.err(
                    f"Scene '{sid}': EN ({voice_dur_en:.2f}s) vs VI ({voice_dur_vi:.2f}s) voice drift = "
                    f"{v_drift:.2f}s (> {VOICE_DRIFT_FAIL_S:.1f}s hard limit)."
                )
            elif v_drift > VOICE_DRIFT_WARN_S:
                report.warn(
                    f"Scene '{sid}': EN ({voice_dur_en:.2f}s) vs VI ({voice_dur_vi:.2f}s) voice drift = "
                    f"{v_drift:.2f}s (> {VOICE_DRIFT_WARN_S:.1f}s; verify paired voice assembly)."
                )
            else:
                report.ok(f"Scene '{sid}': EN/VI voice parity OK (drift {v_drift:.2f}s <= {VOICE_DRIFT_WARN_S:.1f}s).")

        lead_in = float(scene.get("lead_in_s", 0.0) or 0.0)
        breathe = float(scene.get("breathe_s", 0.0) or 0.0)
        has_any_start = len(beats) > 1 and any(
            b.get("start_s_en") is not None or b.get("start_s_vi") is not None or b.get("start_s") is not None
            for b in beats[1:]
        )
        if has_any_start:
            for lang, vdur in (("en", voice_dur_en), ("vi", voice_dur_vi)):
                starts: list[float] = []
                for bidx, beat in enumerate(beats):
                    sv = beat.get(f"start_s_{lang}", beat.get("start_s"))
                    if sv is None:
                        if bidx == 0:
                            fval = 0.0
                        else:
                            report.err(
                                f"{sid}.beat[{bidx}]: missing start_s_{lang} (mixed timeline-locked and unlocked beats in {sid})."
                            )
                            continue
                    else:
                        try:
                            fval = float(sv)
                        except (TypeError, ValueError):
                            report.err(f"{sid}.beat[{bidx}]: non-numeric start_s_{lang}={sv!r}.")
                            continue
                    if fval < 0.0:
                        report.err(f"{sid}.beat[{bidx}]: negative start_s_{lang}={fval:.2f}s.")
                    if starts and fval - starts[-1] < BEAT_MIN_GAP_S:
                        report.err(
                            f"{sid}.beat[{bidx}]: start_s_{lang}={fval:.2f}s is < {BEAT_MIN_GAP_S:.1f}s after previous beat ({starts[-1]:.2f}s)."
                        )
                    if vdur is not None and fval >= max(0.0, vdur + lead_in + breathe - BEAT_SCENE_END_MARGIN_S):
                        report.err(
                            f"{sid}.beat[{bidx}]: start_s_{lang}={fval:.2f}s exceeds scene window "
                            f"({vdur + lead_in + breathe:.2f}s - {BEAT_SCENE_END_MARGIN_S:.1f}s)."
                        )
                    starts.append(fval)

        voice_durs_avail = [d for d in (voice_dur_en, voice_dur_vi) if d is not None]
        if ffprobe_available and voice_durs_avail and beats:
            max_voice_dur = max(voice_durs_avail)
            trans_pad = sum(
                TRANS_INK_BLOOM_S
                if (beats[i].get("transition") == "ink_bloom" or beats[i + 1].get("transition") == "ink_bloom")
                else TRANS_DISSOLVE_S
                for i in range(max(0, len(beats) - 1))
            )
            required = max_voice_dur + lead_in + breathe + trans_pad + PURE_VIDEO_BUFFER_S
            if has_elastic_beat:
                report.ok(
                    f"Scene '{sid}': elastic 2.5D/image beat(s) cover scene duration "
                    f"(fixed video {video_dur_sum:.2f}s / required {required:.2f}s)."
                )
            elif all_video_beats_resolved and video_beats_checked > 0:
                if video_dur_sum < required:
                    report.err(
                        f"Scene '{sid}': available video beat duration ({video_dur_sum:.2f}s) < "
                        f"required ({required:.2f}s = max_voice {max_voice_dur:.2f}s + lead {lead_in:.2f}s "
                        f"+ breathe {breathe:.2f}s + trans_pad {trans_pad:.2f}s + {PURE_VIDEO_BUFFER_S:.1f}s buffer). "
                        "Risk of -shortest voice truncation."
                    )
                else:
                    report.ok(f"Scene '{sid}': video duration ({video_dur_sum:.2f}s) >= required ({required:.2f}s).")

    # Resolve all referenced assets & fail on 0-byte files
    missing: list[str] = []
    zero_byte: list[str] = []
    seen_checked: set[str] = set()
    for fname, ctx, prefs in referenced:
        if fname in seen_checked:
            continue
        seen_checked.add(fname)
        resolved = resolve_asset_indexed(fname, ep_dir, ep_index, shared_index, prefs)
        if resolved is None:
            missing.append(f"{fname} ({ctx})")
        elif resolved.stat().st_size == 0:
            zero_byte.append(f"{fname} ({ctx})")

    if missing:
        report.err(f"Missing {len(missing)} referenced asset(s): " + "; ".join(missing))
    if zero_byte:
        report.err(f"Zero-byte (0 KB) referenced asset(s): " + "; ".join(zero_byte))
    if not missing and not zero_byte:
        report.ok(f"All {len(seen_checked)} referenced manifest assets resolved (> 0 bytes).")

    # Cinema Craft & B-Roll Cooldown checks
    craft_entries: list[tuple[str, str, float]] = []
    used_brolls: list[str] = []
    for scene in scenes:
        if scene.get("is_prebuilt_intro"):
            continue
        for beat in scene.get("visual_beats") or []:
            btype = beat.get("type", "")
            bf = beat.get("file") or beat.get("file_en") or ""
            is_doc_macro = bool(beat.get("doc_macro", False)) or (
                bool(bf) and "_doc_" in Path(bf).name.lower() and "highlight" in Path(bf).name.lower()
            )
            if btype in ("kinetic_quote", "archival_callout", "split_timeline", "portrait_25d", "manuscript_25d") or is_doc_macro:
                craft_entries.append((f"__signature_{btype or 'doc_macro'}__", "signature_v10", float(beat.get("dur_s", 6.0) or 6.0)))
            elif bf and Path(bf).suffix.lower() in VIDEO_EXTS:
                used_brolls.append(Path(bf).name)
                craft_entries.append((bf, "", float(beat.get("dur_s", 6.0) or 6.0)))
            if beat.get("file_vi") and Path(beat["file_vi"]).suffix.lower() in VIDEO_EXTS:
                used_brolls.append(Path(beat["file_vi"]).name)
    check_cinema_craft_quotas(craft_entries, report)
    check_broll_ledger(cfg.get("episode_id", ep_dir.name), used_brolls, ledger_path, report)

    # Static image repetition cap
    img_counts: Counter[str] = Counter()
    for scene in scenes:
        if scene.get("is_prebuilt_intro"):
            continue
        for beat in scene.get("visual_beats") or []:
            btype = beat.get("type", "")
            bf = (beat.get("file") or beat.get("file_en") or "").strip()
            if not bf:
                continue
            bname = Path(bf).name
            if btype in ("portrait_25d", "manuscript_25d", "image", "archival_callout") or (
                not btype and Path(bname).suffix.lower() in IMAGE_EXTS
            ):
                img_counts[bname] += 1
    if img_counts:
        max_img_name, max_img_cnt = img_counts.most_common(1)[0]
        if max_img_cnt > MAX_STATIC_IMG_REPEATS_HARD:
            report.err(
                f"Static image '{max_img_name}' repeated {max_img_cnt} times (> {MAX_STATIC_IMG_REPEATS_HARD} hard cap) — "
                "diversify with video clips or distinct archival plates."
            )
        elif max_img_cnt > MAX_STATIC_IMG_REPEATS_RECOMMENDED:
            report.warn(
                f"Static image '{max_img_name}' repeated {max_img_cnt} times (recommended <= {MAX_STATIC_IMG_REPEATS_RECOMMENDED}x)."
            )
        else:
            report.ok(f"Static image repetition cap passed (max {max_img_cnt}x <= {MAX_STATIC_IMG_REPEATS_RECOMMENDED}x).")

    # Unused bespoke/AI video check (v2 assets/ or legacy code/assets/)
    assets_scan_dirs = [ep_dir / "assets"] if layout.is_v2 else [ep_dir / "code" / "assets"]
    used_basenames = {Path(f).name for f in seen_checked}
    outro_vname = Path(outro.get("video_file", "")).name if isinstance(outro, dict) and outro.get("video_file") else ""
    excluded_exact = {DEFAULT_OUTRO_VIDEO}
    if outro_vname:
        excluded_exact.add(outro_vname)
    unused_bespoke = []
    for adir in assets_scan_dirs:
        if not adir.is_dir():
            continue
        for mp4 in sorted(adir.glob("*.mp4")):
            name = mp4.name
            low = name.lower()
            if (
                name in excluded_exact
                or name.startswith(("_old_", "OLD_", "."))
                or low.startswith("broll_")
                or any(tok in low for tok in ("intro", "demo", "preview", "short"))
            ):
                continue
            is_bespoke = low.startswith(("ai_", "hero_", "sim_")) or (low.startswith("ep") and "_" in low)
            if is_bespoke and name not in used_basenames:
                unused_bespoke.append(name)
    if unused_bespoke:
        report.warn(
            f"Unused bespoke/AI video clip(s) ({len(unused_bespoke)}): " + ", ".join(unused_bespoke)
        )
    elif any(d.is_dir() for d in assets_scan_dirs):
        report.ok("All bespoke/AI rendered videos are referenced in manifest.")


def validate_remaster(
    cfg: dict[str, Any],
    ep_dir: Path,
    ep_index: dict[str, list[Path]],
    shared_index: dict[str, list[Path]],
    report: PreFlightReport,
    ledger_path: Path | None = None,
) -> None:
    """Validate legacy Season 1 remaster_config.json."""
    referenced: list[tuple[str, str, tuple[str, ...]]] = []

    if cfg.get("lut"):
        referenced.append((cfg["lut"], "lut", ("assets", "code", "code/assets")))
    if not cfg.get("is_short_or_trailer"):
        outro_vid = resolve_asset_indexed(DEFAULT_OUTRO_VIDEO, ep_dir, ep_index, shared_index, ("code/assets", "source_video"))
        outro_bgm = resolve_asset_indexed(DEFAULT_OUTRO_BGM, ep_dir, ep_index, shared_index, ("code/assets", "bgm"))
        if outro_vid and outro_bgm:
            report.ok("Universal Season 2+ Outro (video + bgm_outro_serene.mp3) verified locally/in cache.")
        else:
            report.warn("Universal Outro not yet staged locally (remaster engine will pull from OUTRO_FOLDER_ID).")
    if cfg.get("source_video_en"):
        referenced.append((cfg["source_video_en"], "source_video_en", ("source_video", "output")))
    if cfg.get("source_audio_vi"):
        referenced.append((cfg["source_audio_vi"], "source_audio_vi", ("source_video", "audio_vi", "output")))

    voice_en = cfg.get("voice_en_parts") or []
    voice_vi = cfg.get("voice_vi_parts") or []
    if len(voice_en) != len(voice_vi):
        report.err(f"Voice part count mismatch: voice_en_parts={len(voice_en)}, voice_vi_parts={len(voice_vi)}.")
    else:
        report.ok(f"Voice parts aligned: {len(voice_en)} EN + {len(voice_vi)} VI entries.")

    for idx, fname in enumerate(voice_en):
        referenced.append((fname, f"voice_en_parts[{idx}]", ("voice/en", "voice_en", "audio_en")))
    for idx, fname in enumerate(voice_vi):
        referenced.append((fname, f"voice_vi_parts[{idx}]", ("voice/vi", "voice_vi", "audio_vi")))

    craft_entries: list[tuple[str, str, float]] = []
    used_brolls: list[str] = []
    for idx, ins in enumerate(cfg.get("broll_inserts") or []):
        bfile = ins.get("file", "")
        trim_s = float(ins.get("trim_start_s", 0.0) or 0.0)
        itype = ins.get("type", "")
        dur_s = float(ins.get("dur_s", 9.0) or 9.0)
        if bfile:
            check_blacklist_and_trim(bfile, trim_s, f"broll_inserts[{idx}]", report)
            if _is_map_filename(bfile) and not bool(ins.get("skip_lut", False)):
                report.err(f"Antique map '{bfile}' in broll_inserts[{idx}] MUST set skip_lut: true.")
            sub = ins.get("subfolder", "")
            prefs = (sub, "images", "code/images", "code/assets") if sub else ("images", "code/images", "code/assets")
            if itype in ("portrait_25d", "manuscript_25d"):
                local_img = resolve_asset_indexed(bfile, ep_dir, ep_index, shared_index, ("images", "code/images", "code/assets"))
                if local_img is None and not ins.get("folder_id"):
                    report.err(f"{itype} '{bfile}' in broll_inserts[{idx}] missing locally AND has no Drive folder_id.")
                else:
                    report.ok(f"{itype}[{idx}] verified: {bfile}")
            else:
                referenced.append((bfile, f"broll_inserts[{idx}].file", prefs))
                used_brolls.append(Path(bfile).name)
                craft_entries.append((bfile, sub, dur_s))

    check_cinema_craft_quotas(craft_entries, report)
    check_broll_ledger(cfg.get("episode_dir", ep_dir.name), used_brolls, ledger_path, report)

    missing, zero_byte = [], []
    seen_checked: set[str] = set()
    for fname, ctx, prefs in referenced:
        if fname in seen_checked:
            continue
        seen_checked.add(fname)
        resolved = resolve_asset_indexed(fname, ep_dir, ep_index, shared_index, prefs)
        if resolved is None:
            missing.append(f"{fname} ({ctx})")
        elif resolved.stat().st_size == 0:
            zero_byte.append(f"{fname} ({ctx})")
    if missing:
        report.err(f"Missing {len(missing)} referenced asset(s): " + "; ".join(missing))
    if zero_byte:
        report.err(f"Zero-byte (0 KB) referenced asset(s): " + "; ".join(zero_byte))
    if not missing and not zero_byte:
        report.ok(f"All {len(seen_checked)} referenced remaster assets resolved (> 0 bytes).")


def run_validation(
    ep_dir: Path,
    shared_dir: Path | None = None,
    ledger_path: Path | None = None,
    fix: bool = False,
    strict: bool = False,
    json_report: Path | None = None,
) -> tuple[int, PreFlightReport]:
    ep_dir = ep_dir.resolve()
    report = PreFlightReport()
    if not ep_dir.is_dir():
        report.err(f"Episode directory does not exist: {ep_dir}")
        return 1, report

    layout = detect_episode_layout(ep_dir, share_core_dir=shared_dir)
    if ledger_path is None and shared_dir:
        ledger_path = shared_dir / "BROLL_USAGE_LEDGER.json"

    print(f"=== TLabtool v{FACTORY_VERSION} Pre-Flight Validator ({layout.layout_version}): {ep_dir.name} ===")
    check_structure_and_stale(ep_dir, layout, fix, report)
    sync_dual_manifests(ep_dir, layout, fix, report)
    # Re-detect after --fix in case manifest.json was just mirrored
    layout = detect_episode_layout(ep_dir, share_core_dir=shared_dir)

    ep_index = index_files(ep_dir)
    shared_index = index_files(shared_dir) if shared_dir else {}

    cfg = layout.load_config()
    if layout.config_kind is None or cfg is None or layout.config_path is None:
        report.err("No episode.json, manifest.json, or remaster_config.json found in episode directory.")
    else:
        report.ok(f"Detected {layout.layout_version}/{layout.config_kind} config: {layout.config_path.relative_to(ep_dir)}")
        if layout.config_kind == "manifest":
            validate_manifest(cfg, ep_dir, layout, ep_index, shared_index, report, ledger_path=ledger_path)
        else:
            validate_remaster(cfg, ep_dir, ep_index, shared_index, report, ledger_path=ledger_path)

    for msg in report.passes:
        print(f"  [PASS] {msg}")
    for msg in report.warnings:
        print(f"  [WARN] {msg}")
    for msg in report.errors:
        print(f"  [FAIL] {msg}")

    print(f"\nSummary: {len(report.passes)} PASS | {len(report.warnings)} WARN | {len(report.errors)} FAIL")

    if json_report:
        json_report.parent.mkdir(parents=True, exist_ok=True)
        json_report.write_text(
            json.dumps(report.to_dict(ep_dir.name, strict, layout.layout_version), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    if report.errors or (strict and report.warnings):
        print("PRE-FLIGHT FAILED — fix errors before rendering.")
        return 1, report
    print("PRE-FLIGHT PASSED — ready to render.")
    return 0, report


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description=f"TLabtool v{FACTORY_VERSION} Zero-Drift Pre-Flight Validator")
    parser.add_argument("--episode_dir", "--episode-dir", dest="episode_dir", required=True)
    parser.add_argument("--shared_core_dir", "--shared-core-dir", "--share_core_dir", dest="shared_core_dir", default="")
    parser.add_argument("--broll_ledger", "--broll-ledger", dest="broll_ledger", default="")
    parser.add_argument("--json_report", "--json-report", dest="json_report", default="")
    parser.add_argument("--fix", action="store_true", help="Auto-create output/ and sync legacy dual manifests.")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as errors.")
    args = parser.parse_args(argv)

    shared_dir = Path(args.shared_core_dir).resolve() if args.shared_core_dir else None
    ledger_path = Path(args.broll_ledger).resolve() if args.broll_ledger else None
    json_rep = Path(args.json_report).resolve() if args.json_report else None
    rc, _ = run_validation(
        ep_dir=Path(args.episode_dir),
        shared_dir=shared_dir,
        ledger_path=ledger_path,
        fix=args.fix,
        strict=args.strict,
        json_report=json_rep,
    )
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
