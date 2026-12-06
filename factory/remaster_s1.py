#!/usr/bin/env python3
"""
TLabtool Season 1 Universal Cinema Remaster Engine (v9.0 — Cinema Prestige: Multi-Plane 2.5D Parallax + Manuscript Macro + Ink-Bloom + Fail-Fast)
Upgrades Season 1 episodes (Ep 03, 04, 06, 07, ...) to Season 2 & 3 BBC/History prestige standards:
  1. PRE-STAGED STUDIO VOICEOVER SUPPORT (v8.0+):
     If `voice_en_parts` / `voice_vi_parts` are configured in `remaster_config.json`, concatenates
     the pre-staged Studio Orus MP3s from `code/voice_en/` & `code/voice_vi/` (with automatic
     Drive folder-ID fallback!) and locks the entire visual timeline to the new epic narration!
  2. BESPOKE A-ROLL / B-ROLL ANTIQUE MAP + FULL-COVERAGE SHARE_CORE 24FPS B-ROLL:
     Supports local/episode assets (e.g. `ep04_map_aroll_journey.mp4`, `ep04_map_broll_backdrop.mp4`,
     with `skip_lut: true` to preserve museum parchment colors) plus Share_Core 24fps B-roll & 3D loops.
     Preserves 100% of original Live Math / Geometry animations, smoothly time-fitted via `setpts`.
  3. 3D LUT CINEMA GRADE + UNIFIED INK-BLOOM TRANSITIONS + 4-LAYER ORCHESTRAL SOUNDSTAGE + STRICT QA GUARD.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

W, H, FPS = 1920, 1080, 24
BAR = 54
OUTRO_FOLDER_ID = "1ChzRf3cmZ7Nm7wRhH9M6eEtk9Zd7CeSs"
OUTRO_FILE_ID = "11m2z4joPM7eCM97dyR6KQjx2juAj4UT3"

SHARE_CORE_FOLDER_IDS = {
    "00_TLabtool_Cinema_Factory_v7": "1kB7mKG6025KeBpi4v8LxmPyekbwb10sw",
    "01_Loops_3D_24fps":             "1z1Jx7ysda8Rg9qY8ufAzkQStGqKagdom",
    "02_Nhac_Nen_BGM":               "1dFKy32EURgGjAtZyoG__qwGk01efK4Cp",
    "03_Hieu_Ung_Am_Thanh_SFX":      "1nC4aWvH8ncqJU2BQRKDCv3_9wpIaOn81",
    "04_Ambient_Foley_Library":      "1dpPi8S4ncvBCQwguKQdkKelNN2HS4L2X",
    "05_Shared_Broll_24fps":         "1gc_N-gL2amxutSlm9QZzXin5wXxp18nE",
    "Shared_Cinema_Loops":           "1Cz8COjcfY6DjQoF604okVhVoqQy2bJlp",
}

BLACKLIST = {
    "broll_forge_fire.mp4",
    "broll_leaf_droplets_macro.mp4",
    "broll_finch_bird_slowmo.mp4",
    "broll_forest_stream_rocks_4k_dup.mp4",
    "broll_rain_city_street.mp4",
    "03_spacetime_mesh_3d.mp4",
    "04_prime_constellation_3d.mp4",
    "05_platonic_symmetry_3d.mp4",
    "sim_s3_02_dna_photo51_xray_matchcut.mp4",
    "16_dna_double_helix_3d.mp4",
    "18_tree_of_life_evolution_3d.mp4",
    "foley_space_bigbang_drone.mp3",
    "foley_electric_hum.mp3",
}

MIN_TRIM_RULES = {
    "broll_earth_night_iss.mp4": 7.0,
}


def run_cmd(cmd: list, timeout: Optional[int] = 3600) -> subprocess.CompletedProcess:
    res = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if res.returncode != 0:
        print("CMD ERROR:", " ".join(str(x) for x in cmd[:16]), file=sys.stderr)
        print("STDERR:\n", res.stderr[-2200:], file=sys.stderr)
        raise RuntimeError(f"Command failed (exit {res.returncode})")
    return res


def probe_duration(path: Path) -> float:
    res = run_cmd([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path),
    ], timeout=60)
    return max(0.5, float(res.stdout.strip()))


def resolve_config_and_root(cli_episode_dir: str) -> Tuple[Path, Path]:
    script_dir = Path(__file__).resolve().parent
    cwd = Path.cwd().resolve()
    candidates: List[Path] = []

    if cli_episode_dir:
        cli_p = Path(cli_episode_dir).resolve()
        candidates.extend([
            cli_p / "code" / "remaster_config.json",
            cli_p / "remaster_config.json",
        ])

    candidates.extend([
        script_dir / "remaster_config.json",
        script_dir / "code" / "remaster_config.json",
        script_dir.parent / "code" / "remaster_config.json",
        script_dir.parent / "remaster_config.json",
        cwd / "remaster_config.json",
        cwd / "code" / "remaster_config.json",
    ])

    seen = set()
    checked: List[str] = []
    for c in candidates:
        c_res = c.resolve()
        if str(c_res) in seen:
            continue
        seen.add(str(c_res))
        checked.append(str(c_res))
        if c_res.is_file():
            cfg_dir = c_res.parent
            ep_root = cfg_dir.parent if cfg_dir.name in ("code", "github_factory") else cfg_dir
            return c_res, ep_root

    raise FileNotFoundError(
        "Missing remaster_config.json. Checked paths:\n  - " + "\n  - ".join(checked)
    )


def fetch_drive_file(
    cache_dir: Path,
    subfolder: str,
    filename: str,
    local_dirs: Optional[List[Path]] = None,
    direct_folder_id: Optional[str] = None,
) -> Optional[Path]:
    if not filename:
        return None
    if filename in BLACKLIST:
        print(f"[QA GUARD BLOCKED] Refusing blacklisted asset: {filename}", file=sys.stderr)
        return None

    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / filename
    if cached.exists() and cached.stat().st_size > 2048:
        return cached

    for d in (local_dirs or []):
        p = d / filename
        if p.exists() and p.stat().st_size > 2048:
            return p

    folder_id = direct_folder_id or SHARE_CORE_FOLDER_IDS.get(subfolder)
    candidates = []
    if folder_id:
        candidates.append((
            ["rclone", "copyto", f"--drive-root-folder-id={folder_id}", f"gdrive:{filename}", str(cached)],
            f"FolderID({subfolder or 'custom'})",
        ))
    if subfolder == "Shared_Cinema_Loops":
        candidates.append((
            ["rclone", "copyto", f"gdrive:1. CÁ NHÂN/video AI/Shared_Cinema_Loops/{filename}", str(cached)],
            "MyDrive Shared_Cinema_Loops",
        ))
    elif subfolder and subfolder != "episode_assets":
        candidates.append((
            ["rclone", "copyto", f"gdrive:1. CÁ NHÂN/video AI/Share_Core_TLabtool/{subfolder}/{filename}", str(cached)],
            "MyDrive Share_Core",
        ))
        candidates.append((
            ["rclone", "copyto", "--drive-shared-with-me", f"gdrive:Share_Core_TLabtool/{subfolder}/{filename}", str(cached)],
            "SharedWithMe Share_Core",
        ))

    for cmd, label in candidates:
        try:
            res = subprocess.run(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", timeout=180,
            )
            if res.returncode == 0 and cached.exists() and cached.stat().st_size > 2048:
                print(f"[Fetch OK] {filename} <- {label}")
                return cached
        except Exception as exc:
            print(f"[Fetch Retry] {label} failed for {filename}: {exc}")

    print(f"[Fetch WARN] Could not pull {filename} ({subfolder})", file=sys.stderr)
    return None


def assemble_studio_voice(
    parts: List[str],
    lang: str,
    folder_id: str,
    ep_root: Path,
    cache_dir: Path,
    work_dir: Path,
) -> Path:
    """Loads & concatenates pre-staged Studio Orus Act MP3s into a single master narration WAV."""
    local_dirs = [
        ep_root / "code" / f"voice_{lang}",
        ep_root / f"voice_{lang}",
        Path.cwd() / f"voice_{lang}",
        Path.cwd() / "code" / f"voice_{lang}",
    ]
    resolved: List[Path] = []
    for fname in parts:
        p = fetch_drive_file(cache_dir, f"voice_{lang}", fname, local_dirs, direct_folder_id=folder_id)
        if p is None:
            raise FileNotFoundError(f"[STRICT STUDIO VOICE] Missing {fname} in voice_{lang}/ or Drive folder {folder_id}")
        resolved.append(p)

    concat_txt = work_dir / f"studio_voice_{lang}_list.txt"
    with open(concat_txt, "w", encoding="utf-8") as f:
        for p in resolved:
            esc = str(p.resolve()).replace("\\", "/").replace("'", "'\\''")
            f.write(f"file '{esc}'\n")
    out_wav = work_dir / f"studio_voice_{lang}_master.wav"
    run_cmd([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav),
    ])
    print(f"[Studio Voice OK] {lang.upper()} assembled from {len(resolved)} Acts ({probe_duration(out_wav):.2f}s)")
    return out_wav



def assemble_studio_voice_paired(
    en_parts: List[str],
    vi_parts: List[str],
    en_folder_id: str,
    vi_folder_id: str,
    ep_root: Path,
    cache_dir: Path,
    work_dir: Path,
    breathe_s: float = 1.4,
) -> Tuple[Path, Path]:
    """
    Locks EN and VI scene-by-scene so each scene i occupies the EXACT same slot duration
    `max(dur_en_i, dur_vi_i) + breathe_s`. Eliminates dead silence at the end of VI when VI speaks faster!
    """
    en_local = [ep_root / "code" / "voice_en", ep_root / "voice_en", Path.cwd() / "voice_en", Path.cwd() / "code" / "voice_en"]
    vi_local = [ep_root / "code" / "voice_vi", ep_root / "voice_vi", Path.cwd() / "voice_vi", Path.cwd() / "code" / "voice_vi"]
    slot_dir = work_dir / "voice_slots"
    slot_dir.mkdir(parents=True, exist_ok=True)
    en_slots: List[Path] = []
    vi_slots: List[Path] = []

    for i, (ef, vf) in enumerate(zip(en_parts, vi_parts)):
        ep_p = fetch_drive_file(cache_dir, "voice_en", ef, en_local, direct_folder_id=en_folder_id)
        vp_p = fetch_drive_file(cache_dir, "voice_vi", vf, vi_local, direct_folder_id=vi_folder_id)
        if ep_p is None:
            raise FileNotFoundError(f"[STRICT STUDIO VOICE] Missing {ef}")
        if vp_p is None:
            raise FileNotFoundError(f"[STRICT STUDIO VOICE] Missing {vf}")
        d_en = probe_duration(ep_p)
        d_vi = probe_duration(vp_p)
        slot_dur = max(d_en, d_vi) + breathe_s

        e_out = slot_dir / f"slot_{i:02d}_en.wav"
        v_out = slot_dir / f"slot_{i:02d}_vi.wav"
        for src_p, dst_p in ((ep_p, e_out), (vp_p, v_out)):
            run_cmd([
                "ffmpeg", "-y", "-i", str(src_p), "-vn",
                "-af", f"aformat=sample_rates=44100:channel_layouts=stereo,apad=whole_dur={slot_dur:.3f},atrim=0:{slot_dur:.3f}",
                "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(dst_p),
            ])
        en_slots.append(e_out)
        vi_slots.append(v_out)

    def _concat(paths: List[Path], tag: str) -> Path:
        cfile = work_dir / f"studio_voice_{tag}_paired_list.txt"
        with open(cfile, "w", encoding="utf-8") as f:
            for p in paths:
                esc = str(p.resolve()).replace("\\", "/").replace("'", "'\\''")
                f.write(f"file '{esc}'\n")
        out_w = work_dir / f"studio_voice_{tag}_master.wav"
        run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(cfile), "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_w)])
        return out_w

    en_master = _concat(en_slots, "en")
    vi_master = _concat(vi_slots, "vi")
    print(f"[Studio Voice PAIRED SYNC OK] {len(en_slots)} scenes locked | EN={probe_duration(en_master):.2f}s | VI={probe_duration(vi_master):.2f}s")
    return en_master, vi_master


def _pick_serif_font(size: int, bold: bool = False, italic: bool = False):
    from PIL import ImageFont
    if bold:
        cands = [
            "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "C:/Windows/Fonts/georgiab.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        ]
    elif italic:
        cands = [
            "/usr/share/fonts/truetype/noto/NotoSerif-Italic.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            "C:/Windows/Fonts/georgiai.ttf",
            "C:/Windows/Fonts/ariali.ttf",
        ]
    else:
        cands = [
            "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:/Windows/Fonts/georgia.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
    for fp in cands:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def render_portrait_25d_clip(
    img_path: Path,
    caption_title: str,
    caption_sub: str,
    dur: float,
    out_mp4: Path,
    w: int,
    h: int,
    bar: int,
    preset: str,
    camera_style: str = "parallax_push",
) -> float:
    """Renders a true multi-plane 2.5D archival portrait in silver-gelatin 35mm (locked dy=0) with opposite FG/BG depth parallax, drop shadow, and subtle dust motes."""
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw

    raw = cv2.imread(str(img_path))
    if raw is None:
        raise FileNotFoundError(f"Cannot read archival portrait: {img_path}")

    # Silver-gelatin 35mm monochrome grade
    gray = cv2.cvtColor(raw, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    gray = np.clip((gray - 0.5) * 1.18 + 0.50, 0.0, 1.0)
    sg = np.zeros_like(raw, dtype=np.float32)
    sg[:, :, 0] = gray * 234.0
    sg[:, :, 1] = gray * 242.0
    sg[:, :, 2] = gray * 252.0
    port_sg = np.clip(sg, 0, 255).astype(np.uint8)

    bg_blur = np.clip(cv2.GaussianBlur(cv2.resize(port_sg, (w, h)), (65, 65), 0).astype(np.float32) * 0.26, 0, 255).astype(np.uint8)
    usable_h = h - 2 * bar
    ph = int(usable_h * 0.76)
    pw = int(ph * (port_sg.shape[1] / max(1, port_sg.shape[0])))
    if pw > int(w * 0.44):
        pw = int(w * 0.44)
        ph = int(pw * (port_sg.shape[0] / max(1, port_sg.shape[1])))

    # Oversample foreground 1.06x so smooth 2.5D internal push-in has zero aliasing
    hi_w, hi_h = max(pw + 4, int(round(pw * 1.06))), max(ph + 4, int(round(ph * 1.06)))
    port_res_hi = cv2.resize(port_sg, (hi_w, hi_h), interpolation=cv2.INTER_LANCZOS4)

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    vig = np.clip(1.0 - 0.30 * (((xx - w * 0.5) / (w * 0.54)) ** 2 + ((yy - h * 0.5) / (h * 0.56)) ** 2) ** 1.3, 0.42, 1.0)[:, :, None]

    font_t = _pick_serif_font(max(24, int(h * 0.036)), bold=True)
    font_s = _pick_serif_font(max(18, int(h * 0.023)), italic=True)
    n_frames = max(24, int(round(dur * FPS)))

    bg_dir = 1.0 if camera_style == "drift_right" else -1.0
    fg_dir = -bg_dir  # opposite foreground drift creates genuine 2.5D parallax

    proc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
            "-s", f"{w}x{h}", "-r", str(FPS), "-i", "pipe:0",
            "-an", "-c:v", "libx264", "-preset", preset, "-crf", "17",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-video_track_timescale", "12288", str(out_mp4),
        ],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    try:
        for f in range(n_frames):
            prog = f / max(1, n_frames - 1)
            ease = prog * prog * (3.0 - 2.0 * prog)
            s = 1.04 + 0.09 * ease
            tx = (w * 0.5) * (1.0 - s) + bg_dir * (w * 0.028 * (ease - 0.5))
            ty = (h * 0.5) * (1.0 - s)
            M = np.array([[s, 0.0, tx], [0.0, s, ty]], dtype=np.float32)
            frame = cv2.warpAffine(bg_blur, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)

            # Internal foreground push-in + opposite parallax shift (strictly locked dy = 0)
            fg_zoom = 1.00 + 0.045 * ease
            crop_w = max(8, int(round(hi_w / fg_zoom)))
            crop_h = max(8, int(round(hi_h / fg_zoom)))
            cx0 = max(0, (hi_w - crop_w) // 2)
            cy0 = max(0, (hi_h - crop_h) // 2)
            port_crop = cv2.resize(port_res_hi[cy0:cy0 + crop_h, cx0:cx0 + crop_w], (pw, ph), interpolation=cv2.INTER_LINEAR)

            x0 = int(w * 0.13 + fg_dir * (w * 0.008 * (ease - 0.5)))
            y0 = bar + (usable_h - ph) // 2
            x0 = max(12, min(w - pw - 12, x0))

            # Soft drop shadow + subtle tungsten motes
            sx1, sy1 = max(0, x0 + 10), max(0, y0 + 12)
            sx2, sy2 = min(w, x0 + pw + 18), min(h, y0 + ph + 18)
            frame[sy1:sy2, sx1:sx2] = (frame[sy1:sy2, sx1:sx2].astype(np.float32) * 0.35).astype(np.uint8)
            cv2.rectangle(frame, (x0 - 4, y0 - 4), (x0 + pw + 4, y0 + ph + 4), (76, 185, 229), 2)
            frame[y0:y0 + ph, x0:x0 + pw] = port_crop

            for k in range(18):
                mx = int((((k * 197 + 53) % 1000) / 1000.0 + 0.04 * prog * (1 if k % 2 == 0 else -1)) % 1.0 * w)
                my = int((((k * 313 + 17) % 1000) / 1000.0 - 0.05 * prog) % 1.0 * h)
                if bar + 4 < my < h - bar - 4:
                    cv2.circle(frame, (mx, my), 1 + (k % 2), (110, 190, 230), -1, cv2.LINE_AA)

            frame = np.clip(frame.astype(np.float32) * vig, 0, 255).astype(np.uint8)
            pil_img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            draw = ImageDraw.Draw(pil_img)
            rx = x0 + pw + int(w * 0.05)
            ry = y0 + int(ph * 0.35)
            draw.rectangle((rx, ry - 18, rx + 64, ry - 15), fill=(229, 185, 76))
            draw.text((rx, ry), caption_title, font=font_t, fill=(240, 236, 228))
            draw.text((rx, ry + int(h * 0.056)), caption_sub, font=font_s, fill=(229, 185, 76))
            frame = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
            frame[:bar, :] = 0
            frame[h - bar:, :] = 0
            proc.stdin.write(frame.tobytes())
    finally:
        if proc.stdin:
            proc.stdin.close()
        stderr_data = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"render_portrait_25d_clip ffmpeg failed (exit {rc}):\n{stderr_data[-1500:]}")
    return probe_duration(out_mp4)


def render_manuscript_25d_clip(
    img_path: Path,
    caption_title: str,
    caption_sub: str,
    dur: float,
    out_mp4: Path,
    w: int,
    h: int,
    bar: int,
    preset: str,
    focus_x: float = 0.5,
    focus_y: float = 0.45,
) -> float:
    """Renders a macro archival manuscript / letter / notebook inspection preserving authentic parchment tones with a gentle spotlight."""
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw

    raw = cv2.imread(str(img_path))
    if raw is None:
        raise FileNotFoundError(f"Cannot read archival manuscript: {img_path}")

    ih, iw = raw.shape[:2]
    scale = max(w / max(1, iw), h / max(1, ih)) * 1.22
    rw, rh = int(round(iw * scale)), int(round(ih * scale))
    base_hi = cv2.resize(raw, (rw, rh), interpolation=cv2.INTER_LANCZOS4)

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    fx_px, fy_px = w * max(0.2, min(0.8, focus_x)), h * max(0.2, min(0.8, focus_y))
    spot = np.clip(1.0 - 0.42 * (((xx - fx_px) / (w * 0.56)) ** 2 + ((yy - fy_px) / (h * 0.56)) ** 2) ** 1.15, 0.36, 1.05)[:, :, None]

    font_t = _pick_serif_font(max(22, int(h * 0.030)), bold=True)
    font_s = _pick_serif_font(max(16, int(h * 0.020)), italic=True)
    n_frames = max(24, int(round(dur * FPS)))

    proc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
            "-s", f"{w}x{h}", "-r", str(FPS), "-i", "pipe:0",
            "-an", "-c:v", "libx264", "-preset", preset, "-crf", "17",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-video_track_timescale", "12288", str(out_mp4),
        ],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    try:
        for f in range(n_frames):
            prog = f / max(1, n_frames - 1)
            ease = prog * prog * (3.0 - 2.0 * prog)
            zoom = 1.04 + 0.14 * ease
            crop_w = min(rw, max(16, int(round(rw / zoom))))
            crop_h = min(rh, max(16, int(round(rh / zoom))))
            cx = int((rw - crop_w) * (0.5 + (focus_x - 0.5) * ease))
            cy = int((rh - crop_h) * (0.5 + (focus_y - 0.5) * ease))
            cx = max(0, min(rw - crop_w, cx))
            cy = max(0, min(rh - crop_h, cy))
            frame = cv2.resize(base_hi[cy:cy + crop_h, cx:cx + crop_w], (w, h), interpolation=cv2.INTER_LINEAR)
            frame = np.clip(frame.astype(np.float32) * spot, 0, 255).astype(np.uint8)

            if caption_title or caption_sub:
                pil_img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).convert("RGBA")
                draw = ImageDraw.Draw(pil_img, "RGBA")
                bx1, by1, bx2, by2 = int(w * 0.05), h - bar - int(h * 0.14), int(w * 0.58), h - bar - int(h * 0.025)
                draw.rounded_rectangle([bx1, by1, bx2, by2], radius=8, fill=(10, 11, 14, 190), outline=(229, 185, 76, 130), width=1)
                if caption_title:
                    draw.text((bx1 + 22, by1 + 14), caption_title, font=font_t, fill=(240, 236, 228, 255))
                if caption_sub:
                    draw.text((bx1 + 22, by1 + 18 + int(h * 0.040)), caption_sub, font=font_s, fill=(229, 185, 76, 255))
                frame = cv2.cvtColor(np.array(pil_img.convert("RGB")), cv2.COLOR_RGB2BGR)

            frame[:bar, :] = 0
            frame[h - bar:, :] = 0
            proc.stdin.write(frame.tobytes())
    finally:
        if proc.stdin:
            proc.stdin.close()
        stderr_data = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"render_manuscript_25d_clip ffmpeg failed (exit {rc}):\n{stderr_data[-1500:]}")
    return probe_duration(out_mp4)


def fetch_source_media(ep_root: Path, cache_dir: Path, cfg: dict) -> Tuple[Path, Optional[Path]]:
    ep_name = cfg["episode_dir"]
    out_folder_id = cfg.get("output_folder_id", "")
    src_vid_name = cfg["source_video_en"]
    src_vi_name = cfg.get("source_audio_vi", "")

    local_dirs = [
        ep_root / "code" / "source_video",
        ep_root / "source_video",
        ep_root / "output",
        ep_root,
        Path.cwd() / "output",
        Path.cwd(),
    ]

    def _pull_ep_output(fname: str) -> Optional[Path]:
        if not fname:
            return None
        for d in local_dirs:
            p = d / fname
            if p.exists() and p.stat().st_size > 100_000:
                return p
        cached = cache_dir / fname
        if cached.exists() and cached.stat().st_size > 100_000:
            return cached
        cmds = []
        if out_folder_id:
            cmds.append((
                ["rclone", "copyto", f"--drive-root-folder-id={out_folder_id}", f"gdrive:{fname}", str(cached)],
                "OutputFolderID",
            ))
        cmds.append((
            ["rclone", "copyto", f"gdrive:1. CÁ NHÂN/video AI/{ep_name}/output/{fname}", str(cached)],
            "MyDrive Output",
        ))
        cmds.append((
            ["rclone", "copyto", "--drive-shared-with-me", f"gdrive:{ep_name}/output/{fname}", str(cached)],
            "SharedWithMe Output",
        ))
        for cmd, label in cmds:
            try:
                res = subprocess.run(
                    cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, encoding="utf-8", errors="replace", timeout=300,
                )
                if res.returncode == 0 and cached.exists() and cached.stat().st_size > 100_000:
                    print(f"[Source OK] {fname} <- {label}")
                    return cached
            except Exception as exc:
                print(f"[Source Retry] {label} failed for {fname}: {exc}")
        return None

    src_en = _pull_ep_output(src_vid_name)
    if src_en is None:
        raise FileNotFoundError(f"Could not find or pull source video: {src_vid_name}")
    src_vi = _pull_ep_output(src_vi_name) if src_vi_name else None
    return src_en, src_vi


def fetch_outro_video(ep_root: Path, cache_dir: Path) -> Optional[Path]:
    fname = "TLabtool_Cinema_Outro_Mute.mp4"
    for d in (
        ep_root / "code" / "source_video",
        ep_root / "images",
        Path.cwd() / "images",
        ep_root / "code" / "assets",
        ep_root / "assets",
        ep_root,
        cache_dir,
    ):
        p = d / fname
        if p.exists() and p.stat().st_size > 100_000:
            return p
    out_p = cache_dir / fname
    cmds = [
        (["rclone", "copyto", f"--drive-root-folder-id={OUTRO_FOLDER_ID}", f"gdrive:{fname}", str(out_p)], "OutroFolderID"),
        (["rclone", "backend", "copyid", "gdrive:", OUTRO_FILE_ID, str(out_p)], "OutroFileID"),
        (["rclone", "copyto", f"gdrive:1. CÁ NHÂN/video AI/Share_Core_TLabtool/{fname}", str(out_p)], "MyDrive Share_Core"),
        (["rclone", "copyto", "--drive-shared-with-me", f"--drive-root-folder-id={OUTRO_FOLDER_ID}", f"gdrive:{fname}", str(out_p)], "SharedWithMe OutroFolderID"),
    ]
    for cmd, label in cmds:
        try:
            res = subprocess.run(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", timeout=180,
            )
            if res.returncode == 0 and out_p.exists() and out_p.stat().st_size > 100_000:
                print(f"[Outro OK] Pulled {fname} <- {label}")
                return out_p
        except Exception as exc:
            print(f"[Outro Retry] {label} failed: {exc}")
    return None


def grade_and_cut_broll(
    clip_path: Path,
    trim_start: float,
    target_dur: float,
    lut_path: Optional[Path],
    out_mp4: Path,
    w: int,
    h: int,
    bar: int,
    preset: str,
    skip_lut: bool = False,
) -> float:
    native_dur = probe_duration(clip_path)
    min_trim = MIN_TRIM_RULES.get(clip_path.name, 0.0)
    safe_start = min(max(min_trim, trim_start), max(0.0, native_dur - 2.0))
    avail = max(1.5, native_dur - safe_start - 0.05)
    actual_dur = min(target_dur, avail)

    vf_parts = [
        f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}",
        f"fps={FPS}",
    ]
    if not skip_lut:
        if lut_path is not None and lut_path.exists():
            lut_esc = str(lut_path.resolve()).replace("\\", "/").replace(":", "\\:")
            vf_parts.append(f"lut3d=file='{lut_esc}':interp=trilinear")
        else:
            vf_parts.append("eq=contrast=1.08:brightness=-0.03:saturation=0.84")

    vf_parts.extend([
        f"drawbox=x=0:y=0:w=iw:h={bar}:color=black@1.0:t=fill",
        f"drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black@1.0:t=fill",
        "setsar=1",
    ])
    vf = ",".join(vf_parts)

    run_cmd([
        "ffmpeg", "-y", "-ss", f"{safe_start:.3f}", "-t", f"{actual_dur:.3f}",
        "-i", str(clip_path), "-an", "-vf", vf,
        "-c:v", "libx264", "-preset", preset, "-crf", "17",
        "-pix_fmt", "yuv420p", "-r", str(FPS), "-video_track_timescale", "12288",
        str(out_mp4),
    ])
    return probe_duration(out_mp4)


def cut_source_segment(
    src_video: Path,
    src_start: float,
    src_dur: float,
    target_dur: float,
    out_mp4: Path,
    w: int,
    h: int,
    bar: int,
    preset: str,
) -> float:
    """Slices a Live Math segment from source_video and smoothly time-fits to target_dur."""
    pts_ratio = max(0.5, min(2.0, target_dur / max(0.5, src_dur)))
    vf = (
        f"setpts={pts_ratio:.5f}*PTS,"
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,"
        f"fps={FPS},"
        f"drawbox=x=0:y=0:w=iw:h={bar}:color=black@1.0:t=fill,"
        f"drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black@1.0:t=fill,"
        "setsar=1"
    )
    run_cmd([
        "ffmpeg", "-y", "-ss", f"{src_start:.3f}", "-t", f"{src_dur:.3f}",
        "-i", str(src_video), "-an", "-vf", vf,
        "-t", f"{target_dur:.3f}",
        "-c:v", "libx264", "-preset", preset, "-crf", "17",
        "-pix_fmt", "yuv420p", "-r", str(FPS), "-video_track_timescale", "12288",
        str(out_mp4),
    ])
    return probe_duration(out_mp4)


def _make_ink_mask(h: int, w: int, seed: int = 1905):
    import cv2
    import numpy as np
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


def _read_frames_range(mp4: Path, start_s: float, n_frames: int) -> list:
    import cv2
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


def _merge_ink_bloom_pair(
    clip_a: Path, dur_a: float,
    clip_b: Path, dur_b: float,
    td: float, w: int, h: int, preset: str,
    ink_map, out_mp4: Path,
) -> Tuple[Path, float]:
    import cv2
    import numpy as np

    work_dir = out_mp4.parent
    stem = out_mp4.stem
    parts: List[Path] = []

    if dur_a - td > 0.25:
        a_body = work_dir / f"{stem}_a.mp4"
        run_cmd([
            "ffmpeg", "-y", "-i", str(clip_a), "-t", f"{dur_a - td:.3f}",
            "-an", "-c:v", "libx264", "-preset", preset, "-crf", "17",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-video_track_timescale", "12288", str(a_body),
        ])
        parts.append(a_body)

    n_tr = max(6, int(round(td * FPS)))
    fa = _read_frames_range(clip_a, max(0.0, dur_a - td), n_tr)
    fb = _read_frames_range(clip_b, 0.0, n_tr)
    n_tr = min(len(fa), len(fb))
    if n_tr >= 2:
        br_p = work_dir / f"{stem}_br.mp4"
        proc = subprocess.Popen(
            [
                "ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
                "-s", f"{w}x{h}", "-r", str(FPS), "-i", "pipe:0",
                "-an", "-c:v", "libx264", "-preset", preset, "-crf", "17",
                "-pix_fmt", "yuv420p", "-r", str(FPS), "-video_track_timescale", "12288", str(br_p),
            ],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        try:
            for k in range(n_tr):
                t_p = (k + 1) / float(n_tr + 1)
                soft = 0.22
                thr = t_p * (1.0 + soft) - soft * 0.5
                alpha = np.clip((thr - ink_map) / soft + 0.5, 0.0, 1.0)[:, :, None]
                fa_f = cv2.resize(fa[k], (w, h)).astype(np.float32) if fa[k].shape[:2] != (h, w) else fa[k].astype(np.float32)
                fb_f = cv2.resize(fb[k], (w, h)).astype(np.float32) if fb[k].shape[:2] != (h, w) else fb[k].astype(np.float32)
                blended = fa_f * (1.0 - alpha) + fb_f * alpha
                proc.stdin.write(np.clip(blended, 0, 255).astype(np.uint8).tobytes())
        finally:
            if proc.stdin:
                proc.stdin.close()
            err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            if proc.wait() != 0:
                raise RuntimeError(f"ink_bloom bridge failed:\n{err[-1500:]}")
        parts.append(br_p)

    if dur_b - td > 0.25:
        b_body = work_dir / f"{stem}_b.mp4"
        run_cmd([
            "ffmpeg", "-y", "-ss", f"{td:.3f}", "-i", str(clip_b),
            "-an", "-c:v", "libx264", "-preset", preset, "-crf", "17",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-video_track_timescale", "12288", str(b_body),
        ])
        parts.append(b_body)

    lst = work_dir / f"{stem}_list.txt"
    with open(lst, "w", encoding="utf-8") as f:
        for p in parts:
            esc = str(p.resolve()).replace("\\", "/").replace("'", "'\\''")
            f.write(f"file '{esc}'\n")
    run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:v", "copy", str(out_mp4)])
    return out_mp4, probe_duration(out_mp4)


def concat_with_smooth_xfades(
    clips: List[Tuple[Path, float]],
    out_mp4: Path,
    fade_s: float,
    preset: str,
    boundary_modes: Optional[List[str]] = None,
    w: int = W,
    h: int = H,
):
    if len(clips) == 1:
        run_cmd(["ffmpeg", "-y", "-i", str(clips[0][0]), "-c:v", "copy", "-movflags", "+faststart", str(out_mp4)])
        return

    work_dir = out_mp4.parent
    cur_list = list(clips)

    if boundary_modes and any(m == "ink_bloom" for m in boundary_modes):
        try:
            ink_map = _make_ink_mask(h, w, seed=1905)
            collapsed: List[Tuple[Path, float]] = [cur_list[0]]
            for bi in range(len(cur_list) - 1):
                mode = boundary_modes[bi] if bi < len(boundary_modes) else "fade"
                nxt_p, nxt_d = cur_list[bi + 1]
                if mode == "ink_bloom":
                    prev_p, prev_d = collapsed[-1]
                    td = max(0.35, min(1.05, prev_d * 0.35, nxt_d * 0.35))
                    merged_p = work_dir / f"ink_pair_{bi:03d}.mp4"
                    collapsed[-1] = _merge_ink_bloom_pair(
                        prev_p, prev_d, nxt_p, nxt_d, td, w, h, preset, ink_map, merged_p
                    )
                else:
                    collapsed.append((nxt_p, nxt_d))
            cur_list = collapsed
        except ImportError:
            print("[WARN] cv2 not available for ink_bloom; falling back to xfade=fade.", file=sys.stderr)

    if len(cur_list) == 1:
        run_cmd(["ffmpeg", "-y", "-i", str(cur_list[0][0]), "-c:v", "copy", "-movflags", "+faststart", str(out_mp4)])
        return

    chunk_size = 8
    round_idx = 0
    while len(cur_list) > 1:
        is_final_round = len(cur_list) <= chunk_size
        round_preset = preset if is_final_round else ("ultrafast" if preset == "veryfast" else "superfast")
        round_crf = "17" if is_final_round else "15"
        next_list: List[Tuple[Path, float]] = []
        for ci in range(0, len(cur_list), chunk_size):
            batch = cur_list[ci:ci + chunk_size]
            if len(batch) == 1:
                next_list.append(batch[0])
                continue
            chunk_out = work_dir / f"xfade_r{round_idx}_c{ci}.mp4"
            cmd = ["ffmpeg", "-y"]
            for p, _ in batch:
                cmd.extend(["-i", str(p)])
            filters = []
            for j in range(len(batch)):
                filters.append(f"[{j}:v]fps={FPS},format=yuv420p,settb=AVTB[in{j}]")
            prev_lbl = "[in0]"
            acc_dur = batch[0][1]
            for j in range(1, len(batch)):
                f_dur = min(fade_s, batch[j - 1][1] * 0.35, batch[j][1] * 0.35)
                offset = max(0.05, acc_dur - f_dur)
                out_lbl = f"[v{j}]" if j < len(batch) - 1 else "[vout]"
                filters.append(
                    f"{prev_lbl}[in{j}]xfade=transition=fade:duration={f_dur:.3f}:offset={offset:.3f}{out_lbl}"
                )
                prev_lbl = out_lbl
                acc_dur = offset + batch[j][1]
            cmd.extend([
                "-filter_complex", ";".join(filters),
                "-map", "[vout]",
                "-c:v", "libx264", "-preset", round_preset, "-crf", round_crf,
                "-pix_fmt", "yuv420p", "-r", str(FPS), "-video_track_timescale", "12288",
                str(chunk_out),
            ])
            run_cmd(cmd)
            next_list.append((chunk_out, probe_duration(chunk_out)))
        cur_list = next_list
        round_idx += 1

    final_p = cur_list[0][0]
    run_cmd(["ffmpeg", "-y", "-i", str(final_p), "-c:v", "copy", "-movflags", "+faststart", str(out_mp4)])


def build_cinema_audio_track(
    narr_src: Path,
    target_dur: float,
    audio_acts: List[dict],
    cache_dir: Path,
    local_asset_dirs: List[Path],
    work_dir: Path,
    tag: str,
) -> Path:
    narr_clean = work_dir / f"narr_{tag}_clean.wav"
    run_cmd([
        "ffmpeg", "-y", "-t", f"{target_dur:.3f}", "-i", str(narr_src),
        "-vn", "-af",
        (
            "aformat=sample_rates=44100:channel_layouts=stereo,"
            "highpass=f=65,equalizer=f=135:t=q:w=1.2:g=2.2,"
            "equalizer=f=3200:t=q:w=1.4:g=1.4,highshelf=f=9000:g=-1.2,"
            "acompressor=threshold=-20dB:ratio=2.2:attack=12:release=140,"
            "loudnorm=I=-16:TP=-1.5:LRA=9,"
            f"apad=whole_dur={target_dur:.3f},atrim=0:{target_dur:.3f}"
        ),
        "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(narr_clean),
    ])

    act_wavs: List[Path] = []
    sfx_boom = fetch_drive_file(cache_dir, "03_Hieu_Ung_Am_Thanh_SFX", "sfx_cinema_boom_subdrop.mp3", local_asset_dirs)

    for idx, act in enumerate(audio_acts):
        a_start = float(act["start_pct"]) * target_dur
        a_end = float(act["end_pct"]) * target_dur
        a_dur = a_end - a_start
        if a_dur < 1.0:
            continue

        bgm_path = fetch_drive_file(cache_dir, "02_Nhac_Nen_BGM", act.get("bgm", ""), local_asset_dirs)
        foley_path = fetch_drive_file(cache_dir, "04_Ambient_Foley_Library", act.get("foley", ""), local_asset_dirs)
        bgm_vol = float(act.get("bgm_vol", 0.30))
        foley_vol = float(act.get("foley_vol", 0.085))
        use_boom = bool(act.get("boom", idx == 0)) and sfx_boom is not None

        act_out = work_dir / f"act_{tag}_{idx:02d}.wav"
        cmd = ["ffmpeg", "-y", "-ss", f"{a_start:.3f}", "-t", f"{a_dur:.3f}", "-i", str(narr_clean)]
        filters = [
            "[0:a]asplit=2[v_main][v_sc]",
        ]
        mix_inputs = ["[v_main]"]
        in_idx = 1
        fade_out_st = max(0.2, a_dur - 1.4)

        if bgm_path is not None:
            cmd.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
            filters.append(
                f"[{in_idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,"
                f"atrim=0:{a_dur:.3f},volume={bgm_vol:.3f},"
                f"afade=t=in:st=0:d=1.4,afade=t=out:st={fade_out_st:.2f}:d=1.4[bgm_raw]"
            )
            filters.append(
                "[bgm_raw][v_sc]sidechaincompress=threshold=0.025:ratio=2.8:attack=25:release=650:makeup=1.0[bgm_duck]"
            )
            mix_inputs.append("[bgm_duck]")
            in_idx += 1

        if foley_path is not None:
            cmd.extend(["-stream_loop", "-1", "-i", str(foley_path)])
            filters.append(
                f"[{in_idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,"
                f"atrim=0:{a_dur:.3f},volume={foley_vol:.3f},"
                f"afade=t=in:st=0:d=1.0,afade=t=out:st={fade_out_st:.2f}:d=1.0[foley]"
            )
            mix_inputs.append("[foley]")
            in_idx += 1

        if use_boom and sfx_boom is not None:
            cmd.extend(["-i", str(sfx_boom)])
            filters.append(
                f"[{in_idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,"
                f"volume=0.25,apad=whole_dur={a_dur:.3f},atrim=0:{a_dur:.3f}[boom]"
            )
            mix_inputs.append("[boom]")
            in_idx += 1

        if len(mix_inputs) == 1:
            filters = ["[0:a]acopy[aout]"]
        else:
            filters.append(
                f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:normalize=0,"
                "alimiter=limit=0.95[aout]"
            )

        cmd.extend([
            "-filter_complex", ";".join(filters),
            "-map", "[aout]", "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(act_out),
        ])
        run_cmd(cmd)
        act_wavs.append(act_out)

    if not act_wavs:
        return narr_clean

    concat_txt = work_dir / f"concat_audio_{tag}.txt"
    with open(concat_txt, "w", encoding="utf-8") as f:
        for p in act_wavs:
            esc = str(p.resolve()).replace("\\", "/").replace("'", "'\\''")
            f.write(f"file '{esc}'\n")
    final_wav = work_dir / f"cinema_audio_{tag}.wav"
    run_cmd([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(final_wav),
    ])
    return final_wav


def mirror_outputs(files: List[Path], ep_root: Path):
    targets = [ep_root / "output", ep_root / "code" / "output", Path.cwd() / "output"]
    for tdir in targets:
        tdir.mkdir(parents=True, exist_ok=True)
        for src in files:
            if not src.exists():
                continue
            dst = tdir / src.name
            if dst.resolve() == src.resolve():
                continue
            try:
                if dst.exists():
                    dst.unlink()
                os.link(src, dst)
            except OSError:
                pass


def main():
    parser = argparse.ArgumentParser(description="TLabtool Season 1 Universal Remaster Engine v8.0")
    parser.add_argument("--episode_dir", "--ep-dir", "--episode-dir", dest="episode_dir", default="")
    parser.add_argument("--draft", "--smoke-test", dest="draft", action="store_true")
    args, _ = parser.parse_known_args()

    cfg_path, ep_root = resolve_config_and_root(args.episode_dir)
    print(f"[Config OK] Loaded {cfg_path} (ep_root={ep_root})")

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    work_dir = ep_root / "work_remaster_v8"
    cache_dir = work_dir / "shared_cache"
    seg_dir = work_dir / "segments"
    out_dir = ep_root / "output"
    for d in (work_dir, cache_dir, seg_dir, out_dir):
        d.mkdir(parents=True, exist_ok=True)

    w, h, bar = (1280, 720, 36) if args.draft else (W, H, BAR)
    preset = "veryfast" if args.draft else "fast"

    print(f"=== TLabtool S1 Universal Remaster v8.2: {cfg['episode_dir']} (draft={args.draft}, preset={preset}) ===")
    src_en_vid, src_vi_fallback = fetch_source_media(ep_root, cache_dir, cfg)
    src_vid_dur = probe_duration(src_en_vid)

    # Check if Studio Orus voice tracks are configured (v8.0)
    if cfg.get("voice_en_parts"):
        en_p_list = cfg["voice_en_parts"]
        vi_p_list = cfg.get("voice_vi_parts", [])
        if vi_p_list and len(en_p_list) == len(vi_p_list):
            narr_en_src, narr_vi_src = assemble_studio_voice_paired(
                en_p_list, vi_p_list,
                cfg.get("voice_en_folder_id", ""), cfg.get("voice_vi_folder_id", ""),
                ep_root, cache_dir, work_dir,
                breathe_s=float(cfg.get("voice_breathe_s", 1.4)),
            )
            voice_mode = "STUDIO_ORUS_V81_PAIRED_SYNC"
        else:
            narr_en_src = assemble_studio_voice(
                en_p_list, "en", cfg.get("voice_en_folder_id", ""), ep_root, cache_dir, work_dir
            )
            narr_vi_src = (
                assemble_studio_voice(
                    vi_p_list, "vi", cfg.get("voice_vi_folder_id", ""), ep_root, cache_dir, work_dir
                )
                if vi_p_list else src_vi_fallback
            )
            voice_mode = "STUDIO_ORUS_V8"
        master_dur = probe_duration(narr_en_src)
    else:
        narr_en_src = src_en_vid
        narr_vi_src = src_vi_fallback
        master_dur = src_vid_dur
        voice_mode = "SOURCE_V51"

    target_dur = min(master_dur, 120.0) if args.draft else master_dur
    print(f"Voice mode: {voice_mode} | Source video: {src_vid_dur:.1f}s | Master timeline: {target_dur:.1f}s")

    local_dirs = [
        ep_root / "images",
        ep_root / "code" / "images",
        Path.cwd() / "images",
        ep_root / "code" / "assets",
        ep_root / "assets",
        Path.cwd() / "assets",
        Path.cwd() / "code" / "assets",
        ep_root / "04_Nhac_Nen_4_Tam_Trang",
        ep_root / "code" / "foley",
        ep_root / "foley",
    ]
    ep_assets_folder_id = cfg.get("episode_assets_folder_id", "")
    lut_path = fetch_drive_file(cache_dir, "00_TLabtool_Cinema_Factory_v7", "tlabtool_warm_obsidian_35mm.cube", local_dirs)

    # 1. Build visual timeline mapped cleanly to master_dur (preserving 100% of Live Math scenes!)
    inserts = sorted(cfg.get("broll_inserts", []), key=lambda x: float(x["at_pct"]))
    timeline_clips: List[Tuple[Path, float]] = []
    boundary_modes: List[str] = []
    cursor = 0.0
    fade_s = 0.55
    eligible_inserts = 0
    applied_inserts = 0
    broll_total_s = 0.0

    for idx, ins in enumerate(inserts):
        at_t = float(ins["at_pct"]) * master_dur
        req_dur = float(ins.get("dur_s", 9.0))
        if at_t >= target_dur - 2.0:
            continue
        eligible_inserts += 1
        if at_t < cursor + 1.0:
            at_t = cursor

        is_special = (ins.get("type") in ("portrait_25d", "manuscript_25d")) or bool(ins.get("skip_lut", False))
        ins_trans = ins.get("transition", "ink_bloom" if is_special else "fade")
        ins_pad_s = 1.05 if ins_trans == "ink_bloom" else fade_s

        # Original Live Math segment (mapped proportionally into src_en_vid and smoothly time-fitted)
        if at_t > cursor + 0.8:
            pad = fade_s if timeline_clips else 0.0
            seg_start = max(0.0, cursor - pad)
            seg_len = at_t - seg_start
            s0 = (seg_start / master_dur) * src_vid_dur
            s_len = max(0.5, (seg_len / master_dur) * src_vid_dur)
            s_len = min(s_len, max(0.5, src_vid_dur - s0))
            seg_p = seg_dir / f"src_{idx:02d}.mp4"
            actual_seg = cut_source_segment(src_en_vid, s0, s_len, seg_len, seg_p, w, h, bar, preset)
            if timeline_clips:
                boundary_modes.append("fade")
            timeline_clips.append((seg_p, actual_seg))
            cursor = at_t

        sub = ins.get("subfolder", "05_Shared_Broll_24fps")
        fname = ins["file"]
        trim_s = float(ins.get("trim_start_s", 0.5))
        skip_lut = bool(ins.get("skip_lut", False))
        direct_fid = ins.get("folder_id") or (ep_assets_folder_id if sub == "episode_assets" else None)
        b_path = fetch_drive_file(cache_dir, sub, fname, local_dirs, direct_folder_id=direct_fid)
        if b_path is not None:
            pad = ins_pad_s if timeline_clips else 0.0
            avail_room = max(2.0, target_dur - cursor)
            b_out = seg_dir / f"broll_{idx:02d}.mp4"
            if ins.get("type") == "portrait_25d":
                actual_d = render_portrait_25d_clip(
                    b_path,
                    ins.get("caption_title", ""),
                    ins.get("caption_sub", ""),
                    min(req_dur + pad, avail_room + pad),
                    b_out, w, h, bar, preset,
                    camera_style=ins.get("camera_style", "parallax_push"),
                )
            elif ins.get("type") == "manuscript_25d":
                actual_d = render_manuscript_25d_clip(
                    b_path,
                    ins.get("caption_title", ""),
                    ins.get("caption_sub", ""),
                    min(req_dur + pad, avail_room + pad),
                    b_out, w, h, bar, preset,
                    focus_x=float(ins.get("focus_x", 0.5)),
                    focus_y=float(ins.get("focus_y", 0.45)),
                )
            else:
                actual_d = grade_and_cut_broll(
                    b_path, trim_s, min(req_dur + pad, avail_room + pad),
                    lut_path, b_out, w, h, bar, preset, skip_lut=skip_lut,
                )
            if timeline_clips:
                boundary_modes.append(ins_trans)
            timeline_clips.append((b_out, actual_d))
            eff_d = max(0.5, actual_d - pad)
            cursor += eff_d
            broll_total_s += eff_d
            applied_inserts += 1
            print(f"  [Insert {idx:02d}] {at_t:6.1f}s -> +{eff_d:4.1f}s | {fname} ({sub} | {ins_trans})")

    if eligible_inserts > 0 and (applied_inserts / eligible_inserts) < 0.80:
        raise RuntimeError(
            f"[STRICT QA FAILED] Only {applied_inserts}/{eligible_inserts} B-roll inserts loaded (<80%)."
        )

    if cursor < target_dur - 0.5:
        pad = fade_s if timeline_clips else 0.0
        seg_start = max(0.0, cursor - pad)
        tail_len = target_dur - seg_start
        s0 = (seg_start / master_dur) * src_vid_dur
        s_len = max(0.5, min((tail_len / master_dur) * src_vid_dur, max(0.5, src_vid_dur - s0)))
        tail_p = seg_dir / "src_tail.mp4"
        actual_tail = cut_source_segment(src_en_vid, s0, s_len, tail_len, tail_p, w, h, bar, preset)
        if timeline_clips:
            boundary_modes.append("fade")
        timeline_clips.append((tail_p, actual_tail))

    body_vid = work_dir / "body_video.mp4"
    concat_with_smooth_xfades(timeline_clips, body_vid, fade_s=fade_s, preset=preset, boundary_modes=boundary_modes, w=w, h=h)
    body_dur = probe_duration(body_vid)
    broll_pct = 100.0 * broll_total_s / max(1.0, body_dur)
    print(f"Body video assembled: {body_dur:.1f}s | B-roll/Map/3D: {applied_inserts}/{eligible_inserts} ({broll_total_s:.1f}s = {broll_pct:.1f}%) | LUT={'YES' if lut_path else 'NO'}")

    # 2. Build 4-layer Cinema Audio (Studio Orus EN + VI)
    audio_acts = cfg.get("audio_acts", [])
    en_wav = build_cinema_audio_track(narr_en_src, body_dur, audio_acts, cache_dir, local_dirs, work_dir, "en")
    vi_wav = (
        build_cinema_audio_track(narr_vi_src, body_dur, audio_acts, cache_dir, local_dirs, work_dir, "vi")
        if narr_vi_src is not None else None
    )

    body_en_mux = work_dir / "body_en_mux.mp4"
    run_cmd([
        "ffmpeg", "-y", "-i", str(body_vid), "-i", str(en_wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-ar", "44100",
        "-shortest", "-movflags", "+faststart", str(body_en_mux),
    ])

    final_video_parts = [body_en_mux]
    final_vi_audio_parts = [vi_wav] if vi_wav is not None else []
    outro_applied = False

    # 3. Universal 24fps Cinema Outro (Full 16:9 ONLY — skipped in draft mode)
    if not args.draft:
        outro_src = fetch_outro_video(ep_root, cache_dir)
        outro_bgm = fetch_drive_file(cache_dir, "02_Nhac_Nen_BGM", "bgm_outro_serene.mp3", local_dirs)
        if outro_src is None:
            raise FileNotFoundError(
                "[STRICT QA FAILED] Could not pull Universal 24fps Cinema Outro (TLabtool_Cinema_Outro_Mute.mp4)."
            )
        o_dur = probe_duration(outro_src)
        o_wav = work_dir / "outro_audio.wav"
        if outro_bgm is not None:
            fo = max(0.5, o_dur - 2.0)
            run_cmd([
                "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(outro_bgm),
                "-af", f"aformat=sample_rates=44100:channel_layouts=stereo,atrim=0:{o_dur:.3f},volume=0.30,afade=t=in:st=0:d=1.2,afade=t=out:st={fo:.2f}:d=2.0",
                "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(o_wav),
            ])
        else:
            run_cmd([
                "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                "-t", f"{o_dur:.3f}", "-c:a", "pcm_s16le", str(o_wav),
            ])
        outro_mux = work_dir / "outro_mux.mp4"
        run_cmd([
            "ffmpeg", "-y", "-i", str(outro_src), "-i", str(o_wav),
            "-map", "0:v:0", "-map", "1:a:0",
            "-vf", f"scale={w}:{h}:flags=lanczos,fps={FPS},setsar=1",
            "-c:v", "libx264", "-preset", preset, "-crf", "17", "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-video_track_timescale", "12288",
            "-c:a", "aac", "-b:a", "256k", "-ar", "44100",
            "-shortest", "-movflags", "+faststart", str(outro_mux),
        ])
        final_video_parts.append(outro_mux)
        if vi_wav is not None:
            final_vi_audio_parts.append(o_wav)
        outro_applied = True

    # 4. Final Outputs: Full_EN_Remastered.mp4 + Full_Audio_VI_Remastered.mp3 + Full_VI_Remastered.mp4
    prefix = cfg["output_prefix"]
    suffix = "_DRAFT" if args.draft else "_Remastered"
    full_en_out = out_dir / f"{prefix}_Full_EN{suffix}.mp4"
    produced: List[Path] = []

    c_vid = work_dir / "concat_final_vid.txt"
    with open(c_vid, "w", encoding="utf-8") as f:
        for p in final_video_parts:
            esc = str(p.resolve()).replace("\\", "/").replace("'", "'\\''")
            f.write(f"file '{esc}'\n")
    run_cmd([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(c_vid),
        "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-ar", "44100",
        "-movflags", "+faststart", str(full_en_out),
    ])
    produced.append(full_en_out)

    if final_vi_audio_parts:
        vi_mp3_out = out_dir / f"{prefix}_Full_Audio_VI{suffix}.mp3"
        c_vi = work_dir / "concat_final_vi.txt"
        with open(c_vi, "w", encoding="utf-8") as f:
            for p in final_vi_audio_parts:
                esc = str(p.resolve()).replace("\\", "/").replace("'", "'\\''")
                f.write(f"file '{esc}'\n")
        run_cmd([
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(c_vi),
            "-c:a", "libmp3lame", "-b:a", "256k", "-ar", "44100", str(vi_mp3_out),
        ])
        produced.append(vi_mp3_out)

        full_vi_out = out_dir / f"{prefix}_Full_VI{suffix}.mp4"
        run_cmd([
            "ffmpeg", "-y", "-i", str(full_en_out), "-i", str(vi_mp3_out),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-ar", "44100",
            "-shortest", "-movflags", "+faststart", str(full_vi_out),
        ])
        produced.append(full_vi_out)

    mirror_outputs(produced, ep_root)
    print(f"=== REMASTER v8.0 COMPLETE ({voice_mode} | B-Roll/Map: {applied_inserts}/{eligible_inserts} [{broll_pct:.1f}%] | Outro: {outro_applied}) ===")
    for p in produced:
        print(f"  -> {p.name} ({p.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
