#!/usr/bin/env python3
"""
TLabtool Cinema Factory v13.0 — Multi-Platform Packager (Full EN + Full VI + Shorts EN & VI).

Supports both v2 (`episode.json`) and legacy (`manifest.json` / `code/manifest.json`) layouts,
importing all shared geometry and drift constants from `factory.constants`.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

from PIL import Image, ImageDraw, ImageFont

from factory.constants import (
    DRAFT_SHORT_HEIGHT,
    DRAFT_SHORT_WIDTH,
    FACTORY_VERSION,
    FINAL_AV_DRIFT_MAX_S,
    SHORT_DEFAULT_MAX_DUR_S,
    SHORT_HEIGHT,
    SHORT_WIDTH,
    TARGET_FPS,
    VOICE_LUFS,
)
from factory.episode_adapter import detect_episode_layout


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


def run_cmd(cmd: list[str], timeout: int = 1800, check: bool = True) -> subprocess.CompletedProcess:
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if check and res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd[:6])}\n{res.stderr.strip()[:600]}")
    return res


def probe_duration(path: Path) -> float:
    if shutil.which("ffprobe"):
        res = run_cmd([
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ])
        try:
            return max(0.0, float((res.stdout or "0").strip()))
        except ValueError:
            return 0.0
    res = run_cmd(["ffmpeg", "-i", str(path)], check=False)
    m = re.search(r"Duration:\s*(\d{2}):(\d{2}):(\d{2}(?:\.\d+)?)", res.stderr or "")
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return 0.0


def find_font(bold: bool = False) -> str:
    cands = (
        [
            "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "C:/Windows/Fonts/georgiab.ttf",
            "C:/Windows/Fonts/timesbd.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:/Windows/Fonts/georgia.ttf",
            "C:/Windows/Fonts/times.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
    )
    for c in cands:
        if Path(c).exists():
            return c
    return ""


def load_manifest(ep_dir: Path) -> dict[str, Any]:
    layout = detect_episode_layout(ep_dir)
    try:
        return layout.load_config() or {}
    except Exception:
        return {}


def is_marathon_or_trailer(ep_dir: Path, manifest: dict[str, Any]) -> bool:
    if manifest.get("is_trailer") or manifest.get("is_marathon"):
        return True
    ep_id = str(manifest.get("episode_id") or "")
    combined = f"{ep_dir.name} {ep_id}".lower()
    return any(tok in combined for tok in ("marathon", "complete_movie", "trailer"))


def _score_full_candidate(path: Path, lang: str) -> tuple[int, int, float]:
    name = path.name.lower()
    score = 0
    if f"_full_{lang}" in name or f"full_{lang}" in name:
        score += 40
    if "withoutro" in name:
        score += 30
    if "remastered" in name:
        score += 20
    if "_v7" in name or "_v8" in name:
        score += 10
    if "review" in name:
        score -= 5
    try:
        st = path.stat()
        return (score, st.st_size, st.st_mtime)
    except OSError:
        return (score, 0, 0.0)


_VI_TOKEN_RE = re.compile(r"(?:^|[_\-\s.])(?:vi|vn|vietnamese)(?:[_\-\s.]|\.mp4$|$)", re.IGNORECASE)


def is_vi_filename(name: str) -> bool:
    return bool(_VI_TOKEN_RE.search(name))


def find_all_full_mp4s(out_dir: Path, lang: str, draft: bool = False) -> list[Path]:
    lang_l = lang.lower()
    if not out_dir.is_dir():
        return []
    pat_full = re.compile(rf"(?:^|_)full_{lang_l}(?:_|\.|$)", re.IGNORECASE)
    pat_tail = re.compile(rf"_{lang_l}(?:_remastered|_withoutro|_v\d+|_draft)?\.mp4$", re.IGNORECASE)
    cands: list[Path] = []
    for p in out_dir.iterdir():
        if not p.is_file() or p.suffix.lower() != ".mp4":
            continue
        if p.stat().st_size < 10_000:
            continue
        low = p.name.lower()
        if low.startswith("short_") or "demo" in low or "preview" in low:
            continue
        if not draft and "draft" in low:
            continue
        if pat_full.search(low) or pat_tail.search(low):
            cands.append(p)
    cands.sort(key=lambda p: _score_full_candidate(p, lang_l), reverse=True)
    return cands


def find_best_full_mp4(out_dir: Path, lang: str, draft: bool = False) -> Optional[Path]:
    cands = find_all_full_mp4s(out_dir, lang, draft=draft)
    return cands[0] if cands else None


def find_all_vi_audios(out_dir: Path) -> list[Path]:
    if not out_dir.is_dir():
        return []
    cands: list[Path] = []
    for p in out_dir.iterdir():
        if not p.is_file() or p.suffix.lower() != ".mp3":
            continue
        if p.stat().st_size < 10_000:
            continue
        low = p.name.lower()
        if "full_audio_vi" in low:
            cands.append(p)

    def _score_mp3(p: Path) -> tuple[int, int, float]:
        low = p.name.lower()
        sc = 0
        if "withoutro" in low:
            sc += 30
        if "remastered" in low:
            sc += 20
        if low == "full_audio_vi.mp3":
            sc += 15
        st = p.stat()
        return (sc, st.st_size, st.st_mtime)

    cands.sort(key=_score_mp3, reverse=True)
    return cands


def list_existing_shorts(out_dir: Path) -> dict[str, list[Path]]:
    result: dict[str, list[Path]] = {"vi": [], "en": []}
    scan_dirs: list[Path] = []
    if (out_dir / "Shorts").is_dir():
        scan_dirs.append(out_dir / "Shorts")
    if out_dir.is_dir():
        scan_dirs.append(out_dir)

    seen: set[Path] = set()
    for d in scan_dirs:
        for p in sorted(d.iterdir()):
            if not p.is_file() or p.suffix.lower() != ".mp4":
                continue
            if p in seen:
                continue
            low = p.name.lower()
            if "short" not in low:
                continue
            if low.startswith("full_") or re.search(r"(?:^|_)(?:bak|old|draft)(?:_|\.|$)", low):
                continue
            if p.stat().st_size < 50_000:
                continue
            seen.add(p)
            if is_vi_filename(p.name):
                result["vi"].append(p)
            else:
                result["en"].append(p)
    return result


def _derive_vi_filename(en_mp4: Path, ep_base: str) -> str:
    name = en_mp4.name
    if re.search(r"_Full_EN", name, re.IGNORECASE):
        return re.sub(r"_Full_EN", "_Full_VI", name, count=1, flags=re.IGNORECASE)
    if re.search(r"_EN(?=(?:_|\.mp4$))", name, re.IGNORECASE):
        return re.sub(r"_EN(?=(?:_|\.mp4$))", "_VI", name, count=1, flags=re.IGNORECASE)
    return f"{ep_base}_Full_VI.mp4"


def ensure_full_vi(
    ep_dir: Path,
    out_dir: Path,
    draft: bool = False,
    created: Optional[dict[str, Any]] = None,
) -> Optional[Path]:
    existing_vi = find_best_full_mp4(out_dir, "VI", draft=draft)
    vi_audios = find_all_vi_audios(out_dir)

    if existing_vi is None:
        en_cands = find_all_full_mp4s(out_dir, "EN", draft=draft)
        if not en_cands or not vi_audios:
            print(f"INFO [Full VI]: Cannot auto-mux Full VI (en_mp4={len(en_cands)}, vi_mp3={len(vi_audios)}).")
            return None

        en_durs = {p: probe_duration(p) for p in en_cands}
        vi_durs = {p: probe_duration(p) for p in vi_audios}
        matched_pair: Optional[tuple[Path, Path]] = None
        for en_p in en_cands:
            d_en = en_durs[en_p]
            if d_en <= 1.0:
                continue
            for vi_p in vi_audios:
                d_vi = vi_durs[vi_p]
                if d_vi > 1.0 and abs(d_en - d_vi) <= FINAL_AV_DRIFT_MAX_S:
                    matched_pair = (en_p, vi_p)
                    break
            if matched_pair is not None:
                break

        if matched_pair is None:
            en_desc = ", ".join(f"{p.name}={en_durs[p]:.2f}s" for p in en_cands)
            vi_desc = ", ".join(f"{p.name}={vi_durs[p]:.2f}s" for p in vi_audios)
            raise RuntimeError(
                f"Cannot safely mux Full VI: no EN/VI duration pair matches within <= {FINAL_AV_DRIFT_MAX_S:.1f}s! "
                f"EN=[{en_desc}] | VI_Audio=[{vi_desc}]"
            )

        en_mp4, vi_mp3 = matched_pair
        target_vi = out_dir / _derive_vi_filename(en_mp4, ep_dir.name)
        print(
            f"🎬 [Full VI] Fast stream-copy mux (drift {abs(en_durs[en_mp4] - vi_durs[vi_mp3]):.2f}s): "
            f"{en_mp4.name} + {vi_mp3.name} -> {target_vi.name}"
        )
        run_cmd([
            "ffmpeg", "-y", "-nostdin", "-v", "error",
            "-i", str(en_mp4),
            "-i", str(vi_mp3),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            "-shortest", "-movflags", "+faststart",
            str(target_vi),
        ])
        existing_vi = target_vi
        if created is not None:
            created["created_full_vi"] = existing_vi.name
        print(f"✅ [Full VI] Created {existing_vi.name} ({existing_vi.stat().st_size / (1024 * 1024):.1f} MB)")
    else:
        print(f"✅ [Full VI] Already present: {existing_vi.name}")

    if existing_vi is not None and not vi_audios:
        out_mp3 = out_dir / "Full_Audio_VI.mp3"
        print(f"🎙️ [Full Audio VI] Extracting {out_mp3.name} from {existing_vi.name}...")
        run_cmd([
            "ffmpeg", "-y", "-nostdin", "-v", "error",
            "-i", str(existing_vi),
            "-map", "0:a:0", "-vn",
            "-c:a", "libmp3lame", "-ar", "44100", "-ac", "2", "-b:a", "192k",
            str(out_mp3),
        ])
    return existing_vi


def _parse_chapters_file(out_dir: Path, lang: str) -> list[tuple[float, str]]:
    candidates = [
        out_dir / f"chapters_{lang}.txt",
        out_dir / f"Chapters_{lang.upper()}.txt",
    ]
    for p in out_dir.glob(f"*[Cc]hapters*{lang.upper()}*.txt"):
        if p not in candidates:
            candidates.append(p)
    entries: list[tuple[float, str]] = []
    for path in candidates:
        if not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            m = re.match(r"^(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\s+(.+)$", line)
            if not m:
                continue
            hh = int(m.group(1) or 0)
            mm = int(m.group(2))
            ss = int(m.group(3))
            sec = hh * 3600 + mm * 60 + ss
            title = re.sub(r"^\d+[\.\)]\s*", "", m.group(4).strip())
            if title:
                entries.append((float(sec), title))
        if entries:
            break
    entries.sort(key=lambda x: x[0])
    return entries


def _clean_ep_display_name(ep_dir: Path, manifest: dict[str, Any], lang: str) -> str:
    raw = str(manifest.get(f"title_{lang}") or manifest.get("title_en") or "").strip()
    if raw:
        return raw.split(":")[0].strip() if len(raw) > 54 and ":" in raw else raw
    name = ep_dir.name
    name = re.sub(r"^(?:Tap|Ep)_?\d+_", "", name, flags=re.IGNORECASE)
    name = name.replace("_", " ").strip()
    return name or "TLabtool Science"


def _pick_hook_text(
    slot_idx: int,
    start_s: float,
    total_dur: float,
    lang: str,
    chapters: list[tuple[float, str]],
    manifest: dict[str, Any],
    ep_dir: Path,
) -> str:
    if chapters:
        chosen = chapters[0][1]
        for ch_t, ch_title in chapters:
            if ch_t <= start_s + 10.0:
                chosen = ch_title
            else:
                break
        if chosen:
            return chosen

    scenes = [sc for sc in (manifest.get("scenes") or []) if not sc.get("is_prebuilt_intro")]
    if scenes:
        frac = min(0.99, max(0.0, start_s / max(1.0, total_dur)))
        idx = min(len(scenes) - 1, int(frac * len(scenes)))
        sc = scenes[idx]
        for key in (f"chapter_{lang}", f"title_{lang}", "chapter_en", "title_en"):
            val = str(sc.get(key) or "").strip()
            if val:
                val = re.sub(r"^(?:ACT|HỒI|CHƯƠNG|PART)\s+[IVX0-9]+[:\-\s]*", "", val, flags=re.IGNORECASE).strip()
                if val:
                    return val

    base = _clean_ep_display_name(ep_dir, manifest, lang)
    return f"{base} — Phần {slot_idx}" if lang == "vi" else f"{base} — Highlight #{slot_idx}"


def _detect_silence_midpoints(video_path: Path) -> list[float]:
    res = run_cmd(
        [
            "ffmpeg", "-v", "info", "-nostats",
            "-i", str(video_path),
            "-af", "silencedetect=noise=-35dB:d=0.35",
            "-vn", "-f", "null", "-",
        ],
        timeout=300,
        check=False,
    )
    log = (res.stderr or "") + "\n" + (res.stdout or "")
    starts: list[float] = []
    mids: list[float] = []
    for line in log.splitlines():
        ms = re.search(r"silence_start:\s*([0-9.]+)", line)
        if ms:
            starts.append(float(ms.group(1)))
            continue
        me = re.search(r"silence_end:\s*([0-9.]+)", line)
        if me and starts:
            s_t = starts.pop(0)
            e_t = float(me.group(1))
            mids.append(0.5 * (s_t + e_t))
    return mids


def _snap_to_silence(target: float, lo: float, hi: float, mids: list[float], window: float = 5.0) -> float:
    cands = [m for m in mids if lo <= m <= hi and abs(m - target) <= window]
    if not cands:
        return target
    return min(cands, key=lambda m: abs(m - target))


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_w: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for wd in words:
        cand = f"{cur} {wd}".strip()
        bb = draw.textbbox((0, 0), cand, font=font)
        if (bb[2] - bb[0]) <= max_w or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines


def _build_short_hook_overlay_png(
    sw: int,
    sh: int,
    hook_text: str,
    lang: str,
    out_png: Path,
    draft: bool = False,
) -> Path:
    im = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im, "RGBA")

    fp_b = find_font(bold=True)
    fp_r = find_font(bold=False)
    kicker_fs = 18 if draft else 26
    font_k = ImageFont.truetype(fp_b, kicker_fs) if fp_b else ImageFont.load_default()

    pad_x = int(sw * 0.055)
    max_text_w = sw - 2 * pad_x - 36
    fs = 34 if draft else 50
    min_fs = 24 if draft else 34
    font_h = ImageFont.truetype(fp_b or fp_r, fs) if (fp_b or fp_r) else ImageFont.load_default()
    lines = _wrap_text(dr, hook_text.strip(), font_h, max_text_w)
    while len(lines) > 2 and fs > min_fs:
        fs -= 3
        font_h = ImageFont.truetype(fp_b or fp_r, fs) if (fp_b or fp_r) else ImageFont.load_default()
        lines = _wrap_text(dr, hook_text.strip(), font_h, max_text_w)
    if len(lines) > 2:
        lines = lines[:2]
        lines[-1] = lines[-1].rstrip(" .,-—") + "..."

    kicker = "TLABTOOL KHOA HỌC" if lang == "vi" else "TLABTOOL SCIENCE"
    line_h = int(fs * 1.24)
    block_h = kicker_fs + 14 + len(lines) * line_h + 36
    box_x0 = int(sw * 0.04)
    box_x1 = sw - box_x0
    box_y0 = int(sh * 0.115)
    box_y1 = box_y0 + block_h

    dr.rounded_rectangle([box_x0, box_y0, box_x1, box_y1], radius=18, fill=(11, 13, 18, 212))

    k_bb = dr.textbbox((0, 0), kicker, font=font_k)
    kx = (sw - (k_bb[2] - k_bb[0])) // 2
    ky = box_y0 + 16
    dr.text((kx + 1, ky + 1), kicker, font=font_k, fill=(0, 0, 0, 190))
    dr.text((kx, ky), kicker, font=font_k, fill=(239, 236, 230, 200))

    cur_y = ky + kicker_fs + 12
    for ln in lines:
        bb = dr.textbbox((0, 0), ln, font=font_h)
        tx = (sw - (bb[2] - bb[0])) // 2
        dr.text((tx + 2, cur_y + 2), ln, font=font_h, fill=(0, 0, 0, 215))
        dr.text((tx, cur_y), ln, font=font_h, fill=(229, 185, 76, 248))
        cur_y += line_h

    out_png.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_png)
    return out_png


def render_vertical_short_pil(
    src_mp4: Path,
    start_s: float,
    dur_s: float,
    hook_text: str,
    lang: str,
    out_mp4: Path,
    cache_dir: Path,
    draft: bool = False,
) -> None:
    sw, sh = (DRAFT_SHORT_WIDTH, DRAFT_SHORT_HEIGHT) if draft else (SHORT_WIDTH, SHORT_HEIGHT)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    out_mp4.with_suffix(".hook.txt").write_text(hook_text, encoding="utf-8")

    overlay_png = cache_dir / f"{out_mp4.stem}_overlay.png"
    _build_short_hook_overlay_png(sw, sh, hook_text, lang, overlay_png, draft=draft)

    fade_out_st = max(0.5, dur_s - 0.65)
    fc = (
        f"[0:v]split=2[bg][fg];"
        f"[bg]scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},gblur=sigma=30,eq=brightness=-0.22[bgb];"
        f"[fg]scale={sw}:-2[fgf];"
        f"[bgb][fgf]overlay=(W-w)/2:(H-h)/2[base];"
        f"[base][1:v]overlay=0:0:shortest=1,"
        f"fade=t=in:st=0:d=0.45,fade=t=out:st={fade_out_st:.2f}:d=0.65,fps={TARGET_FPS},format=yuv420p[vout]"
    )
    run_cmd([
        "ffmpeg", "-y", "-nostdin", "-v", "error",
        "-ss", f"{start_s:.2f}", "-t", f"{dur_s:.2f}", "-i", str(src_mp4),
        "-loop", "1", "-t", f"{dur_s:.2f}", "-i", str(overlay_png),
        "-filter_complex", fc,
        "-map", "[vout]", "-map", "0:a:0",
        "-af", f"loudnorm=I={VOICE_LUFS:.1f}:TP=-1.5:LRA=7,afade=t=in:st=0:d=0.35,afade=t=out:st={fade_out_st:.2f}:d=0.65",
        "-c:v", "libx264", "-preset", "veryfast" if draft else "medium",
        "-crf", "22" if draft else "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-shortest", "-movflags", "+faststart",
        str(out_mp4),
    ])


def ensure_shorts(
    ep_dir: Path,
    out_dir: Path,
    manifest: dict[str, Any],
    mode: str,
    shorts_count: int,
    max_short_dur: float,
    draft: bool = False,
    force_shorts: bool = False,
    created: Optional[dict[str, Any]] = None,
) -> None:
    if is_marathon_or_trailer(ep_dir, manifest):
        print("INFO [Shorts]: Marathon/Trailer detected; skipping vertical Shorts (Zero Outro/Shorts rule).")
        return

    eff_count = shorts_count
    if mode == "shorts_en_vi_fast" and eff_count <= 0:
        eff_count = 3
    if eff_count <= 0:
        print("INFO [Shorts]: shorts_count=0; skipping Shorts generation.")
        return

    if mode in ("full_en_vi_shorts", "pack_vi_shorts_fast", "shorts_en_vi_fast"):
        target_langs = ["vi", "en"]
    elif mode == "full_vi_and_shorts_vi":
        target_langs = ["vi"]
    else:
        target_langs = ["en"]

    existing = list_existing_shorts(out_dir)
    shorts_dir = out_dir / "Shorts"
    shorts_dir.mkdir(parents=True, exist_ok=True)
    raw_ep_id = str(manifest.get("episode_id") or ep_dir.name)
    ep_base = re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9.-]+", "_", raw_ep_id)).strip("_") or "Episode"
    cache_dir = ep_dir / "cache_packager"
    cache_dir.mkdir(parents=True, exist_ok=True)

    try:
        for lang in target_langs:
            if existing[lang] and not force_shorts:
                print(f"✅ [Shorts {lang.upper()}] Already present ({len(existing[lang])} file(s)); skipping.")
                continue

            src_mp4 = find_best_full_mp4(out_dir, lang.upper(), draft=draft)
            if src_mp4 is None:
                print(f"⚠️ [Shorts {lang.upper()}] Missing Full {lang.upper()} MP4 in {out_dir}; cannot slice Shorts.")
                continue

            total_dur = probe_duration(src_mp4)
            if total_dur < 10.0:
                print(f"⚠️ [Shorts {lang.upper()}] Source {src_mp4.name} too short ({total_dur:.1f}s); skipping.")
                continue

            # Strictly skip Intro and 24s Universal Outro on full-length episodes
            if total_dur > 150.0:
                body_start = min(40.0, total_dur * 0.08)
                body_end = max(body_start + 25.0, total_dur - 35.0)
            elif total_dur > 40.0:
                body_start = min(8.0, total_dur * 0.05)
                body_end = max(body_start + 15.0, total_dur - 6.0)
            else:
                body_start = 1.0
                body_end = max(body_start + 6.0, total_dur - 1.0)

            usable = max(6.0, body_end - body_start)
            n_slots = max(1, min(eff_count, int(usable // 35.0) or 1))

            chapters = _parse_chapters_file(out_dir, lang)
            mids = _detect_silence_midpoints(src_mp4)
            target_dur = min(max_short_dur, 52.0, usable)

            step = usable / n_slots
            for i in range(1, n_slots + 1):
                min_clip = min(15.0, usable)
                raw_st = body_start + (i - 1) * step + max(0.0, (step - target_dur) * 0.25)
                raw_st = min(raw_st, max(body_start, body_end - min_clip))
                st = _snap_to_silence(raw_st, body_start, max(body_start, body_end - min_clip), mids, window=5.0)
                raw_en = min(body_end, st + target_dur)
                en = _snap_to_silence(raw_en, min(body_end, st + min_clip), min(body_end, st + max_short_dur), mids, window=5.0)
                du = max(min_clip, min(max_short_dur, en - st))
                if st + du > body_end:
                    du = max(6.0, body_end - st)

                hook = _pick_hook_text(i, st, total_dur, lang, chapters, manifest, ep_dir)
                out_short = shorts_dir / f"Short_{i:02d}_{ep_base}_{lang.upper()}.mp4"
                print(
                    f"📱 [Short {lang.upper()} {i}/{n_slots}] {out_short.name} "
                    f"({st:.1f}s -> {st + du:.1f}s, {du:.1f}s) | {hook[:50]}"
                )
                render_vertical_short_pil(src_mp4, st, du, hook, lang, out_short, cache_dir, draft=draft)
                if created is not None:
                    created["created_shorts"].append(out_short.name)
    finally:
        shutil.rmtree(cache_dir, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description=f"TLabtool v{FACTORY_VERSION} Multi-Platform Packager")
    parser.add_argument("--episode_dir", "--episode-dir", dest="episode_dir", required=True)
    parser.add_argument(
        "--mode",
        default="full_en_vi_shorts",
        choices=[
            "full_en_vi_shorts",
            "pack_vi_shorts_fast",
            "full_vi_and_shorts_vi",
            "full_en_only",
            "shorts_en_vi_fast",
        ],
    )
    parser.add_argument("--shorts_count", "--shorts-count", dest="shorts_count", type=int, default=3)
    parser.add_argument("--max_short_dur", "--max-short-dur", dest="max_short_dur", type=float, default=SHORT_DEFAULT_MAX_DUR_S)
    parser.add_argument("--draft", action="store_true")
    parser.add_argument("--force_shorts", "--force-shorts", dest="force_shorts", action="store_true")
    parser.add_argument("--report_created", "--report-created", dest="report_created", default="")
    args = parser.parse_args(argv)

    ep_dir = Path(args.episode_dir).resolve()
    out_dir = ep_dir / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest(ep_dir)

    print(
        f"=== TLabtool v{FACTORY_VERSION} Multi-Platform Packager | ep={ep_dir.name} | "
        f"mode={args.mode} | shorts={args.shorts_count} | draft={args.draft} ==="
    )

    created: dict[str, Any] = {"created_full_vi": "", "created_shorts": []}

    if args.mode in ("full_en_vi_shorts", "pack_vi_shorts_fast", "full_vi_and_shorts_vi"):
        ensure_full_vi(ep_dir, out_dir, draft=args.draft, created=created)

    ensure_shorts(
        ep_dir=ep_dir,
        out_dir=out_dir,
        manifest=manifest,
        mode=args.mode,
        shorts_count=args.shorts_count,
        max_short_dur=min(59.0, max(15.0, float(args.max_short_dur))),
        draft=args.draft,
        force_shorts=args.force_shorts,
        created=created,
    )

    if args.report_created:
        rep_path = Path(args.report_created).resolve()
        rep_path.parent.mkdir(parents=True, exist_ok=True)
        rep_path.write_text(json.dumps(created, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"📝 Wrote packager created manifest: {rep_path}")

    print("✅ Multi-Platform Packager completed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
