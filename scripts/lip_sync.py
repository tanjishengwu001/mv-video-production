"""Independent SyncNet diagnostics and reversible, frame-exact picture shifts."""
import argparse
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
HOME = Path(os.environ.get('MV_LIPSYNC_HOME', Path.home() / '.local/share/mv-lipsync')).expanduser().resolve()
MODELS = HOME / 'models'
WEIGHTS = {
    'syncnet_v2.model': '961e8696f888fce4f3f3a6c3d5b3267cf5b343100b238e79b2659bff2c605442',
    'sfd_face.pth': 'd54a87c2b7543b64729c9a25eafd188da15fd3f6e02f0ecec76ae1b30d86c491',
}


def sha(p):
    with open(p, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def run(*args):
    return subprocess.check_output(list(map(str, args)), stdin=subprocess.DEVNULL)


def engines(install=False):
    for name, digest in WEIGHTS.items():
        path = MODELS / name
        if not path.exists() and install:
            MODELS.mkdir(parents=True, exist_ok=True)
            url = 'https://www.robots.ox.ac.uk/~vgg/software/lipsync/data/' + name
            with tempfile.TemporaryDirectory(dir=MODELS) as t:
                tmp = Path(t) / name
                run('curl', '-fsSL', '--proto', '=https', '--retry', 2, '-o', tmp, url)
                if sha(tmp) != digest:
                    raise ValueError(f'Unverified download: {name}')
                tmp.replace(path)
        if not path.is_file() or sha(path) != digest:
            raise ValueError(f'Missing or unverified model: {path}. See references/setup.md.')
    import cv2
    import torch
    import python_speech_features
    from _syncnet.model import S
    from _syncnet.s3fd import S3FD
    torch.set_num_threads(4)
    cv2.setNumThreads(1)
    model = S().eval()
    model.load_state_dict(torch.load(MODELS / 'syncnet_v2.model', map_location='cpu', weights_only=True))
    return model, S3FD(MODELS / 'sfd_face.pth', device='cpu')


def probe(video):
    data = json.loads(run('ffprobe', '-v', 'error', '-select_streams', 'v:0',
                          '-show_entries', 'stream=width,height,r_frame_rate,avg_frame_rate,start_time,time_base:frame=best_effort_timestamp_time',
                          '-of', 'json', video))
    v = data['streams'][0]
    fps = Fraction(v['avg_frame_rate'])
    times = [float(f['best_effort_timestamp_time']) for f in data['frames']]
    if fps <= 0 or not times or any(abs(t-i/float(fps)) > max(.0001, float(Fraction(v['time_base'])) * 1.1) for i,t in enumerate(times)):
        raise ValueError('Expected a zero-based CFR source. Inspect PTS/time base before shifting.')
    return fps, len(times), v['width'], v['height']


def bounds(a, b, offset, n):
    if not (0 <= a < b <= n and 0 <= a+offset < b+offset <= n):
        raise ValueError(f'Insufficient source frames. Allowed offset: {-a}..{n-b}')
    return a + offset, b + offset


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=path.parent, delete=False) as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write('\n')
    os.replace(f.name, path)


def shift(args):
    video, sound, out = args.video.resolve(), args.audio_clip.resolve(), args.output.resolve()
    meta = out.with_suffix('.json')
    if out.suffix.lower() != '.mp4' or out.exists() or meta.exists() or out in (video, sound):
        raise ValueError('Choose a new .mp4 path and sidecar. Existing outputs will not be replaced.')
    fps, count, w, h = probe(video)
    a, b = args.cut
    x, y = bounds(a, b, args.advance, count)
    aud = json.loads(run('ffprobe','-v','error','-select_streams','a:0','-show_entries',
                         'stream=start_time,duration,sample_rate','-of','json',sound))['streams'][0]
    duration = float((b-a)/fps)
    if abs(float(aud.get('start_time', 0))) > .001 or abs(float(aud['duration'])-duration) > .002:
        raise ValueError('Supply a zero-based soundtrack already trimmed to the exact edit duration.')
    filters = [f'trim=start_frame={x}:end_frame={y}', 'setpts=PTS-STARTPTS']
    if args.crop_16_9:
        unit = min(w//32, h//18)
        w, h = unit*32, unit*18
        filters.append(f'crop={w}:{h}')
    filters.append('setsar=1')
    out.parent.mkdir(parents=True, exist_ok=True)
    def pcm(path):
        return run('ffmpeg','-v','error','-i',path,'-map','0:a:0','-f','s32le','-')
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        temp = Path(tmp)/'shift.mp4'
        run('ffmpeg','-nostdin','-v','error','-i',video,'-i',sound,'-map','0:v:0','-map','1:a:0',
            '-vf',','.join(filters),'-fps_mode','passthrough','-c:v','libx264','-crf',15,'-preset','fast',
            '-pix_fmt','yuv420p','-video_track_timescale',fps.numerator*1000,'-c:a','copy','-movflags','+faststart',temp)
        if probe(temp) != (fps, b-a, w, h):
            raise ValueError('Output timing or geometry changed')
        raw = pcm(sound)
        if not raw or pcm(temp) != raw:
            raise ValueError('Decoded soundtrack changed')
        result = dict(video=str(video), audio_clip=str(sound), fps=str(fps), frames=b-a,
                      base_source=[a,b], source=[x,y], picture_advance_frames=args.advance,
                      video_sha256=sha(video), soundtrack_sha256=sha(sound), pcm_identical=True,
                      output_sha256=sha(temp), size=[w,h], status='candidate')
        os.link(temp, out)
        write_json(meta, result)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    subs = ap.add_subparsers(dest='action',required=True)
    check = subs.add_parser('check', help='Verify and load the two pinned weights')
    check.add_argument('--install',action='store_true',help='Download missing weights with SHA-256 verification')
    scan = subs.add_parser('scan',help='Measure visible faces against a same-origin reference track')
    scan.add_argument('video',type=Path)
    scan.add_argument('reference',type=Path)
    scan.add_argument('--vocal',type=Path,help='Optional same-origin vocal stem')
    scan.add_argument('--cut',type=int,nargs=2,metavar=('IN','OUT'))
    scan.add_argument('--radius',type=float,default=3.0,help='Search radius in seconds (default 3)')
    scan.add_argument('--output',type=Path,required=True)
    scan.add_argument('--faces', choices=['auto','single','pair'],default='auto')
    move = subs.add_parser('shift',help='Move only picture, copy audio from the exact unshifted edit')
    move.add_argument('video',type=Path)
    move.add_argument('--audio-clip',type=Path,required=True,help='Exact cut with an MP4-compatible audio stream')
    move.add_argument('--cut',type=int,nargs=2,required=True,metavar=('IN','OUT'))
    move.add_argument('--advance',type=int,required=True,help='Total source-frame advance from the original edit')
    move.add_argument('--crop-16-9',action='store_true')
    move.add_argument('--output',type=Path,required=True)
    args = ap.parse_args()
    if args.action == 'check':
        engines(args.install)
        print(f'OK: {sys.executable}, {MODELS}, SyncNet + S3FD')
    elif args.action == 'shift':
        print(json.dumps(shift(args), ensure_ascii=False))
    else:
        from lip_scan import analyze
        if not math.isfinite(args.radius) or args.radius < .2:
            ap.error('radius must be finite and >= 0.2 seconds')
        if args.output.suffix.lower() != '.json' or args.output.resolve() in {p.resolve() for p in (args.video,args.reference,args.vocal) if p}:
            ap.error('Choose a separate JSON report path')
        data = analyze(args)
        write_json(args.output,data)
        print(json.dumps([p['decision'] for p in data['people']],ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
