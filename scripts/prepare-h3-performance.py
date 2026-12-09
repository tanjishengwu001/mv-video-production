#!/usr/bin/env python3
"""Prepare an offline H3 MLX request with a continuous PCM clip and relative timing.

支持两种计划格式（字段说明见 references/models/minimax-h3.md，
JSON Schema 见 assets/h3-plan.schema.json）：

- ``mv-h3-singing-plan-v1``：旧版单一主唱计划，沿用原字段与新版播放顺序。
- ``mv-h3-performance-plan-v1``：演唱或对白计划，支持多句、多说话人、
  叠话（不同人物的区间可以重叠）以及聆听／反应区间。

脚本只准备文件，不联网、不提交、不生成。
"""

import argparse
import base64
import hashlib
import json
import math
import re
import shutil
import tempfile
import unicodedata
import wave
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from pathlib import Path


LEGACY_SCHEMA = 'mv-h3-singing-plan-v1'
PERFORMANCE_SCHEMA = 'mv-h3-performance-plan-v1'
PACKAGE_SCHEMAS = {LEGACY_SCHEMA: 'mv-h3-singing-package-v1',
                   PERFORMANCE_SCHEMA: 'mv-h3-performance-package-v1'}
STATES = {'candidate': '候选', 'verified': '已听审', 'unresolved': '未定位'}
# 旧版计划的动作类型保持原样，避免改变已有计划的校验结果。
KINDS = {'lead_in', 'singing', 'sustain', 'breath', 'release'}
# 新版计划按模式区分动作类型；listening 用于非发声人物的聆听与反应。
MODE_KINDS = {
    'singing': {'lead_in', 'singing', 'sustain', 'breath', 'release', 'listening'},
    'dialogue': {'lead_in', 'speaking', 'pause', 'breath', 'release', 'listening'},
}
# 已定位的字头必须落在同一人物的这些发声区间内。
ACTIVE_KINDS = {'singing': {'singing', 'sustain'}, 'dialogue': {'speaking'}}
MODE_VERB = {'singing': '唱', 'dialogue': '说'}
PARAMS = {'model', 'width', 'height', 'seed', 'steps', 'fast', 'stream',
          'preview', 'ref_image_size'}
LEGACY_TEXT_KEYS = ('id', 'lyrics', 'occurrence', 'singer', 'scene', 'camera',
                    'lighting_environment', 'ending')
PERFORMANCE_TEXT_KEYS = ('id', 'scene', 'camera', 'lighting_environment', 'ending')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def number(value, name):
    if isinstance(value, bool) or value is None:
        raise ValueError(f'{name} must be finite seconds.')
    try:
        n = Decimal(str(value))
    except Exception as exc:
        raise ValueError(f'{name} must be finite seconds.') from exc
    if not n.is_finite():
        raise ValueError(f'{name} must be finite seconds.')
    return n


def text_field(obj, key):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{key} must be a nonempty string.')
    return value.strip()


def integer(obj, key, minimum=1):
    value = obj.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f'{key} must be an integer >= {minimum}.')
    return value


def lyric_chars(text):
    return ''.join(c for c in text if unicodedata.category(c)[0] in 'LN')


def map_rows(rows, origin, end, performance=False, kinds=KINDS):
    """校验每一行并换算片内时间；先后顺序由 check_order 按分组检查。"""
    if not isinstance(rows, list) or not rows:
        raise ValueError('Words and performance intervals must be nonempty lists.')
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Each timing row must be an object.')
        state = row.get('state')
        if state not in STATES or (performance and state == 'unresolved'):
            raise ValueError('Invalid timing state.')
        text_field(row, 'basis')
        text_field(row, 'label' if performance else 'text')
        if performance:
            if row.get('kind') not in kinds:
                raise ValueError('Invalid performance kind.')
            for key in ('voice', 'mouth', 'expression'):
                text_field(row, key)
        start = None if row.get('start') is None else number(row['start'], 'start')
        finish = None if row.get('end') is None else number(row['end'], 'end')
        if performance and (start is None or finish is None):
            raise ValueError('Performance intervals need explicit candidate or verified bounds.')
        if state == 'verified' and (start is None or finish is None):
            raise ValueError('Verified words need both bounds.')
        if start is None and finish is not None:
            raise ValueError('An end requires a start.')
        if state == 'unresolved' and start is not None:
            raise ValueError('Unresolved words must have null bounds; use candidate for estimates.')
        if start is not None and (not origin <= start < end or (finish is not None and not start < finish <= end)):
            raise ValueError('A timing interval is outside the actual reference audio or has zero length.')
        result.append(dict(row, clip_start=None if start is None else float(start-origin),
                           clip_end=None if finish is None else float(finish-origin)))
    return result


def check_order(rows, performance=False):
    """同一分组内：字头严格递增；动作区间首尾相接或留空，不能重叠。"""
    previous = None
    for row in rows:
        start, finish = row['clip_start'], row['clip_end']
        if start is None:
            continue
        if previous is not None and (start < previous if performance else start <= previous):
            raise ValueError('Sequential timings overlap or reuse the same word onset.')
        previous = finish if performance else start


def mapped_intervals(rows, origin, end, performance=False):
    """旧版接口：单一分组。"""
    result = map_rows(rows, origin, end, performance)
    check_order(result, performance)
    return result


def singing_opening(performance, duration, video_duration):
    """Start the actual WAV at frame zero and time the performance relative to it."""
    result = ['从输出第 0 帧（0.000 秒）立即播放原唱音频 <Audio 1>，从第一个采样按原速连续播放一次。'
              '保留原有伴奏、停顿和气口，不另加前奏、不重唱、不叠加第二条人声。',
              '以下时段从本段原声起点计时，人物随实际原唱连续表演。']
    ordered = sorted(performance, key=lambda row: (row['clip_start'], row.get('_subject', 1)))
    active = [row for row in ordered if row['kind'] in ACTIVE_KINDS['singing']]
    if ordered[0]['clip_start'] > 0:
        t = ordered[0]['clip_start']
        result.append(f'0.000–{t:.3f} 秒，原声已经播放，人物按原声准备或聆听，尚未唱字。')
    if active and active[0]['clip_start'] == 0:
        result.append('第 0 帧直接接住原声的起音或延音，不另加吸气。')
    for e in ordered:
        who = f"<Subject {e['_subject']}> " if '_subject' in e else ''
        result.append(f"{e['clip_start']:.3f}–{e['clip_end']:.3f} 秒，{who}{e['label']}"
                      f"（{STATES[e['state']]}）。{e['voice']}。{e['mouth']}。{e['expression']}。")
    if video_duration > duration:
        result.append(f'原声从 0.000 秒播放至 {duration:.3f} 秒。多出的 {video_duration-duration:.3f} 秒'
                      '只留在片尾，保持自然余势，不在开头补时，不拉伸或重复原声。')
    return result


def render_prompt(plan, words, opening):
    """Render a legacy singing plan with the shared playback instructions."""
    lines = opening + [f"<Picture {i}>：{r['role']}。" for i, r in enumerate(plan['references'], 1)]
    subjects = plan.get('subjects') or []
    if subjects:
        for i, subject in enumerate(subjects, 1):
            pictures = '、'.join(f'<Picture {index}>' for index in subject['picture_indices'])
            lines.append(f"<Subject {i}>：{subject['description']}；参考素材：{pictures}。")
    else:
        lines.append(f"<Subject 1>：{plan['singer']}。")
    lines += [f"场景与人物：{plan['scene']}",
              f"演唱者与位置：{plan['singer']}；唱段：{plan['occurrence']}。",
              f"跟随实际上传的 <Audio 1> 原唱连续演唱完整歌词：<d>{plan['lyrics']}</d>。",
              '保持原唱的起音、句间间隔、换气、拖腔和收声。候选时间用于引导，实际唱腔以参考音频为准。',
              '逐字定位：']
    for word in words:
        lines.append(f"{word['text']}：{interval_text(word)}（{STATES[word['state']]}）。")
    lines += closing_lines(plan)
    return '\n'.join(lines) + '\n'


def interval_text(word, unknown='未定位，跟随原唱'):
    start, end = word['clip_start'], word['clip_end']
    if start is None:
        return unknown
    if end is None:
        return f'{start:.3f} 秒起，结束随实际声线'
    return f'{start:.3f}–{end:.3f} 秒'


def closing_lines(plan):
    lines = [f"镜头与动作：{plan['camera']}", f"光线与环境声：{plan['lighting_environment']}",
             f"结束状态：{plan['ending']}"]
    if plan.get('constraints'):
        lines.append(f"画面要求：{plan['constraints']}")
    return lines


def subject_index(obj, count, key='subject'):
    value = obj.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= count:
        raise ValueError(f'{key} must refer to an entry in subjects.')
    return value


def validate_performance_plan(plan, origin, end):
    """校验新版计划，返回 (mode, lines, words, performance, subject_names, warnings)。"""
    mode = plan.get('mode')
    if mode not in MODE_KINDS:
        raise ValueError('mode must be "singing" or "dialogue".')
    if 'language' in plan:
        text_field(plan, 'language')
    subjects = plan.get('subjects') or []
    warnings = []
    lines = plan.get('lines')
    if not isinstance(lines, list) or not lines:
        raise ValueError('lines must be a nonempty list.')
    for line in lines:
        if not isinstance(line, dict):
            raise ValueError('Each line must be an object.')
        text_field(line, 'speaker')
        text_field(line, 'text')
        if 'occurrence' in line:
            text_field(line, 'occurrence')
        if subjects and subject_index(line, len(subjects)) is None:
            raise ValueError('Every line needs a subject when subjects are declared.')
        if not subjects and 'subject' in line:
            raise ValueError('Line subjects require a subjects list.')
    if subjects:
        names = [s['description'] for s in subjects]
    else:
        # 未声明 subjects 时按说话人首次出现顺序生成提示词主体，只用于文字指代。
        names = list(dict.fromkeys(line['speaker'].strip() for line in lines))
        for line in lines:
            line['_subject'] = names.index(line['speaker'].strip()) + 1
        warnings.append('Speakers are not linked to any <Picture N>; declare subjects for identity references.')
    for line in lines:
        line.setdefault('_subject', line.get('subject'))

    words = map_rows(plan.get('words'), origin, end)
    for word in words:
        if len(lines) > 1 and 'line' not in word:
            raise ValueError('Each word needs a 1-based line index when the plan has several lines.')
        word['line'] = integer(word, 'line') if 'line' in word else 1
        if word['line'] > len(lines):
            raise ValueError('A word refers to a missing line.')
    for index, line in enumerate(lines, 1):
        group = [w for w in words if w['line'] == index]
        if lyric_chars(''.join(w['text'] for w in group)) != lyric_chars(line['text']):
            raise ValueError(f'Word sequence does not match the text of line {index}.')
        check_order(group)

    kinds = MODE_KINDS[mode]
    performance = map_rows(plan.get('performance'), origin, end, performance=True, kinds=kinds)
    multi = len(names) > 1
    for event in performance:
        if subjects:
            index = subject_index(event, len(subjects))
        else:
            index = subject_index(event, len(names))
        if multi and index is None:
            raise ValueError('Each performance interval needs a subject when several people appear.')
        event['_subject'] = index if index is not None else 1
    for key in sorted({e['_subject'] for e in performance}):
        check_order([e for e in performance if e['_subject'] == key], performance=True)

    active = ACTIVE_KINDS[mode]
    for word in words:
        onset = word['clip_start']
        owner = lines[word['line'] - 1]['_subject']
        if onset is None:
            continue
        if not any(e['kind'] in active and e['_subject'] == owner and e['clip_start'] <= onset < e['clip_end']
                   for e in performance):
            raise ValueError(f'A known word onset has no {"singing or sustain" if mode == "singing" else "speaking"} '
                             'instruction for its speaker.')
    return mode, lines, words, performance, names, warnings


def render_performance_prompt(plan, mode, lines, words, performance, names, opening):
    out = opening + [f"<Picture {i}>：{r['role']}。" for i, r in enumerate(plan['references'], 1)]
    subjects = plan.get('subjects') or []
    if subjects:
        for i, subject in enumerate(subjects, 1):
            pictures = '、'.join(f'<Picture {index}>' for index in subject['picture_indices'])
            out.append(f"<Subject {i}>：{subject['description']}；参考素材：{pictures}。")
    else:
        out += [f'<Subject {i}>：{name}。' for i, name in enumerate(names, 1)]
    out.append(f"场景与人物：{plan['scene']}")
    if plan.get('language'):
        out.append(f"语言：{plan['language']}。<d> 内只写原文。")
    verb = MODE_VERB[mode]
    if mode == 'singing':
        out.append('跟随实际上传的 <Audio 1> 原唱连续演唱，唱词按出现顺序如下：')
    else:
        out.append('跟随实际上传的 <Audio 1> 中的原声对白，台词按出现顺序如下：')
    for index, line in enumerate(lines, 1):
        occurrence = f"（{line['occurrence']}）" if line.get('occurrence') else ''
        out.append(f"{index}. <Subject {line['_subject']}>（{line['speaker']}）{verb}{occurrence}："
                   f"<d>{line['text']}</d>")
    rule = ('保持原唱的起音、句间间隔、换气、拖腔和收声。' if mode == 'singing' else
            '保持原声的语速、停顿、重音、气口和叠话；只有正在发声的人物张口，其余人物按聆听区间表演。')
    if mode == 'dialogue':
        out.append('以下时间均为音频片内秒数，音频首采样与视频第零帧对齐。')
    out.append(f'{rule}候选时间用于引导，实际发声以参考音频为准。')
    out.append('逐字定位：')
    for index, line in enumerate(lines, 1):
        if len(lines) > 1:
            out.append(f"第 {index} 句（<Subject {line['_subject']}>）：")
        for word in (w for w in words if w['line'] == index):
            out.append(f"{word['text']}：{interval_text(word, '未定位，跟随原声')}（{STATES[word['state']]}）。")
    if mode == 'dialogue':
        out.append('连续表演动作：')
        for event in performance:
            who = f"<Subject {event['_subject']}> " if len(names) > 1 else ''
            out.append(f"{event['clip_start']:.3f}–{event['clip_end']:.3f} 秒，{who}{event['label']}"
                       f"（{STATES[event['state']]}）：声音：{event['voice']}；"
                       f"嘴唇与下颌：{event['mouth']}；微表情：{event['expression']}。")
    out += closing_lines(plan)
    return '\n'.join(out) + '\n'


def public(rows):
    """去掉内部辅助字段，写入 manifest。"""
    return [{k: v for k, v in row.items() if not k.startswith('_')} | (
        {'subject': row['_subject']} if '_subject' in row else {}) for row in rows]


def prepare(audio, plan_path, output):
    audio, plan_path, output = Path(audio), Path(plan_path), Path(output)
    if output.exists():
        raise ValueError('Output directory exists; choose a new version directory.')
    plan_bytes = plan_path.read_bytes()
    plan = json.loads(plan_bytes.decode('utf-8-sig'))
    schema = plan.get('schema')
    if schema not in PACKAGE_SCHEMAS:
        raise ValueError('Unsupported plan schema.')
    legacy = schema == LEGACY_SCHEMA
    master_hash = file_hash(audio)
    if plan.get('master_sha256') != master_hash:
        raise ValueError('Master SHA-256 mismatch.')
    for key in LEGACY_TEXT_KEYS if legacy else PERFORMANCE_TEXT_KEYS:
        text_field(plan, key)
    requested_start = number(plan.get('master_start'), 'master_start')
    requested_end = number(plan.get('master_end'), 'master_end')
    with wave.open(str(audio), 'rb') as source:
        if source.getcomptype() != 'NONE':
            raise ValueError('Input must be uncompressed PCM WAV.')
        rate = source.getframerate()
        if not 0 <= requested_start < requested_end <= Decimal(source.getnframes()) / rate:
            raise ValueError('Invalid master audio bounds.')
        lo = int((requested_start * rate).to_integral_value(rounding=ROUND_FLOOR))
        hi = int((requested_end * rate).to_integral_value(rounding=ROUND_CEILING))
        if 'sample_range' in plan and plan['sample_range'] != [lo, hi]:
            raise ValueError('Stored sample_range is stale or disagrees with the requested master window.')
        origin, end = Decimal(lo) / rate, Decimal(hi) / rate
        wav_params = source.getparams()
        source.setpos(lo)
        pcm = source.readframes(hi - lo)
        if len(pcm) != (hi - lo) * source.getnchannels() * source.getsampwidth():
            raise ValueError('Incomplete PCM read.')

    refs = plan.get('references')
    if not isinstance(refs, list) or not refs:
        raise ValueError('At least one reference image with a role is required.')
    subjects = plan.get('subjects', [])
    if not isinstance(subjects, list):
        raise ValueError('subjects must be a list.')
    for subject in subjects:
        if not isinstance(subject, dict):
            raise ValueError('Each subject must be an object.')
        text_field(subject, 'description')
        indices = subject.get('picture_indices')
        if not isinstance(indices, list) or not indices:
            raise ValueError('Each subject needs at least one picture index.')
        if any(isinstance(index, bool) or not isinstance(index, int) or not 1 <= index <= len(refs)
               for index in indices) or len(set(indices)) != len(indices):
            raise ValueError('Subject picture indices must be unique and refer to uploaded images.')

    warnings = []
    if legacy:
        words = mapped_intervals(plan.get('words'), origin, end)
        if lyric_chars(''.join(w['text'] for w in words)) != lyric_chars(plan['lyrics']):
            raise ValueError('Word sequence does not match the complete lyrics.')
        performance = mapped_intervals(plan.get('performance'), origin, end, performance=True)
        active = [e for e in performance if e['kind'] in ('singing', 'sustain')]
        for word in words:
            onset = word['clip_start']
            if onset is not None and not any(e['clip_start'] <= onset < e['clip_end'] for e in active):
                raise ValueError('A known word onset has no singing or sustain instruction.')
        mode, lines, names = 'singing', None, None
    else:
        mode, lines, words, performance, names, extra = validate_performance_plan(plan, origin, end)
        warnings += extra

    params = plan.get('request_parameters', {})
    if set(params) != PARAMS:
        raise ValueError(f'request_parameters must contain exactly: {sorted(PARAMS)}')
    if 'REF2VA' not in text_field(params, 'model'):
        raise ValueError('This adapter requires the tested audio-reference REF2VA model family.')
    for key in ('width', 'height', 'steps'):
        integer(params, key)
    integer(params, 'seed', 0)
    for key in ('fast', 'stream', 'preview'):
        if not isinstance(params[key], bool):
            raise ValueError(f'{key} must be boolean.')
    text_field(params, 'ref_image_size')
    render = plan.get('render', {})
    fps, base, step, maximum = [integer(render, key) for key in
                                ('fps', 'frame_base', 'frame_step', 'max_frames')]
    required = int(((end-origin) * fps).to_integral_value(rounding=ROUND_CEILING))
    automatic = base + max(0, math.ceil((required-base) / step)) * step
    frames = integer(render, 'num_frames') if 'num_frames' in render else automatic
    if frames < required or frames > maximum or frames < base or (frames-base) % step:
        raise ValueError('Video frames cannot cover the audio under the declared frame limits.')
    ref_sources = []
    for ref in refs:
        text_field(ref, 'role')
        path = Path(text_field(ref, 'path'))
        path = path if path.is_absolute() else plan_path.parent / path
        data = path.read_bytes()
        if not data or path.suffix.lower() not in ('.png', '.jpg', '.jpeg', '.webp'):
            raise ValueError('Reference must be a nonempty supported image file.')
        ref_sources.append((path.resolve(), data))
    allow_mixed = plan.get('allow_local_mixed_conditioning', False)
    if not isinstance(allow_mixed, bool):
        raise ValueError('allow_local_mixed_conditioning must be a boolean.')
    has_keyframe = any(key in plan for key in ('first_frame_ref', 'last_frame_ref'))
    if has_keyframe and not allow_mixed:
        raise ValueError('REF2VA references and keyframes are separate modes; explicitly opt in only for a verified local mixed-conditioning experiment.')
    for key in ('first_frame_ref', 'last_frame_ref'):
        if key in plan and integer(plan, key) > len(refs):
            raise ValueError(f'{key} is outside the reference list.')

    opening = singing_opening(performance, end-origin, Decimal(frames)/fps) if mode == 'singing' else []
    if legacy:
        prompt = render_prompt(plan, words, opening)
        if not subjects:
            warnings.append('The singer is not explicitly linked to a <Picture N>; review subjects and reference roles.')
    else:
        prompt = render_performance_prompt(plan, mode, lines, words, performance, names, opening)
    if mode == 'singing' and re.search(r'<Video\s+\d+>', prompt, re.IGNORECASE):
        raise ValueError('This singing package contains images and one WAV only. Remove the missing video reference.')
    if has_keyframe:
        warnings.append('Local mixed-conditioning experiment: reference and keyframe inputs do not follow the official mutually exclusive modes; verify deployment support and results.')
    if any(r['state'] != 'verified' for r in words + performance):
        warnings.append('Contains candidate timings; preparation does not certify lip sync or listening review.')
    if frames / fps > float(end-origin):
        warnings.append('Video outlasts reference audio; extra frames are not verified performance.')
    if 'last_frame_ref' in plan:
        warnings.append('Check that the explicit last-frame mouth pose agrees with the final vocal release.')

    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix='.prepare-h3-', dir=output.parent))
    try:
        with wave.open(str(staging/'reference.wav'), 'wb') as target:
            target.setparams(wav_params)
            target.writeframes(pcm)
        reference_wav = (staging/'reference.wav').read_bytes()
        request = dict(params, prompt=prompt, num_frames=frames,
                       ref_audios=[base64.b64encode(reference_wav).decode('ascii')], ref_images=[])
        ref_manifest = []
        for i, (path, data) in enumerate(ref_sources, 1):
            name = f'reference-{i}{path.suffix.lower()}'
            (staging/name).write_bytes(data)
            request['ref_images'].append(base64.b64encode(data).decode('ascii'))
            ref_manifest.append({'source': str(path), 'file': name,
                                 'role': refs[i-1]['role'], 'sha256': digest(data)})
        for key, field in [('first_frame_ref', 'first_frame_image'), ('last_frame_ref', 'last_frame_image')]:
            if key in plan:
                request[field] = request['ref_images'][plan[key]-1]
        request_bytes = (json.dumps(request, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        manifest = {'schema': PACKAGE_SCHEMAS[schema], 'id': plan['id'],
                    'status': 'prepared_not_submitted', 'plan_sha256': digest(plan_bytes),
                    'master': {'path': str(audio.resolve()), 'sha256': master_hash,
                               'sample_rate': rate, 'start_sample': lo, 'end_sample_exclusive': hi,
                               'start_seconds': float(origin), 'end_seconds': float(end)},
                    'audio': {'file': 'reference.wav', 'sha256': digest(reference_wav),
                              'pcm_sha256': digest(pcm), 'duration_seconds': float(end-origin),
                              'leading_silence_added_samples': 0, 'trailing_silence_added_samples': 0},
                    'references': ref_manifest}
        if legacy:
            manifest |= {'words': words, 'performance': performance}
        else:
            manifest |= {'mode': mode, 'lines': public(lines), 'words': public(words),
                         'performance': public(performance)}
        manifest |= {'render': dict(render, num_frames=frames, duration_seconds=frames/fps),
                     'request_sha256': digest(request_bytes), 'request_fields': list(request),
                     'prompt_sha256': digest(prompt.encode('utf-8')), 'warnings': warnings}
        (staging/'request.json').write_bytes(request_bytes)
        (staging/'plan.json').write_bytes(plan_bytes)
        (staging/'prompt.txt').write_text(prompt, encoding='utf-8')
        (staging/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        packed = json.loads((staging/'request.json').read_bytes())
        if (packed['prompt'] != (staging/'prompt.txt').read_text(encoding='utf-8')
                or digest(packed['prompt'].encode('utf-8')) != manifest['prompt_sha256']
                or base64.b64decode(packed['ref_audios'][0], validate=True) != reference_wav):
            raise ValueError('Final prompt or reference audio changed during packaging.')
        if opening and not packed['prompt'].startswith('\n'.join(opening)+'\n'):
            raise ValueError('Missing initial audio playback or vocal instructions.')
        if output.exists():
            raise ValueError('Output directory appeared during preparation; no files overwritten.')
        staging.rename(output)
        return manifest
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--audio', type=Path, required=True)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = prepare(args.audio, args.plan, args.output_dir)
    except (ValueError, OSError, KeyError, TypeError, wave.Error) as error:
        parser.exit(1, f'{error}\n')
    print(f"Prepared {result['render']['num_frames']} frames in {args.output_dir}; no request submitted.")
    for warning in result['warnings']:
        print(f'Warning: {warning}')


if __name__ == '__main__':
    main()
