#!/usr/bin/env python3
"""Estimate the fixed waveform lag between an input clip and a generated clip."""

import argparse
from fractions import Fraction
import json
import math
import subprocess

import numpy as np
from scipy.signal import correlate, correlation_lags


SAMPLE_RATE = 16_000


def read_audio(path):
    command = [
        "ffmpeg", "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0",
        "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "pipe:1",
    ]
    result = subprocess.run(command, capture_output=True, check=True)
    return np.frombuffer(result.stdout, dtype="<f4").astype(np.float64)


def range_totals(samples, starts, ends):
    sums = np.concatenate(([0.0], np.cumsum(samples)))
    squares = np.concatenate(([0.0], np.cumsum(samples * samples)))
    return sums[ends] - sums[starts], squares[ends] - squares[starts]


def measure(reference, generated, max_lag):
    minimum_length = min(len(reference), len(generated))
    if minimum_length < SAMPLE_RATE // 10:
        raise ValueError("Each input needs at least 0.1 seconds of audio.")
    if not np.all(np.isfinite(reference)) or not np.all(np.isfinite(generated)):
        raise ValueError("An audio stream contains non-finite samples.")

    reference = reference - reference.mean()
    generated = generated - generated.mean()
    candidate_lags = correlation_lags(len(generated), len(reference))
    in_range = np.abs(candidate_lags) <= max_lag
    lags = candidate_lags[in_range]
    products = correlate(generated, reference, method="fft")[in_range]

    # Positive lag pairs reference sample zero with a later generated sample.
    generated_start = np.maximum(lags, 0)
    reference_start = np.maximum(-lags, 0)
    overlap = np.minimum(len(generated) - generated_start, len(reference) - reference_start)
    enough_audio = overlap >= max(SAMPLE_RATE // 10, math.ceil(minimum_length * 0.5))
    lags = lags[enough_audio]
    products = products[enough_audio]
    generated_start = generated_start[enough_audio]
    reference_start = reference_start[enough_audio]
    overlap = overlap[enough_audio]

    gen_sum, gen_squares = range_totals(generated, generated_start, generated_start + overlap)
    ref_sum, ref_squares = range_totals(reference, reference_start, reference_start + overlap)
    gen_energy = gen_squares - gen_sum**2 / overlap
    ref_energy = ref_squares - ref_sum**2 / overlap
    valid = (gen_energy > 1e-12) & (ref_energy > 1e-12)
    if not np.any(valid):
        raise ValueError("No candidate has enough non-silent audio in both inputs.")

    normalized = (products[valid] - gen_sum[valid] * ref_sum[valid] / overlap[valid]) / np.sqrt(
        gen_energy[valid] * ref_energy[valid]
    )
    best = int(np.argmax(normalized))
    return int(lags[valid][best]), float(np.clip(normalized[best], -1, 1)), int(overlap[valid][best])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", help="Input WAV or video containing the reference audio")
    parser.add_argument("generated", help="Generated audio or a video containing it")
    parser.add_argument("--fps", type=Fraction, help="Optional timeline frame rate, e.g. 24 or 24000/1001")
    parser.add_argument("--max-lag", type=float, default=0.5, metavar="SECONDS", help="Search radius (default 0.5)")
    args = parser.parse_args()
    if not math.isfinite(args.max_lag) or args.max_lag <= 0:
        parser.error("--max-lag must be finite and positive")
    if args.fps is not None and args.fps <= 0:
        parser.error("--fps must be positive")

    try:
        reference = read_audio(args.reference)
        generated = read_audio(args.generated)
        lag, correlation, overlap = measure(reference, generated, round(args.max_lag * SAMPLE_RATE))
    except subprocess.CalledProcessError as error:
        parser.exit(1, error.stderr.decode(errors="replace").strip() + "\n")
    except (FileNotFoundError, ValueError) as error:
        parser.exit(1, str(error) + "\n")

    lag_seconds = lag / SAMPLE_RATE
    report = {
        "lag_seconds_generated_minus_reference": lag_seconds,
        "waveform_correlation": correlation,
        "overlap_seconds": overlap / SAMPLE_RATE,
        "reference_seconds": len(reference) / SAMPLE_RATE,
        "generated_seconds": len(generated) / SAMPLE_RATE,
        "search_radius_seconds": args.max_lag,
    }
    if args.fps is not None:
        report["candidate_source_frame_adjustment"] = round(lag * args.fps / SAMPLE_RATE)
    report["limitation"] = "Waveform timing only. Confirm mouth movement against the reference before editing."
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
