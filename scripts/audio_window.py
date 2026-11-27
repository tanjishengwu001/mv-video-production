"""Read a sample-accurate window on the source audio clock."""

import math
import subprocess

import numpy as np


SAMPLE_RATE = 16_000


def read_window(path, start, end):
    if not math.isfinite(start) or start < 0:
        raise ValueError("The start time must be finite and nonnegative.")
    if end is not None and (not math.isfinite(end) or end <= start):
        raise ValueError("The end time must be finite and greater than the start time.")

    start_sample = round(start * SAMPLE_RATE)
    trim = f"atrim=start_sample={start_sample}"
    if end is not None:
        trim += f":end_sample={round(end * SAMPLE_RATE)}"

    command = [
        "ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0",
        "-vn", "-af", f"aresample={SAMPLE_RATE},{trim}",
        "-ac", "1", "-f", "f32le", "pipe:1",
    ]
    result = subprocess.run(command, capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace").strip())
    audio = np.frombuffer(result.stdout, dtype="<f4").copy()
    if len(audio) < SAMPLE_RATE // 10:
        raise ValueError("The selected window contains less than 0.1 seconds of audio.")
    return start_sample / SAMPLE_RATE, audio
