#!/usr/bin/env python3
"""Align known lyrics and report candidate timestamps on the source audio clock."""

import argparse
import json
from pathlib import Path

from audio_window import read_window


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("lyrics", type=Path, help="UTF-8 text with one phrase per line")
    parser.add_argument("output", type=Path)
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--end", type=float)
    parser.add_argument("--language", default="zh")
    parser.add_argument("--model", help="CTranslate2 model name or local directory")
    args = parser.parse_args()

    try:
        lyrics = args.lyrics.read_text(encoding="utf-8-sig").strip()
        if not lyrics:
            raise ValueError("The lyrics file is empty.")
        start, audio = read_window(args.audio, args.start, args.end)
    except (OSError, ValueError) as error:
        parser.exit(1, str(error) + "\n")

    import stable_whisper

    shared_model = Path.home() / ".local/share/mv-audio/models/turbo"
    model_name = args.model or (str(shared_model) if (shared_model / "model.bin").is_file() else "turbo")
    model = stable_whisper.load_faster_whisper(model_name, device="cpu", compute_type="int8")
    result = model.align(
        audio, lyrics, language=args.language, original_split=True, regroup=False,
        suppress_silence=False, verbose=None,
    )
    result.offset_time(start)
    args.output.write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
