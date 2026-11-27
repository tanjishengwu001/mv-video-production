#!/usr/bin/env python3
"""Repackage Suno word candidates by phrase without inventing character timings."""

import argparse
import json
from pathlib import Path


def convert(source, plan):
    alignment = source.get('audio_alignment', source)
    if alignment.get('status') != 'complete' or not isinstance(alignment.get('words'), list):
        raise ValueError('Suno alignment must be complete and contain a words list.')
    clips = plan.get('clips')
    if not isinstance(clips, list) or not clips:
        raise ValueError('Phrase plan must contain a nonempty clips list.')
    starts = [float(item['start']) for item in clips]
    if any(a >= b for a, b in zip(starts, starts[1:])):
        raise ValueError('Phrase start times must be strictly increasing.')
    result = []
    for i, clip in enumerate(clips):
        end = starts[i + 1] if i + 1 < len(clips) else float(clip['end'])
        words = []
        for item in alignment['words']:
            start, finish = item.get('start_s'), item.get('end_s')
            if (item.get('success') is not True or not isinstance(start, (int, float))
                    or not isinstance(finish, (int, float)) or finish < start):
                continue
            if starts[i] <= start < end:
                words.append({'word': item.get('word', ''), 'start': start, 'end': finish})
        result.append({'index': int(clip.get('index', i + 1)), 'lyric': clip.get('lyric', ''),
                       'window': [starts[i], end], 'words': words})
    return {'model': 'Suno 原曲对齐候选', 'clips': result,
            'limitation': '自动结果仅供参考；歌词字形不同、跨句与合并词可能无法映射，不插值，不代表已听审。'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args()
    if args.output.exists() and not args.force:
        parser.error('Output exists; choose another path or use --force.')
    source = json.loads(args.input.read_text(encoding='utf-8-sig'))
    plan = json.loads(args.plan.read_text(encoding='utf-8-sig'))
    result = convert(source, plan)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f"{args.output}: {len(result['clips'])} phrase windows")


if __name__ == '__main__':
    main()
