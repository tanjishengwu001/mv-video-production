#!/usr/bin/env python3
"""Build a lyric-timing review page and adjacent audio assets from existing sources."""

import argparse
import difflib
import hashlib
import importlib.util
import io
import json
import math
import re
import shutil
import subprocess
import wave
from array import array
from pathlib import Path
from urllib.parse import quote


SKILL = Path(__file__).resolve().parents[1]
TOKEN = re.compile(r"[\u3400-\u9fff]|[A-Za-z0-9]+(?:['’\-][A-Za-z0-9]+)*")
RATE = 16000
PEAK_RATE = 50


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def tokenize(text):
    return TOKEN.findall(str(text))


def words_of(item):
    if isinstance(item.get('words'), list):
        return item['words']
    if isinstance(item.get('tokens'), list):
        return item['tokens']
    return [w for s in item.get('segments', []) for w in s.get('words', [])]


def media_duration(path):
    cmd = ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(path)]
    result = json.loads(subprocess.check_output(cmd))
    return float(result['format']['duration'])


def decode_mono(path, rate=RATE):
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-i', str(path), '-map', '0:a:0',
           '-ac', '1', '-ar', str(rate), '-f', 's16le', 'pipe:1']
    return subprocess.check_output(cmd)


def peaks(pcm):
    values = array('h')
    values.frombytes(pcm)
    if sys_byteorder() != 'little':
        values.byteswap()
    size = RATE // PEAK_RATE
    return [[round(min(values[i:i + size]) / 32768, 4), round(max(values[i:i + size]) / 32768, 4)]
            for i in range(0, len(values), size) if values[i:i + size]]


def sys_byteorder():
    import sys
    return sys.byteorder


def wav_data(pcm, rate=RATE):
    result = io.BytesIO()
    with wave.open(result, 'wb') as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm)
    return result.getvalue()


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def spectrogram_module():
    spec = importlib.util.spec_from_file_location('lyric_spectrogram', SKILL / 'scripts/lyric_spectrogram.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def model_items(data):
    if isinstance(data.get('clips'), list):
        return {int(x.get('index', i + 1)): x for i, x in enumerate(data['clips'])}
    if isinstance(data.get('segments'), list):
        return {i + 1: x for i, x in enumerate(data['segments'])}
    raise ValueError('Alignment JSON must contain clips or segments.')


def plans_from(data):
    if isinstance(data.get('clips'), list):
        return data['clips']
    if isinstance(data.get('segments'), list):
        return [{'index': i + 1, 'lyric': x.get('text', ''),
                 'start': x.get('start'), 'end': x.get('end')}
                for i, x in enumerate(data['segments'])]
    raise ValueError('Plan JSON must contain clips or segments.')


def assign(text, model_words):
    expected = tokenize(text)
    flattened, evidence = [], []
    for group_id, word in enumerate(model_words):
        text_pieces = tokenize(word.get('word', word.get('token', word.get('text', ''))))
        for piece in text_pieces:
            flattened.append(piece)
            evidence.append({'start': word.get('start'), 'end': word.get('end'),
                             'score': word.get('probability'),
                             'grouped': len(text_pieces) > 1,
                             'group_id': group_id if len(text_pieces) > 1 else None})
    mapped = [None] * len(expected)
    matcher = difflib.SequenceMatcher(a=expected, b=flattened, autojunk=False)
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            mapped[block.a + offset] = evidence[block.b + offset]
    return expected, mapped


def make_phrases(plan, primary, secondary, tertiary=None):
    first, second = model_items(primary), model_items(secondary) if secondary else {}
    third = model_items(tertiary) if tertiary else {}
    phrases = []
    for n, item in enumerate(plans_from(plan), 1):
        index = int(item.get('index', n))
        text = str(item.get('lyric', item.get('text', ''))).strip()
        tokens, a = assign(text, words_of(first.get(index, {})))
        _, b = assign(text, words_of(second.get(index, {})))
        _, c = assign(text, words_of(third.get(index, {})))
        words = []
        for i, token in enumerate(tokens):
            estimate = a[i] or b[i] or c[i]
            words.append({'id': f'{index}-{i}', 'text': token,
                          'start': estimate['start'] if estimate else None,
                          'end': estimate['end'] if estimate else None,
                          'state': 'auto' if estimate else 'missing',
                          'primary': a[i], 'secondary': b[i], 'tertiary': c[i]})
        phrases.append({'index': index, 'lyric': text, 'start': item.get('start'),
                        'end': item.get('end'), 'words': words})
    return phrases


def apply_estimates(project, estimates):
    if estimates.get('schema') != 'mv-lyric-estimates-v1' or estimates.get('master_sha256') != project['audio'][0]['sha256']:
        raise ValueError('Estimates do not match the current master audio.')
    source = estimates.get('phrases')
    if not isinstance(source, list) or len(source) != len(project['phrases']):
        raise ValueError('Estimate phrase count does not match the project.')
    for phrase, proposed in zip(project['phrases'], source):
        if phrase['index'] != proposed.get('index') or phrase['lyric'] != proposed.get('lyric'):
            raise ValueError('Estimate phrase does not match the project.')
        words = proposed.get('words')
        if not isinstance(words, list) or len(words) != len(phrase['words']):
            raise ValueError('Estimate word count does not match the project.')
        for word, candidate in zip(phrase['words'], words):
            if word['text'] != candidate.get('text'):
                raise ValueError('Estimate word does not match the project lyric.')
            a, b = candidate.get('start'), candidate.get('end')
            if a is None and b is None:
                word.update(start=None, end=None, state='missing', estimate=candidate)
            elif (isinstance(a, (int, float)) and not isinstance(a, bool) and math.isfinite(a)
                  and isinstance(b, (int, float)) and not isinstance(b, bool) and math.isfinite(b)
                  and 0 <= a < b <= project['duration']):
                word.update(start=a, end=b, state='estimated', estimate=candidate)
            else:
                raise ValueError('Estimate word has invalid start/end times.')
    canonical = json.dumps(estimates, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    project['timeline_revision'] = hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:16]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audio', type=Path, required=True, help='Original song master')
    parser.add_argument('--vocals', type=Path, help='Optional separated vocal on the same clock')
    parser.add_argument('--plan', type=Path, help='Optional JSON containing phrase clips')
    parser.add_argument('--primary', type=Path, required=True, help='Automatic alignment JSON')
    parser.add_argument('--secondary', type=Path, help='Optional second set of alignment candidates')
    parser.add_argument('--tertiary', type=Path, help='Optional third set of alignment candidates')
    parser.add_argument('--estimates', type=Path, help='Optional reconciled estimates, still unverified')
    parser.add_argument('--title', default='歌词逐字时间轴')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args()
    if args.output.exists() and not args.force:
        parser.error('Output exists; choose another path or use --force.')
    primary = load(args.primary)
    secondary = load(args.secondary) if args.secondary else None
    tertiary = load(args.tertiary) if args.tertiary else None
    plan = load(args.plan) if args.plan else primary
    assets = args.output.parent / (args.output.stem + '.assets')
    if assets.exists() and not args.force:
        parser.error('The companion asset directory already exists; choose another path or use --force.')
    assets.mkdir(parents=True, exist_ok=True)
    master_pcm = decode_mono(args.audio)
    master_copy = assets / ('master' + args.audio.suffix.lower())
    if args.audio.resolve() != master_copy.resolve():
        shutil.copyfile(args.audio, master_copy)
    audio_uri = quote(assets.name + '/' + master_copy.name, safe='/')
    audio = [{'name': '原曲母带', 'uri': audio_uri, 'duration': media_duration(args.audio),
              'sha256': digest(args.audio), 'peaks': peaks(master_pcm), 'offset': 0}]
    spectrum = spectrogram_module()
    audio[0]['spectrogram'] = spectrum.generate(master_pcm, assets, 'track-0', force=args.force)
    audio[0]['spectrogram']['analyzed_audio_sha256'] = digest(master_copy)
    if args.vocals:
        vocal_pcm = decode_mono(args.vocals)
        vocal_copy = assets / 'vocals-16k-mono.wav'
        vocal_copy.write_bytes(wav_data(vocal_pcm))
        vocal_uri = quote(assets.name + '/' + vocal_copy.name, safe='/')
        audio.append({'name': '分离人声', 'uri': vocal_uri, 'duration': len(vocal_pcm) / 2 / RATE,
                      'sha256': digest(args.vocals), 'peaks': peaks(vocal_pcm), 'offset': 0})
        audio[-1]['spectrogram'] = spectrum.generate(vocal_pcm, assets, 'track-1', force=args.force)
        audio[-1]['spectrogram']['analyzed_audio_sha256'] = digest(vocal_copy)
    project = {'version': 1, 'title': args.title, 'duration': audio[0]['duration'],
               'peak_rate': PEAK_RATE, 'audio': audio,
               'model_labels': [primary.get('model', primary.get('alignment_method', '自动模型 1')),
                                secondary.get('model', secondary.get('alignment_method', '自动模型 2')) if secondary else None,
                                tertiary.get('model', tertiary.get('alignment_method', '自动模型 3')) if tertiary else None],
               'phrases': make_phrases(plan, primary, secondary, tertiary)}
    if not project['phrases'] or not any(p['words'] for p in project['phrases']):
        raise ValueError('No lyric words found in plan.')
    if args.estimates:
        apply_estimates(project, load(args.estimates))
    template = (SKILL / 'assets/lyric-review.html').read_text(encoding='utf-8')
    payload = json.dumps(project, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(template.replace('__PROJECT_DATA__', payload), encoding='utf-8')
    print(f'{args.output}: {len(project["phrases"])} phrases, {sum(len(p["words"]) for p in project["phrases"])} tokens')


if __name__ == '__main__':
    main()
