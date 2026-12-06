"""
Unified Media Prober (ffprobe primary + ffmpeg -i fallback).

Ensures Pre-Flight (`validator.py`), Renderer (`renderer.py`), Packager (`packager.py`),
and Post-Render Audit (`auditor.py`) work identically on Linux CI (ffprobe + ffmpeg)
and Windows workstations where only `ffmpeg` is on PATH.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any


def has_media_prober() -> bool:
    return bool(shutil.which("ffprobe") or shutil.which("ffmpeg"))


def _parse_fps(rate_str: str) -> float | None:
    if not rate_str or rate_str in ("0/0", "N/A"):
        return None
    if "/" in rate_str:
        num_s, den_s = rate_str.split("/", 1)
        num, den = float(num_s), float(den_s)
        return (num / den) if den != 0 else None
    return float(rate_str)


def _probe_with_ffmpeg_fallback(path: Path) -> dict[str, Any] | None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not path.is_file():
        return None
    try:
        res = subprocess.run(
            [ffmpeg_bin, "-i", str(path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except subprocess.SubprocessError:
        return None
    txt = res.stderr or ""
    dur: float | None = None
    m_dur = re.search(r"Duration:\s*(\d{2}):(\d{2}):(\d{2}(?:\.\d+)?)", txt)
    if m_dur:
        dur = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3))

    has_video, width, height, fps = False, None, None, None
    m_vid = re.search(
        r"Stream #\S+:\s*Video:.*?,\s*(\d{3,5})x(\d{3,5})\b(?:.*?,\s*([0-9]+(?:\.[0-9]+)?)\s*fps\b)?",
        txt,
    )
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

    if dur is None and not has_video and not has_audio:
        return None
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


def probe_media_meta(path: Path) -> dict[str, Any] | None:
    """Probe media duration, video dimensions/fps, and audio stream via ffprobe or ffmpeg fallback."""
    if not path.is_file():
        return None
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
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return _probe_with_ffmpeg_fallback(path)
        data = json.loads(res.stdout)
        fmt = data.get("format") or {}
        dur_raw = fmt.get("duration")
        dur = float(dur_raw) if dur_raw not in (None, "", "N/A") else None

        v_stream: dict[str, Any] | None = None
        a_stream: dict[str, Any] | None = None
        for st in data.get("streams") or []:
            if st.get("codec_type") == "video" and v_stream is None:
                v_stream = st
            elif st.get("codec_type") == "audio" and a_stream is None:
                a_stream = st

        fps = _parse_fps(v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate") or "") if v_stream else None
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
    except (subprocess.SubprocessError, ValueError, json.JSONDecodeError, TypeError):
        return _probe_with_ffmpeg_fallback(path)


def probe_duration(path: Path) -> float | None:
    meta = probe_media_meta(path)
    return meta["duration"] if meta else None


def probe_has_audio(path: Path) -> bool | None:
    meta = probe_media_meta(path)
    return meta["has_audio"] if meta else None
