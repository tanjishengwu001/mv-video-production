#!/usr/bin/env python3
"""Plot waveform and spectrogram for a review window on the source audio clock."""

import argparse
import math
from pathlib import Path

import matplotlib
import numpy as np

from audio_window import SAMPLE_RATE, read_window

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("output", type=Path, help="Output image, e.g. review.png")
    parser.add_argument("--start", required=True, type=float)
    parser.add_argument("--end", required=True, type=float)
    parser.add_argument("--mark", action="append", nargs=2, default=[], metavar=("SECONDS", "LABEL"))
    args = parser.parse_args()

    try:
        start, audio = read_window(args.audio, args.start, args.end)
        end = start + len(audio) / SAMPLE_RATE
        markers = [(float(timestamp), label) for timestamp, label in args.mark]
        if any(not math.isfinite(timestamp) or not start <= timestamp <= end for timestamp, _ in markers):
            raise ValueError("Markers must be inside the decoded audio window.")
    except (OSError, ValueError) as error:
        parser.exit(1, str(error) + "\n")

    fonts = {font.name for font in font_manager.fontManager.ttflist}
    cjk_fonts = ["PingFang SC", "Heiti SC", "Noto Sans CJK SC", "Microsoft YaHei", "Arial Unicode MS"]
    matplotlib.rcParams["font.family"] = ["DejaVu Sans", *(name for name in cjk_fonts if name in fonts)]
    figure, (waveform, spectrum) = plt.subplots(2, 1, sharex=True, figsize=(12, 5.5), layout="constrained")
    waveform.plot(start + np.arange(len(audio)) / SAMPLE_RATE, audio, linewidth=0.65)
    waveform.set(ylabel="Amplitude", title=f"{args.audio.name}   |   {start:.3f}–{end:.3f} s")
    with np.errstate(divide="ignore"):
        image = spectrum.specgram(
            audio, NFFT=512, Fs=SAMPLE_RATE, noverlap=384, xextent=(start, end), vmin=-90, vmax=-30,
        )[3]
    spectrum.set(xlabel="Source time (s)", ylabel="Frequency (Hz)", ylim=(0, 5000), xlim=(start, end))
    figure.colorbar(image, ax=spectrum, label="Power spectral density (dB)")
    for timestamp, label in markers:
        for axis in (waveform, spectrum):
            axis.axvline(timestamp, color="#ec6f3b", linewidth=1)
        waveform.text(timestamp, 0.95, label, va="top", ha="center", transform=waveform.get_xaxis_transform())
    for axis in (waveform, spectrum):
        axis.grid(axis="x", alpha=0.2)
    figure.savefig(args.output, dpi=160)


if __name__ == "__main__":
    main()
