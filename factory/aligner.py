#!/usr/bin/env python3
"""
TLabtool Cinema Factory v13.0 — Cached Faster-Whisper Word-Level Aligner & SRT Writer.
- Caches WhisperModel once per (model_size, device, compute_type).
- Fails fast with RuntimeError if faster-whisper is missing when strict=True.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_MODEL_CACHE: Dict[Tuple[str, str, str], object] = {}


def get_whisper_model(model_size: str = "base", device: str = "cpu", compute_type: str = "int8"):
    key = (model_size, device, compute_type)
    if key in _MODEL_CACHE:
        return _MODEL_CACHE[key]
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "faster-whisper is not installed! Install it with `pip install faster-whisper` "
            "or set `enable_whisper_align: false` in episode.json / manifest.json."
        ) from exc

    model = WhisperModel(model_size, device=device, compute_type=compute_type)
    _MODEL_CACHE[key] = model
    return model


def detect_pauses_ffmpeg(voice_mp3: Path, lead_in: float = 0.0) -> List[float]:
    res = subprocess.run(
        ["ffmpeg", "-nostdin", "-i", str(voice_mp3), "-af", "silencedetect=noise=-34dB:d=0.40", "-f", "null", "-"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    starts = [float(x) for x in re.findall(r"silence_start:\s*([\d.]+)", res.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([\d.]+)", res.stderr)]
    return sorted(lead_in + (s + e) * 0.5 for s, e in zip(starts, ends) if s > 1.5)


def extract_word_timestamps(
    voice_mp3: Path,
    lang: str = "en",
    lead_in: float = 0.0,
    model_size: str = "base",
    strict: bool = True,
) -> Tuple[List[Dict], List[Dict]]:
    """Return (words, segments) using cached faster-whisper."""
    try:
        model = get_whisper_model(model_size=model_size)
    except (RuntimeError, ImportError) as exc:
        if strict:
            raise
        print(f"⚠️ Whisper fallback (strict=False): {exc}", file=sys.stderr)
        return [], []

    segments_gen, _ = model.transcribe(str(voice_mp3), language=lang, word_timestamps=True, vad_filter=True)
    words, segments = [], []
    for seg in segments_gen:
        segments.append({
            "start": lead_in + float(seg.start),
            "end": lead_in + float(seg.end),
            "text": seg.text.strip(),
        })
        if seg.words:
            for w in seg.words:
                words.append({
                    "word": w.word.strip(),
                    "start": lead_in + float(w.start),
                    "end": lead_in + float(w.end),
                })
    return words, segments


def find_keyword_timestamp(
    words: List[Dict], keyword: str, approx_t: float, max_window_s: float = 10.0
) -> Optional[float]:
    """Find the timestamp of a single or multi-word keyword closest to approx_t."""
    if not words or not keyword or not keyword.strip():
        return None
    tokens = [t.lower() for t in re.findall(r"[\w']+", keyword)]
    if not tokens:
        return None
    n = len(tokens)
    best_t = None
    best_dist = max_window_s + 1.0
    for i in range(len(words) - n + 1):
        window_words = [re.sub(r"[^\w']", "", words[i + j]["word"].lower()) for j in range(n)]
        if window_words == tokens:
            t_cand = words[i]["start"]
            dist = abs(t_cand - approx_t)
            if dist <= max_window_s and dist < best_dist:
                best_dist = dist
                best_t = t_cand
    return best_t


def _fmt_srt_time(sec: float) -> str:
    ms = int(round(max(0.0, sec) * 1000))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(segments: List[Dict], out_srt: Path, time_offset: float = 0.0) -> None:
    if not segments:
        return
    lines = []
    for idx, seg in enumerate(segments, start=1):
        lines.append(str(idx))
        lines.append(f"{_fmt_srt_time(seg['start'] + time_offset)} --> {_fmt_srt_time(seg['end'] + time_offset)}")
        lines.append(seg["text"])
        lines.append("")
    out_srt.write_text("\n".join(lines), encoding="utf-8")
