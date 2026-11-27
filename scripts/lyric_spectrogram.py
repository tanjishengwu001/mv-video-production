#!/usr/bin/env python3
"""Add time-aligned local spectrogram and spectral-change data to a lyric review page.

分析参数（用于定位音节与拖腔线索，不能直接等同于精确音素边界）：
- 采样率 16 kHz，频谱图列宽约 0.01 s（100 px/s，每分片 20 s、高 512 px 线性频率）；
- 频谱变化曲线（spectral flux）使用 1024 采样（0.064 s）Hann 窗、256 采样（0.016 s）步长，
  各音轨独立按分位数归一化显示。
"""

import argparse
import hashlib
import json
import math
import os
import re
import struct
import subprocess
import tempfile
import wave
from pathlib import Path
from urllib.parse import quote, unquote


RATE = 16000
TILE_SECONDS = 20
PIXELS_PER_SECOND = 100
HEIGHT = 512
SKILL = Path(__file__).resolve().parents[1]


def sha256(path):
    value = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def decode(path):
    command = ['ffmpeg', '-nostdin', '-v', 'error', '-i', str(path), '-map', '0:a:0',
               '-ac', '1', '-ar', str(RATE), '-f', 's16le', 'pipe:1']
    return subprocess.check_output(command)


def make_wav(pcm, path):
    with wave.open(str(path), 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(RATE)
        output.writeframes(pcm)


def spectral_flux(audio):
    graph = 'aspectralstats=win_size=1024:overlap=0.75:measure=flux,ametadata=mode=print:file=-'
    command = ['ffmpeg', '-nostdin', '-v', 'error', '-i', str(audio), '-af', graph, '-f', 'null', '-']
    text = subprocess.check_output(command, text=True)
    points, timestamp = [], None
    for line in text.splitlines():
        match = re.search(r'pts_time:([-+0-9.eE]+)', line)
        if match:
            timestamp = float(match.group(1))
        elif '.flux=' in line and timestamp is not None:
            value = float(line.rsplit('=', 1)[1])
            if math.isfinite(timestamp) and math.isfinite(value):
                points.append([round(timestamp, 6), round(max(0, value), 6)])
            timestamp = None
    if not points:
        raise ValueError('FFmpeg did not return spectral flux metadata.')
    ordered = sorted(point[1] for point in points)
    scale = ordered[min(len(ordered)-1, int(len(ordered)*.98))]
    if scale <= 0:
        scale = max(ordered[-1], 1e-9)
    return {'points': points, 'display_scale': scale, 'window_samples': 1024,
            'hop_samples': 256, 'interpretation': 'Relative spectral change, not a verified syllable onset.'}


def generate(pcm, assets, track_name, *, force=False):
    if not pcm or len(pcm) % 2:
        raise ValueError('Spectrogram input must be nonempty 16-bit mono PCM.')
    sample_count = len(pcm) // 2
    chunk = TILE_SECONDS * RATE
    spans = [(start, min(sample_count, start + chunk)) for start in range(0, sample_count, chunk)]
    directory = assets / 'spectrogram'
    targets = [directory / f'{track_name}-{index:03d}.png' for index in range(len(spans))]
    if not force and any(path.exists() for path in targets):
        raise FileExistsError('Spectrogram files already exist; use --force or another output directory.')
    directory.mkdir(parents=True, exist_ok=True)
    tiles = []
    with tempfile.TemporaryDirectory(prefix='mv-lyric-spectrum-') as temporary:
        source = Path(temporary) / 'audio.wav'
        make_wav(pcm, source)
        for index, ((start, end), target) in enumerate(zip(spans, targets)):
            duration = (end-start) / RATE
            width = max(2, math.ceil((end-start) * PIXELS_PER_SECOND / RATE))
            temp = Path(temporary) / f'tile-{index:03d}.png'
            graph = (f'[0:a]showspectrumpic=s={width}x{HEIGHT}:legend=0:scale=log:'
                     'fscale=lin:color=viridis:win_func=hann:drange=80:limit=0:orientation=vertical[v]')
            command = ['ffmpeg', '-nostdin', '-v', 'error', '-y', '-ss', f'{start/RATE:.9f}',
                       '-t', f'{duration:.9f}', '-i', str(source), '-filter_complex', graph,
                       '-map', '[v]', '-frames:v', '1', '-update', '1', str(temp)]
            subprocess.run(command, check=True)
            with temp.open('rb') as image:
                header = image.read(24)
            if header[:8] != b'\x89PNG\r\n\x1a\n' or struct.unpack('>II', header[16:24]) != (width, HEIGHT):
                raise ValueError('FFmpeg returned an invalid spectrogram image.')
            os.replace(temp, target)
            tiles.append({'uri': quote(assets.name + '/spectrogram/' + target.name, safe='/'),
                          'start': start/RATE, 'end': end/RATE, 'width': width, 'height': HEIGHT})
        flux = spectral_flux(source)
    return {'tiles': tiles, 'sample_rate': RATE, 'frequency_min_hz': 0, 'frequency_max_hz': RATE//2,
            'frequency_scale': 'linear', 'window': 'hann', 'window_samples': 1024,
            'time_resolution_seconds': 1/PIXELS_PER_SECOND, 'dynamic_range_db': 80, 'flux': flux}


def parse_page(path):
    html = path.read_text(encoding='utf-8')
    match = re.search(r'(<script id="project" type="application/json">)(.*?)(</script>)', html, re.S)
    if not match:
        raise ValueError('The page does not contain a lyric project payload.')
    return html, match, json.loads(match.group(2))


def update_page(page, *, refresh_template=False, force=False):
    html, match, project = parse_page(page)
    if 'id="spectrum"' not in html and not refresh_template:
        raise ValueError('This page predates spectrogram support; pass --refresh-template to upgrade it.')
    tracks = project.get('audio')
    if not isinstance(tracks, list) or not tracks:
        raise ValueError('The page has no audio tracks.')
    assets = page.parent / (page.stem + '.assets')
    sources = []
    for index, track in enumerate(tracks):
        uri = track.get('uri', '')
        if not uri or '://' in uri or uri.startswith('data:'):
            raise ValueError('Audio must be a local companion file.')
        audio = (page.parent / unquote(uri)).resolve()
        if not audio.is_file():
            raise FileNotFoundError(audio)
        if index == 0 and track.get('sha256') != sha256(audio):
            raise ValueError('Master audio hash differs from the page data.')
        sources.append(audio)
    for index, (track, source) in enumerate(zip(tracks, sources)):
        spectrum = generate(decode(source), assets, f'track-{index}', force=force)
        spectrum['analyzed_audio_sha256'] = sha256(source)
        track['spectrogram'] = spectrum
    payload = json.dumps(project, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    if refresh_template:
        template = (SKILL / 'assets/lyric-review.html').read_text(encoding='utf-8')
        if template.count('__PROJECT_DATA__') != 1:
            raise ValueError('The review template has no unique project placeholder.')
        output = template.replace('__PROJECT_DATA__', payload)
    else:
        output = html[:match.start(2)] + payload + html[match.end(2):]
    assets.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', prefix='频谱升级前-', suffix='.html', dir=assets, delete=False) as backup:
        backup.write(html)
    temporary = page.with_name(page.name+'.tmp')
    try:
        temporary.write_text(output, encoding='utf-8')
        os.replace(temporary, page)
    finally:
        temporary.unlink(missing_ok=True)
    return {'page': str(page), 'tracks': len(tracks), 'backup': backup.name,
            'tiles': sum(len(track['spectrogram']['tiles']) for track in tracks)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--page', required=True, type=Path)
    parser.add_argument('--refresh-template', action='store_true')
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args()
    try:
        print(json.dumps(update_page(args.page, refresh_template=args.refresh_template, force=args.force), ensure_ascii=False))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, str(error)+'\n')


if __name__ == '__main__':
    main()
