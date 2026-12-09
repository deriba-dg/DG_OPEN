"""Still frames of the stimulus videos, for the film strip above the time figures.

Frames are cut with ffmpeg: the one on PATH if there is one, else the binary that
the imageio-ffmpeg package ships. Without either, there is simply no strip.
"""
from __future__ import annotations

import io
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np

from .protocol import Protocol

VIDEO_EXT = {".mp4", ".m4v", ".mov", ".avi", ".mkv", ".webm", ".wmv", ".ogv", ".mpg", ".mpeg"}
SECONDS_PER_FRAME = 4.0  # about one still per this many seconds …
MIN_FRAMES, MAX_FRAMES = 3, 8  # … within these limits per phase


@lru_cache(maxsize=1)
def ffmpeg_exe() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - optional
        return None


@lru_cache(maxsize=256)
def _frame(path: str, mtime: float, t: float, width: int) -> np.ndarray | None:
    exe = ffmpeg_exe()
    if exe is None:
        return None
    try:
        out = subprocess.run([exe, "-v", "error", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
                              "-vf", f"scale={width}:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                             capture_output=True, timeout=20).stdout
        if not out:
            return None
        from matplotlib import image as mpimg
        return mpimg.imread(io.BytesIO(out), format="png")
    except Exception:  # noqa: BLE001 - a missing still must never break an analysis
        return None


def frame(path: Path, t: float, width: int = 320) -> np.ndarray | None:
    """The video frame at t seconds as an image array, or None."""
    try:
        return _frame(str(path), path.stat().st_mtime, round(float(t), 2), width)
    except OSError:
        return None


def strips(protocol: Protocol) -> dict[str, list[tuple[float, float, np.ndarray]]]:
    """Per condition: [(t0, t1, image)] on the trial's planned timeline — the stills
    of each video phase, each covering the stretch of time it stands for."""
    out: dict[str, list] = {}
    for c in protocol.conditions:
        off = 0.0
        for ph in protocol.phases:
            f = protocol.media_for(ph, c)
            if f is not None and f.suffix.lower() in VIDEO_EXT and f.exists():
                n = int(np.clip(round(ph.duration / SECONDS_PER_FRAME), MIN_FRAMES, MAX_FRAMES))
                step = ph.duration / n
                for k in range(n):
                    img = frame(f, (k + 0.5) * step)
                    if img is not None:
                        out.setdefault(c.id, []).append((off + k * step, off + (k + 1) * step, img))
            off += ph.duration
    return out
