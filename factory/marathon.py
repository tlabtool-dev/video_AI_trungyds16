#!/usr/bin/env python3
"""
TLabtool Season Marathon Stitcher (v1.1 — Cross-Drive File-ID Locked + Smart Single-Outro + Audio-Only VI)
===========================================================================================================
Stitches all episodes of Season 1 (Ep 01–10) or Season 2 (Ep 12–16) into:
  - 1080p 24fps Full EN movie (`_Full_EN.mp4`)
  - Optional Full VI movie (`_Full_VI.mp4`, when `vi` is requested)
  - Fast Audio-Only Full VI (`_Full_Audio_VI.mp3`, when `vi_audio` or `vi` is requested)
    synced 1:1 to `Full_EN.mp4` chapter timestamps without re-encoding VI video!
  - YouTube Chapters (`_Chapters_EN.txt`, `_Chapters_VI.txt`)

Key Guarantees:
1. Pulls ONLY verified NEWEST files by exact Google Drive File ID across BOTH
   `tlabtool@gmail.com` and `trungyds16@gmail.com` via `rclone backend copyid`.
2. Smart Outro Detector: compares the final 24s of each episode against the official
   `TLabtool_Cinema_Outro_Mute.mp4` (`11m2z4joPM7eCM97dyR6KQjx2juAj4UT3`).
   - Episodes 1..N-1: automatically strips the 24s Universal Outro if present (never cuts
     real narration if an episode has no Outro).
   - Final Episode (N): keeps 1 single Universal Outro (or appends it if missing).
3. Disk-safe streaming architecture: normalizes one episode at a time and deletes raw
   downloads immediately so GitHub Actions (ubuntu-latest) never runs out of disk space.
4. UTF-8 subprocess guard on every ffmpeg/ffprobe/rclone call.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from factory.constants import OUTRO_DEFAULT_DUR_S, TRUNGYDS_VIDEO_AI_FOLDER_ID
from factory.media_probe import probe_duration as _probe_duration_opt

OUTRO_FILE_ID = "11m2z4joPM7eCM97dyR6KQjx2juAj4UT3"
OUTRO_DURATION_S = OUTRO_DEFAULT_DUR_S
DEFAULT_DEST_FOLDER_ID = TRUNGYDS_VIDEO_AI_FOLDER_ID  # trungyds16 video AI root

# Verified NEWEST Drive File IDs (Cross-checked across tlabtool@gmail.com & trungyds16@gmail.com on 2026-12-04)
SEASON_CATALOG: Dict[str, Dict[str, Any]] = {
    "season_1": {
        "output_prefix": "TLabtool_Season1_Complete_Giants_Of_Mathematics",
        "title_en": "Season 1 Complete: The Giants of Mathematics & Logic (Episodes #1–#10)",
        "title_vi": "Mùa 1 Trọn Bộ: Những Người Khổng Lồ Toán Học & Logic (Tập #1–#10)",
        "episodes": [
            {
                "num": 1,
                "key": "Ep01_Riemann",
                "title_en": "#1 Bernhard Riemann & The Riemann Hypothesis",
                "title_vi": "#1 Bernhard Riemann & Giả Thuyết Riemann",
                "en_id": "1LDqO4BhL2N1WP9kcjqivIj1ERGNHVQtt",
                "vi_id": "1UtuqZ4fbvfStC5Zagu1MJ5Rm16afL9Vl",
                "vi_audio_id": "1kXCh7BxrsmdqxiWk09Iz08mw8dOyCm8n",
                "has_outro": "auto",
            },
            {
                "num": 2,
                "key": "Ep02_Galois",
                "title_en": "#2 Évariste Galois: The Duel That Created Group Theory",
                "title_vi": "#2 Évariste Galois: Trận Đấu Súng Khai Sinh Lý Thuyết Nhóm",
                "en_id": "1705VEDChsQowBkkWEyqzxYBamg55N-Qk",
                "vi_id": "1Ssk06ipBdrourEARxyEth1a-6OkuOpoS",
                "vi_audio_id": "1gW03WMBFnxVJAyfVkVX5w56b69K7XbiY",
                "has_outro": "auto",
            },
            {
                "num": 3,
                "key": "Ep03_Impossible_Geometry",
                "title_en": "#3 The 3 Impossible Problems of Ancient Geometry",
                "title_vi": "#3 Ba Bài Toán Hình Học Bất Khả Thi Thời Cổ Đại",
                "en_id": "14Z321LUiqhT0VpNhUG0WWigrMMRTcpDI",
                "vi_id": "1sh6z6yOEP1ZRmY2R6Ln9fBCbd0Ts0KWM",
                "vi_audio_id": "",
                "has_outro": "auto",
            },
            {
                "num": 4,
                "key": "Ep04_Calculus",
                "title_en": "#4 The Birth of Calculus: Newton, Leibniz & The Bernoulli Challenge",
                "title_vi": "#4 Cuộc Chiến Giải Tích: Newton, Leibniz & Thử Thách Bernoulli",
                "en_id": "1KWDyNI-SaM1fTBhoSu41jUUiiz7IAKCo",
                "vi_id": "1ioFxZ2EFh9fxcBJX0EeT50LxOpqEGxhf",
                "vi_audio_id": "1202BN_X_rnOmQVYxYcvw27a2DPVju8iQ",
                "has_outro": "auto",
            },
            {
                "num": 5,
                "key": "Ep05_Euler",
                "title_en": "#5 Leonhard Euler: The Blind Master Who Wrote Mathematics in the Dark",
                "title_vi": "#5 Leonhard Euler: Bậc Thầy Mù Viết Toán Trong Bóng Tối",
                "en_id": "1-Ez0Uuqu3zjOQKbNS_bWN6xpst4XfTOD",
                "vi_id": "1my6TOItjtAoJ5Cbsb4Ib4YwdCgyCn-in",
                "vi_audio_id": "1rjoioNbO-dp2gar11B-cH8evWL1wZJPl",
                "has_outro": "auto",
            },
            {
                "num": 6,
                "key": "Ep06_Ramanujan",
                "title_en": "#6 Srinivasa Ramanujan: The Man Who Knew Infinity",
                "title_vi": "#6 Srinivasa Ramanujan: Người Chạm Tới Vô Cực",
                "en_id": "1K61NpL9w1agoGTtmaKSlOAw6e7Qh3FWj",
                "vi_id": "1AzBzAySFX8YH-VDNlgPztJlmdc7lzHvp",
                "vi_audio_id": "1ii6h1VbG45Td6zuMeMtTX0LVZCA6JV5x",
                "has_outro": "auto",
            },
            {
                "num": 7,
                "key": "Ep07_Godel",
                "title_en": "#7 Kurt Gödel: The Theorem That Shattered Mathematical Certainty",
                "title_vi": "#7 Kurt Gödel: Định Lý Phá Vỡ Giấc Mơ Hoàn Hảo Của Toán Học",
                "en_id": "1_bFwuPrJxnIodWeskf2n01Foh_jAbXk0",
                "vi_id": "1LIpnXBBJC08TWXL2uEa6umZVap-tyC3O",
                "vi_audio_id": "1bIG9Gn1CYFK24kNrYe_gTrmX3-YHGEoe",
                "has_outro": "auto",
            },
            {
                "num": 8,
                "key": "Ep08_Turing",
                "title_en": "#8 Alan Turing: The Mind Who Cracked Enigma & Invented Computing",
                "title_vi": "#8 Alan Turing: Bộ Óc Giải Mã Enigma & Khai Sinh Máy Tính",
                "en_id": "1k9rzUVgDW6oodZx7qUmTkQ_jnCau7UW8",
                "vi_id": "1CK7Z8nJi07TdD4zZIn1kJDw61X6rziHY",
                "vi_audio_id": "1kMcjmL_da3FoP-jRcyePAVIra07tYtu9",
                "has_outro": "auto",
            },
            {
                "num": 9,
                "key": "Ep09_Fermat",
                "title_en": "#9 Fermat's Last Theorem: The 358-Year Obsession (1637–1995)",
                "title_vi": "#9 Định Lý Cuối Cùng Của Fermat: 358 Năm Ám Ảnh (1637–1995)",
                "en_id": "1Wd4LdWJrUvdWQJtW9s1Y5q7hecWKulYW",
                "vi_id": "1a_VFi1OoNCiQBjel5wgF-cyjSBX06y0N",
                "vi_audio_id": "1elkG9BTh-PQfFswHXN4d8NH5aup2URw-",
                "has_outro": "auto",
            },
            {
                "num": 10,
                "key": "Ep10_Gauss",
                "title_en": "#10 Carl Friedrich Gauss: The Prince of Mathematics (Season 1 Finale)",
                "title_vi": "#10 Carl Friedrich Gauss: Hoàng Tử Của Toán Học (Tập Kết Mùa 1)",
                "en_id": "1RFFKfT_sofOJGsC_p0Xjpo3fJv9HsXnq",
                "vi_id": "1dmu31mxLykjbMP9s1rBQ5viYFNhak4Y-",
                "vi_audio_id": "1IE718YUqcYmbOH5ccicA-K4l0vfQbMHl",
                "has_outro": "auto",
            },
        ],
    },
    "season_2": {
        "output_prefix": "TLabtool_Season2_Complete_Five_Equations_Of_Physics",
        "title_en": "Season 2 Complete: Five Equations That Changed Physics (Episodes #1–#5)",
        "title_vi": "Mùa 2 Trọn Bộ: 5 Phương Trình Vật Lý Thay Đổi Thế Giới (Tập #1–#5)",
        "episodes": [
            {
                "num": 1,
                "key": "Ep12_Newton",
                "title_en": "#1 Isaac Newton & Universal Gravitation (F = G·Mm/d²)",
                "title_vi": "#1 Isaac Newton & Định Luật Vạn Vật Hấp Dẫn (F = G·Mm/d²)",
                "en_id": "1AMB_VyIHpffp39kC1jeBBKgzpeyprP-J",
                "vi_id": "1bCQhWbwspyJc8oCI1iSh_uzK3iTtBwhG",
                "vi_audio_id": "1euPw-jy5MIJCXaTUlDRS_VqTdBftwtu7",
                "has_outro": False,
            },
            {
                "num": 2,
                "key": "Ep13_Bernoulli",
                "title_en": "#2 Daniel Bernoulli & Hydrodynamic Pressure",
                "title_vi": "#2 Daniel Bernoulli & Áp Suất Thủy Động Lực Học",
                "en_id": "1-l_pk_VM_bZDfx5VRGxHubeQUWwyZQP6",
                "vi_id": "1RcmUQqKZn-gkZAB-khi1TGKgMZmoLmWq",
                "vi_audio_id": "1yXc1E17yI4tlijTdRHTRs_Kf2AQeIui1",
                "has_outro": "auto",
            },
            {
                "num": 3,
                "key": "Ep14_Faraday",
                "title_en": "#3 Michael Faraday & Electromagnetic Induction",
                "title_vi": "#3 Michael Faraday & Cảm Ứng Điện Từ",
                "en_id": "1Wi4Y8JbaQn85sqKmCN-zJJ--akkdJ0Ek",
                "vi_id": "1rwem1sNCo4d7i4RMJKRVfEYdh4_0LGTS",
                "vi_audio_id": "1KxjylPqYoL0ApVsSKqwlaoTnSm5uGLjE",
                "has_outro": "auto",
            },
            {
                "num": 4,
                "key": "Ep15_Clausius",
                "title_en": "#4 Rudolf Clausius & The Arrow of Entropy",
                "title_vi": "#4 Rudolf Clausius & Mũi Tên Entropy",
                "en_id": "1OZynpRSRlX-A2OgTrGHg8SPyV9SRGvJV",
                "vi_id": "",
                "vi_audio_id": "1ebei1LV5yRHx0MzbqKLK-AH2FM4sTL1L",
                "has_outro": "auto",
            },
            {
                "num": 5,
                "key": "Ep16_Einstein",
                "title_en": "#5 Albert Einstein & Special Relativity (E = mc²)",
                "title_vi": "#5 Albert Einstein & Thuyết Tương Đối Hẹp (E = mc²)",
                "en_id": "118vk870ZRgKtXkqlUV7_Whlb-C5j94Z5",
                "vi_id": "1rQRBqp74nQ7dtVtoMvJmrIBkqMpEFwqF",
                "vi_audio_id": "1pcZyPNysLhl7yqKyi4pf-JiX_bXpMSfi",
                "has_outro": "auto",
            },
        ],
    },
    "season_3": {
        "output_prefix": "TLabtool_Season3_Complete_The_Code_Of_Life",
        "title_en": "Season 3 Complete: The Code of Life — From Microbes to DNA (Episodes #18–#22)",
        "title_vi": "Mùa 3 Trọn Bộ: Mật Mã Sự Sống — Từ Vi Sinh Vật Đến Chuỗi Xoắn Kép ADN (Tập #18–#22)",
        "folder_root_id": "1AAkgdYE7FByO--zJs6DS7C7f0lrBYlsp",
        "episodes": [
            {
                "num": 1,
                "key": "Ep18_Pasteur",
                "folder": "Tap_18_Louis_Pasteur",
                "title_en": "#18 Louis Pasteur: The Battle Against the Invisible World",
                "title_vi": "#18 Louis Pasteur: Cuộc Chiến Chống Lại Thế Giới Vô Hình",
                "en_id": "1JqaegYcMJvV3v2bShFmcR-djsa2tFrYX",
                "vi_id": "1cb0SmXmzlK6_9YdwwkK7bar1gNe6lp9E",
                "vi_audio_id": "1WUxQDGiasXJFu3NipAMOsr3KPFl0_rAr",
                "has_outro": "auto",
            },
            {
                "num": 2,
                "key": "Ep19_Darwin",
                "folder": "Tap_19_Charles_Darwin",
                "title_en": "#19 Charles Darwin: The Voyage That Rewrote Life",
                "title_vi": "#19 Charles Darwin: Hải Trình Viết Lại Sự Sống",
                "en_id": "1euc5CXZsw8aJkCzTePzqTjbXOCDxyTyU",
                "vi_id": "1CXEGP_CoBCcRM90MQ3CpYPEssILeGsnH",
                "vi_audio_id": "11O1w203BRiaJ0NCPBKkR0yqqMdmTqD05",
                "has_outro": "auto",
            },
            {
                "num": 3,
                "key": "Ep20_Mendel",
                "folder": "Tap_20_Gregor_Mendel",
                "title_en": "#20 Gregor Mendel: The Silent Monk Who Counted Heredity",
                "title_vi": "#20 Gregor Mendel: Tu Sĩ Thầm Lặng Đếm Quy Luật Di Truyền",
                "en_id": "1q8VkC6htowEiRwes8f-B4U-GvzFCe9t-",
                "vi_id": "1EKJuH6351erJ5t4B2SYfCDUoLDhg4dPq",
                "vi_audio_id": "19MelrJ0HWH67AqIzN0OqgJEVOC2CTOy2",
                "has_outro": "auto",
            },
            {
                "num": 4,
                "key": "Ep21_Morgan",
                "folder": "Tap_21_Thomas_Hunt_Morgan",
                "title_en": "#21 Thomas Hunt Morgan: The Fly Room & The Map of Chromosomes",
                "title_vi": "#21 Thomas Hunt Morgan: Căn Phòng Ruồi Giấm & Bản Đồ Nhiễm Sắc Thể",
                "en_id": "1G9zuTfOczn38MMMa16irCBnf65RJNlfX",
                "vi_id": "1QJdql42Lc62KwgcTNvQINeQ9729Uvhoz",
                "vi_audio_id": "1GVfkvN2FHv6raCZ-_SeSjTQ-dIoNn8-o",
                "has_outro": "auto",
            },
            {
                "num": 5,
                "key": "Ep22_Franklin",
                "folder": "Tap_22_Rosalind_Franklin",
                "title_en": "#22 Rosalind Franklin & Photograph 51: The Unseen Architect of DNA",
                "title_vi": "#22 Rosalind Franklin & Bức Ảnh 51: Kiến Trúc Sư Bị Lãng Quên Của ADN",
                "en_id": "1fEtDhi9d6D7Sw01GXt0g0A5Dhdxrzg_z",
                "vi_id": "1RwGjQ3x5EEb-J36O81q21FuR2ZiCuGZK",
                "vi_audio_id": "1mcI4PdT2apEWM8RNmLvJtNBIYT3G3RN5",
                "has_outro": "auto",
            },
        ],
    },
}


def run_cmd(cmd: List[str], check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        check=check,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def probe_duration(path: Path) -> float:
    dur = _probe_duration_opt(path)
    return float(dur) if dur is not None else 0.0


def resolve_latest_output_id(
    folder_root_id: str, ep_folder: str, kind: str, remote: str = "gdrive:"
) -> Optional[str]:
    """Query Drive episode output/ folder for the newest non-draft EN, VI, or Full_Audio_VI file ID."""
    if not folder_root_id or not ep_folder:
        return None
    patterns = {
        "en": r"(?:^|_)full_en(?:_[^.]*)?\.mp4$",
        "vi": r"(?:^|_)full_vi(?:_[^.]*)?\.mp4$",
        "vi_audio": r"(?:^|_)full_audio_vi(?:_[^.]*)?\.mp3$",
    }
    rx_str = patterns.get(kind)
    if not rx_str:
        return None
    rx = re.compile(rx_str, re.IGNORECASE)
    res = run_cmd(
        ["rclone", "lsjson", f"{remote}{ep_folder}/output", f"--drive-root-folder-id={folder_root_id}"],
        check=False,
        capture=True,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return None
    try:
        items = json.loads(res.stdout)
    except Exception:
        return None
    cands = []
    for it in items:
        if it.get("IsDir"):
            continue
        name = str(it.get("Name", ""))
        low = name.lower()
        if any(skip in low for skip in ("draft", "demo", "preview", "short_")):
            continue
        if int(it.get("Size", 0)) < 100_000:
            continue
        if rx.search(low):
            cands.append(it)
    if not cands:
        return None
    cands.sort(key=lambda x: str(x.get("ModTime", "")), reverse=True)
    chosen = cands[0]
    print(f"  [DYNAMIC RESOLVE] {ep_folder} ({kind}) -> {chosen['Name']} (id={chosen['ID']})")
    return str(chosen["ID"])


def download_by_file_id(file_id: str, dest_path: Path, remote: str = "gdrive:") -> Path:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if dest_path.exists() and dest_path.stat().st_size > 100_000:
        print(f"  [CACHE] {dest_path.name} ({dest_path.stat().st_size / 1e6:.1f} MB)")
        return dest_path

    cmd = ["rclone", "backend", "copyid", remote, file_id, str(dest_path)]
    print(f"  [PULL] file_id={file_id} -> {dest_path.name}")
    res = run_cmd(cmd, check=False, capture=True)
    if res.returncode != 0 or not dest_path.exists():
        cmd2 = ["rclone", "backend", "copyid", remote, file_id, str(dest_path), "--drive-shared-with-me"]
        res2 = run_cmd(cmd2, check=False, capture=True)
        if res2.returncode != 0 or not dest_path.exists():
            raise RuntimeError(
                f"Failed to download Drive file_id={file_id}.\n"
                f"Attempt 1 stderr: {res.stderr}\nAttempt 2 stderr: {res2.stderr}\n"
                f"Ensure the Google account in RCLONE_CONF has access to both tlabtool & trungyds folders."
            )
    print(f"  [OK] Downloaded {dest_path.name} ({dest_path.stat().st_size / 1e6:.1f} MB)")
    return dest_path


def extract_rgb_vector(video_path: Path, timestamp_s: float) -> Optional[bytes]:
    ts = max(0.0, timestamp_s)
    res = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            f"{ts:.2f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-vf",
            "scale=64:36",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if res.returncode != 0 or len(res.stdout) < 64 * 36 * 3:
        return None
    return res.stdout[: 64 * 36 * 3]


def frame_similarity(buf_a: bytes, buf_b: bytes) -> float:
    if not buf_a or not buf_b or len(buf_a) != len(buf_b):
        return 0.0
    mad = sum(abs(a - b) for a, b in zip(buf_a, buf_b)) / (len(buf_a) * 255.0)
    return max(0.0, 1.0 - mad)


def detect_universal_outro(video_path: Path, outro_ref_frames: List[Tuple[float, bytes]]) -> Tuple[bool, float]:
    dur = probe_duration(video_path)
    if dur < OUTRO_DURATION_S + 20.0 or not outro_ref_frames:
        return False, 0.0
    scores = []
    for offset_from_end, ref_buf in outro_ref_frames:
        sample_ts = dur - offset_from_end
        cand_buf = extract_rgb_vector(video_path, sample_ts)
        if cand_buf:
            scores.append(frame_similarity(cand_buf, ref_buf))
    if not scores:
        return False, 0.0
    avg_sim = sum(scores) / len(scores)
    return (avg_sim >= 0.88), avg_sim


def format_timestamp(seconds: float) -> str:
    total = int(round(max(0.0, seconds)))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def normalize_segment(
    src_video: Path,
    out_mp4: Path,
    trim_duration_s: Optional[float],
    audio_override: Optional[Path] = None,
    fade_in_s: float = 0.8,
    fade_out_s: float = 1.0,
    preset: str = "fast",
    crf: int = 18,
) -> float:
    dur = trim_duration_s if trim_duration_s is not None else probe_duration(src_video)
    fade_out_start = max(0.0, dur - fade_out_s)

    vf_parts = [
        "scale=1920:1080:force_original_aspect_ratio=decrease",
        "pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black",
        "fps=24",
        "format=yuv420p",
    ]
    if fade_in_s > 0:
        vf_parts.append(f"fade=t=in:st=0:d={fade_in_s:.2f}")
    if fade_out_s > 0:
        vf_parts.append(f"fade=t=out:st={fade_out_start:.2f}:d={fade_out_s:.2f}")
    vf = ",".join(vf_parts)

    af_parts = ["aresample=44100", "aformat=sample_fmts=fltp:channel_layouts=stereo"]
    if fade_in_s > 0:
        af_parts.append(f"afade=t=in:st=0:d={fade_in_s:.2f}")
    if fade_out_s > 0:
        af_parts.append(f"afade=t=out:st={fade_out_start:.2f}:d={fade_out_s:.2f}")
    af = ",".join(af_parts)

    cmd = ["ffmpeg", "-y", "-i", str(src_video)]
    if audio_override is not None:
        cmd.extend(["-i", str(audio_override), "-map", "0:v:0", "-map", "1:a:0"])
    else:
        cmd.extend(["-map", "0:v:0", "-map", "0:a:0"])

    if trim_duration_s is not None:
        cmd.extend(["-t", f"{trim_duration_s:.3f}"])

    cmd.extend(
        [
            "-vf",
            vf,
            "-af",
            af,
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-profile:v",
            "high",
            "-level:v",
            "4.1",
            "-pix_fmt",
            "yuv420p",
            "-r",
            "24",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ]
    )
    run_cmd(cmd, check=True)
    return probe_duration(out_mp4)


def normalize_audio_segment(
    src_audio: Path,
    out_m4a: Path,
    target_duration_s: float,
    fade_in_s: float = 0.0,
    fade_out_s: float = 0.9,
) -> float:
    """Normalize audio to 44.1kHz stereo AAC and lock duration to match EN video segment."""
    fade_out_start = max(0.0, target_duration_s - fade_out_s)
    af_parts = [
        "aresample=44100",
        "aformat=sample_fmts=fltp:channel_layouts=stereo",
        "apad",
    ]
    if fade_in_s > 0:
        af_parts.append(f"afade=t=in:st=0:d={fade_in_s:.2f}")
    if fade_out_s > 0:
        af_parts.append(f"afade=t=out:st={fade_out_start:.2f}:d={fade_out_s:.2f}")
    af = ",".join(af_parts)

    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(src_audio),
            "-vn",
            "-t",
            f"{target_duration_s:.3f}",
            "-af",
            af,
            "-c:a",
            "aac",
            "-b:a",
            "256k",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(out_m4a),
        ],
        check=True,
    )
    return probe_duration(out_m4a)


def build_silent_audio_segment(out_m4a: Path, duration_s: float) -> float:
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-t",
            f"{duration_s:.3f}",
            "-c:a",
            "aac",
            "-b:a",
            "256k",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(out_m4a),
        ],
        check=True,
    )
    return probe_duration(out_m4a)


def build_outro_segment(outro_mp4: Path, out_seg: Path, preset: str = "fast", crf: int = 18) -> float:
    """Normalize mute Universal Outro with silent stereo track if final episode lacked one."""
    dur = probe_duration(outro_mp4)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(outro_mp4),
        "-f",
        "lavfi",
        "-i",
        "anullsrc=channel_layout=stereo:sample_rate=44100",
        "-t",
        f"{dur:.3f}",
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-vf",
        "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black,fps=24,format=yuv420p,fade=t=in:st=0:d=0.6",
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-r",
        "24",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-shortest",
        str(out_seg),
    ]
    run_cmd(cmd, check=True)
    return probe_duration(out_seg)


def concat_segments(segment_paths: List[Path], final_mp4: Path) -> None:
    list_txt = final_mp4.parent / f"{final_mp4.stem}_concat.txt"
    with list_txt.open("w", encoding="utf-8") as f:
        for seg in segment_paths:
            escaped = str(seg.resolve()).replace("\\", "/").replace("'", "'\\''")
            f.write(f"file '{escaped}'\n")
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_txt),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(final_mp4),
        ],
        check=True,
    )
    list_txt.unlink(missing_ok=True)


def stitch_vi_audio_only(
    season_key: str,
    work_dir: Path,
    out_dir: Path,
    remote: str,
    ref_seg_durs: Dict[str, float],
    ref_outro_appended: bool,
) -> Tuple[Path, Path]:
    """Fast audio-only stitcher for Full_Audio_VI.mp3 synced 1:1 to Full_EN.mp4."""
    cfg = SEASON_CATALOG[season_key]
    episodes = cfg["episodes"]
    total_eps = len(episodes)

    seg_dir = work_dir / "segments_vi_audio"
    raw_dir = work_dir / "raw_vi_audio"
    seg_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)

    segment_paths: List[Path] = []
    chapters: List[str] = []
    cursor_s = 0.0

    print(f"\n================ STITCHING {season_key.upper()} (VI AUDIO ONLY) ================")
    for idx, ep in enumerate(episodes):
        is_first = idx == 0
        is_last = idx == total_eps - 1
        ep_key = ep["key"]
        title = ep["title_vi"]
        print(f"\n--- [{idx + 1}/{total_eps}] {title} ---")

        vi_audio_id = ep.get("vi_audio_id", "")
        if cfg.get("folder_root_id") and ep.get("folder"):
            vi_audio_id = resolve_latest_output_id(cfg["folder_root_id"], ep["folder"], "vi_audio", remote=remote) or vi_audio_id
        if vi_audio_id:
            src_aud_path = download_by_file_id(vi_audio_id, raw_dir / f"{ep_key}_vi.mp3", remote=remote)
        else:
            # Ep03 fallback: pull VI video once and extract audio stream without video re-encode
            vi_vid_id = ep["vi_id"]
            if cfg.get("folder_root_id") and ep.get("folder"):
                vi_vid_id = resolve_latest_output_id(cfg["folder_root_id"], ep["folder"], "vi", remote=remote) or vi_vid_id
            raw_vid_path = download_by_file_id(vi_vid_id, raw_dir / f"{ep_key}_vi.mp4", remote=remote)
            src_aud_path = raw_dir / f"{ep_key}_vi.mp3"
            run_cmd(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(raw_vid_path),
                    "-vn",
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "192k",
                    "-ar",
                    "44100",
                    "-ac",
                    "2",
                    str(src_aud_path),
                ],
                check=True,
            )
            raw_vid_path.unlink(missing_ok=True)

        orig_aud_dur = probe_duration(src_aud_path)
        if ep_key in ref_seg_durs:
            target_dur = ref_seg_durs[ep_key]
            print(f"  [SYNC TO EN] raw_vi={orig_aud_dur:.2f}s -> locked_en_seg={target_dur:.2f}s")
        else:
            has_outro = bool(ep.get("has_outro") is True)
            if not is_last and has_outro and orig_aud_dur > OUTRO_DURATION_S + 20.0:
                target_dur = orig_aud_dur - OUTRO_DURATION_S
            else:
                target_dur = orig_aud_dur
            print(f"  [NO EN REF] raw_vi={orig_aud_dur:.2f}s -> target={target_dur:.2f}s")

        seg_path = seg_dir / f"{idx + 1:02d}_{ep_key}_vi.m4a"
        seg_dur = normalize_audio_segment(
            src_audio=src_aud_path,
            out_m4a=seg_path,
            target_duration_s=target_dur,
            fade_in_s=0.0 if is_first else 0.7,
            fade_out_s=0.0 if (is_last and not ref_outro_appended) else 0.9,
        )
        chapters.append(f"{format_timestamp(cursor_s)} {title}")
        cursor_s += seg_dur
        segment_paths.append(seg_path)
        src_aud_path.unlink(missing_ok=True)

    if ref_outro_appended:
        print("  [APPEND OUTRO SILENCE] Appending 24s silent audio to match Full_EN.mp4 Outro.")
        outro_aud = seg_dir / "99_Universal_Outro_vi.m4a"
        outro_dur = build_silent_audio_segment(outro_aud, OUTRO_DURATION_S)
        chapters.append(f"{format_timestamp(cursor_s)} Outro & TLabtool Credits")
        cursor_s += outro_dur
        segment_paths.append(outro_aud)

    mp3_path = out_dir / f"{cfg['output_prefix']}_Full_Audio_VI.mp3"
    list_txt = seg_dir / "concat_vi_audio.txt"
    with list_txt.open("w", encoding="utf-8") as f:
        for seg in segment_paths:
            escaped = str(seg.resolve()).replace("\\", "/").replace("'", "'\\''")
            f.write(f"file '{escaped}'\n")

    print(f"\n[CONCAT AUDIO-VI] Stitching {len(segment_paths)} audio segments -> {mp3_path.name}")
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_txt),
            "-c:a",
            "libmp3lame",
            "-b:a",
            "192k",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(mp3_path),
        ],
        check=True,
    )
    final_dur = probe_duration(mp3_path)
    print(f"[DONE] {mp3_path.name} | Duration: {format_timestamp(final_dur)} ({mp3_path.stat().st_size / 1e6:.1f} MB)")

    chap_path = out_dir / f"{cfg['output_prefix']}_Chapters_VI.txt"
    chap_path.write_text("\n".join(chapters) + "\n", encoding="utf-8")
    print(f"[CHAPTERS] Saved {chap_path.name}")

    shutil.rmtree(seg_dir, ignore_errors=True)
    shutil.rmtree(raw_dir, ignore_errors=True)
    return mp3_path, chap_path


def stitch_language(
    season_key: str,
    lang: str,
    work_dir: Path,
    out_dir: Path,
    outro_ref_path: Path,
    outro_ref_frames: List[Tuple[float, bytes]],
    remote: str,
    preset: str,
    crf: int,
) -> Tuple[Path, Path, Dict[str, float], bool]:
    cfg = SEASON_CATALOG[season_key]
    episodes = cfg["episodes"]
    total_eps = len(episodes)

    seg_dir = work_dir / f"segments_{lang}"
    raw_dir = work_dir / f"raw_{lang}"
    seg_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)

    segment_paths: List[Path] = []
    chapters: List[str] = []
    seg_durs: Dict[str, float] = {}
    outro_appended = False
    cursor_s = 0.0

    print(f"\n================ STITCHING {season_key.upper()} ({lang.upper()}) ================")
    for idx, ep in enumerate(episodes):
        is_first = idx == 0
        is_last = idx == total_eps - 1
        ep_key = ep["key"]
        title = ep[f"title_{lang}"]

        print(f"\n--- [{idx + 1}/{total_eps}] {title} ---")
        raw_vid_id = ep[f"{lang}_id"]
        if cfg.get("folder_root_id") and ep.get("folder"):
            raw_vid_id = resolve_latest_output_id(cfg["folder_root_id"], ep["folder"], lang, remote=remote) or raw_vid_id
        audio_override_path: Optional[Path] = None

        if raw_vid_id:
            raw_vid_path = download_by_file_id(raw_vid_id, raw_dir / f"{ep_key}_{lang}.mp4", remote=remote)
        else:
            print(f"  [MUX-VI] No separate {lang.upper()} video for {ep_key}; pulling EN video + Full_Audio_VI.mp3")
            en_id = ep["en_id"]
            vi_aud_id = ep["vi_audio_id"]
            if cfg.get("folder_root_id") and ep.get("folder"):
                en_id = resolve_latest_output_id(cfg["folder_root_id"], ep["folder"], "en", remote=remote) or en_id
                vi_aud_id = resolve_latest_output_id(cfg["folder_root_id"], ep["folder"], "vi_audio", remote=remote) or vi_aud_id
            raw_vid_path = download_by_file_id(en_id, raw_dir / f"{ep_key}_en_for_vi.mp4", remote=remote)
            audio_override_path = download_by_file_id(
                vi_aud_id, raw_dir / f"{ep_key}_vi.mp3", remote=remote
            )

        orig_dur = probe_duration(raw_vid_path)
        has_outro_setting = ep.get("has_outro", "auto")
        if has_outro_setting == "auto":
            detected_outro, sim = detect_universal_outro(raw_vid_path, outro_ref_frames)
            print(f"  [OUTRO CHECK] duration={orig_dur:.2f}s | similarity={sim:.3f} -> has_outro={detected_outro}")
        else:
            detected_outro = bool(has_outro_setting)
            print(f"  [OUTRO CHECK] duration={orig_dur:.2f}s | explicit has_outro={detected_outro}")

        trim_to: Optional[float] = None
        if not is_last and detected_outro:
            trim_to = max(10.0, orig_dur - OUTRO_DURATION_S)
            print(f"  [TRIM OUTRO] Stripping {OUTRO_DURATION_S:.1f}s Universal Outro -> {trim_to:.2f}s")
        elif is_last:
            print(f"  [FINAL EP] Keeping full ending (has_outro={detected_outro})")

        seg_path = seg_dir / f"{idx + 1:02d}_{ep_key}_{lang}.mp4"
        seg_dur = normalize_segment(
            src_video=raw_vid_path,
            out_mp4=seg_path,
            trim_duration_s=trim_to,
            audio_override=audio_override_path,
            fade_in_s=0.0 if is_first else 0.7,
            fade_out_s=0.0 if (is_last and detected_outro) else 0.9,
            preset=preset,
            crf=crf,
        )

        seg_durs[ep_key] = seg_dur
        chapters.append(f"{format_timestamp(cursor_s)} {title}")
        cursor_s += seg_dur
        segment_paths.append(seg_path)

        raw_vid_path.unlink(missing_ok=True)
        if audio_override_path:
            audio_override_path.unlink(missing_ok=True)

        if is_last and not detected_outro:
            print("  [APPEND SINGLE OUTRO] Final episode lacked Universal Outro -> appending 1 official 24s Outro.")
            outro_seg = seg_dir / f"99_Universal_Outro_{lang}.mp4"
            outro_dur = build_outro_segment(outro_ref_path, outro_seg, preset=preset, crf=crf)
            chapters.append(f"{format_timestamp(cursor_s)} Outro & TLabtool Credits")
            cursor_s += outro_dur
            segment_paths.append(outro_seg)
            outro_appended = True

    final_mp4 = out_dir / f"{cfg['output_prefix']}_Full_{lang.upper()}.mp4"
    print(f"\n[CONCAT] Stitching {len(segment_paths)} normalized episodes -> {final_mp4.name}")
    concat_segments(segment_paths, final_mp4)
    final_dur = probe_duration(final_mp4)
    print(f"[DONE] {final_mp4.name} | Duration: {format_timestamp(final_dur)} ({final_mp4.stat().st_size / 1e9:.2f} GB)")

    chap_path = out_dir / f"{cfg['output_prefix']}_Chapters_{lang.upper()}.txt"
    chap_path.write_text("\n".join(chapters) + "\n", encoding="utf-8")
    print(f"[CHAPTERS] Saved {chap_path.name}")

    if lang == "vi":
        mp3_path = out_dir / f"{cfg['output_prefix']}_Full_Audio_VI.mp3"
        print(f"[AUDIO-VI] Extracting {mp3_path.name} for YouTube multi-language audio...")
        run_cmd(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(final_mp4),
                "-vn",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                "-ar",
                "44100",
                "-ac",
                "2",
                str(mp3_path),
            ],
            check=True,
        )

    shutil.rmtree(seg_dir, ignore_errors=True)
    shutil.rmtree(raw_dir, ignore_errors=True)
    return final_mp4, chap_path, seg_durs, outro_appended


def push_to_drive(local_file: Path, dest_folder_id: str, remote: str = "gdrive:") -> None:
    print(f"[PUSH] Uploading {local_file.name} -> Drive folder {dest_folder_id}")
    cmd = [
        "rclone",
        "copy",
        str(local_file),
        f"{remote}Season_Marathons/",
        f"--drive-root-folder-id={dest_folder_id}",
        "--transfers=2",
        "--stats-one-line",
        "-v",
    ]
    res = run_cmd(cmd, check=False, capture=True)
    if res.returncode != 0:
        cmd2 = cmd + ["--drive-shared-with-me"]
        run_cmd(cmd2, check=True)
    print(f"[PUSH OK] {local_file.name}")


def main() -> None:
    parser = argparse.ArgumentParser(description="TLabtool Season Marathon Stitcher (Single Outro + Audio-Only VI)")
    parser.add_argument("--season", choices=sorted(SEASON_CATALOG.keys()), required=True)
    parser.add_argument(
        "--langs",
        default="en,vi_audio",
        help="Comma-separated targets: en, vi, vi_audio (default: en,vi_audio)",
    )
    parser.add_argument("--work_dir", default="work_marathon")
    parser.add_argument("--out_dir", default="output_marathon")
    parser.add_argument("--remote", default="gdrive:")
    parser.add_argument("--dest_folder_id", default=DEFAULT_DEST_FOLDER_ID)
    parser.add_argument("--preset", default="fast")
    parser.add_argument("--crf", type=int, default=18)
    parser.add_argument("--skip_upload", action="store_true")
    args, _ = parser.parse_known_args()

    work_dir = Path(args.work_dir)
    out_dir = Path(args.out_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    langs = [x.strip().lower() for x in args.langs.split(",") if x.strip().lower() in ("en", "vi", "vi_audio")]
    need_video = any(x in ("en", "vi") for x in langs)

    outro_ref_path = None
    outro_ref_frames: List[Tuple[float, bytes]] = []
    if need_video:
        outro_ref_path = download_by_file_id(
            OUTRO_FILE_ID, work_dir / "TLabtool_Cinema_Outro_Mute.mp4", remote=args.remote
        )
        outro_dur = probe_duration(outro_ref_path)
        for offset_from_end in (18.0, 12.0, 6.0):
            buf = extract_rgb_vector(outro_ref_path, max(0.0, outro_dur - offset_from_end))
            if buf:
                outro_ref_frames.append((offset_from_end, buf))
        print(f"[OUTRO REF] Loaded {len(outro_ref_frames)} reference frames from Universal Outro ({outro_dur:.2f}s).")

    ref_seg_durs: Dict[str, float] = {}
    ref_outro_appended = False

    # Always run video languages before vi_audio so vi_audio locks 1:1 to EN segment durations
    ordered_langs = [x for x in ("en", "vi", "vi_audio") if x in langs]
    for lang in ordered_langs:
        if lang in ("en", "vi"):
            assert outro_ref_path is not None
            final_mp4, chap_path, seg_durs, outro_appended = stitch_language(
                season_key=args.season,
                lang=lang,
                work_dir=work_dir,
                out_dir=out_dir,
                outro_ref_path=outro_ref_path,
                outro_ref_frames=outro_ref_frames,
                remote=args.remote,
                preset=args.preset,
                crf=args.crf,
            )
            if lang == "en":
                ref_seg_durs = seg_durs
                ref_outro_appended = outro_appended
            if not args.skip_upload:
                push_to_drive(final_mp4, args.dest_folder_id, remote=args.remote)
                push_to_drive(chap_path, args.dest_folder_id, remote=args.remote)
                if lang == "vi":
                    mp3_path = out_dir / f"{SEASON_CATALOG[args.season]['output_prefix']}_Full_Audio_VI.mp3"
                    if mp3_path.exists():
                        push_to_drive(mp3_path, args.dest_folder_id, remote=args.remote)
                        mp3_path.unlink(missing_ok=True)
                final_mp4.unlink(missing_ok=True)
        elif lang == "vi_audio":
            mp3_path, chap_path = stitch_vi_audio_only(
                season_key=args.season,
                work_dir=work_dir,
                out_dir=out_dir,
                remote=args.remote,
                ref_seg_durs=ref_seg_durs,
                ref_outro_appended=ref_outro_appended,
            )
            if not args.skip_upload:
                push_to_drive(mp3_path, args.dest_folder_id, remote=args.remote)
                push_to_drive(chap_path, args.dest_folder_id, remote=args.remote)
                mp3_path.unlink(missing_ok=True)

    print("\n✅ HOÀN TẤT NỐI TRỌN BỘ MÙA PHIM (CHỈ 1 OUTRO DUY NHẤT Ở TẬP CUỐI)!")


if __name__ == "__main__":
    main()
