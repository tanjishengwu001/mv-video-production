#!/usr/bin/env python3
"""Propose per-token timestamps from multiple candidates and a vocal envelope."""

import argparse
import json
import math
import re
import statistics
import wave
from array import array
from pathlib import Path


def valid(candidate):
    if not candidate or candidate.get('grouped'):
        return False
    start, end = candidate.get('start'), candidate.get('end')
    return (isinstance(start, (int, float)) and isinstance(end, (int, float))
            and math.isfinite(start) and math.isfinite(end) and end - start > .04)


def pair_close(a, b):
    return valid(a) and valid(b) and abs(a['start'] - b['start']) <= .12 and abs(a['end'] - b['end']) <= .24


def parse_page(path):
    text = path.read_text(encoding='utf-8')
    match = re.search(r'<script id="project" type="application/json">(.*?)</script>', text, re.S)
    if not match:
        raise ValueError('Could not find a project payload in the review page.')
    return json.loads(match.group(1))


def vocal_envelope(path):
    if not path:
        return None
    with wave.open(str(path), 'rb') as audio:
        if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
            raise ValueError('Vocal analysis requires a 16-bit mono PCM WAV.')
        rate = audio.getframerate()
        values = array('h', audio.readframes(audio.getnframes()))
    import sys
    if sys.byteorder != 'little':
        values.byteswap()
    width = max(1, round(rate * .02))
    return {'step': width / rate, 'values': [
        math.sqrt(sum(value * value for value in values[i:i + width]) / len(values[i:i + width])) / 32768
        for i in range(0, len(values), width) if values[i:i + width]]}


def interval_energy(envelope, start, end):
    if not envelope or end <= start:
        return None
    step, values = envelope['step'], envelope['values']
    a = max(0, int(start / step))
    b = min(len(values), max(a + 1, math.ceil(end / step)))
    return statistics.mean(values[a:b]) if a < b else None


def estimate_group(group, envelope):
    sources = []
    for key in ('primary', 'secondary'):
        found = [w.get(key) for w in group]
        if all(x and x.get('grouped') and x.get('group_id') == found[0].get('group_id')
               and x.get('start') == found[0].get('start') and x.get('end') == found[0].get('end') for x in found):
            x = found[0]
            if isinstance(x.get('start'), (int, float)) and isinstance(x.get('end'), (int, float)) and x['end'] > x['start']:
                sources.append((key, x['start'], x['end']))
    if not sources:
        return None
    close = len(sources) > 1 and abs(sources[0][1] - sources[1][1]) <= .12 and abs(sources[0][2] - sources[1][2]) <= .24
    used = sources if close else sources[:1]
    start = statistics.mean(s[1] for s in used)
    end = statistics.mean(s[2] for s in used)
    n = len(group)
    if end - start < .04 * n:
        return None
    boundaries = [start]
    method = 'group_equal_split'
    for i in range(1, n):
        ideal = start + (end - start) * i / n
        position = ideal
        if envelope:
            radius = min(.06, (end - start) / n * .25)
            step, values = envelope['step'], envelope['values']
            indexes = range(max(0, math.ceil((ideal-radius)/step)), min(len(values), math.floor((ideal+radius)/step)+1))
            options = [(values[k], k * step) for k in indexes if boundaries[-1]+.03 < k * step < end-(n-i)*.03]
            if options and max(v for v, _ in options) >= .004:
                position = min(options, key=lambda x: (x[0], abs(x[1]-ideal)))[1]
                method = 'group_waveform_valley'
        boundaries.append(position)
    boundaries.append(end)
    return [{'text': w['text'], 'start': round(boundaries[i], 3), 'end': round(boundaries[i+1], 3),
             'method': method, 'sources': [s[0] for s in used],
             'note': '合并段按邻近位置及人声能量低谷拆分，仅为近似字界，需听审。'} for i, w in enumerate(group)]


def from_candidate(word, source, note):
    value = word[source]
    return {'text': word['text'], 'start': round(value['start'], 3), 'end': round(value['end'], 3),
            'method': 'source_fallback', 'sources': [source], 'note': note}


def choose(word, phrase, envelope):
    a, b, c = (word.get(k) for k in ('primary', 'secondary', 'tertiary'))
    if pair_close(a, b):
        return {'text': word['text'], 'start': round((a['start']+b['start'])/2, 3),
                'end': round((a['end']+b['end'])/2, 3), 'method': 'two_model_consensus',
                'sources': ['primary', 'secondary'], 'note': '模型一、二区间接近，取中间值；不是听审结果。'}
    if valid(a) and valid(b):
        if valid(c):
            if pair_close(a, c) and not pair_close(b, c):
                return from_candidate(word, 'primary', '模型一更接近第三组；仍有来源分歧，需听审。')
            if pair_close(b, c) and not pair_close(a, c):
                return from_candidate(word, 'secondary', '模型二更接近第三组；仍有来源分歧，需听审。')
        return from_candidate(word, 'primary', '模型一、二区间差异较大，暂留模型一作为待审候选。')
    source = 'primary' if valid(a) else 'secondary' if valid(b) else None
    if source:
        chosen = word[source]
        if valid(c):
            if pair_close(chosen, c):
                return {'text': word['text'], 'start': round((chosen['start']+c['start'])/2, 3),
                        'end': round((chosen['end']+c['end'])/2, 3), 'method': 'two_source_consensus',
                        'sources': [source, 'tertiary'], 'note': '两组可用候选接近，取中间值；需听审。'}
            a_energy = interval_energy(envelope, chosen['start'], min(chosen['start']+.12, chosen['end']))
            c_energy = interval_energy(envelope, c['start'], min(c['start']+.12, c['end']))
            if (a_energy is not None and c_energy is not None and abs(c['start']-chosen['start']) > .2
                    and a_energy < .003 and c_energy > .012 and c_energy > a_energy*4):
                return from_candidate(word, 'tertiary', '当前模型字头落在较弱的人声区，第三组与能量起伏更接近；需听审。')
        return from_candidate(word, source, '另一模型缺失、合并或零时长；使用可用候选，需听审。')
    if valid(c):
        return from_candidate(word, 'tertiary', '模型一、二没有可用的单字区间，暂用第三组候选，需听审。')
    return {'text': word['text'], 'start': None, 'end': None, 'method': 'unresolved', 'sources': [],
            'note': '没有足够的单字或合并段证据；保留未定位，不能视为准确时间。'}


def low_or_invalid(candidate):
    return not valid(candidate) or (isinstance(candidate.get('score'), (int, float)) and candidate['score'] <= .05)


def reconcile_phrase(phrase, envelope):
    words = phrase['words']
    repeated = len(words) <= 6 and len({w['text'] for w in words}) < len(words)
    third = [w.get('tertiary') for w in words]
    bad = sum(low_or_invalid(w.get('primary')) and low_or_invalid(w.get('secondary')) for w in words)
    ordered = all(valid(x) for x in third) and all(a['start'] < b['start'] for a, b in zip(third, third[1:]))
    if repeated and bad >= 2 and ordered:
        return [from_candidate(w, 'tertiary', '重复短句的模型一、二有多个零长或低分项；第三组按顺序提供单字候选，需听审。') for w in words]

    result = [None] * len(words)
    i = 0
    while i < len(words):
        current = words[i].get('primary')
        j = i + 1
        if current and current.get('grouped'):
            while j < len(words):
                next_value = words[j].get('primary')
                if not next_value or not next_value.get('grouped') or next_value.get('group_id') != current.get('group_id'):
                    break
                j += 1
        group = estimate_group(words[i:j], envelope) if j > i+1 else None
        if group:
            result[i:j] = group
        else:
            for k in range(i, j):
                result[k] = choose(words[k], phrase, envelope)
        i = j

    for i, item in enumerate(result):
        c = words[i].get('tertiary')
        begin = phrase.get('start')
        if item['start'] is not None and isinstance(begin, (int, float)) and item['start'] < begin-.10:
            item['note'] += ' 候选早于本句粗窗口；句窗口不是已核准字界，应扩大试听范围并核对相邻句。'
            if valid(c) and c['start'] >= begin-.10:
                item['note'] += ' 第三组位于窗口内，保留为冲突候选，不能仅凭窗口选择。'
    return result


def normalize_boundaries(words, originals):
    for i, (previous, current) in enumerate(zip(words, words[1:]), 1):
        if previous['start'] is None or current['start'] is None:
            continue
        if current['start'] <= previous['start']:
            following = words[i+1]['start'] if i+1 < len(words) else float('inf')
            alternate = next((key for key in ('secondary','tertiary','primary')
                              if valid(originals[i].get(key))
                              and previous['start']+.03 < originals[i][key]['start'] < following), None)
            if alternate:
                current.update(from_candidate(originals[i], alternate, '原候选字序倒置，改用符合字序的另一来源；需听审。'))
            else:
                current.update(start=None, end=None, method='unresolved', sources=[],
                               note='候选顺序倒置或字头重合，无法可靠推算；需手动定位。')
                continue
        if previous['end'] > current['start']:
            boundary = min((previous['end'] + current['start']) / 2, current['end']-.01)
            if boundary > previous['start']+.01 and boundary < current['end']:
                previous['end'] = round(boundary, 3)
                current['start'] = round(boundary, 3)
                previous['note'] += ' 与下一字重叠，边界已折中，需听审。'
                current['note'] += ' 与上一字重叠，边界已折中，需听审。'


def trim_silent_tails(words, envelope):
    if not envelope:
        return
    step, values = envelope['step'], envelope['values']
    for item in words:
        start, end = item['start'], item['end']
        if start is None or end-start < .4:
            continue
        lo, hi = max(0, int(start/step)), min(len(values), math.ceil(end/step))
        region = values[lo:hi]
        if not region or max(region) < .02:
            continue
        threshold = max(.0015, max(region)*.04)
        active = [lo+i for i, value in enumerate(region) if value >= threshold]
        last = (active[-1]+1)*step if active else end
        tail = interval_energy(envelope, max(start, end-.18), end)
        proposed = round(min(end, last+.06), 3)
        if tail is not None and tail < .0015 and end-proposed >= .20 and proposed > start+.04:
            item['end'] = proposed
            item['note'] += ' 人声分离轨末段长时间近静音，尾部依据波形暂缩短；换气与轻声须听审。'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--page', type=Path, required=True)
    parser.add_argument('--vocals', type=Path)
    parser.add_argument('--first-phrase-override', type=Path, help='Optional already-saved unverified per-word candidate')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args()
    if args.output.exists() and not args.force:
        parser.error('Output exists; choose a new path or use --force.')
    project = parse_page(args.page)
    envelope = vocal_envelope(args.vocals)
    overrides = json.loads(args.first_phrase_override.read_text()) if args.first_phrase_override else None
    phrases = []
    for phrase in project['phrases']:
        if phrase['index'] == 1 and overrides:
            src = overrides['words']
            if [x['text'] for x in src] != [x['text'] for x in phrase['words']]:
                raise ValueError('First phrase override does not match the lyric.')
            words = [{'text': x['text'], 'start': x['master_start'], 'end': x['master_end'],
                      'method': 'saved_multisource_waveform_estimate', 'sources': ['primary','secondary','tertiary','waveform'],
                      'note': 'S45 v03 提交前保存的三组候选与人声曲线估计；不是已听审时间。'} for x in src]
        else:
            words = reconcile_phrase(phrase, envelope)
            normalize_boundaries(words, phrase['words'])
            trim_silent_tails(words, envelope)
        phrases.append({'index': phrase['index'], 'lyric': phrase['lyric'], 'words': words})
    out = {'schema': 'mv-lyric-estimates-v1', 'master_sha256': project['audio'][0]['sha256'],
           'status': 'estimated_unverified', 'note': '时间是自动候选，声学能量不能证明音素边界；必须试听和视听复核。',
           'phrases': phrases}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(out, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    flat = [w for p in phrases for w in p['words']]
    print(f"{args.output}: {len(flat)} words, {sum(w['start'] is None for w in flat)} unresolved")


if __name__ == '__main__':
    main()
