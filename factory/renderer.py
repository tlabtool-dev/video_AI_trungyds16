#!/usr/bin/env python3
"""
TLabtool Universal Cinema Factory v10.5 (Cinema Prestige Director-Lock + Audible Foley + AI Slowmo + Split Callouts — Exact Timeline-Lock Engine)
=========================================================================
Retains legacy filename `render_episode_v7_template.py` for 100% backward compatibility
with all Season 1/2/3 manifests, shims, and `video_AI.yml` CI/CD.

v10.0 Cinema Prestige Upgrades:
  1. Frameless 2.5D Silver-Gelatin Portraits (`portrait_25d` / `is_portrait: true`):
     Elliptical soft feather mask (0% hard box borders), Warm Silver-Gelatin 35mm
     (1.08R/0.95G/0.76B), opposite-direction parallax (dy=0), warm golden dust motes,
     and Frameless Serif Credit (Gold title / White source with soft drop shadow).
  2. Streaming Macro Lightbox Document Highlight (`doc_macro: true` or `focus_x`/`focus_y`
     or `*_doc_*_highlight*.mp4`): Zero-RAM-bloat frame streaming, smooth ease-in-out
     push-in zoom, Dynamic Warm Desk-Lamp Spotlight, 1.5% Warm Halation, independent
     frameless credit overlay (no horizontal seam), and optional quill point SFX.
  3. 3 Native Archival Motion-Graphics Beat Types (Lemmino / BBC Horizon Craft):
     - `kinetic_quote`: Animated minimalist serif typographic quote card.
     - `archival_callout`: Animated gold vector pointers & labels over archival images.
     - `split_timeline`: Parallel 2-track historical timeline race animation.
  4. Exact Timestamp Sync (`timestamps_en.json` / `timestamps_vi.json` / `bgm_drop_s` / Whisper)
     + Oppenheimer Hard-Mute (`bgm_drop_en` / `bgm_drop_vi`) + 48Hz sub-bass pulse.
  5. Unified Kodak 2383 3D LUT + Subtle 35mm Fine Film Grain (`alls=4`) on live/AI clips
     when `skip_lut` is False (maps & primary scans stay 100% crisp with `skip_lut: true`).
  6. Shared Visual Master 1x Render (cuts CI render time ~50% when EN/VI durations match
     within 0.08s and beats are language-neutral).
  7. Synchronized Act-to-Act Crossfade (`act_xfade_s`, default 0.85s video+audio, 0% drift).
"""
import argparse
from contextlib import contextmanager
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from factory.constants import (
    BLACKLIST_ASSETS,
    DEFAULT_ACT_XFADE_S,
    DEFAULT_LUT_FILE,
    DRAFT_SHORT_HEIGHT,
    DRAFT_SHORT_WIDTH,
    ELASTIC_TYPES as _ELASTIC_TYPES,
    FACTORY_VERSION,
    FOLEY_DEFAULT_LUFS,
    FULL_HEIGHT,
    FULL_WIDTH,
    INTRO_SYNC_TOLERANCE_S,
    LETTERBOX_BAR_PX,
    MIN_TRIM_RULES,
    OUTRO_DEFAULT_DUR_S,
    SCENE_SYNC_TOLERANCE_S,
    SHARED_VISUAL_DRIFT_MAX_S,
    SHORT_DEFAULT_MAX_DUR_S,
    SHORT_HEIGHT,
    SHORT_MIN_DUR_S,
    SHORT_WIDTH,
    TARGET_FPS,
    VOICE_LUFS,
)
from factory.episode_adapter import detect_episode_layout, resolve_file_in_dirs
from factory.media_probe import probe_duration as _probe_duration_meta, probe_has_audio as _probe_has_audio_meta

try:
    from factory import aligner as wa
except ImportError:
    wa = None

W, H, FPS = FULL_WIDTH, FULL_HEIGHT, TARGET_FPS
BAR = LETTERBOX_BAR_PX
BLACKLIST = set(BLACKLIST_ASSETS)
ELASTIC_TYPES = set(_ELASTIC_TYPES)


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


@contextmanager
def _rawvideo_ffmpeg_writer(cmd: list, err_label: str, timeout: int = 360):
    """Stream rawvideo frames into ffmpeg without stderr pipe buffer deadlock (Windows & Linux safe)."""
    safe_cmd = list(cmd)
    if "-v" not in safe_cmd and "-loglevel" not in safe_cmd:
        safe_cmd = [safe_cmd[0], "-v", "error", *safe_cmd[1:]]
    with tempfile.TemporaryFile() as err_f:
        proc = subprocess.Popen(safe_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err_f)
        try:
            yield proc.stdin
        finally:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
        rc = proc.wait(timeout=timeout)
        if rc != 0:
            err_f.seek(0)
            err_txt = err_f.read().decode("utf-8", errors="replace")[-1200:]
            raise RuntimeError(f"{err_label} (rc={rc}): {err_txt}")


def run_cmd(cmd: list, timeout: int = 3600):
    res = subprocess.run(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )
    if res.returncode != 0:
        print("CMD FAILED:", " ".join(str(x) for x in cmd[:14]), file=sys.stderr)
        print(res.stderr[-1800:], file=sys.stderr)
        raise RuntimeError(f"Command failed ({res.returncode})")
    return res


def probe_duration(path: Path) -> float:
    dur = _probe_duration_meta(path)
    if dur is None:
        raise RuntimeError(f"Could not probe duration for {path}")
    return max(0.5, float(dur))


def has_audio_stream(path: Path) -> bool:
    return bool(_probe_has_audio_meta(path))


def find_font(bold: bool = False) -> str:
    cands = (
        [
            "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
            "C:/Windows/Fonts/georgiab.ttf",
            "C:/Windows/Fonts/timesbd.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
            "C:/Windows/Fonts/georgia.ttf",
            "C:/Windows/Fonts/times.ttf",
        ]
    )
    for c in cands:
        if Path(c).exists():
            return c
    return ""


def _escape_ffmpeg_filter_path(path: Path | str) -> str:
    """Escape a filesystem path for ffmpeg filter options (drawtext/lut3d) on Windows & Linux."""
    norm = str(Path(path).resolve()).replace("\\", "/")
    return norm.replace(":", "\\:").replace("'", "\\'")


def resolve_file(search_dirs: List[Path], filename: str) -> Optional[Path]:
    if not filename:
        return None
    if Path(filename).name in BLACKLIST:
        raise ValueError(f"BLACKLISTED ASSET BLOCKED: {filename}")
    return resolve_file_in_dirs(search_dirs, filename)


def apply_bw_silver_gelatin(img_bgr: np.ndarray) -> np.ndarray:
    """v10.0 Warm Silver-Gelatin 35mm (1.08R / 0.95G / 0.76B)."""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    p5, p95 = np.percentile(gray, 5), np.percentile(gray, 95)
    gray = np.clip((gray - p5) / max(1.0, p95 - p5) * 245.0, 0, 255)
    out = np.zeros_like(img_bgr, dtype=np.float32)
    out[:, :, 0] = gray * 0.76
    out[:, :, 1] = gray * 0.95
    out[:, :, 2] = gray * 1.08
    return np.clip(out, 0, 255).astype(np.uint8)


def _render_frameless_serif_credit(w: int, h: int, bar: int, credit: str) -> Tuple[np.ndarray, np.ndarray]:
    """v10.0 Frameless Serif Credit: Gold title / White source with soft drop shadow (no box)."""
    pil_c = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dc = ImageDraw.Draw(pil_c, "RGBA")
    fp_b = find_font(bold=True)
    fp_r = find_font(bold=False)
    fs_title = 15 if w <= 1280 else 21
    fs_sub = 13 if w <= 1280 else 17
    font_t = ImageFont.truetype(fp_b, fs_title) if fp_b else ImageFont.load_default()
    font_s = ImageFont.truetype(fp_r, fs_sub) if fp_r else ImageFont.load_default()

    title_line, sub_line = credit.strip(), ""
    if " (" in credit and credit.endswith(")"):
        idx = credit.rfind(" (")
        title_line = credit[:idx].strip()
        sub_line = credit[idx + 2:-1].strip()
    elif " — " in credit:
        parts = credit.split(" — ", 1)
        title_line, sub_line = parts[0].strip(), parts[1].strip()

    x_left = int(w * 0.035)
    y_base = h - bar - (54 if sub_line else 34)
    dc.text((x_left + 2, y_base + 2), title_line, font=font_t, fill=(0, 0, 0, 190))
    dc.text((x_left, y_base), title_line, font=font_t, fill=(229, 185, 76, 240))
    if sub_line:
        y_sub = y_base + fs_title + 4
        dc.text((x_left + 2, y_sub + 2), sub_line, font=font_s, fill=(0, 0, 0, 180))
        dc.text((x_left, y_sub), sub_line, font=font_s, fill=(239, 236, 230, 218))

    c_rgba = np.array(pil_c, dtype=np.float32)
    return c_rgba[:, :, [2, 1, 0]], c_rgba[:, :, 3:4] / 255.0


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> List[str]:
    words = text.split()
    lines, cur = [], ""
    for wd in words:
        cand = f"{cur} {wd}".strip()
        bb = draw.textbbox((0, 0), cand, font=font)
        if bb[2] - bb[0] <= max_w or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines


def _render_editorial_side_panel(
    w: int, h: int, bar: int, side: str,
    kicker: str, title: str, lines: List[str], source: str, draft: bool = False,
) -> Tuple[np.ndarray, np.ndarray]:
    """v10.3 Editorial Side Panel: Gold Title + Crisp White Caption/Bullets on one side (zero harsh box)."""
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im, "RGBA")
    fp_b = find_font(bold=True)
    fp_r = find_font(bold=False)
    fs_k = 15 if draft else 22
    fs_t = 34 if draft else 50
    fs_l = 21 if draft else 30
    fs_s = 14 if draft else 19
    f_k = ImageFont.truetype(fp_b, fs_k) if fp_b else ImageFont.load_default()
    f_t = ImageFont.truetype(fp_b, fs_t) if fp_b else ImageFont.load_default()
    f_l = ImageFont.truetype(fp_r, fs_l) if fp_r else ImageFont.load_default()
    f_s = ImageFont.truetype(fp_r, fs_s) if fp_r else ImageFont.load_default()

    if side == "left":
        px0, px1 = int(w * 0.055), int(w * 0.495)
    else:
        px0, px1 = int(w * 0.505), int(w * 0.945)
    max_w = px1 - px0

    # Measure total height to vertically center cleanly inside [bar, h - bar]
    t_wrapped = _wrap_text(dr, title, f_t, max_w) if title else []
    l_wrapped = []
    for ln in lines:
        l_wrapped.extend(_wrap_text(dr, ln, f_l, max_w))
    s_wrapped = _wrap_text(dr, source, f_s, max_w) if source else []

    lh_k = int(fs_k * 1.45)
    lh_t = int(fs_t * 1.24)
    lh_l = int(fs_l * 1.48)
    lh_s = int(fs_s * 1.38)
    total_h = (
        (lh_k + 8 if kicker else 0)
        + len(t_wrapped) * lh_t
        + (26 if title else 0)
        + len(l_wrapped) * lh_l
        + (22 + len(s_wrapped) * lh_s if s_wrapped else 0)
    )
    y = bar + max(30, ((h - 2 * bar) - total_h) // 2)

    if kicker:
        dr.text((px0 + 2, y + 2), kicker.upper(), font=f_k, fill=(0, 0, 0, 190))
        dr.text((px0, y), kicker.upper(), font=f_k, fill=(218, 178, 86, 245))
        y += lh_k + 8

    for tl in t_wrapped:
        dr.text((px0 + 2, y + 3), tl, font=f_t, fill=(0, 0, 0, 215))
        dr.text((px0, y), tl, font=f_t, fill=(242, 201, 76, 255))  # Bright Gold Title
        y += lh_t

    if title:
        y += 8
        dr.rectangle([px0, y, px0 + min(220, int(max_w * 0.38)), y + 3], fill=(229, 185, 76, 235))
        y += 22

    for bl in l_wrapped:
        dr.text((px0 + 2, y + 2), bl, font=f_l, fill=(0, 0, 0, 200))
        dr.text((px0, y), bl, font=f_l, fill=(246, 243, 236, 255))  # Crisp White Caption
        y += lh_l

    if s_wrapped:
        y += 20
        for sl in s_wrapped:
            dr.text((px0 + 1, y + 1), sl, font=f_s, fill=(0, 0, 0, 180))
            dr.text((px0, y), sl, font=f_s, fill=(204, 200, 190, 225))
            y += lh_s

    arr = np.array(im, dtype=np.float32)
    return arr[:, :, [2, 1, 0]], arr[:, :, 3:4] / 255.0


def make_living_plate_clip(
    img_path: Path, dur: float, out_mp4: Path, backdrop_vid: Optional[Path] = None,
    is_portrait: bool = False, grade: str = "", credit: str = "", draft: bool = False,
    camera_style: str = "parallax_push", beat: Optional[dict] = None, lang: str = "en",
):
    """v10.3 Split Editorial 2.5D Silver-Gelatin Portrait / Archival Plate (Image 1 Side, Gold Title + White Caption Other Side, Rich Non-Empty Backdrop)."""
    w, h = (1280, 720) if draft else (W, H)
    bar = 36 if draft else BAR
    n_frames = max(24, int(round(dur * FPS)))

    src = cv2.imread(str(img_path))
    if src is None:
        raise FileNotFoundError(f"Cannot read archival image: {img_path}")
    if is_portrait or grade in ("bw_archival", "bw_19c"):
        src = apply_bw_silver_gelatin(src)

    sh, sw = src.shape[:2]
    usable_h = h - 2 * bar
    aspect_src = sw / max(1, sh)

    # Rich Warm-Obsidian Archival Backdrop (NEVER empty black)
    bg_w = int(w * 1.12)
    bg_raw = cv2.resize(src, (bg_w, h), interpolation=cv2.INTER_LINEAR)
    bg_blur = cv2.GaussianBlur(bg_raw, (75, 75), 0).astype(np.float32) * 0.34
    by, bx = np.mgrid[0:h, 0:bg_w].astype(np.float32)
    amber_glow = np.exp(-(((bx - bg_w * 0.50) / (bg_w * 0.42)) ** 2 + ((by - h * 0.46) / (h * 0.48)) ** 2))
    bg_base = bg_blur.copy()
    bg_base[:, :, 0] += amber_glow * 16.0
    bg_base[:, :, 1] += amber_glow * 30.0
    bg_base[:, :, 2] += amber_glow * 48.0
    step = 64 if w > 1280 else 44
    bg_base[::step, :, :] = np.clip(bg_base[::step, :, :] + np.array([7.0, 12.0, 17.0]), 0, 255)
    bg_base[:, ::step, :] = np.clip(bg_base[:, ::step, :] + np.array([7.0, 12.0, 17.0]), 0, 255)
    bg_base = np.clip(bg_base, 14, 255).astype(np.uint8)

    # Determine Split Editorial Layout (Image 1 Side, Text Other Side)
    beat = beat or {}
    c_kicker = (beat.get(f"card_kicker_{lang}") or beat.get("card_kicker") or "").strip()
    c_title = (beat.get(f"card_title_{lang}") or beat.get("card_title") or "").strip()
    c_lines = beat.get(f"card_lines_{lang}") or beat.get("card_lines") or []
    c_source = (beat.get(f"card_source_{lang}") or beat.get("card_source") or credit or "").strip()
    if not c_title and credit and (is_portrait or beat.get("type") == "manuscript_25d"):
        parts = [p.strip() for p in credit.replace("—", "·").split("·") if p.strip()]
        if len(parts) >= 2:
            c_title = parts[0]
            c_lines = [parts[1]]
            c_source = " · ".join(parts[2:]) if len(parts) > 2 else ""
        else:
            c_title = credit
    use_split = bool(c_title or c_lines)
    text_side = beat.get("card_side", "right")  # "right" => Image Left, Text Right; "left" => Text Left, Image Right

    if use_split:
        max_fw = int(w * 0.43)
        fg_h = int(usable_h * 0.86)
        fg_w = int(fg_h * aspect_src)
        if fg_w > max_fw:
            fg_w = max_fw
            fg_h = int(fg_w / max(0.2, aspect_src))
        fg_src = cv2.resize(src, (fg_w, fg_h), interpolation=cv2.INTER_LANCZOS4).astype(np.float32)
        fy, fx = np.mgrid[0:fg_h, 0:fg_w].astype(np.float32)
        if is_portrait:
            md = np.sqrt(((fx - 0.5 * fg_w) / (0.45 * fg_w)) ** 2 + ((fy - 0.45 * fg_h) / (0.45 * fg_h)) ** 2)
            alpha_fg = np.clip(1.0 - np.clip((md - 0.62) / 0.38, 0.0, 1.0) ** 1.65, 0.0, 1.0)[:, :, None]
        else:
            ex = np.minimum(fx, fg_w - 1 - fx) / max(1.0, fg_w * 0.045)
            ey = np.minimum(fy, fg_h - 1 - fy) / max(1.0, fg_h * 0.045)
            alpha_fg = np.clip(np.minimum(ex, ey), 0.0, 1.0)[:, :, None]
        panel_layer = _render_editorial_side_panel(w, h, bar, text_side, c_kicker, c_title, c_lines, c_source, draft=draft)
        credit_layer = None
    else:
        fg_h = int(usable_h * 0.88)
        fg_w = int(fg_h * aspect_src)
        if fg_w > int(w * 0.82):
            fg_w = int(w * 0.82)
            fg_h = int(fg_w / max(0.2, aspect_src))
        fg_src = cv2.resize(src, (fg_w, fg_h), interpolation=cv2.INTER_LANCZOS4).astype(np.float32)
        fy, fx = np.mgrid[0:fg_h, 0:fg_w].astype(np.float32)
        ex = np.minimum(fx, fg_w - 1 - fx) / max(1.0, fg_w * 0.05)
        ey = np.minimum(fy, fg_h - 1 - fy) / max(1.0, fg_h * 0.05)
        alpha_fg = np.clip(np.minimum(ex, ey), 0.0, 1.0)[:, :, None]
        panel_layer = None
        credit_layer = _render_frameless_serif_credit(w, h, bar, credit) if credit else None

    rng = np.random.default_rng(abs(hash(img_path.name)) % (2**31))
    n_motes = 34 if not draft else 18
    m_x = rng.uniform(0, w, n_motes)
    m_y = rng.uniform(bar + 10, h - bar - 10, n_motes)
    m_vx = rng.uniform(-0.35, 0.45, n_motes)
    m_vy = rng.uniform(-0.32, -0.08, n_motes)
    m_r = rng.integers(1, 3, n_motes)
    m_a = rng.uniform(0.18, 0.42, n_motes)

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    vig = np.clip(1.0 - 0.30 * (((xx - w * 0.5) / (w * 0.56)) ** 2 + ((yy - h * 0.5) / (h * 0.58)) ** 2) ** 1.35, 0.44, 1.0)[:, :, None]

    preset = "veryfast" if draft else "medium"
    crf = "21" if draft else "17"
    cmd = [
        "ffmpeg", "-y", "-nostdin", "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{w}x{h}", "-pix_fmt", "bgr24", "-r", str(FPS),
        "-i", "-", "-c:v", "libx264", "-preset", preset, "-crf", crf, "-pix_fmt", "yuv420p", str(out_mp4),
    ]
    with _rawvideo_ffmpeg_writer(cmd, f"make_living_plate_clip failed for {img_path.name}") as stdin_pipe:
        max_bg_shift = bg_w - w
        drift_sign = -1.0 if camera_style == "drift_left" else 1.0
        for fi in range(n_frames):
            p = fi / max(1, n_frames - 1)
            if drift_sign > 0:
                bg_x0 = int(round(max_bg_shift * (1.0 - p)))
                fg_dx = int(round((p - 0.5) * (w * 0.022)))
            else:
                bg_x0 = int(round(max_bg_shift * p))
                fg_dx = int(round((0.5 - p) * (w * 0.022)))

            canvas = bg_base[:, bg_x0:bg_x0 + w].astype(np.float32)
            zoom = 1.0 + (0.048 if camera_style == "parallax_push" else 0.022) * p
            zw, zh = max(8, int(fg_w * zoom)), max(8, int(fg_h * zoom))
            fg_z = cv2.resize(fg_src, (zw, zh), interpolation=cv2.INTER_LINEAR)
            al_z = cv2.resize(alpha_fg[:, :, 0], (zw, zh), interpolation=cv2.INTER_LINEAR)[:, :, None]

            if use_split:
                img_cx = int(w * 0.255) if text_side == "right" else int(w * 0.745)
                cx_dst = img_cx - zw // 2 + fg_dx
            else:
                cx_dst = (w - zw) // 2 + fg_dx
            cy_dst = bar + (usable_h - zh) // 2
            x1_d, y1_d = max(0, cx_dst), max(bar, cy_dst)
            x2_d, y2_d = min(w, cx_dst + zw), min(h - bar, cy_dst + zh)
            x1_s, y1_s = x1_d - cx_dst, y1_d - cy_dst
            x2_s, y2_s = x1_s + (x2_d - x1_d), y1_s + (y2_d - y1_d)

            if x2_d > x1_d and y2_d > y1_d:
                patch_fg = fg_z[y1_s:y2_s, x1_s:x2_s]
                patch_al = al_z[y1_s:y2_s, x1_s:x2_s]
                canvas[y1_d:y2_d, x1_d:x2_d] = canvas[y1_d:y2_d, x1_d:x2_d] * (1.0 - patch_al) + patch_fg * patch_al

            for mi in range(n_motes):
                px = int((m_x[mi] + m_vx[mi] * fi) % w)
                py = int(bar + ((m_y[mi] - bar + m_vy[mi] * fi) % max(1, usable_h)))
                r = int(m_r[mi])
                a = float(m_a[mi]) * (0.65 + 0.35 * math.sin(fi * 0.08 + mi))
                y0m, y1m = max(bar, py - r), min(h - bar, py + r + 1)
                x0m, x1m = max(0, px - r), min(w, px + r + 1)
                if y1m > y0m and x1m > x0m:
                    canvas[y0m:y1m, x0m:x1m] = canvas[y0m:y1m, x0m:x1m] * (1.0 - a) + np.array([120.0, 195.0, 240.0]) * a

            f32 = canvas * vig
            if panel_layer is not None:
                pbgr, palph = panel_layer
                fade_p = float(np.clip((p - 0.04) / 0.16, 0.0, 1.0))
                if fade_p > 0:
                    f32 = f32 * (1.0 - palph * fade_p) + pbgr * (palph * fade_p)
            f32[:bar, :] = (18, 13, 11)
            f32[h - bar:, :] = (18, 13, 11)
            if credit_layer is not None:
                cbgr, calpha = credit_layer
                f32 = f32 * (1.0 - calpha) + cbgr * calpha
            stdin_pipe.write(np.clip(f32, 0, 255).astype(np.uint8).tobytes())


def render_macro_lightbox_doc_highlight(
    vid_path: Path, dur: float, out_mp4: Path,
    focus_x: float = 0.50, focus_y: float = 0.50, max_zoom: float = 1.20,
    credit: str = "", draft: bool = False,
):
    """v10.0 Streaming Macro Lightbox for Primary-Source Doc Highlights (0 RAM bloat, 0 horizontal seam)."""
    w, h = (1280, 720) if draft else (W, H)
    bar = 36 if draft else BAR
    cap = cv2.VideoCapture(str(vid_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open doc highlight video: {vid_path}")

    src_fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    n_target = max(24, int(round(dur * FPS)))

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    fx_px, fy_px = focus_x * w, focus_y * h
    spot_dist = np.sqrt(((xx - fx_px) / (w * 0.44)) ** 2 + ((yy - fy_px) / (h * 0.46)) ** 2)
    spot_map = np.clip(1.0 - 0.26 * (spot_dist ** 1.55), 0.64, 1.03)[:, :, None]
    credit_layer = _render_frameless_serif_credit(w, h, bar, credit) if credit else None

    preset = "veryfast" if draft else "medium"
    crf = "21" if draft else "17"
    cmd = [
        "ffmpeg", "-y", "-nostdin", "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{w}x{h}", "-pix_fmt", "bgr24", "-r", str(FPS),
        "-i", "-", "-c:v", "libx264", "-preset", preset, "-crf", crf, "-pix_fmt", "yuv420p", str(out_mp4),
    ]
    try:
        with _rawvideo_ffmpeg_writer(cmd, f"render_macro_lightbox_doc_highlight failed for {vid_path.name}") as stdin_pipe:
            cur_src_idx = -1
            last_fr = None
            for fi in range(n_target):
                want_idx = int(round(fi * (src_fps / FPS)))
                while cur_src_idx < want_idx:
                    ok, fr = cap.read()
                    if not ok:
                        break
                    cur_src_idx += 1
                    if fr.shape[1] != w or fr.shape[0] != h:
                        fr = cv2.resize(fr, (w, h), interpolation=cv2.INTER_AREA)
                    last_fr = fr
                if last_fr is None:
                    break

                p = fi / max(1, n_target - 1)
                ease = 0.5 - 0.5 * math.cos(math.pi * p)
                z = 1.0 + (max_zoom - 1.0) * ease

                cw, ch = max(16, int(round(w / z))), max(16, int(round(h / z)))
                cx = max(0, min(w - cw, int(round(fx_px - cw / 2.0))))
                cy = max(0, min(h - ch, int(round(fy_px - ch / 2.0))))
                zoomed = cv2.resize(last_fr[cy:cy + ch, cx:cx + cw], (w, h), interpolation=cv2.INTER_CUBIC).astype(np.float32)

                spot_blend = (1.0 - 0.72 * ease) + (0.72 * ease) * spot_map
                zoomed *= spot_blend

                bright_mask = np.clip((zoomed - 195.0) / 60.0, 0.0, 1.0)
                halo = cv2.GaussianBlur(bright_mask, (15, 15), 0)
                zoomed[:, :, 2] += halo[:, :, 2] * 7.0
                zoomed[:, :, 1] += halo[:, :, 1] * 3.8

                zoomed[:bar, :] = (18, 13, 11)
                zoomed[h - bar:, :] = (18, 13, 11)
                if credit_layer is not None:
                    cbgr, calpha = credit_layer
                    zoomed = zoomed * (1.0 - calpha) + cbgr * calpha
                stdin_pipe.write(np.clip(zoomed, 0, 255).astype(np.uint8).tobytes())
    finally:
        cap.release()


def _build_atmospheric_backdrop(w: int, h: int, bar: int, bg_img_path: Optional[Path] = None, grid: bool = False) -> np.ndarray:
    """v10.1 Rich Cinema Backdrop: blurred warm-obsidian archival photo + amber volumetric glow + optional blueprint grid."""
    bg_w = int(w * 1.08)
    yy, xx = np.mgrid[0:h, 0:bg_w].astype(np.float32)
    dist = np.sqrt(((xx - bg_w * 0.48) / (bg_w * 0.44)) ** 2 + ((yy - h * 0.48) / (h * 0.46)) ** 2)
    glow = np.clip(1.0 - dist, 0.0, 1.0) ** 2.0

    if bg_img_path is not None and bg_img_path.exists():
        raw = cv2.imread(str(bg_img_path))
        if raw is not None:
            raw = apply_bw_silver_gelatin(raw)
            rs = cv2.resize(raw, (bg_w, h), interpolation=cv2.INTER_LINEAR)
            base = cv2.GaussianBlur(rs, (65, 65), 0).astype(np.float32) * 0.36
        else:
            base = np.full((h, bg_w, 3), (18.0, 14.0, 12.0), dtype=np.float32)
    else:
        base = np.full((h, bg_w, 3), (18.0, 14.0, 12.0), dtype=np.float32)

    # Warm amber desk-lamp volumetric glow (BGR)
    base[:, :, 0] += glow * 14.0
    base[:, :, 1] += glow * 26.0
    base[:, :, 2] += glow * 42.0

    if grid:
        step = 64 if w > 1280 else 44
        base[::step, :, :] = np.clip(base[::step, :, :] + np.array([10.0, 16.0, 22.0]), 0, 255)
        base[:, ::step, :] = np.clip(base[:, ::step, :] + np.array([10.0, 16.0, 22.0]), 0, 255)

    return np.clip(base, 10, 255).astype(np.uint8)


def _draw_dust_motes(canvas: np.ndarray, fi: int, w: int, h: int, bar: int, motes):
    m_x, m_y, m_vx, m_vy, m_r, m_a = motes
    usable_h = max(1, h - 2 * bar)
    for mi in range(len(m_x)):
        px = int((m_x[mi] + m_vx[mi] * fi) % w)
        py = int(bar + ((m_y[mi] - bar + m_vy[mi] * fi) % usable_h))
        r = int(m_r[mi])
        a = float(m_a[mi]) * (0.65 + 0.35 * math.sin(fi * 0.08 + mi))
        y0m, y1m = max(bar, py - r), min(h - bar, py + r + 1)
        x0m, x1m = max(0, px - r), min(w, px + r + 1)
        if y1m > y0m and x1m > x0m:
            canvas[y0m:y1m, x0m:x1m] = canvas[y0m:y1m, x0m:x1m] * (1.0 - a) + np.array([125.0, 198.0, 242.0]) * a


def _make_motes(w: int, h: int, bar: int, seed: int, draft: bool):
    rng = np.random.default_rng(seed)
    n = 18 if draft else 36
    return (
        rng.uniform(0, w, n),
        rng.uniform(bar + 12, h - bar - 12, n),
        rng.uniform(-0.35, 0.45, n),
        rng.uniform(-0.30, -0.08, n),
        rng.integers(1, 3, n),
        rng.uniform(0.18, 0.42, n),
    )


def render_kinetic_quote_clip(beat: dict, lang: str, dur: float, out_mp4: Path, draft: bool = False, bg_img_path: Optional[Path] = None):
    """v10.3 Split Editorial Kinetic Quote: Frameless 2.5D Archival Photo Left + Gold Title & Crisp White Quote Right over Rich Backdrop."""
    w, h = (1280, 720) if draft else (W, H)
    bar = 36 if draft else BAR
    usable_h = h - 2 * bar
    n_frames = max(24, int(round(dur * FPS)))

    quote = beat.get(f"quote_{lang}") or beat.get("quote") or beat.get("text", "")
    author = beat.get(f"author_{lang}") or beat.get("author", "")
    year = beat.get("year", "")

    fp_b = find_font(bold=True)
    fp_r = find_font(bold=False)
    fs_q = 28 if draft else 42
    fs_a = 22 if draft else 32
    fs_y = 15 if draft else 22
    fs_mark = 110 if draft else 160
    font_q = ImageFont.truetype(fp_r, fs_q) if fp_r else ImageFont.load_default()
    font_a = ImageFont.truetype(fp_b, fs_a) if fp_b else ImageFont.load_default()
    font_y = ImageFont.truetype(fp_b, fs_y) if fp_b else ImageFont.load_default()
    font_m = ImageFont.truetype(fp_b, fs_mark) if fp_b else ImageFont.load_default()

    bg_strip = _build_atmospheric_backdrop(w, h, bar, bg_img_path=bg_img_path, grid=True)
    max_shift = bg_strip.shape[1] - w
    motes = _make_motes(w, h, bar, seed=101, draft=draft)

    # Prepare Frameless 2.5D Left-Side Portrait/Photo when bg_img_path is present
    fg_src, alpha_fg, fg_w, fg_h = None, None, 0, 0
    if bg_img_path is not None and bg_img_path.exists():
        raw_fg = cv2.imread(str(bg_img_path))
        if raw_fg is not None:
            raw_fg = apply_bw_silver_gelatin(raw_fg)
            sh_f, sw_f = raw_fg.shape[:2]
            asp_f = sw_f / max(1, sh_f)
            fg_h = int(usable_h * 0.84)
            fg_w = int(fg_h * asp_f)
            if fg_w > int(w * 0.39):
                fg_w = int(w * 0.39)
                fg_h = int(fg_w / max(0.2, asp_f))
            fg_src = cv2.resize(raw_fg, (fg_w, fg_h), interpolation=cv2.INTER_LANCZOS4).astype(np.float32)
            fy, fx = np.mgrid[0:fg_h, 0:fg_w].astype(np.float32)
            md = np.sqrt(((fx - 0.5 * fg_w) / (0.45 * fg_w)) ** 2 + ((fy - 0.45 * fg_h) / (0.45 * fg_h)) ** 2)
            alpha_fg = np.clip(1.0 - np.clip((md - 0.62) / 0.38, 0.0, 1.0) ** 1.65, 0.0, 1.0)[:, :, None]

    has_side_img = fg_src is not None
    tx0 = int(w * 0.475) if has_side_img else int(w * 0.14)
    max_tw = int(w * 0.47) if has_side_img else int(w * 0.72)

    # Decorative subtle golden quote mark on text side
    im_wm = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr_wm = ImageDraw.Draw(im_wm, "RGBA")
    dr_wm.text((tx0 - 18, bar + int(usable_h * 0.12)), "“", font=font_m, fill=(229, 185, 76, 46))
    arr_wm = np.array(im_wm, dtype=np.float32)
    wm_bgr, wm_alp = arr_wm[:, :, [2, 1, 0]], arr_wm[:, :, 3:4] / 255.0

    tmp_img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    lines = _wrap_text(ImageDraw.Draw(tmp_img), f'"{quote}"', font_q, max_tw)
    line_h = int(fs_q * 1.42)
    header_h = (int(fs_y * 1.4) + 6 if year else 0) + (int(fs_a * 1.35) + 26 if author else 0)
    total_h = header_h + len(lines) * line_h
    y_start = bar + max(36, (usable_h - total_h) // 2)

    # Gold Header (Author / Title in Bright Gold + Accent Line)
    attr_layer = None
    y_q_start = y_start
    if author or year:
        im_a = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        dr_a = ImageDraw.Draw(im_a, "RGBA")
        cy = y_start
        if year:
            k_txt = f"ARCHIVAL RECORD  ·  {year}" if lang == "en" else f"TƯ LIỆU LỊCH SỬ  ·  {year}"
            dr_a.text((tx0 + 2, cy + 2), k_txt, font=font_y, fill=(0, 0, 0, 190))
            dr_a.text((tx0, cy), k_txt, font=font_y, fill=(218, 178, 86, 240))
            cy += int(fs_y * 1.4) + 6
        if author:
            dr_a.text((tx0 + 2, cy + 2), author, font=font_a, fill=(0, 0, 0, 210))
            dr_a.text((tx0, cy), author, font=font_a, fill=(242, 201, 76, 255))  # Bright Gold Title
            cy += int(fs_a * 1.32)
            dr_a.rectangle([tx0, cy + 2, tx0 + 200, cy + 5], fill=(229, 185, 76, 235))
            cy += 24
        y_q_start = cy
        arr_a = np.array(im_a, dtype=np.float32)
        attr_layer = (arr_a[:, :, [2, 1, 0]], arr_a[:, :, 3:4] / 255.0)

    # Crisp White Quote Lines
    line_layers = []
    for li, ln in enumerate(lines):
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im, "RGBA")
        tx = tx0 if has_side_img else (w - (dr.textbbox((0, 0), ln, font=font_q)[2] - dr.textbbox((0, 0), ln, font=font_q)[0])) // 2
        ty = y_q_start + li * line_h
        dr.text((tx + 2, ty + 2), ln, font=font_q, fill=(0, 0, 0, 205))
        dr.text((tx, ty), ln, font=font_q, fill=(248, 244, 236, 255))  # Crisp White Quote
        arr = np.array(im, dtype=np.float32)
        line_layers.append((arr[:, :, [2, 1, 0]], arr[:, :, 3:4] / 255.0))

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    vig = np.clip(1.0 - 0.30 * (((xx - w * 0.5) / (w * 0.56)) ** 2 + ((yy - h * 0.5) / (h * 0.58)) ** 2) ** 1.35, 0.42, 1.0)[:, :, None]

    cmd = [
        "ffmpeg", "-y", "-nostdin", "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{w}x{h}", "-pix_fmt", "bgr24", "-r", str(FPS),
        "-i", "-", "-c:v", "libx264", "-preset", "veryfast" if draft else "medium",
        "-crf", "21" if draft else "17", "-pix_fmt", "yuv420p", str(out_mp4),
    ]
    with _rawvideo_ffmpeg_writer(cmd, f"render_kinetic_quote_clip failed for {out_mp4.name}") as stdin_pipe:
        for fi in range(n_frames):
            p = fi / max(1, n_frames - 1)
            bx0 = int(round(max_shift * p))
            frame = bg_strip[:, bx0:bx0 + w].astype(np.float32)
            if has_side_img:
                zoom = 1.0 + 0.042 * p
                zw, zh = max(8, int(fg_w * zoom)), max(8, int(fg_h * zoom))
                fg_z = cv2.resize(fg_src, (zw, zh), interpolation=cv2.INTER_LINEAR)
                al_z = cv2.resize(alpha_fg[:, :, 0], (zw, zh), interpolation=cv2.INTER_LINEAR)[:, :, None]
                cx_dst = int(w * 0.24) - zw // 2 + int(round((p - 0.5) * (w * 0.018)))
                cy_dst = bar + (usable_h - zh) // 2
                x1_d, y1_d = max(0, cx_dst), max(bar, cy_dst)
                x2_d, y2_d = min(w, cx_dst + zw), min(h - bar, cy_dst + zh)
                x1_s, y1_s = x1_d - cx_dst, y1_d - cy_dst
                x2_s, y2_s = x1_s + (x2_d - x1_d), y1_s + (y2_d - y1_d)
                if x2_d > x1_d and y2_d > y1_d:
                    frame[y1_d:y2_d, x1_d:x2_d] = (
                        frame[y1_d:y2_d, x1_d:x2_d] * (1.0 - al_z[y1_s:y2_s, x1_s:x2_s])
                        + fg_z[y1_s:y2_s, x1_s:x2_s] * al_z[y1_s:y2_s, x1_s:x2_s]
                    )
            frame = frame * (1.0 - wm_alp) + wm_bgr * wm_alp
            _draw_dust_motes(frame, fi, w, h, bar, motes)
            frame *= vig
            t_sec = fi / float(FPS)
            if attr_layer is not None:
                fade_a = float(np.clip((t_sec - 0.12) / 0.45, 0.0, 1.0))
                if fade_a > 0:
                    abgr, aalp = attr_layer
                    frame = frame * (1.0 - aalp * fade_a) + abgr * (aalp * fade_a)
            # Fixed-second reveal: all quote lines fully visible by 1.8s
            n_ln = max(1, len(line_layers))
            for li, (bgr, alp) in enumerate(line_layers):
                st_s = 0.25 + li * (1.10 / n_ln)
                fade = float(np.clip((t_sec - st_s) / 0.45, 0.0, 1.0))
                if fade > 0:
                    frame = frame * (1.0 - alp * fade) + bgr * (alp * fade)
            frame[:bar, :] = (11, 13, 18)
            frame[h - bar:, :] = (11, 13, 18)
            stdin_pipe.write(np.clip(frame, 0, 255).astype(np.uint8).tobytes())


def render_archival_callout_clip(
    img_path: Path, beat: dict, lang: str, dur: float, out_mp4: Path, draft: bool = False,
):
    """v10.5 Split-Screen Archival Callout: Left Specimen + Right Frameless Yellow Title & White Caption (ZERO boxes)."""
    w, h = (1280, 720) if draft else (W, H)
    bar = 36 if draft else BAR
    n_frames = max(24, int(round(dur * FPS)))

    src = cv2.imread(str(img_path))
    if src is None:
        raise FileNotFoundError(f"Cannot read archival callout image: {img_path}")

    usable_h = h - 2 * bar
    sh, sw = src.shape[:2]
    scale = min((w * 0.46) / sw, (usable_h * 0.78) / sh)
    fw, fh = int(sw * scale), int(sh * scale)
    fg = cv2.resize(src, (fw, fh), interpolation=cv2.INTER_LANCZOS4)

    bg_strip = _build_atmospheric_backdrop(w, h, bar, bg_img_path=img_path, grid=False)
    max_shift = bg_strip.shape[1] - w
    motes = _make_motes(w, h, bar, seed=202, draft=draft)

    ox, oy = int(w * 0.065), bar + (usable_h - fh) // 2
    rx = ox + fw + (50 if draft else 75)
    max_rw = max(200, w - rx - (46 if draft else 70))

    fp_b = find_font(bold=True)
    fp_r = find_font(bold=False)
    f_tg = ImageFont.truetype(fp_b, 14 if draft else 21) if fp_b else ImageFont.load_default()
    f_hd = ImageFont.truetype(fp_b, 28 if draft else 42) if fp_b else ImageFont.load_default()
    f_ct = ImageFont.truetype(fp_b, 22 if draft else 34) if fp_b else ImageFont.load_default()
    f_cd = ImageFont.truetype(fp_r, 16 if draft else 24) if fp_r else ImageFont.load_default()
    credit_layer = _render_frameless_serif_credit(w, h, bar, beat.get("credit", "")) if beat.get("credit") else None

    # Static right-hand section header (Yellow)
    hdr_layer = None
    hdr_title = beat.get(f"panel_title_{lang}") or beat.get("panel_title", "")
    hdr_tag = beat.get(f"panel_tag_{lang}") or beat.get("panel_tag", "")
    if hdr_title or hdr_tag:
        im_h = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        dr_h = ImageDraw.Draw(im_h, "RGBA")
        hy = bar + (54 if draft else 80)
        if hdr_tag:
            dr_h.text((rx + 2, hy + 2), hdr_tag, font=f_tg, fill=(0, 0, 0, 210))
            dr_h.text((rx, hy), hdr_tag, font=f_tg, fill=(229, 185, 76, 250))
            hy += (26 if draft else 36)
        if hdr_title:
            dr_h.text((rx + 2, hy + 2), hdr_title, font=f_hd, fill=(0, 0, 0, 210))
            dr_h.text((rx, hy), hdr_title, font=f_hd, fill=(229, 185, 76, 255))
            hy += (38 if draft else 56)
            dr_h.rectangle([rx, hy, rx + (160 if draft else 240), hy + 3], fill=(229, 185, 76, 215))
        ha = np.array(im_h, dtype=np.float32)
        hdr_layer = (ha[:, :, [2, 1, 0]], ha[:, :, 3:4] / 255.0)

    callouts = beat.get("callouts") or []
    co_layers = []
    for ci, co in enumerate(callouts):
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im, "RGBA")
        px_t = int(ox + float(co.get("x", 0.5)) * fw)
        py_t = int(oy + float(co.get("y", 0.5)) * fh)
        ly = int(float(co.get("ty", 0.36 + 0.24 * ci)) * h)
        mid_x = ox + fw + (22 if draft else 32)
        lbl = co.get(f"label_{lang}") or co.get("label", "")
        desc = co.get(f"desc_{lang}") or co.get("desc", "")
        # Crisp gold ring + dot + angled elbow leader line (ZERO boxes!)
        r_out = 10 if draft else 14
        r_in = 4 if draft else 5
        dr.ellipse([px_t - r_out, py_t - r_out, px_t + r_out, py_t + r_out], outline=(229, 185, 76, 200), width=2 if draft else 3)
        dr.ellipse([px_t - r_in, py_t - r_in, px_t + r_in, py_t + r_in], fill=(229, 185, 76, 255))
        dr.line([(px_t, py_t), (mid_x, ly + (12 if draft else 18)), (rx - 12, ly + (12 if draft else 18))], fill=(229, 185, 76, 235), width=2 if draft else 3)
        # Yellow Title
        dr.text((rx + 2, ly + 2), lbl, font=f_ct, fill=(0, 0, 0, 215))
        dr.text((rx, ly), lbl, font=f_ct, fill=(229, 185, 76, 255))
        # White Caption underneath
        if desc:
            dy = ly + (30 if draft else 44)
            for ln in _wrap_text(dr, desc, f_cd, max_rw):
                dr.text((rx + 2, dy + 2), ln, font=f_cd, fill=(0, 0, 0, 210))
                dr.text((rx, dy), ln, font=f_cd, fill=(245, 242, 235, 250))
                dy += (24 if draft else 34)
        arr = np.array(im, dtype=np.float32)
        co_layers.append((float(co.get("start_p", 0.12 + ci * 0.24)), arr[:, :, [2, 1, 0]], arr[:, :, 3:4] / 255.0))

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    vig = np.clip(1.0 - 0.28 * (((xx - w * 0.5) / (w * 0.58)) ** 2 + ((yy - h * 0.5) / (h * 0.58)) ** 2) ** 1.35, 0.45, 1.0)[:, :, None]

    cmd = [
        "ffmpeg", "-y", "-nostdin", "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{w}x{h}", "-pix_fmt", "bgr24", "-r", str(FPS),
        "-i", "-", "-c:v", "libx264", "-preset", "veryfast" if draft else "medium",
        "-crf", "21" if draft else "17", "-pix_fmt", "yuv420p", str(out_mp4),
    ]
    with _rawvideo_ffmpeg_writer(cmd, f"render_archival_callout_clip failed for {img_path.name}") as stdin_pipe:
        for fi in range(n_frames):
            p = fi / max(1, n_frames - 1)
            bx0 = int(round(max_shift * p))
            frame = bg_strip[:, bx0:bx0 + w].astype(np.float32)
            _draw_dust_motes(frame, fi, w, h, bar, motes)
            sx1, sy1 = max(0, ox + 14), max(bar, oy + 14)
            sx2, sy2 = min(w, ox + fw + 18), min(h - bar, oy + fh + 18)
            frame[sy1:sy2, sx1:sx2] *= 0.30
            frame[oy:oy + fh, ox:ox + fw] = fg.astype(np.float32)
            frame *= vig
            if hdr_layer is not None:
                hbgr, halp = hdr_layer
                frame = frame * (1.0 - halp) + hbgr * halp
            t_sec = fi / float(FPS)
            n_co = max(1, len(co_layers))
            for ci, (st_p, bgr, alp) in enumerate(co_layers):
                st_s = 0.40 + ci * (2.60 / n_co)
                fade = float(np.clip((t_sec - st_s) / 0.55, 0.0, 1.0))
                if fade > 0:
                    frame = frame * (1.0 - alp * fade) + bgr * (alp * fade)
            if credit_layer is not None:
                cbgr, calp = credit_layer
                frame = frame * (1.0 - calp) + cbgr * calp
            frame[:bar, :] = (11, 13, 18)
            frame[h - bar:, :] = (11, 13, 18)
            stdin_pipe.write(np.clip(frame, 0, 255).astype(np.uint8).tobytes())

def render_split_timeline_clip(beat: dict, lang: str, dur: float, out_mp4: Path, draft: bool = False, bg_img_path: Optional[Path] = None):
    """v10.1 Native Beat: Atmospheric Archival Blueprint Split Timeline (Glass Milestone Cards + Parallax Backdrop)."""
    w, h = (1280, 720) if draft else (W, H)
    bar = 36 if draft else BAR
    n_frames = max(24, int(round(dur * FPS)))

    title = beat.get(f"title_{lang}") or beat.get("title", "TIMELINE")
    track_a = beat.get(f"track_a_{lang}") or beat.get("track_a", "TRACK A")
    track_b = beat.get(f"track_b_{lang}") or beat.get("track_b", "TRACK B")
    events = beat.get("events") or []

    fp_b = find_font(bold=True)
    fp_r = find_font(bold=False)
    f_t = ImageFont.truetype(fp_b, 28 if draft else 42) if fp_b else ImageFont.load_default()
    f_tr = ImageFont.truetype(fp_b, 20 if draft else 28) if fp_b else ImageFont.load_default()
    f_dt = ImageFont.truetype(fp_b, 18 if draft else 26) if fp_b else ImageFont.load_default()
    f_ev = ImageFont.truetype(fp_r, 20 if draft else 30) if fp_r else ImageFont.load_default()

    bg_strip = _build_atmospheric_backdrop(w, h, bar, bg_img_path=bg_img_path, grid=True)
    max_shift = bg_strip.shape[1] - w
    motes = _make_motes(w, h, bar, seed=303, draft=draft)

    x0, x1 = int(w * 0.08), int(w * 0.92)
    ya, yb = int(h * 0.40), int(h * 0.68)

    cmd = [
        "ffmpeg", "-y", "-nostdin", "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{w}x{h}", "-pix_fmt", "bgr24", "-r", str(FPS),
        "-i", "-", "-c:v", "libx264", "-preset", "veryfast" if draft else "medium",
        "-crf", "21" if draft else "17", "-pix_fmt", "yuv420p", str(out_mp4),
    ]
    with _rawvideo_ffmpeg_writer(cmd, f"render_split_timeline_clip failed for {out_mp4.name}") as stdin_pipe:
        for fi in range(n_frames):
            p = fi / max(1, n_frames - 1)
            bx0 = int(round(max_shift * p))
            p_tl = float(np.clip((fi / float(FPS)) / 5.0, 0.0, 1.0))
            frame = bg_strip[:, bx0:bx0 + w].astype(np.float32)
            _draw_dust_motes(frame, fi, w, h, bar, motes)

            ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            dr = ImageDraw.Draw(ov, "RGBA")

            # Title + gold accent rule
            bb = dr.textbbox((0, 0), title, font=f_t)
            tw = bb[2] - bb[0]
            ty_title = bar + int(h * 0.055)
            dr.text(((w - tw) // 2 + 2, ty_title + 2), title, font=f_t, fill=(0, 0, 0, 190))
            dr.text(((w - tw) // 2, ty_title), title, font=f_t, fill=(229, 185, 76, 250))
            dr.rectangle([w // 2 - 140, ty_title + (38 if draft else 50), w // 2 + 140, ty_title + (40 if draft else 52)], fill=(229, 185, 76, 175))

            # Track headers
            dr.text((x0, ya - 46), track_a, font=f_tr, fill=(248, 242, 228, 245))
            dr.text((x0, yb - 46), track_b, font=f_tr, fill=(185, 212, 240, 245))

            cur_x = int(x0 + (x1 - x0) * min(1.0, p_tl * 1.15))
            dr.line([(x0, ya), (x1, ya)], fill=(95, 90, 82, 160), width=2)
            dr.line([(x0, yb), (x1, yb)], fill=(95, 90, 82, 160), width=2)
            dr.line([(x0, ya), (cur_x, ya)], fill=(229, 185, 76, 240), width=4)
            dr.line([(x0, yb), (cur_x, yb)], fill=(140, 192, 240, 240), width=4)
            # Glowing progress heads
            dr.ellipse([cur_x - 6, ya - 6, cur_x + 6, ya + 6], fill=(255, 232, 150, 240))
            dr.ellipse([cur_x - 6, yb - 6, cur_x + 6, yb + 6], fill=(200, 230, 255, 240))

            for ei, ev in enumerate(events):
                ep_pos = float(ev.get("pos", (ei + 0.5) / max(1, len(events))))
                if p_tl * 1.15 < ep_pos:
                    continue
                ex = int(x0 + (x1 - x0) * ep_pos)
                ey = ya if ev.get("track", "a").lower() == "a" else yb
                col = (229, 185, 76, 255) if ev.get("highlight") else (238, 234, 226, 240)
                dr.ellipse([ex - 13, ey - 13, ex + 13, ey + 13], outline=(229, 185, 76, 150), width=2)
                dr.ellipse([ex - 7, ey - 7, ex + 7, ey + 7], fill=col)

                date_s = ev.get("date", "")
                txt_s = ev.get(f"text_{lang}") or ev.get("text", "")
                bb_d = dr.textbbox((0, 0), date_s, font=f_dt)
                bb_t = dr.textbbox((0, 0), txt_s, font=f_ev)
                card_w = max(bb_d[2] - bb_d[0], bb_t[2] - bb_t[0]) + 28
                cx1 = max(x0, min(w - card_w - 24, ex - 22))
                cy1 = ey + 20
                dr.rounded_rectangle([cx1, cy1, cx1 + card_w, cy1 + (58 if draft else 76)], radius=6, fill=(14, 16, 22, 185))
                dr.text((cx1 + 14, cy1 + 8), date_s, font=f_dt, fill=(229, 185, 76, 250))
                dr.text((cx1 + 14, cy1 + (30 if draft else 40)), txt_s, font=f_ev, fill=(244, 240, 232, 245))

            ov_arr = np.array(ov, dtype=np.float32)
            ov_bgr, ov_alp = ov_arr[:, :, [2, 1, 0]], ov_arr[:, :, 3:4] / 255.0
            frame = frame * (1.0 - ov_alp) + ov_bgr * ov_alp
            frame[:bar, :] = (11, 13, 18)
            frame[h - bar:, :] = (11, 13, 18)
            stdin_pipe.write(np.clip(frame, 0, 255).astype(np.uint8).tobytes())


def make_video_clip_no_loop(
    vid_path: Path, dur: float, out_mp4: Path, grade: str = "", lut_path: Optional[Path] = None,
    credit: str = "", draft: bool = False, skip_lut: bool = False, trim_start_s: float = 0.0,
    film_grain: bool = True, max_slow: Optional[float] = None,
):
    """v13.1 ZERO-LOOP 24fps clip normalizer with configurable AI slow-motion, Kodak 2383 LUT, and 35mm fine grain."""
    native = probe_duration(vid_path)
    min_trim = MIN_TRIM_RULES.get(vid_path.name, 0.0)
    start_s = min(max(min_trim, trim_start_s), max(0.0, native - 1.5))
    avail = max(1.0, native - start_s - 0.12)
    slow_ratio = 1.0
    tpad_s = 0.0
    default_slow = 2.05 if vid_path.name.lower().startswith("ai_") else 1.50
    max_slow_val = max(1.0, min(2.25, float(max_slow))) if max_slow is not None else default_slow
    if dur > avail + 0.02:
        slow_ratio = min(max_slow_val, dur / avail)
        if dur > avail * slow_ratio + 0.02:
            tpad_s = dur - avail * slow_ratio
    safe_dur = dur
    w, h = (1280, 720) if draft else (W, H)
    bar = 36 if draft else BAR
    vf_parts = []
    if slow_ratio > 1.005:
        vf_parts.append(f"setpts={slow_ratio:.5f}*PTS")
    is_framed_graphic = skip_lut and ("_map_" in vid_path.name.lower() or "_sim_" in vid_path.name.lower())
    if is_framed_graphic:
        inner_h = h - 2 * bar
        vf_parts.extend([
            f"scale={w}:{inner_h}:force_original_aspect_ratio=decrease:flags=lanczos",
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x0B0D12",
            f"fps={FPS}",
        ])
    else:
        vf_parts.extend([f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos", f"crop={w}:{h}", f"fps={FPS}"])
    if tpad_s > 0.02:
        vf_parts.append(f"tpad=stop_mode=clone:stop_duration={tpad_s:.3f}")

    if not skip_lut:
        if grade == "bw_19c":
            vf_parts.append("eq=contrast=1.18:brightness=-0.04:saturation=0.15")
        elif lut_path and lut_path.exists():
            lut_esc = str(lut_path.resolve()).replace("\\", "/").replace(":", "\\:")
            vf_parts.append(f"lut3d=file='{lut_esc}'")
        elif grade == "cinema_warm":
            vf_parts.append("eq=contrast=1.10:brightness=-0.02:saturation=0.86")

        if film_grain and not draft:
            vf_parts.append("noise=alls=4:allf=t+u")
        vf_parts.append("vignette=PI/4.2")
    vf_parts.append(f"drawbox=x=0:y=0:w={w}:h={bar}:color=0x0B0D12:t=fill")
    vf_parts.append(f"drawbox=x=0:y={h - bar}:w={w}:h={bar}:color=0x0B0D12:t=fill")

    if credit and credit.strip():
        tf_c = out_mp4.with_suffix(".credit.txt")
        tf_c.write_text(credit, encoding="utf-8")
        fr = find_font(bold=False)
        fs = 14 if draft else 19
        tf_esc = _escape_ffmpeg_filter_path(tf_c)
        font_opt = f"fontfile='{_escape_ffmpeg_filter_path(fr)}':" if fr else ""
        vf_parts.append(
            f"drawtext={font_opt}textfile='{tf_esc}':fontcolor=0xE5B94C@0.92:fontsize={fs}:"
            f"shadowcolor=0x000000@0.75:shadowx=2:shadowy=2:x={int(w * 0.035)}:y={h - bar - 34}"
        )
    vf_parts.append("format=yuv420p")

    run_cmd([
        "ffmpeg", "-y", "-nostdin", "-ss", f"{start_s:.3f}", "-i", str(vid_path), "-an", "-t", f"{safe_dur:.3f}",
        "-vf", ",".join(vf_parts),
        "-c:v", "libx264", "-preset", "veryfast" if draft else "medium", "-crf", "21" if draft else "17",
        "-pix_fmt", "yuv420p", str(out_mp4),
    ])


def _make_ink_mask(h: int, w: int, seed: int = 42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    acc = np.zeros((h // 4, w // 4), dtype=np.float32)
    amp = 0.55
    for sc in (4, 8, 16, 32):
        sm = rng.random((max(2, (h // 4) // sc), max(2, (w // 4) // sc)), dtype=np.float32)
        acc += cv2.resize(sm, (w // 4, h // 4), interpolation=cv2.INTER_CUBIC) * amp
        amp *= 0.52
    acc = (acc - acc.min()) / (acc.max() - acc.min() + 1e-6)
    noise = cv2.resize(acc, (w, h), interpolation=cv2.INTER_CUBIC)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dist = np.sqrt(((xx - w * 0.48) / (w * 0.65)) ** 2 + ((yy - h * 0.5) / (h * 0.65)) ** 2)
    field = 0.58 * dist + 0.42 * noise
    return (field - field.min()) / (field.max() - field.min() + 1e-6)


def _read_frames_range(mp4: Path, start_s: float, n_frames: int) -> List[np.ndarray]:
    cap = cv2.VideoCapture(str(mp4))
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, start_s * 1000.0))
    frames = []
    while len(frames) < n_frames:
        ok, fr = cap.read()
        if not ok:
            break
        frames.append(fr)
    cap.release()
    return frames


def concat_clips_cinema_transitions(clips_with_modes: List[Tuple[Path, str]], out_mp4: Path, draft: bool = False) -> List[float]:
    if len(clips_with_modes) == 1:
        run_cmd(["ffmpeg", "-y", "-nostdin", "-i", str(clips_with_modes[0][0]), "-c", "copy", str(out_mp4)])
        return [0.0]

    w, h = (1280, 720) if draft else (W, H)
    durs = [probe_duration(p) for p, _ in clips_with_modes]
    starts = [0.0]
    parts = []
    tmp_dir = out_mp4.parent / f"_tr_{out_mp4.stem}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    preset = "veryfast" if draft else "superfast"
    crf = "20" if draft else "15"

    for i, (clip_p, mode) in enumerate(clips_with_modes):
        prev_fade = 0.0
        if i > 0:
            prev_m = clips_with_modes[i - 1][1]
            prev_fade = 1.05 if (prev_m == "ink_bloom" or mode == "ink_bloom") else 0.65
        next_fade = 0.0
        if i < len(clips_with_modes) - 1:
            next_m = clips_with_modes[i + 1][1]
            next_fade = 1.05 if (mode == "ink_bloom" or next_m == "ink_bloom") else 0.65

        body_start = prev_fade
        body_dur = max(0.1, durs[i] - prev_fade - next_fade)
        body_p = tmp_dir / f"b_{i:02d}.mp4"
        run_cmd([
            "ffmpeg", "-y", "-nostdin", "-ss", f"{body_start:.3f}", "-i", str(clip_p),
            "-t", f"{body_dur:.3f}", "-c:v", "libx264", "-preset", preset, "-crf", crf, "-pix_fmt", "yuv420p", str(body_p),
        ])
        parts.append(body_p)

        if i < len(clips_with_modes) - 1:
            is_ink = mode == "ink_bloom" or clips_with_modes[i + 1][1] == "ink_bloom"
            fade_s = 1.05 if is_ink else 0.65
            n_f = max(4, int(round(fade_s * FPS)))
            f_a = _read_frames_range(clip_p, max(0.0, durs[i] - fade_s), n_f)
            f_b = _read_frames_range(clips_with_modes[i + 1][0], 0.0, n_f)
            n_use = min(len(f_a), len(f_b))
            tr_p = tmp_dir / f"t_{i:02d}.mp4"
            mask = _make_ink_mask(h, w, seed=42 + i * 7) if is_ink else None
            tr_cmd = [
                "ffmpeg", "-y", "-nostdin", "-f", "rawvideo", "-vcodec", "rawvideo",
                "-s", f"{w}x{h}", "-pix_fmt", "bgr24", "-r", str(FPS),
                "-i", "-", "-c:v", "libx264", "-preset", preset, "-crf", crf, "-pix_fmt", "yuv420p", str(tr_p),
            ]
            with _rawvideo_ffmpeg_writer(tr_cmd, f"Transition failed at index {i}", timeout=180) as stdin_pipe:
                for k in range(n_use):
                    p = k / max(1, n_use - 1)
                    a_fr = f_a[k].astype(np.float32)
                    b_fr = f_b[k].astype(np.float32)
                    if is_ink and mask is not None:
                        soft = 0.22
                        thr = p * (1.0 + soft) - soft * 0.5
                        al = np.clip((thr - mask) / soft + 0.5, 0.0, 1.0)[:, :, None]
                        out_fr = a_fr * (1.0 - al) + b_fr * al
                    else:
                        out_fr = a_fr * (1.0 - p) + b_fr * p
                    stdin_pipe.write(np.clip(out_fr, 0, 255).astype(np.uint8).tobytes())
            parts.append(tr_p)
            starts.append(starts[-1] + durs[i] - fade_s)

    lst = tmp_dir / "concat.txt"
    lst.write_text("\n".join(f"file '{str(p.resolve()).replace(chr(92), '/')}'" for p in parts), encoding="utf-8")
    run_cmd([
        "ffmpeg", "-y", "-nostdin", "-f", "concat", "-safe", "0", "-i", str(lst),
        "-c:v", "libx264", "-preset", "veryfast" if draft else "medium", "-crf", "21" if draft else "17",
        "-pix_fmt", "yuv420p", str(out_mp4),
    ])
    return starts


def prepare_prebuilt_intro(src_mp4: Path, out_mp4: Path, draft: bool = False, fallback_bgm: Optional[Path] = None):
    w, h = (1280, 720) if draft else (W, H)
    if has_audio_stream(src_mp4):
        run_cmd([
            "ffmpeg", "-y", "-nostdin", "-i", str(src_mp4),
            "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={FPS},format=yuv420p",
            "-af", "aresample=44100,aformat=channel_layouts=stereo,alimiter=limit=0.95",
            "-c:v", "libx264", "-preset", "veryfast" if draft else "medium", "-crf", "21" if draft else "17",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-movflags", "+faststart", str(out_mp4),
        ])
    elif fallback_bgm and fallback_bgm.exists():
        dur = probe_duration(src_mp4)
        run_cmd([
            "ffmpeg", "-y", "-nostdin", "-i", str(src_mp4), "-stream_loop", "-1", "-i", str(fallback_bgm),
            "-t", f"{dur:.3f}",
            "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={FPS},format=yuv420p",
            "-af", f"atrim=0:{dur:.3f},loudnorm=I=-16.0:TP=-2.0:LRA=8,volume=0.35,alimiter=limit=0.95",
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "libx264", "-preset", "veryfast" if draft else "medium", "-crf", "21" if draft else "17",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-movflags", "+faststart", str(out_mp4),
        ])
    else:
        raise RuntimeError(f"Prebuilt intro has no audio stream: {src_mp4}")


def load_scene_timestamps(voice_dirs: List[Path], ep_dir: Path, sid: str, lang: str) -> List[Dict]:
    """v10.0: Reads exact sentence/word timestamps JSON generated at Gate 4 if available (0.00s precision)."""
    for d in [*voice_dirs, ep_dir / "code", ep_dir]:
        for name in (f"{sid}_{lang}_timestamps.json", f"timestamps_{lang}.json", "timestamps.json"):
            p = d / name
            if p.exists():
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and sid in data:
                        return data[sid]
                    if isinstance(data, list):
                        return data
                except Exception:
                    pass
    return []


def find_keyword_in_timestamps(ts_list: List[Dict], keyword: str, lead_in: float) -> Optional[float]:
    kw = keyword.strip().lower()
    if not kw or not ts_list:
        return None
    for item in ts_list:
        txt = str(item.get("text", item.get("word", ""))).lower()
        if kw in txt:
            return lead_in + float(item.get("start", item.get("start_s", 0.0)))
    return None


def apply_chapter_title_overlay(v_scene: Path, chapter_text: str, out_mp4: Path, draft: bool = False) -> Path:
    """Render minimalist BBC Horizon lower-left serif chapter chyron over opening seconds."""
    text = (chapter_text or "").strip()
    if not text:
        return v_scene
    w, h = (1280, 720) if draft else (W, H)
    bar = 36 if draft else BAR
    actual_dur = probe_duration(v_scene)
    if actual_dur < 2.2:
        return v_scene

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    fs = 26 if draft else 38
    fp_ch = find_font(bold=False)
    font = ImageFont.truetype(fp_ch, fs) if fp_ch else ImageFont.load_default()
    x0 = 56 if draft else 84
    y_text = h - bar - (74 if draft else 108)
    y_rule = y_text - (12 if draft else 16)
    rule_w = 120 if draft else 180

    # Thin gold accent rule + soft drop shadow + warm parchment-white serif text
    draw.rectangle([x0, y_rule, x0 + rule_w, y_rule + (2 if draft else 3)], fill=(229, 185, 76, 230))
    draw.text((x0 + 2, y_text + 2), text, font=font, fill=(8, 10, 14, 190))
    draw.text((x0, y_text), text, font=font, fill=(246, 241, 228, 242))

    png_p = out_mp4.with_suffix(".chapter.png")
    img.save(png_p)

    fade_in_st = 0.5
    fade_out_st = max(1.4, min(3.9, actual_dur - 0.9))
    fc = (
        f"[1:v]format=rgba,loop=-1:size=1:start=0,trim=duration={actual_dur:.3f},setpts=PTS-STARTPTS,"
        f"fade=t=in:st={fade_in_st:.2f}:d=0.6:alpha=1,"
        f"fade=t=out:st={fade_out_st:.2f}:d=0.7:alpha=1[ch];"
        f"[0:v][ch]overlay=0:0:shortest=1,format=yuv420p[vout]"
    )
    run_cmd([
        "ffmpeg", "-y", "-nostdin", "-i", str(v_scene), "-i", str(png_p),
        "-filter_complex", fc, "-map", "[vout]",
        "-c:v", "libx264", "-preset", "veryfast" if draft else "medium",
        "-crf", "21" if draft else "17", "-pix_fmt", "yuv420p", str(out_mp4),
    ])
    return out_mp4


def build_scene_audio(
    voice_mp3: Path, bgm_mp3: Path, total_dur: float, lead_in: float, bgm_vol: float, out_m4a: Path,
    foley_mp3: Optional[Path] = None, sfx_events: Optional[List[Tuple]] = None,
    bgm_drop_t: Optional[float] = None, foley_lufs: float = -25.0,
    bgm_swell: Optional[Dict[str, float]] = None,
):
    """v13.1 Mastering: BBC Horizon Voice (-16 LUFS), BGM 2.5kHz Pocket + Sidechain, Optional Swell, Sub-Drop, Soft Foley."""
    cmd = ["ffmpeg", "-y", "-nostdin", "-i", str(voice_mp3), "-stream_loop", "-1", "-i", str(bgm_mp3)]

    bgm_chain = (
        f"[1:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,"
        f"equalizer=f=2500:t=q:w=1.2:g=-2.5,"
        f"acompressor=threshold=-20dB:ratio=2.2:attack=40:release=350,"
        f"loudnorm=I=-16.0:TP=-2.0:LRA=8,aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
        f"volume={bgm_vol:.3f},afade=t=in:st=0:d=1.4,afade=t=out:st={max(0.1, total_dur - 1.6):.3f}:d=1.6"
    )
    use_drop = bgm_drop_t is not None and 2.0 < bgm_drop_t < total_dur - 2.5
    if use_drop:
        d_start = max(1.2, bgm_drop_t - 0.18)
        d_end = min(total_dur - 1.5, d_start + 2.2)
        r_end = min(total_dur - 0.8, d_end + 0.9)
        d_ramp = min(d_end - 0.1, d_start + 0.18)
        vol_expr = (
            f"if(between(t,{d_start:.2f},{d_ramp:.2f}),1.0-0.94*(t-{d_start:.2f})/{max(0.05, d_ramp - d_start):.2f},"
            f"if(between(t,{d_ramp:.2f},{d_end:.2f}),0.06,"
            f"if(between(t,{d_end:.2f},{r_end:.2f}),0.06+0.94*(t-{d_end:.2f})/{max(0.1, r_end - d_end):.2f},1.0)))"
        )
        bgm_chain += f",volume='{vol_expr}':eval=frame"
    bgm_chain += "[bgm_base];"

    voice_base = (
        f"[0:a]highpass=f=65,equalizer=f=180:t=q:w=1.2:g=1.5,equalizer=f=3200:t=q:w=1.4:g=1.8,"
        f"acompressor=threshold=-18dB:ratio=2.4:attack=15:release=180:makeup=1.0,"
        f"loudnorm=I=-16.0:TP=-1.5:LRA=7,aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo"
    )
    if lead_in > 0.005:
        voice_chain = (
            f"{voice_base}[v_raw];"
            f"anullsrc=r=44100:cl=stereo:d={lead_in:.3f}[v_sil];"
            f"[v_sil][v_raw]concat=n=2:v=0:a=1,apad=pad_dur=20,atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,asplit=2[v_main][v_sc];"
        )
    else:
        voice_chain = f"{voice_base},apad=pad_dur=20,atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,asplit=2[v_main][v_sc];"

    fc_parts = [
        voice_chain,
        bgm_chain,
        f"[bgm_base][v_sc]sidechaincompress=threshold=0.03:ratio=2.8:attack=150:release=850:makeup=1.0[bgm_duck];",
    ]
    bgm_out_label = "[bgm_duck]"
    if isinstance(bgm_swell, dict):
        sw_start = float(bgm_swell.get("start_s", -1.0))
        sw_peak = float(bgm_swell.get("peak_s", sw_start + 1.5))
        sw_hold_end = float(bgm_swell.get("hold_end_s", sw_peak + 1.5))
        sw_end = float(bgm_swell.get("end_s", sw_hold_end + 2.0))
        sw_gain = max(1.0, min(2.8, float(bgm_swell.get("gain", 1.85))))
        if 0.0 <= sw_start < sw_peak <= sw_hold_end < sw_end <= total_dur and sw_gain > 1.01:
            delta = sw_gain - 1.0
            r_up = max(0.05, sw_peak - sw_start)
            r_dn = max(0.05, sw_end - sw_hold_end)
            sw_expr = (
                f"if(between(t,{sw_start:.2f},{sw_peak:.2f}),1.0+{delta:.3f}*(t-{sw_start:.2f})/{r_up:.3f},"
                f"if(between(t,{sw_peak:.2f},{sw_hold_end:.2f}),{sw_gain:.3f},"
                f"if(between(t,{sw_hold_end:.2f},{sw_end:.2f}),{sw_gain:.3f}-{delta:.3f}*(t-{sw_hold_end:.2f})/{r_dn:.3f},1.0)))"
            )
            fc_parts.append(f"[bgm_duck]volume='{sw_expr}':eval=frame[bgm_swell];")
            bgm_out_label = "[bgm_swell]"
    mix_labels = ["[v_main]", bgm_out_label]
    next_idx = 2

    if foley_mp3 and foley_mp3.exists():
        cmd += ["-stream_loop", "-1", "-i", str(foley_mp3)]
        fc_parts.append(
            f"[{next_idx}:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,loudnorm=I={foley_lufs:.1f}:TP=-4.0:LRA=6,"
            f"aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"afade=t=in:st=0:d=1.8,afade=t=out:st={max(0.1, total_dur - 1.8):.3f}:d=1.8[foley_bed];"
        )
        mix_labels.append("[foley_bed]")
        next_idx += 1

    if use_drop:
        sub_t = max(0.0, bgm_drop_t - 0.1)
        sub_base = (
            f"sine=frequency=48:sample_rate=44100:duration=2.3,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"afade=t=in:st=0:d=0.35,afade=t=out:st=1.4:d=0.9,volume=-24dB"
        )
        if sub_t > 0.005:
            fc_parts.append(
                f"{sub_base}[sub_raw];anullsrc=r=44100:cl=stereo:d={sub_t:.3f}[sub_sil];"
                f"[sub_sil][sub_raw]concat=n=2:v=0:a=1,apad=pad_dur={total_dur:.2f},atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[sub_drop];"
            )
        else:
            fc_parts.append(f"{sub_base},apad=pad_dur={total_dur:.2f},atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[sub_drop];")
        mix_labels.append("[sub_drop]")

    if sfx_events:
        for ei, ev in enumerate(sfx_events):
            sfx_p, start_s, vol_db, dur_s = ev[0], ev[1], ev[2], ev[3]
            trim_t0 = float(ev[4]) if len(ev) > 4 else 0.0
            if start_s < 0.0 or start_s >= total_dur - 0.3:
                continue
            cmd += ["-i", str(sfx_p)]
            fade_out_st = max(0.2, dur_s - 0.55)
            sfx_base = (
                f"[{next_idx}:a]atrim=start={trim_t0:.3f}:duration={dur_s:.3f},asetpts=PTS-STARTPTS,"
                f"loudnorm=I=-16.0:TP=-2.0:LRA=8,aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                f"afade=t=in:st=0:d=0.08,afade=t=out:st={fade_out_st:.3f}:d=0.50,"
                f"volume={vol_db:.1f}dB"
            )
            if start_s > 0.005:
                fc_parts.append(
                    f"{sfx_base}[sfx_{ei}_raw];anullsrc=r=44100:cl=stereo:d={start_s:.3f}[sfx_{ei}_sil];"
                    f"[sfx_{ei}_sil][sfx_{ei}_raw]concat=n=2:v=0:a=1,apad=pad_dur={total_dur:.2f},atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[sfx_{ei}];"
                )
            else:
                fc_parts.append(f"{sfx_base},apad=pad_dur={total_dur:.2f},atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[sfx_{ei}];")
            mix_labels.append(f"[sfx_{ei}]")
            next_idx += 1

    fc_parts.append(f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0,alimiter=limit=0.95[aout]")
    cmd += ["-filter_complex", "".join(fc_parts), "-map", "[aout]", "-ar", "44100", "-ac", "2", "-c:a", "aac", "-b:a", "192k", str(out_m4a)]
    run_cmd(cmd)


def allocate_beats_whisper_and_pause(
    beats: list, asset_dirs: List[Path], total_dur: float, lang: str, words: List[Dict], pauses: List[float],
    ts_list: Optional[List[Dict]] = None, lead_in: float = 0.0,
):
    """v10.3 Exact Timeline-Lock + Zero-loop beat allocation with keyword/pause snapping (0.00s drift)."""
    resolved_check = []
    has_explicit_starts = any(
        (b.get(f"start_s_{lang}") is not None or b.get("start_s") is not None)
        for b in beats[1:]
    )
    if has_explicit_starts and len(beats) > 1:
        for b in beats:
            btype = b.get("type", "video")
            if btype in ("kinetic_quote", "split_timeline"):
                resolved_check.append((b, None))
            else:
                fname = b.get(f"file_{lang}") or b.get("file", "")
                p = resolve_file(asset_dirs, fname)
                if not p:
                    raise FileNotFoundError(f"Missing beat asset: {fname}")
                resolved_check.append((b, p))
        trans_durs = [
            1.05 if (beats[i].get("transition") == "ink_bloom" or beats[i + 1].get("transition") == "ink_bloom") else 0.65
            for i in range(len(beats) - 1)
        ]
        display_total = max(5.0, total_dur - sum(trans_durs))
        starts = [0.0]
        for i in range(1, len(beats)):
            sv = beats[i].get(f"start_s_{lang}", beats[i].get("start_s"))
            if sv is not None:
                t_val = float(sv)
            else:
                # Linearly interpolate between previous start and next explicit start (or display_total)
                nxt_i, nxt_t = len(beats), display_total
                for j in range(i + 1, len(beats)):
                    jv = beats[j].get(f"start_s_{lang}", beats[j].get("start_s"))
                    if jv is not None:
                        nxt_i, nxt_t = j, float(jv)
                        break
                t_val = starts[-1] + (nxt_t - starts[-1]) / max(1, nxt_i - (i - 1))
            t_val = max(starts[-1] + 2.0, min(display_total - 2.0 * (len(beats) - i), t_val))
            starts.append(t_val)
        starts.append(display_total)
        plan_locked = []
        for i, (b, p) in enumerate(resolved_check):
            span = max(1.8, starts[i + 1] - starts[i])
            out_td = trans_durs[i] if i < len(trans_durs) else 0.0
            plan_locked.append((b, p, span + out_td))
        return plan_locked
    """Zero-loop beat allocation with keyword + natural breath-pause cut snapping (BBC Horizon rhythm)."""
    resolved = []
    for b in beats:
        btype = b.get("type", "video")
        if btype in ("kinetic_quote", "split_timeline"):
            resolved.append((b, None, 0.0))
            continue
        fname = b.get(f"file_{lang}") or b.get("file", "")
        p = resolve_file(asset_dirs, fname)
        if not p:
            raise FileNotFoundError(f"Missing beat asset: {fname}")
        nat = max(1.0, probe_duration(p) - 0.15) if btype == "video" else 0.0
        resolved.append((b, p, nat))
    if not resolved:
        return []

    w_sum = sum(float(b.get("weight", 1.0)) for b, _, _ in resolved)
    allocs = [total_dur * (float(b.get("weight", 1.0)) / w_sum) for b, _, _ in resolved]
    for _ in range(5):
        surplus = 0.0
        elastic_idx = []
        for i, (b, p, nat) in enumerate(resolved):
            if b.get("type", "video") == "video":
                if allocs[i] > nat:
                    surplus += (allocs[i] - nat)
                    allocs[i] = nat
                elif allocs[i] < nat - 0.5:
                    elastic_idx.append(i)
            else:
                md_cap = b.get("max_dur_s")
                if md_cap is not None and allocs[i] > float(md_cap):
                    surplus += (allocs[i] - float(md_cap))
                    allocs[i] = float(md_cap)
                elif md_cap is None or allocs[i] < float(md_cap) - 0.5:
                    elastic_idx.append(i)
        if surplus <= 0.05 or not elastic_idx:
            break
        add = surplus / len(elastic_idx)
        for i in elastic_idx:
            allocs[i] += add

    if len(allocs) > 1:
        cuts = []
        acc = 0.0
        for d in allocs[:-1]:
            acc += d
            cuts.append(acc)

        for i in range(len(cuts)):
            prev_cut = cuts[i - 1] if i > 0 else 0.0
            next_cut = cuts[i + 1] if i + 1 < len(cuts) else total_dur
            b_prev, _, nat_prev = resolved[i]
            b_curr, _, nat_curr = resolved[i + 1]

            min_cut = prev_cut + 2.0
            if b_curr.get("type", "video") == "video" and nat_curr > 0:
                min_cut = max(min_cut, next_cut - nat_curr)
            max_cut = next_cut - 2.0
            if b_prev.get("type", "video") == "video" and nat_prev > 0:
                max_cut = min(max_cut, prev_cut + nat_prev)

            if max_cut <= min_cut + 0.05:
                continue

            target_t = None
            kw = (b_curr.get(f"trigger_keyword_{lang}") or b_curr.get("trigger_keyword") or "").strip()
            if kw:
                if ts_list:
                    target_t = find_keyword_in_timestamps(ts_list, kw, lead_in)
                if target_t is None and wa and words:
                    target_t = wa.find_keyword_timestamp(words, kw, cuts[i], max_window_s=24.0)
                if target_t is not None:
                    target_t = float(target_t) - 0.35  # v10.2 cinematic visual lead-in
            if target_t is None and pauses:
                near = [pt for pt in pauses if abs(pt - cuts[i]) <= 3.0 and min_cut <= pt <= max_cut]
                if near:
                    target_t = min(near, key=lambda pt: abs(pt - cuts[i]))
            if target_t is not None:
                cuts[i] = max(min_cut, min(max_cut, float(target_t)))

        allocs = [cuts[0]] + [cuts[i] - cuts[i - 1] for i in range(1, len(cuts))] + [total_dur - cuts[-1]]

    return [(b, p, max(1.5, d)) for (b, p, _), d in zip(resolved, allocs)]


def _build_short_hook_png(
    sw: int,
    sh: int,
    hook_text: str,
    lang: str,
    out_png: Path,
    draft: bool = False,
) -> Path:
    im = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im, "RGBA")
    fp_b = find_font(bold=True) or find_font(bold=False)
    kicker_fs = 18 if draft else 26
    font_k = ImageFont.truetype(fp_b, kicker_fs) if fp_b else ImageFont.load_default()

    pad_x = int(sw * 0.055)
    max_text_w = sw - 2 * pad_x - 36
    fs = 34 if draft else 50
    min_fs = 24 if draft else 34
    font_h = ImageFont.truetype(fp_b, fs) if fp_b else ImageFont.load_default()
    lines = _wrap_text(dr, (hook_text or "TLabtool Science").strip(), font_h, max_text_w)
    while len(lines) > 2 and fs > min_fs:
        fs -= 3
        font_h = ImageFont.truetype(fp_b, fs) if fp_b else ImageFont.load_default()
        lines = _wrap_text(dr, (hook_text or "TLabtool Science").strip(), font_h, max_text_w)
    if len(lines) > 2:
        lines = lines[:2]
        lines[-1] = lines[-1].rstrip(" .,-—") + "..."

    kicker = "TLABTOOL KHOA HỌC" if lang.lower() == "vi" else "TLABTOOL SCIENCE"
    line_h = int(fs * 1.24)
    block_h = kicker_fs + 14 + len(lines) * line_h + 36
    box_x0 = int(sw * 0.04)
    box_x1 = sw - box_x0
    box_y0 = int(sh * 0.115)
    box_y1 = box_y0 + block_h

    # Zero-Gold-Border Law: translucent obsidian glass bar with zero gold rectangle border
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


def render_vertical_short(
    scene_mp4: Path,
    start_s: float,
    dur_s: float,
    hook_text: str,
    out_mp4: Path,
    draft: bool = False,
    lang: str = "EN",
):
    sw, sh = (DRAFT_SHORT_WIDTH, DRAFT_SHORT_HEIGHT) if draft else (SHORT_WIDTH, SHORT_HEIGHT)
    max_dur = float(os.environ.get("TLABTOOL_SHORT_MAX_DUR_S", str(SHORT_DEFAULT_MAX_DUR_S)))
    dur_s = max(SHORT_MIN_DUR_S, min(float(dur_s), max_dur))
    tf_h = out_mp4.with_suffix(".hook.txt")
    tf_h.write_text(hook_text, encoding="utf-8")
    overlay_png = out_mp4.with_suffix(".overlay.png")
    _build_short_hook_png(sw, sh, hook_text, lang, overlay_png, draft=draft)
    fade_out_st = max(0.5, dur_s - 0.65)
    fc = (
        f"[0:v]split=2[bg][fg];"
        f"[bg]scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},gblur=sigma=30,eq=brightness=-0.22[bg_blur];"
        f"[fg]scale={sw}:-2[fg_fit];"
        f"[bg_blur][fg_fit]overlay=(W-w)/2:(H-h)/2[base];"
        f"[base][1:v]overlay=0:0:shortest=1,"
        f"fade=t=in:st=0:d=0.45,fade=t=out:st={fade_out_st:.2f}:d=0.65,fps={FPS},format=yuv420p[vout]"
    )
    try:
        run_cmd([
            "ffmpeg", "-y", "-nostdin", "-ss", f"{start_s:.2f}", "-t", f"{dur_s:.2f}", "-i", str(scene_mp4),
            "-loop", "1", "-t", f"{dur_s:.2f}", "-i", str(overlay_png),
            "-filter_complex", fc,
            "-map", "[vout]", "-map", "0:a:0",
            "-af", f"loudnorm=I={VOICE_LUFS:.1f}:TP=-1.5:LRA=7,afade=t=in:st=0:d=0.35,afade=t=out:st={fade_out_st:.2f}:d=0.65",
            "-c:v", "libx264", "-preset", "veryfast" if draft else "medium", "-crf", "18" if not draft else "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-shortest", "-movflags", "+faststart", str(out_mp4),
        ])
    finally:
        overlay_png.unlink(missing_ok=True)


def scene_has_lang_specific_visuals(sc: dict) -> bool:
    for b in sc.get("visual_beats") or []:
        if b.get("file_en") or b.get("file_vi") or b.get("quote_vi") or b.get("title_vi") or b.get("card_title_vi") or b.get("card_lines_vi"):
            return True
        if b.get("start_s_en") is not None and b.get("start_s_vi") is not None:
            if abs(float(b["start_s_en"]) - float(b["start_s_vi"])) > 0.15:
                return True
        for co in b.get("callouts") or []:
            if co.get("label_vi"):
                return True
        for ev in b.get("events") or []:
            if ev.get("text_vi"):
                return True
    return False


def stitch_acts_with_crossfade(scene_files: List[Path], out_mp4: Path, xfade_s: float = DEFAULT_ACT_XFADE_S, draft: bool = False):
    """v10.0 Synchronized Act-to-Act Crossfade (video + audio, 0% drift)."""
    for p in scene_files:
        if not has_audio_stream(p):
            raise RuntimeError(f"Concat input missing audio stream: {p.name}")
    if len(scene_files) == 1 or xfade_s <= 0.05:
        lst = out_mp4.parent / f"_concat_{out_mp4.stem}.txt"
        lst.write_text("\n".join(f"file '{str(p.resolve()).replace(chr(92), '/')}'" for p in scene_files), encoding="utf-8")
        run_cmd([
            "ffmpeg", "-y", "-nostdin", "-f", "concat", "-safe", "0", "-i", str(lst),
            "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            "-movflags", "+faststart", str(out_mp4),
        ])
        return

    durs = [probe_duration(p) for p in scene_files]
    cmd = ["ffmpeg", "-y", "-nostdin"]
    for p in scene_files:
        cmd += ["-i", str(p)]
    fc = []
    for i in range(len(scene_files)):
        fc.append(f"[{i}:v]fps={FPS},format=yuv420p,settb=AVTB,setpts=PTS-STARTPTS[v{i}];")
        fc.append(f"[{i}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS[a{i}];")

    cur_v, cur_a = "[v0]", "[a0]"
    acc_v = durs[0]
    for i in range(1, len(scene_files)):
        off_v = max(0.1, acc_v - xfade_s)
        nxt_v = f"[vx{i}]" if i < len(scene_files) - 1 else "[vout]"
        nxt_a = f"[ax{i}]" if i < len(scene_files) - 1 else "[aout]"
        fc.append(f"{cur_v}[v{i}]xfade=transition=fade:duration={xfade_s:.2f}:offset={off_v:.3f}{nxt_v};")
        fc.append(f"{cur_a}[a{i}]acrossfade=d={xfade_s:.2f}:c1=tri:c2=tri{nxt_a};")
        cur_v, cur_a = nxt_v, nxt_a
        acc_v = off_v + durs[i]

    run_cmd([
        *cmd, "-filter_complex", "".join(fc).rstrip(";"),
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast" if draft else "medium", "-crf", "21" if draft else "17", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-movflags", "+faststart", str(out_mp4),
    ], timeout=3600)


def render_language_scene(
    sc, lang: str, voice_p: Path, bgm_p: Path, foley_p: Optional[Path], lut_p: Optional[Path],
    asset_dirs: List[Path], sfx_dirs: List[Path], voice_dirs: List[Path], ep_dir: Path,
    cache_dir: Path, enable_whisper: bool, draft: bool,
    reuse_video: Optional[Tuple[Path, List[float], list]] = None,
    show_chapter_titles: bool = True,
    target_voice_dur: Optional[float] = None,
):
    sid = sc["id"]
    lead_in = float(sc.get("lead_in_s", 1.2))
    breathe = float(sc.get("breathe_s", 2.0))
    beats_cfg = sc.get("visual_beats") or []
    trans_pad = sum(
        1.05 if (beats_cfg[i].get("transition") == "ink_bloom" or beats_cfg[i + 1].get("transition") == "ink_bloom") else 0.65
        for i in range(max(0, len(beats_cfg) - 1))
    )
    voice_dur = probe_duration(voice_p)
    effective_voice_dur = max(voice_dur, float(target_voice_dur)) if target_voice_dur is not None else voice_dur
    total_dur = effective_voice_dur + lead_in + breathe + trans_pad

    words, segments = ([], [])
    pauses = wa.detect_pauses_ffmpeg(voice_p, lead_in) if wa else []
    if enable_whisper and wa:
        words, segments = wa.extract_word_timestamps(voice_p, lang=lang, lead_in=lead_in)

    # Exact timestamp resolution for Oppenheimer Hard-Mute
    ts_list = load_scene_timestamps(voice_dirs, ep_dir, sid, lang)
    bgm_drop_t = sc.get(f"bgm_drop_s_{lang}", sc.get("bgm_drop_s"))
    if bgm_drop_t is not None:
        bgm_drop_t = float(bgm_drop_t)
    else:
        drop_kw = sc.get(f"bgm_drop_{lang}", "").strip()
        if drop_kw:
            bgm_drop_t = find_keyword_in_timestamps(ts_list, drop_kw, lead_in)
            if bgm_drop_t is None and wa and words:
                bgm_drop_t = wa.find_keyword_timestamp(words, drop_kw, lead_in + voice_dur * 0.5, max_window_s=voice_dur)
            if bgm_drop_t is None and sc.get("bgm_drop_fallback", False):
                bgm_drop_t = lead_in + voice_dur * 0.62

    doc_highlight_indices = []
    if reuse_video is not None:
        v_scene, beat_starts, plan = reuse_video
        for bi, (beat, asset_p, _) in enumerate(plan):
            if beat.get("type") == "video" and asset_p and (beat.get("doc_macro") or ("_doc_" in asset_p.name.lower() and "highlight" in asset_p.name.lower())):
                doc_highlight_indices.append(bi)
    else:
        plan = allocate_beats_whisper_and_pause(beats_cfg, asset_dirs, total_dur, lang, words, pauses, ts_list=ts_list, lead_in=lead_in)
        clips_with_modes = []
        for bi, (beat, asset_p, b_dur) in enumerate(plan):
            b_out = cache_dir / f"{sid}_{lang}_beat_{bi:02d}.mp4"
            btype = beat.get("type", "video")
            if btype == "kinetic_quote":
                render_kinetic_quote_clip(beat, lang, b_dur, b_out, draft=draft, bg_img_path=resolve_file(asset_dirs, beat.get("bg_image", "")))
            elif btype == "split_timeline":
                render_split_timeline_clip(beat, lang, b_dur, b_out, draft=draft, bg_img_path=resolve_file(asset_dirs, beat.get("bg_image", "")))
            elif btype == "archival_callout":
                render_archival_callout_clip(asset_p, beat, lang, b_dur, b_out, draft=draft)
            elif btype == "video":
                is_doc_macro = bool(beat.get("doc_macro", False)) or (
                    asset_p is not None and "_doc_" in asset_p.name.lower() and "highlight" in asset_p.name.lower() and beat.get("doc_macro", True)
                )
                if is_doc_macro:
                    render_macro_lightbox_doc_highlight(
                        asset_p, b_dur, b_out,
                        focus_x=float(beat.get("focus_x", 0.50)),
                        focus_y=float(beat.get("focus_y", 0.50)),
                        max_zoom=float(beat.get("max_zoom", 1.20)),
                        credit=beat.get("credit", ""),
                        draft=draft,
                    )
                    doc_highlight_indices.append(bi)
                else:
                    make_video_clip_no_loop(
                        asset_p, b_dur, b_out,
                        grade=beat.get("grade", ""),
                        lut_path=lut_p,
                        credit=beat.get("credit", ""),
                        draft=draft,
                        skip_lut=bool(beat.get("skip_lut", False)),
                        trim_start_s=float(beat.get("trim_start_s", 0.0)),
                        film_grain=bool(beat.get("film_grain", True)),
                        max_slow=beat.get("max_slow"),
                    )
            else:
                bg_p = resolve_file(asset_dirs, beat.get("backdrop_video", ""))
                is_port = bool(beat.get("is_portrait", False)) or (btype == "portrait_25d")
                make_living_plate_clip(
                    asset_p, b_dur, b_out, backdrop_vid=bg_p,
                    is_portrait=is_port, grade=beat.get("grade", ""),
                    credit=beat.get("credit", ""), draft=draft,
                    camera_style=beat.get("camera_style", "parallax_push"),
                    beat=beat, lang=lang,
                )
            clips_with_modes.append((b_out, beat.get("transition", "dissolve")))

        v_scene = cache_dir / f"{sid}_{lang}_video.mp4"
        beat_starts = concat_clips_cinema_transitions(clips_with_modes, v_scene, draft=draft)

    actual_dur = probe_duration(v_scene)
    min_req_dur = effective_voice_dur + lead_in + breathe
    if actual_dur < min_req_dur - 0.08:
        pad_s = (min_req_dur - actual_dur) + 0.12
        v_padded = cache_dir / f"{sid}_{lang}_video_padded.mp4"
        run_cmd([
            "ffmpeg", "-y", "-nostdin", "-i", str(v_scene),
            "-vf", f"tpad=stop_mode=clone:stop_duration={pad_s:.3f},fps={FPS},format=yuv420p",
            "-t", f"{min_req_dur + 0.05:.3f}",
            "-c:v", "libx264", "-preset", "veryfast" if draft else "medium", "-crf", "21" if draft else "17",
            str(v_padded),
        ])
        v_scene = v_padded
        actual_dur = probe_duration(v_scene)
        print(f"🛡️ [v10.6 Guard] Extended {sid}_{lang} video by +{pad_s:.2f}s to {actual_dur:.2f}s (>= voice+lead+breathe {min_req_dur:.2f}s)")
    sfx_events = []
    quill_p = resolve_file(sfx_dirs, "foley_paper_quill.mp3")
    for bi, ((beat, _, b_dur), b_start) in enumerate(zip(plan, beat_starts)):
        for cue in beat.get("sfx_cues", []):
            sp = resolve_file(sfx_dirs, cue["file"])
            if sp:
                sfx_events.append((
                    sp,
                    b_start + float(cue.get("offset_s", 0.0)),
                    float(cue.get("vol_db", -9.0)),
                    float(cue.get("dur_s", 3.5)),
                    float(cue.get("trim_start_s", 0.0)),
                ))
        if bi in doc_highlight_indices and quill_p and beat.get("auto_quill_sfx", True):
            if b_dur >= 4.0:
                sfx_events.append((quill_p, b_start + 0.8, -7.5, min(4.5, max(2.2, b_dur - 1.5)), 2.2))

    a_scene = cache_dir / f"{sid}_{lang}_audio.m4a"
    bgm_swell = sc.get(f"bgm_swell_{lang}") or sc.get("bgm_swell")
    build_scene_audio(
        voice_p, bgm_p, actual_dur, lead_in, float(sc.get("bgm_vol", 0.30)), a_scene,
        foley_mp3=foley_p, sfx_events=sfx_events, bgm_drop_t=bgm_drop_t,
        foley_lufs=float(sc.get("foley_lufs", -25.0)),
        bgm_swell=bgm_swell,
    )

    v_mux = v_scene
    chapter_txt = (sc.get(f"chapter_{lang}") or "").strip()
    if show_chapter_titles and sc.get("show_chapter_title", True) and chapter_txt:
        v_mux = apply_chapter_title_overlay(
            v_scene, chapter_txt, cache_dir / f"{sid}_{lang}_video_ch.mp4", draft=draft,
        )

    out_mp4 = cache_dir / f"{sid}_full_{lang}.mp4"
    run_cmd(["ffmpeg", "-y", "-nostdin", "-i", str(v_mux), "-i", str(a_scene), "-c:v", "copy", "-c:a", "copy", "-shortest", str(out_mp4)])
    return out_mp4, segments, (v_scene, beat_starts, plan)


def _pad_mp4_to_duration(src_mp4: Path, target_d: float, out_mp4: Path, draft: bool) -> Path:
    """Pad a shorter rendered MP4 to target_d via last-frame freeze + apad so EN/VI stay duration-locked."""
    cur_d = probe_duration(src_mp4)
    pad_s = max(0.05, target_d - cur_d)
    run_cmd([
        "ffmpeg", "-y", "-nostdin", "-i", str(src_mp4),
        "-vf", f"tpad=stop_mode=clone:stop_duration={pad_s:.3f},fps={FPS},format=yuv420p",
        "-af", f"apad=pad_dur={pad_s + 1.0:.3f},atrim=0:{target_d:.3f}",
        "-t", f"{target_d:.3f}",
        "-c:v", "libx264", "-preset", "veryfast" if draft else "medium", "-crf", "21" if draft else "17",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-movflags", "+faststart", str(out_mp4),
    ])
    return out_mp4


def main(argv: Optional[List[str]] = None):
    _configure_stdio()
    ap = argparse.ArgumentParser(description=f"TLabtool Cinema Factory v{FACTORY_VERSION} Renderer")
    ap.add_argument("--episode_dir", "--episode-dir", dest="episode_dir", default=".")
    ap.add_argument("--share_core_dir", "--shared_core_dir", "--share-core-dir", dest="share_core_dir", default="")
    ap.add_argument("--langs", default="")
    ap.add_argument("--shorts_langs", default="")
    ap.add_argument("--draft", action="store_true")
    args, _ = ap.parse_known_args(argv)

    raw_langs = (args.langs or os.environ.get("TLABTOOL_LANGS") or "en,vi").lower()
    lang_set = {tok.strip() for tok in raw_langs.split(",") if tok.strip() in ("en", "vi")}
    if not lang_set:
        lang_set = {"en", "vi"}
    render_en = "en" in lang_set
    render_vi = "vi" in lang_set

    raw_s_langs = args.shorts_langs if args.shorts_langs else os.environ.get("TLABTOOL_SHORTS_LANGS", ",".join(sorted(lang_set)))
    shorts_lang_set = {tok.strip() for tok in raw_s_langs.lower().split(",") if tok.strip() in ("en", "vi")}
    shorts_en = "en" in shorts_lang_set
    shorts_vi = "vi" in shorts_lang_set
    auto_shorts_count = int(os.environ.get("TLABTOOL_AUTO_SHORTS_COUNT", "3") or "0")
    max_short_dur_s = float(os.environ.get("TLABTOOL_SHORT_MAX_DUR_S", str(SHORT_DEFAULT_MAX_DUR_S)) or SHORT_DEFAULT_MAX_DUR_S)

    ep_dir = Path(args.episode_dir).resolve()
    if args.share_core_dir:
        share_core = Path(args.share_core_dir).resolve()
    elif (ep_dir.parent / "shared_core").is_dir():
        share_core = (ep_dir.parent / "shared_core").resolve()
    else:
        share_core = (ep_dir.parent / "Share_Core_TLabtool").resolve()

    layout = detect_episode_layout(ep_dir, share_core_dir=share_core)
    manifest = layout.load_config()
    if not manifest:
        raise FileNotFoundError(f"No episode.json or manifest.json found in {ep_dir}")

    asset_dirs = list(layout.asset_dirs)
    bgm_dirs = list(layout.bgm_dirs)
    sfx_dirs = list(layout.sfx_dirs)
    voice_en_dirs = list(layout.voice_en_dirs)
    voice_vi_dirs = list(layout.voice_vi_dirs)

    lut_p = resolve_file(
        list(layout.lut_dirs),
        manifest.get("lut_file") or manifest.get("lut") or DEFAULT_LUT_FILE,
    )
    enable_whisper = bool(manifest.get("enable_whisper_align", True))
    if enable_whisper:
        if wa is None:
            raise ImportError(
                "factory.aligner is required when enable_whisper_align=True, but could not be imported."
            )
        import importlib.util
        if importlib.util.find_spec("faster_whisper") is None:
            raise RuntimeError(
                "faster-whisper is not installed while enable_whisper_align=True! Run `pip install faster-whisper`."
            )
    export_srt = bool(manifest.get("export_srt", True))
    show_chapter_titles = bool(manifest.get("show_chapter_titles", True))
    act_xfade_s = float(manifest.get("act_xfade_s", DEFAULT_ACT_XFADE_S))

    cache_dir = layout.cache_dir
    out_dir = layout.output_dir
    shorts_dir = out_dir / "Shorts"
    for d in (cache_dir, out_dir, shorts_dir):
        d.mkdir(parents=True, exist_ok=True)

    en_scene_mp4s, vi_scene_mp4s = {}, {}
    en_srt_all, vi_srt_all = [], []
    en_offset, vi_offset = 0.0, 0.0

    print(f"🎬 TLABTOOL CINEMA FACTORY v{FACTORY_VERSION} ({layout.layout_version} | langs={','.join(sorted(lang_set))})")
    for sc in manifest["scenes"]:
        sid = sc["id"]
        if sc.get("is_prebuilt_intro"):
            intro_bgm = resolve_file(bgm_dirs, sc["bgm"]) if sc.get("bgm") else None
            if render_en:
                p_en = resolve_file(asset_dirs, sc.get("file_en", ""))
                if not p_en:
                    raise FileNotFoundError(f"Missing approved preview intro EN: {sc.get('file_en')}")
                out_en = cache_dir / f"{sid}_full_en.mp4"
                prepare_prebuilt_intro(p_en, out_en, draft=args.draft, fallback_bgm=intro_bgm)
                en_scene_mp4s[sid] = out_en
            if render_vi:
                p_vi = resolve_file(asset_dirs, sc.get("file_vi", ""))
                if not p_vi:
                    raise FileNotFoundError(f"Missing approved preview intro VI: {sc.get('file_vi')}")
                out_vi = cache_dir / f"{sid}_full_vi.mp4"
                prepare_prebuilt_intro(p_vi, out_vi, draft=args.draft, fallback_bgm=intro_bgm)
                vi_scene_mp4s[sid] = out_vi
            if render_en and render_vi and sid in en_scene_mp4s and sid in vi_scene_mp4s:
                d_en = probe_duration(en_scene_mp4s[sid])
                d_vi = probe_duration(vi_scene_mp4s[sid])
                if abs(d_en - d_vi) > INTRO_SYNC_TOLERANCE_S:
                    target_d = max(d_en, d_vi)
                    if d_vi < target_d - INTRO_SYNC_TOLERANCE_S:
                        vi_scene_mp4s[sid] = _pad_mp4_to_duration(
                            vi_scene_mp4s[sid], target_d, cache_dir / f"{sid}_full_vi_synced.mp4", draft=args.draft
                        )
                        print(f"🛡️ [Zero-Drift Intro Lock] Padded VI intro -> {target_d:.2f}s (matched EN {d_en:.2f}s)")
                    elif d_en < target_d - INTRO_SYNC_TOLERANCE_S:
                        en_scene_mp4s[sid] = _pad_mp4_to_duration(
                            en_scene_mp4s[sid], target_d, cache_dir / f"{sid}_full_en_synced.mp4", draft=args.draft
                        )
                        print(f"🛡️ [Zero-Drift Intro Lock] Padded EN intro -> {target_d:.2f}s (matched VI {d_vi:.2f}s)")
            if render_en and sid in en_scene_mp4s:
                en_offset += max(0.0, probe_duration(en_scene_mp4s[sid]) - act_xfade_s)
            if render_vi and sid in vi_scene_mp4s:
                vi_offset += max(0.0, probe_duration(vi_scene_mp4s[sid]) - act_xfade_s)
            print(f"✅ Approved Intro (-16 LUFS): EN ({en_offset:.1f}s) / VI ({vi_offset:.1f}s)")
            continue

        ve_explicit = sc.get("voice_en") or sc.get("audio_en")
        vv_explicit = sc.get("voice_vi") or sc.get("audio_vi")
        ve = (
            resolve_file(voice_en_dirs, ve_explicit)
            if ve_explicit
            else (resolve_file(voice_en_dirs, f"{sid}_en.mp3") or resolve_file(voice_en_dirs, f"{sid}.mp3"))
        ) if render_en else None
        vv = (
            resolve_file(voice_vi_dirs, vv_explicit)
            if vv_explicit
            else (resolve_file(voice_vi_dirs, f"{sid}_vi.mp3") or resolve_file(voice_vi_dirs, f"{sid}.mp3"))
        ) if render_vi else None
        bgm_p = resolve_file(bgm_dirs, sc["bgm"])
        foley_p = resolve_file(sfx_dirs, sc["ambient_foley"]) if sc.get("ambient_foley") else None
        if not bgm_p or (render_en and not ve) or (render_vi and not vv):
            raise FileNotFoundError(f"Missing voice or BGM for {sid}: ve={ve}, vv={vv}, bgm={bgm_p}")

        slot_voice_dur: Optional[float] = None
        if render_en and render_vi and ve and vv:
            slot_voice_dur = max(probe_duration(ve), probe_duration(vv))

        en_vis = None
        can_reuse = False
        if render_en:
            en_mp4, en_segs, en_vis = render_language_scene(
                sc, "en", ve, bgm_p, foley_p, lut_p, asset_dirs, sfx_dirs, voice_en_dirs, ep_dir, cache_dir, enable_whisper, args.draft,
                show_chapter_titles=show_chapter_titles,
                target_voice_dur=slot_voice_dur,
            )
            en_scene_mp4s[sid] = en_mp4
            for s in en_segs:
                en_srt_all.append({"start": s["start"] + en_offset, "end": s["end"] + en_offset, "text": s["text"]})

        if render_vi:
            can_reuse = (
                render_en
                and (abs(probe_duration(ve) - probe_duration(vv)) < SHARED_VISUAL_DRIFT_MAX_S)
                and (not scene_has_lang_specific_visuals(sc))
            )
            vi_mp4, vi_segs, _ = render_language_scene(
                sc, "vi", vv, bgm_p, foley_p, lut_p, asset_dirs, sfx_dirs, voice_vi_dirs, ep_dir, cache_dir, enable_whisper, args.draft,
                reuse_video=en_vis if can_reuse else None,
                show_chapter_titles=show_chapter_titles,
                target_voice_dur=slot_voice_dur,
            )
            vi_scene_mp4s[sid] = vi_mp4
            for s in vi_segs:
                vi_srt_all.append({"start": s["start"] + vi_offset, "end": s["end"] + vi_offset, "text": s["text"]})

        # Zero-Drift Scene Lock: enforce slot_dur = max(dur_en, dur_vi) so EN & VI never drift > 0.2s
        if render_en and render_vi and sid in en_scene_mp4s and sid in vi_scene_mp4s:
            d_en = probe_duration(en_scene_mp4s[sid])
            d_vi = probe_duration(vi_scene_mp4s[sid])
            if abs(d_en - d_vi) > SCENE_SYNC_TOLERANCE_S:
                slot_dur = max(d_en, d_vi)
                if d_vi < slot_dur - SCENE_SYNC_TOLERANCE_S:
                    vi_scene_mp4s[sid] = _pad_mp4_to_duration(
                        vi_scene_mp4s[sid], slot_dur, cache_dir / f"{sid}_full_vi_locked.mp4", draft=args.draft
                    )
                    print(f"🛡️ [Zero-Drift Scene Lock] {sid}: padded VI {d_vi:.2f}s -> {slot_dur:.2f}s (matched EN {d_en:.2f}s)")
                elif d_en < slot_dur - SCENE_SYNC_TOLERANCE_S:
                    en_scene_mp4s[sid] = _pad_mp4_to_duration(
                        en_scene_mp4s[sid], slot_dur, cache_dir / f"{sid}_full_en_locked.mp4", draft=args.draft
                    )
                    print(f"🛡️ [Zero-Drift Scene Lock] {sid}: padded EN {d_en:.2f}s -> {slot_dur:.2f}s (matched VI {d_vi:.2f}s)")

        if render_en and sid in en_scene_mp4s:
            en_offset += max(0.0, probe_duration(en_scene_mp4s[sid]) - act_xfade_s)
        if render_vi and sid in vi_scene_mp4s:
            vi_offset += max(0.0, probe_duration(vi_scene_mp4s[sid]) - act_xfade_s)
        print(f"✅ Rendered v{FACTORY_VERSION} {sid} (SharedVis1x={can_reuse}, LUT={bool(lut_p)})")

    outro_cfg = manifest.get("outro") or {}
    outro_vid = resolve_file(asset_dirs, outro_cfg.get("video_file", "")) if outro_cfg.get("video_file") else None
    outro_bgm = resolve_file(bgm_dirs, outro_cfg.get("bgm_file", "")) if outro_cfg.get("bgm_file") else None
    outro_ready = None
    if outro_vid and outro_bgm and not manifest.get("is_short_or_trailer"):
        outro_dur = float(outro_cfg.get("duration_s", OUTRO_DEFAULT_DUR_S))
        w, h = (1280, 720) if args.draft else (W, H)
        outro_ready = cache_dir / "universal_outro_24fps_scored.mp4"
        run_cmd([
            "ffmpeg", "-y", "-nostdin", "-i", str(outro_vid), "-stream_loop", "-1", "-i", str(outro_bgm),
            "-t", f"{outro_dur:.3f}",
            "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={FPS},fade=t=in:st=0:d=1.0,fade=t=out:st={max(0.5, outro_dur - 1.5):.2f}:d=1.5,format=yuv420p",
            "-af", f"atrim=0:{outro_dur:.3f},loudnorm=I=-18.0:TP=-1.5:LRA=8,afade=t=in:st=0:d=1.5,afade=t=out:st={max(0.5, outro_dur - 2.5):.2f}:d=2.5",
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "libx264", "-preset", "medium" if not args.draft else "veryfast", "-crf", "17" if not args.draft else "21", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", str(outro_ready),
        ])

    ep_id = manifest.get("episode_id", "TLabtool_Episode")
    ordered_ids = [sc["id"] for sc in manifest["scenes"]]
    build_jobs = []
    if render_en:
        en_list = [en_scene_mp4s[sid] for sid in ordered_ids] + ([outro_ready] if outro_ready else [])
        build_jobs.append(("EN", en_list, f"{ep_id}_Full_EN.mp4"))
    if render_vi:
        vi_list = [vi_scene_mp4s[sid] for sid in ordered_ids] + ([outro_ready] if outro_ready else [])
        build_jobs.append(("VI", vi_list, f"{ep_id}_Full_VI.mp4"))

    for tag, files, out_name in build_jobs:
        out_p = out_dir / out_name
        stitch_acts_with_crossfade(files, out_p, xfade_s=act_xfade_s, draft=args.draft)
        print(f"🎬 BUILT v{FACTORY_VERSION} FULL {tag} (Act Xfade={act_xfade_s}s): {out_p.name} ({probe_duration(out_p) / 60:.1f} min)")

    if render_vi and (out_dir / f"{ep_id}_Full_VI.mp4").exists():
        run_cmd([
            "ffmpeg", "-y", "-nostdin", "-i", str(out_dir / f"{ep_id}_Full_VI.mp4"),
            "-map", "0:a:0", "-vn", "-c:a", "libmp3lame", "-ar", "44100", "-ac", "2", "-b:a", "192k",
            str(out_dir / "Full_Audio_VI.mp3"),
        ])

    if export_srt and wa:
        if render_en and en_srt_all:
            wa.write_srt(en_srt_all, out_dir / f"{ep_id}_EN.srt")
        if render_vi and vi_srt_all:
            wa.write_srt(vi_srt_all, out_dir / f"{ep_id}_VI.srt")

    shorts_cfg = list(manifest.get("shorts") or [])
    if not shorts_cfg and auto_shorts_count > 0 and "trailer" not in ep_id.lower() and "marathon" not in ep_id.lower():
        body_scenes = [sc for sc in manifest["scenes"] if not sc.get("is_prebuilt_intro")]
        if body_scenes:
            n_auto = min(auto_shorts_count, len(body_scenes))
            picks = [body_scenes[int(i * len(body_scenes) / n_auto)] for i in range(n_auto)]
            for idx_s, sc_s in enumerate(picks, start=1):
                shorts_cfg.append({
                    "id": f"Short_{idx_s:02d}_{sc_s['id']}",
                    "scene_id": sc_s["id"],
                    "start_s": 4.0,
                    "duration_s": min(54.0, max_short_dur_s),
                    "hook_en": sc_s.get("chapter_en") or sc_s.get("title_en") or manifest.get("title_en") or ep_id,
                    "hook_vi": sc_s.get("chapter_vi") or sc_s.get("title_vi") or manifest.get("title_vi") or ep_id,
                })

    for sh in shorts_cfg:
        sid = sh["scene_id"]
        lang_pairs = []
        if shorts_en and sid in en_scene_mp4s:
            lang_pairs.append(("EN", en_scene_mp4s[sid], sh.get("hook_en") or ep_id))
        if shorts_vi and sid in vi_scene_mp4s:
            lang_pairs.append(("VI", vi_scene_mp4s[sid], sh.get("hook_vi") or sh.get("hook_en") or ep_id))
        for lang, src, hook in lang_pairs:
            sc_dur = probe_duration(src)
            min_short = min(15.0, max(5.5, sc_dur - 0.5))
            st = min(float(sh.get("start_s", 4.0)), max(0.0, sc_dur - min_short))
            du = min(float(sh.get("duration_s", 54.0)), max_short_dur_s, max(min_short, sc_dur - st - 0.25))
            render_vertical_short(src, st, du, hook, shorts_dir / f"{sh['id']}_{lang}.mp4", draft=args.draft, lang=lang)
        if lang_pairs:
            print(f"📱 BUILT SHORT: {sh['id']} ({'/'.join(lp[0] for lp in lang_pairs)} · ZERO Outro)")

    print(f"🚀 TLABTOOL CINEMA FACTORY v{FACTORY_VERSION} — 100% COMPLETE!")
    return 0


if __name__ == "__main__":
    main()
