#!/usr/bin/env python3
"""
TLabtool Cinema Factory v13.0 — Automated Post-Render Auditor.

All quality & sync thresholds are imported directly from `factory.constants` to guarantee
100% parity with `factory.validator` and `factory.renderer`.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from factory.constants import (
    ANOMALY_EDGE_MARGIN_S,
    AUDIO_CHANNELS,
    AUDIO_MIN_SAMPLE_RATE,
    BLACK_DETECT_MIN_S,
    BLACK_DETECT_PIX_TH,
    DRAFT_HEIGHT,
    DRAFT_SHORT_HEIGHT,
    DRAFT_SHORT_WIDTH,
    DRAFT_WIDTH,
    FACTORY_VERSION,
    FINAL_AV_DRIFT_MAX_S,
    FPS_MAX,
    FPS_MIN,
    FULL_HEIGHT,
    FULL_WIDTH,
    SHORT_HEIGHT,
    SHORT_MIN_DUR_S,
    SHORT_MIN_HEIGHT,
    SHORT_MIN_WIDTH,
    SHORT_REELS_MAX_DUR_S,
    SHORT_WIDTH,
    SHORT_YT_CAP_S,
    SILENCE_DETECT_DB,
    SILENCE_DETECT_MIN_S,
)


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


def _parse_fps(rate_str: str) -> float | None:
    if not rate_str or rate_str in ("0/0", "N/A"):
        return None
    if "/" in rate_str:
        num_s, den_s = rate_str.split("/", 1)
        num, den = float(num_s), float(den_s)
        return (num / den) if den != 0 else None
    return float(rate_str)


def _probe_with_ffmpeg_fallback(path: Path) -> dict[str, Any]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("Neither ffprobe nor ffmpeg found on PATH; post-render audit cannot verify streams.")
    res = subprocess.run(
        [ffmpeg_bin, "-i", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    txt = res.stderr or ""
    dur = 0.0
    m_dur = re.search(r"Duration:\s*(\d{2}):(\d{2}):(\d{2}(?:\.\d+)?)", txt)
    if m_dur:
        dur = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3))

    has_video, width, height, fps = False, None, None, None
    m_vid = re.search(r"Stream #\S+:\s*Video:.*?,\s*(\d{3,5})x(\d{3,5})\b(?:.*?,\s*([0-9]+(?:\.[0-9]+)?)\s*fps\b)?", txt)
    if m_vid:
        has_video = True
        width, height = int(m_vid.group(1)), int(m_vid.group(2))
        if m_vid.group(3):
            fps = float(m_vid.group(3))

    has_audio, channels, sample_rate = False, None, None
    m_aud = re.search(r"Stream #\S+:\s*Audio:.*?(\d+)\s*Hz,\s*([^,\r\n]+)", txt)
    if m_aud:
        has_audio = True
        sample_rate = int(m_aud.group(1))
        ch_desc = m_aud.group(2).lower()
        if "stereo" in ch_desc:
            channels = 2
        elif "mono" in ch_desc:
            channels = 1
        else:
            m_ch = re.search(r"(\d+)\s*ch", ch_desc)
            channels = int(m_ch.group(1)) if m_ch else 2

    return {
        "duration": dur,
        "has_video": has_video,
        "width": width,
        "height": height,
        "fps": fps,
        "has_audio": has_audio,
        "channels": channels,
        "sample_rate": sample_rate,
    }


def probe_media_streams(path: Path) -> dict[str, Any]:
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return _probe_with_ffmpeg_fallback(path)
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_entries",
        "format=duration:stream=codec_type,width,height,r_frame_rate,avg_frame_rate,channels,sample_rate",
        "-of",
        "json",
        str(path),
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    if res.returncode != 0 or not res.stdout.strip():
        raise RuntimeError(f"ffprobe failed on {path.name}: {res.stderr.strip()}")
    data = json.loads(res.stdout)
    fmt = data.get("format") or {}
    dur = float(fmt["duration"]) if fmt.get("duration") not in (None, "", "N/A") else 0.0
    v_stream: dict[str, Any] | None = None
    a_stream: dict[str, Any] | None = None
    for st in data.get("streams") or []:
        if st.get("codec_type") == "video" and v_stream is None:
            v_stream = st
        elif st.get("codec_type") == "audio" and a_stream is None:
            a_stream = st

    fps = None
    if v_stream:
        fps = _parse_fps(v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate") or "")

    return {
        "duration": dur,
        "has_video": v_stream is not None,
        "width": int(v_stream["width"]) if v_stream and v_stream.get("width") else None,
        "height": int(v_stream["height"]) if v_stream and v_stream.get("height") else None,
        "fps": fps,
        "has_audio": a_stream is not None,
        "channels": int(a_stream["channels"]) if a_stream and a_stream.get("channels") else None,
        "sample_rate": int(a_stream["sample_rate"]) if a_stream and a_stream.get("sample_rate") else None,
    }


def detect_silence_segments(
    path: Path, total_dur: float, min_dur: float = SILENCE_DETECT_MIN_S
) -> list[tuple[float, float, float]]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if total_dur <= ANOMALY_EDGE_MARGIN_S * 2 + 2.0 or not ffmpeg_bin:
        return []
    cmd = [
        ffmpeg_bin,
        "-v",
        "info",
        "-nostats",
        "-i",
        str(path),
        "-af",
        f"silencedetect=noise={SILENCE_DETECT_DB:.0f}dB:d={min_dur:.1f}",
        "-f",
        "null",
        "-",
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    log = (res.stderr or "") + "\n" + (res.stdout or "")
    starts: list[float] = []
    hits: list[tuple[float, float, float]] = []
    for line in log.splitlines():
        m_start = re.search(r"silence_start:\s*([0-9.]+)", line)
        if m_start:
            starts.append(float(m_start.group(1)))
            continue
        m_end = re.search(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)", line)
        if m_end:
            s_t = starts.pop(0) if starts else 0.0
            e_t = float(m_end.group(1))
            trimmed_s = max(s_t, ANOMALY_EDGE_MARGIN_S)
            trimmed_e = min(e_t, max(ANOMALY_EDGE_MARGIN_S, total_dur - ANOMALY_EDGE_MARGIN_S))
            if trimmed_e - trimmed_s >= min_dur:
                hits.append((trimmed_s, trimmed_e, trimmed_e - trimmed_s))
    if starts:
        s_t = starts[-1]
        trimmed_s = max(s_t, ANOMALY_EDGE_MARGIN_S)
        trimmed_e = max(ANOMALY_EDGE_MARGIN_S, total_dur - ANOMALY_EDGE_MARGIN_S)
        if trimmed_e - trimmed_s >= min_dur:
            hits.append((trimmed_s, trimmed_e, trimmed_e - trimmed_s))
    return hits


def detect_black_segments(
    path: Path, total_dur: float, min_dur: float = BLACK_DETECT_MIN_S
) -> list[tuple[float, float, float]]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if total_dur <= ANOMALY_EDGE_MARGIN_S * 2 + 2.0 or not ffmpeg_bin:
        return []
    cmd = [
        ffmpeg_bin,
        "-v",
        "info",
        "-nostats",
        "-i",
        str(path),
        "-vf",
        f"blackdetect=d={min_dur:.1f}:pix_th={BLACK_DETECT_PIX_TH:.2f}",
        "-an",
        "-f",
        "null",
        "-",
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    log = (res.stderr or "") + "\n" + (res.stdout or "")
    hits: list[tuple[float, float, float]] = []
    for line in log.splitlines():
        m = re.search(r"black_start:([0-9.]+)\s+black_end:([0-9.]+)\s+black_duration:([0-9.]+)", line)
        if m:
            s_t = float(m.group(1))
            e_t = float(m.group(2))
            trimmed_s = max(s_t, ANOMALY_EDGE_MARGIN_S)
            trimmed_e = min(e_t, max(ANOMALY_EDGE_MARGIN_S, total_dur - ANOMALY_EDGE_MARGIN_S))
            if trimmed_e - trimmed_s >= min_dur:
                hits.append((trimmed_s, trimmed_e, trimmed_e - trimmed_s))
    return hits


def _find_nonempty(out_dir: Path, pattern: str) -> Path | None:
    matches = sorted(p for p in out_dir.glob(pattern) if p.is_file() and p.stat().st_size > 0)
    return matches[0] if matches else None


def _find_full_mp4(out_dir: Path, lang: str, draft: bool = False) -> Path | None:
    lang_l = lang.lower()
    pat_full = re.compile(rf"(?:^|_)full_{lang_l}(?:_|\.|$)", re.IGNORECASE)
    pat_tail = re.compile(rf"_{lang_l}(?:_remastered|_withoutro|_v\d+|_draft)?\.mp4$", re.IGNORECASE)
    cands: list[Path] = []
    for p in out_dir.iterdir():
        if not p.is_file() or p.suffix.lower() != ".mp4" or p.stat().st_size <= 0:
            continue
        low = p.name.lower()
        if low.startswith("short_") or "demo" in low or "preview" in low:
            continue
        if not draft and "draft" in low:
            continue
        if pat_full.search(low) or pat_tail.search(low):
            cands.append(p)
    if not cands:
        return None
    cands.sort(
        key=lambda p: (
            1 if f"full_{lang_l}" in p.name.lower() else 0,
            1 if "withoutro" in p.name.lower() else 0,
            1 if "remastered" in p.name.lower() else 0,
            p.stat().st_size,
        ),
        reverse=True,
    )
    return cands[0]


_VI_TOKEN_RE = re.compile(r"(?:^|[_\-\s.])(?:vi|vn|vietnamese)(?:[_\-\s.]|\.mp4$|$)", re.IGNORECASE)


def is_vi_filename(name: str) -> bool:
    return bool(_VI_TOKEN_RE.search(name))


def _discover_shorts(out_dir: Path) -> dict[str, list[Path]]:
    grouped: dict[str, list[Path]] = {"EN": [], "VI": []}
    scan_dirs: list[Path] = []
    if (out_dir / "Shorts").is_dir():
        scan_dirs.append(out_dir / "Shorts")
    if out_dir.is_dir():
        scan_dirs.append(out_dir)

    seen: set[Path] = set()
    for d in scan_dirs:
        for p in sorted(d.iterdir()):
            if not p.is_file() or p.suffix.lower() != ".mp4" or p in seen:
                continue
            low = p.name.lower()
            if "short" not in low:
                continue
            if low.startswith("full_") or re.search(r"(?:^|_)(?:bak|old|draft)(?:_|\.|$)", low):
                continue
            if p.stat().st_size <= 0:
                continue
            seen.add(p)
            if is_vi_filename(p.name):
                grouped["VI"].append(p)
            else:
                grouped["EN"].append(p)
    return grouped


def audit_shorts(
    out_dir: Path,
    expect_shorts_langs: set[str],
    draft: bool,
    passes: list[str],
    warnings: list[str],
    errors: list[str],
    created_shorts: set[str] | None = None,
) -> list[dict[str, Any]]:
    grouped = _discover_shorts(out_dir)
    exp_sw, exp_sh = (DRAFT_SHORT_WIDTH, DRAFT_SHORT_HEIGHT) if draft else (SHORT_WIDTH, SHORT_HEIGHT)
    rows: list[dict[str, Any]] = []

    for s_lang in sorted(expect_shorts_langs):
        tag = s_lang.upper()
        found = grouped.get(tag, [])
        if not found:
            errors.append(f"Missing non-empty {tag} vertical Short(s) in output/Shorts/.")
        else:
            passes.append(f"Found {len(found)} {tag} vertical Short(s) in output/.")

    all_shorts = [(tag, p) for tag in ("EN", "VI") for p in grouped[tag]]
    strict_verified_count = 0
    for tag, sp in all_shorts:
        meta = probe_media_streams(sp)
        w, h, dur = meta["width"] or 0, meta["height"] or 0, meta["duration"]
        is_legacy = (created_shorts is not None) and (sp.name not in created_shorts)
        sink = warnings if is_legacy else errors
        fail_status = "LEGACY_WARN" if is_legacy else "FAIL"
        prefix = "Legacy Short" if is_legacy else "Short"
        status = "PASS"

        if not meta["has_video"]:
            sink.append(f"{prefix} {tag} ({sp.name}) has no video stream.")
            status = fail_status
        elif h <= w or w < SHORT_MIN_WIDTH or h < SHORT_MIN_HEIGHT:
            sink.append(
                f"{prefix} {tag} ({sp.name}) is {w}x{h}; expected vertical 9:16 (>={SHORT_MIN_WIDTH}x{SHORT_MIN_HEIGHT})."
            )
            status = fail_status
        elif (w, h) != (exp_sw, exp_sh):
            warnings.append(f"{prefix} {tag} ({sp.name}) resolution is {w}x{h}; preferred {exp_sw}x{exp_sh}.")

        if dur < SHORT_MIN_DUR_S or dur > SHORT_REELS_MAX_DUR_S:
            sink.append(
                f"{prefix} {tag} ({sp.name}) duration={dur:.1f}s outside [{SHORT_MIN_DUR_S:.0f}s, {SHORT_REELS_MAX_DUR_S:.1f}s] Reels/Shorts limit."
            )
            status = fail_status
        elif dur > SHORT_YT_CAP_S:
            warnings.append(
                f"{prefix} {tag} ({sp.name}) duration={dur:.1f}s (> {SHORT_YT_CAP_S:.1f}s classic YT Shorts cap, valid for FB Reels)."
            )

        if not meta["has_audio"]:
            sink.append(f"{prefix} {tag} ({sp.name}) has NO audio stream.")
            status = fail_status
        elif meta["channels"] != AUDIO_CHANNELS or (meta["sample_rate"] or 0) < AUDIO_MIN_SAMPLE_RATE:
            sink.append(
                f"{prefix} {tag} ({sp.name}) audio={meta['channels']}ch@{meta['sample_rate']}Hz; "
                f"expected stereo >={AUDIO_MIN_SAMPLE_RATE}Hz."
            )
            status = fail_status

        if not is_legacy and status == "PASS":
            strict_verified_count += 1

        rows.append({
            "lang": tag,
            "name": sp.name,
            "res": f"{w}x{h}" if w else "N/A",
            "dur": dur,
            "audio": f"{meta['channels']}ch@{meta['sample_rate']}Hz" if meta["has_audio"] else "MISSING",
            "status": status,
        })

    if all_shorts and not any(r["status"] == "FAIL" for r in rows):
        passes.append(
            f"Verified {strict_verified_count if created_shorts is not None else len(all_shorts)} strict vertical Short(s) "
            f"(9:16, <={SHORT_REELS_MAX_DUR_S:.1f}s, stereo audio)."
        )
    return rows


def _parse_lang_set(raw: str, allow_none: bool = False) -> set[str]:
    low = (raw or "").strip().lower()
    if allow_none and low in ("none", "off", "false", "-"):
        return set()
    return {tok.strip() for tok in low.split(",") if tok.strip() in ("en", "vi")}


def run_audit(
    out_dir: Path,
    episode_name: str,
    draft: bool = False,
    expect_srt: bool = False,
    report_md: Path | None = None,
    expect_langs: set[str] | None = None,
    expect_shorts_langs: set[str] | None = None,
    lightweight: bool = False,
    created_manifest: Path | None = None,
    legacy_fast_pack: bool = False,
) -> int:
    passes: list[str] = []
    warnings: list[str] = []
    errors: list[str] = []
    metrics: dict[str, dict[str, Any]] = {}

    if expect_langs is None:
        expect_langs = {"en", "vi"}
    if expect_shorts_langs is None:
        expect_shorts_langs = set()

    created_shorts: set[str] | None = None
    if created_manifest and created_manifest.is_file():
        try:
            cm_data = json.loads(created_manifest.read_text(encoding="utf-8", errors="replace"))
            if isinstance(cm_data, dict):
                created_shorts = {str(x) for x in (cm_data.get("created_shorts") or []) if x}
        except Exception as exc:
            warnings.append(f"Could not parse created_manifest ({created_manifest.name}): {exc}")

    exp_w, exp_h = (DRAFT_WIDTH, DRAFT_HEIGHT) if draft else (FULL_WIDTH, FULL_HEIGHT)

    en_mp4 = _find_full_mp4(out_dir, "EN", draft=draft) if "en" in expect_langs else None
    if "en" in expect_langs:
        if not en_mp4:
            errors.append("Missing non-empty Full EN MP4 in output/.")
        else:
            passes.append(f"Found Full EN MP4: {en_mp4.name} ({en_mp4.stat().st_size / (1024 * 1024):.1f} MB)")

    vi_mp4 = _find_full_mp4(out_dir, "VI", draft=draft) if "vi" in expect_langs else None
    if "vi" in expect_langs:
        if not vi_mp4:
            errors.append("Missing non-empty Full VI MP4 in output/.")
        else:
            passes.append(f"Found Full VI MP4: {vi_mp4.name} ({vi_mp4.stat().st_size / (1024 * 1024):.1f} MB)")

        if not draft:
            vi_mp3 = _find_nonempty(out_dir, "*Full_Audio_VI*.mp3")
            if not vi_mp3:
                errors.append("Missing non-empty *Full_Audio_VI*.mp3 in output/.")
            else:
                passes.append(f"Found Full Audio VI MP3: {vi_mp3.name}")

    if expect_langs:
        qc_jpg = out_dir / "QC_Contact_Sheet.jpg"
        if not qc_jpg.is_file() or qc_jpg.stat().st_size == 0:
            errors.append("Missing non-empty QC_Contact_Sheet.jpg in output/.")
        else:
            passes.append(f"Found QC_Contact_Sheet.jpg ({qc_jpg.stat().st_size / 1024:.0f} KB)")

    if expect_srt:
        srts = [p for p in out_dir.glob("*.srt") if p.is_file() and p.stat().st_size > 0]
        if not srts:
            errors.append("Expected non-empty *.srt subtitle file(s) in output/, found none.")
        else:
            passes.append(f"Found {len(srts)} SRT subtitle file(s): {', '.join(s.name for s in srts)}")

    black_checked = False
    for label, mp4_path in (("EN", en_mp4), ("VI", vi_mp4)):
        if not mp4_path:
            continue
        meta = probe_media_streams(mp4_path)
        is_legacy_en = legacy_fast_pack and (label == "EN")
        full_sink = warnings if is_legacy_en else errors

        if lightweight:
            silence_hits = []
            run_black = False
            black_hits = []
        else:
            silence_hits = detect_silence_segments(mp4_path, meta["duration"], min_dur=SILENCE_DETECT_MIN_S)
            run_black = not black_checked
            black_hits = detect_black_segments(mp4_path, meta["duration"], min_dur=BLACK_DETECT_MIN_S) if run_black else []
            if run_black:
                black_checked = True

        meta["silence_hits"] = silence_hits
        meta["black_hits"] = black_hits
        meta["black_checked"] = run_black
        metrics[label] = meta

        if not meta["has_video"]:
            errors.append(f"{label} MP4 ({mp4_path.name}) has no video stream.")
        else:
            if meta["width"] != exp_w or meta["height"] != exp_h:
                full_sink.append(
                    f"{'Legacy ' if is_legacy_en else ''}{label} MP4 resolution is {meta['width']}x{meta['height']}; expected {exp_w}x{exp_h}."
                )
            else:
                passes.append(f"{label} MP4 resolution verified: {exp_w}x{exp_h}")
            if meta["fps"] is None or not (FPS_MIN <= meta["fps"] <= FPS_MAX):
                full_sink.append(f"{'Legacy ' if is_legacy_en else ''}{label} MP4 fps is {meta['fps']}; expected ~24.0 fps.")
            else:
                passes.append(f"{label} MP4 fps verified: {meta['fps']:.3f}")

        if not meta["has_audio"]:
            errors.append(f"{label} MP4 ({mp4_path.name}) has NO audio stream.")
        else:
            if meta["channels"] != AUDIO_CHANNELS:
                full_sink.append(
                    f"{'Legacy ' if is_legacy_en else ''}{label} MP4 audio channels={meta['channels']}; expected stereo ({AUDIO_CHANNELS})."
                )
            if meta["sample_rate"] is None or meta["sample_rate"] < AUDIO_MIN_SAMPLE_RATE:
                full_sink.append(
                    f"{'Legacy ' if is_legacy_en else ''}{label} MP4 sample_rate={meta['sample_rate']}; expected >= {AUDIO_MIN_SAMPLE_RATE} Hz."
                )
            if meta["channels"] == AUDIO_CHANNELS and (meta["sample_rate"] or 0) >= AUDIO_MIN_SAMPLE_RATE:
                passes.append(f"{label} MP4 audio verified: stereo {meta['sample_rate']} Hz")

        if lightweight:
            passes.append(f"{label} MP4 lightweight stream audit complete (silence/black scan skipped for Marathon).")
        else:
            if silence_hits:
                fmt_s = ", ".join(f"{s:.1f}s-{e:.1f}s ({d:.1f}s)" for s, e, d in silence_hits)
                full_sink.append(
                    f"{'Legacy ' if is_legacy_en else ''}{label} MP4 contains unintended dead-air silence >= {SILENCE_DETECT_MIN_S:.1f}s: {fmt_s}"
                )
            else:
                passes.append(f"{label} MP4 dead-air silence check clean (0 segments >= {SILENCE_DETECT_MIN_S:.1f}s).")

            if run_black:
                if black_hits:
                    fmt_b = ", ".join(f"{s:.1f}s-{e:.1f}s ({d:.1f}s)" for s, e, d in black_hits)
                    full_sink.append(
                        f"{'Legacy ' if is_legacy_en else ''}{label} MP4 contains black-screen segment >= {BLACK_DETECT_MIN_S:.1f}s: {fmt_b}"
                    )
                else:
                    passes.append(f"{label} MP4 black-frame check clean (0 segments >= {BLACK_DETECT_MIN_S:.1f}s).")

    drift_s: float | None = None
    if "EN" in metrics and "VI" in metrics:
        drift_s = abs(metrics["EN"]["duration"] - metrics["VI"]["duration"])
        if drift_s > FINAL_AV_DRIFT_MAX_S:
            errors.append(
                f"EN ({metrics['EN']['duration']:.2f}s) vs VI ({metrics['VI']['duration']:.2f}s) "
                f"duration drift = {drift_s:.2f}s (> {FINAL_AV_DRIFT_MAX_S:.1f}s hard limit)."
            )
        else:
            passes.append(f"EN vs VI duration parity verified (drift {drift_s:.2f}s <= {FINAL_AV_DRIFT_MAX_S:.1f}s).")

    if lightweight and not expect_shorts_langs:
        shorts_rows = []
    else:
        shorts_rows = audit_shorts(
            out_dir, expect_shorts_langs, draft, passes, warnings, errors, created_shorts=created_shorts
        )

    verdict = "PASS" if not errors else "FAIL"
    out_report = report_md or (out_dir / "AUDIT_REPORT_v11.md")
    lines = [
        f"# TLabtool v{FACTORY_VERSION} Post-Render Audit Report — `{episode_name}`",
        "",
        f"- **Verdict:** **{verdict}** (`{len(passes)} PASS | {len(warnings)} WARN | {len(errors)} FAIL`)",
        f"- **Mode:** `{'draft-720p' if draft else 'full-1080p'}` | **Expected Full:** `{','.join(sorted(expect_langs)) or 'none'}` | **Expected Shorts:** `{','.join(sorted(expect_shorts_langs)) or 'none'}` | **Lightweight:** `{lightweight}`",
        f"- **EN / VI Duration Drift:** `{f'{drift_s:.2f}s' if drift_s is not None else 'N/A'}`",
        "",
        "## Stream Metrics",
        "| Track | Resolution | FPS | Duration (s) | Audio | Silence >=6s | Black >=3s |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for label in ("EN", "VI"):
        m = metrics.get(label)
        if not m:
            continue
        res_s = f"{m['width']}x{m['height']}" if m["width"] else "N/A"
        fps_s = f"{m['fps']:.2f}" if m["fps"] else "N/A"
        aud_s = f"{m['channels']}ch @ {m['sample_rate']}Hz" if m["has_audio"] else "MISSING"
        sil_n = "-" if lightweight else len(m["silence_hits"])
        blk_n = len(m["black_hits"]) if m.get("black_checked") else "-"
        lines.append(f"| {label} | {res_s} | {fps_s} | {m['duration']:.2f} | {aud_s} | {sil_n} | {blk_n} |")

    if shorts_rows:
        lines.extend([
            "",
            "## Shorts Multi-Platform Metrics",
            "| Lang | File | Resolution | Duration (s) | Audio | Status |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
        ])
        for sr in shorts_rows:
            lines.append(f"| {sr['lang']} | `{sr['name']}` | {sr['res']} | {sr['dur']:.1f} | {sr['audio']} | {sr['status']} |")

    lines.extend(["", "## Audit Findings"])
    for p in passes:
        lines.append(f"- [PASS] {p}")
    for w in warnings:
        lines.append(f"- [WARN] {w}")
    for e in errors:
        lines.append(f"- [FAIL] {e}")

    out_report.parent.mkdir(parents=True, exist_ok=True)
    out_report.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"=== TLabtool v{FACTORY_VERSION} Post-Render Audit: {episode_name} -> {verdict} ===")
    for p in passes:
        print(f"  [PASS] {p}")
    for w in warnings:
        print(f"  [WARN] {w}")
    for e in errors:
        print(f"  [FAIL] {e}")
    print(f"Report written: {out_report}")
    return 0 if not errors else 1


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description=f"TLabtool v{FACTORY_VERSION} Automated Post-Render Auditor")
    parser.add_argument("--output_dir", "--output-dir", dest="output_dir", required=True)
    parser.add_argument("--episode_name", "--episode-name", dest="episode_name", required=True)
    parser.add_argument("--draft", action="store_true", help="Expect 1280x720 EN/VI draft output.")
    parser.add_argument("--expect_srt", "--expect-srt", dest="expect_srt", action="store_true")
    parser.add_argument("--expect_langs", "--expect-langs", dest="expect_langs", default="en,vi")
    parser.add_argument("--expect_shorts_langs", "--expect-shorts-langs", dest="expect_shorts_langs", default="")
    parser.add_argument("--lightweight", action="store_true", help="Skip silence/black scans (for Season Marathons).")
    parser.add_argument("--created_manifest", "--created-manifest", dest="created_manifest", default="")
    parser.add_argument("--legacy_fast_pack", "--legacy-fast-pack", dest="legacy_fast_pack", action="store_true")
    parser.add_argument("--report_md", "--report-md", dest="report_md", default="")
    args = parser.parse_args(argv)

    out_dir = Path(args.output_dir).resolve()
    if not out_dir.is_dir():
        print(f"[FAIL] Output directory does not exist: {out_dir}")
        return 1

    report_md = Path(args.report_md).resolve() if args.report_md else None
    created_manifest = Path(args.created_manifest).resolve() if args.created_manifest else None
    return run_audit(
        out_dir=out_dir,
        episode_name=args.episode_name,
        draft=args.draft,
        expect_srt=args.expect_srt,
        report_md=report_md,
        expect_langs=_parse_lang_set(args.expect_langs, allow_none=True),
        expect_shorts_langs=_parse_lang_set(args.expect_shorts_langs, allow_none=True),
        lightweight=args.lightweight,
        created_manifest=created_manifest,
        legacy_fast_pack=args.legacy_fast_pack,
    )


if __name__ == "__main__":
    raise SystemExit(main())
