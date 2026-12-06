"""Shared synthetic media fixtures for fast real-FFmpeg tests."""

from __future__ import annotations

import subprocess
from pathlib import Path
from PIL import Image


def make_test_image(path: Path, size: tuple[int, int] = (1280, 720), color: tuple[int, int, int] = (90, 72, 54)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, color)
    im.save(path, quality=85)
    return path


def make_test_audio(path: Path, duration_s: float = 4.0, freq_hz: int = 330) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-nostdin", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency={freq_hz}:sample_rate=44100:duration={duration_s:.3f}",
            "-ac", "2", "-c:a", "libmp3lame", "-b:a", "128k", str(path),
        ],
        check=True,
        encoding="utf-8",
        errors="replace",
    )
    return path


def make_test_video(
    path: Path,
    duration_s: float = 4.0,
    width: int = 1280,
    height: int = 720,
    fps: int = 24,
    with_audio: bool = True,
    color: str = "0x354052",
    freq_hz: int = 440,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-nostdin", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s={width}x{height}:r={fps}:d={duration_s:.3f}",
    ]
    if with_audio:
        cmd += [
            "-f", "lavfi", "-i", f"sine=frequency={freq_hz}:sample_rate=44100:duration={duration_s:.3f}",
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        ]
    else:
        cmd += ["-an"]
    cmd += [
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p",
        "-shortest", str(path),
    ]
    subprocess.run(cmd, check=True, encoding="utf-8", errors="replace")
    return path
