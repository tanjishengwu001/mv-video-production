#!/usr/bin/env python3
"""Cut verified lyric phrases from a PCM WAV master at exact sample boundaries."""

import argparse
import hashlib
import json
import sys
import wave
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from pathlib import Path


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def seconds(value, name):
    if isinstance(value, bool) or value is None:
        raise ValueError(f'{name} must be a finite number of seconds.')
    try:
        result = Decimal(str(value))
    except Exception as exc:
        raise ValueError(f'{name} must be a finite number of seconds.') from exc
    if not result.is_finite():
        raise ValueError(f'{name} must be a finite number of seconds.')
    return result


def validate_words(phrase, duration):
    words = phrase.get('words')
    if not isinstance(words, list) or not words:
        raise ValueError(f"Phrase {phrase.get('index')} has no words.")
    clean = []
    for word in words:
        text = str(word.get('text', ''))
        if word.get('state') != 'verified':
            raise ValueError(f"Phrase {phrase.get('index')} word {text!r} has not been marked verified.")
        start = seconds(word.get('start'), 'Word start')
        end = seconds(word.get('end'), 'Word end')
        if start < 0 or end <= start or end > duration:
            raise ValueError(f"Phrase {phrase.get('index')} word {text!r} has invalid bounds.")
        clean.append({'text': text, 'start': start, 'end': end})
    return clean


def neighbor_warnings(phrases, selected_index, left, right):
    warnings = []
    for phrase in phrases:
        if phrase.get('index') == selected_index:
            continue
        suspected = False
        uncertain = False
        for word in phrase.get('words', []):
            try:
                start = seconds(word.get('start'), 'Neighbor start')
                end = seconds(word.get('end'), 'Neighbor end')
            except ValueError:
                uncertain = True
                continue
            if word.get('state') != 'verified':
                uncertain = True
            elif start < right and end > left:
                suspected = True
        if suspected:
            warnings.append(f"Phrase {phrase.get('index')} has verified singing inside this clip.")
        try:
            start = seconds(phrase.get('start'), 'Neighbor phrase start')
            end = seconds(phrase.get('end'), 'Neighbor phrase end')
            if uncertain and start < right and end > left:
                warnings.append(f"Phrase {phrase.get('index')} has unverified words near this clip.")
        except ValueError:
            if uncertain:
                warnings.append(f"Phrase {phrase.get('index')} has unknown boundaries; overlap cannot be ruled out.")
    return warnings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audio', type=Path, required=True, help='PCM WAV used as the timeline master')
    parser.add_argument('--timeline', type=Path, required=True, help='JSON exported by lyric-review.html')
    parser.add_argument('--output-dir', type=Path, required=True, help='A new output directory')
    parser.add_argument('--phrase', type=int, action='append', help='Verified phrase index; repeat to select several')
    parser.add_argument('--pre', default='0.20', help='Seconds retained before the earliest verified word')
    parser.add_argument('--post', default='0.28', help='Seconds retained after the latest verified word')
    args = parser.parse_args()
    try:
        pre, post = seconds(args.pre, 'Pre-roll'), seconds(args.post, 'Post-roll')
        if pre < 0 or post < 0:
            raise ValueError('Pre-roll and post-roll must be non-negative.')
        if args.output_dir.exists():
            raise ValueError('Output directory already exists; choose a new version directory.')
        timeline = json.loads(args.timeline.read_text(encoding='utf-8-sig'))
        if timeline.get('schema') != 'mv-lyric-timing-v1':
            raise ValueError('Timeline must be an export from lyric-review.html.')
        tracks = timeline.get('audio')
        if not isinstance(tracks, list) or not tracks or not tracks[0].get('sha256'):
            raise ValueError('Timeline does not contain the master SHA-256.')
        actual_hash = sha256(args.audio)
        if tracks[0]['sha256'] != actual_hash:
            raise ValueError('The audio is not the same file as the timeline master (SHA-256 mismatch).')
        phrases = timeline.get('phrases')
        if not isinstance(phrases, list) or not phrases:
            raise ValueError('Timeline has no lyric phrases.')
        indices = [p.get('index') for p in phrases]
        if any(isinstance(i, bool) or not isinstance(i, int) or i < 1 for i in indices) or len(set(indices)) != len(indices):
            raise ValueError('Phrase indices must be unique positive integers.')
        requested = set(args.phrase or indices)
        if not requested.issubset(set(indices)):
            raise ValueError('At least one requested phrase index is missing.')
        with wave.open(str(args.audio), 'rb') as source:
            if source.getcomptype() != 'NONE':
                raise ValueError('The master must be an uncompressed PCM WAV.')
            rate = source.getframerate()
            samples = source.getnframes()
            duration = Decimal(samples) / Decimal(rate)
            tasks = []
            for phrase in phrases:
                index = phrase['index']
                if index not in requested:
                    continue
                words = validate_words(phrase, duration)
                first = min(w['start'] for w in words)
                last = max(w['end'] for w in words)
                begin = max(Decimal(0), first - pre)
                finish = min(duration, last + post)
                start_sample = int((begin * rate).to_integral_value(rounding=ROUND_FLOOR))
                end_sample = min(samples, int((finish * rate).to_integral_value(rounding=ROUND_CEILING)))
                true_start, true_end = Decimal(start_sample) / rate, Decimal(end_sample) / rate
                warnings = neighbor_warnings(phrases, index, true_start, true_end)
                tasks.append((phrase, words, start_sample, end_sample, true_start, true_end, warnings))
            args.output_dir.mkdir(parents=True, exist_ok=False)
            manifest = {'schema': 'mv-verified-lyric-clips-v1',
                        'timeline_sha256': sha256(args.timeline),
                        'master': {'path': str(args.audio.resolve()), 'sha256': actual_hash,
                                   'sample_rate': rate, 'channels': source.getnchannels(),
                                   'sample_width_bytes': source.getsampwidth(), 'sample_frames': samples},
                        'requested_padding_seconds': {'pre': float(pre), 'post': float(post)},
                        'note': 'The verified state is supplied by the user; clips with neighbor warnings require review.',
                        'clips': []}
            for phrase, words, lo, hi, start, end, warnings in tasks:
                path = args.output_dir / f"{phrase['index']:02d}.wav"
                source.setpos(lo)
                with wave.open(str(path), 'wb') as output:
                    output.setnchannels(source.getnchannels())
                    output.setsampwidth(source.getsampwidth())
                    output.setframerate(rate)
                    left = hi - lo
                    while left:
                        data = source.readframes(min(left, rate * 10))
                        if not data:
                            raise ValueError('Unexpected end of master while copying audio.')
                        output.writeframes(data)
                        left -= len(data) // (source.getnchannels() * source.getsampwidth())
                manifest['clips'].append({'index': phrase['index'], 'lyric': phrase.get('lyric', ''),
                    'file': path.name, 'sha256': sha256(path), 'master_start_sample': lo,
                    'master_end_sample_exclusive': hi, 'master_start_seconds': float(start),
                    'master_end_seconds': float(end), 'duration_seconds': float(end - start),
                    'words': [{'text': w['text'], 'master_start_seconds': float(w['start']),
                               'master_end_seconds': float(w['end']),
                               'clip_start_seconds': float(w['start'] - start),
                               'clip_end_seconds': float(w['end'] - start)} for w in words],
                    'warnings': warnings})
            (args.output_dir / '时间映射.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            print(f"Wrote {len(tasks)} verified phrase clips to {args.output_dir}.")
            for clip in manifest['clips']:
                for warning in clip['warnings']:
                    print(f"Warning for phrase {clip['index']}: {warning}", file=sys.stderr)
    except (OSError, ValueError, KeyError, wave.Error) as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    main()
