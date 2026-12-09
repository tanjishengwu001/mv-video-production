"""Measure picture delay using fixed audio windows and a wide visual search."""
import json
import math
from pathlib import Path
import subprocess
import sys

import cv2
import numpy as np
import python_speech_features
from scipy.signal import stft
import torch
from lip_sync import WEIGHTS, HERE, bounds, engines, probe, run, sha


def read_video(path, fps, n):
    cap = cv2.VideoCapture(str(path))
    frames = []
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            h,w = frame.shape[:2]
            frames.append(cv2.resize(frame,(640, round(h*640/w)),interpolation=cv2.INTER_AREA))
    finally:
        cap.release()
    if len(frames) != n:
        raise ValueError('Incomplete video decode')
    return [frames[min(round(i*fps/25),n-1)] for i in range(round(n*25/fps))]


def mono(path):
    buf = run('ffmpeg','-v','error','-i',path,'-map','0:a:0','-vn','-ac',1,'-ar',16000,'-f','f32le','-')
    data = np.frombuffer(buf,dtype='<f4') * 32768
    if not np.isfinite(data).all() or len(data) < 640*12:
        raise ValueError(f'Invalid or short audio: {path}')
    return data


def face_tracks(frames, detector, layout):
    samples = []
    for i in sorted(set(range(0,len(frames),6)) | {len(frames)-1}):
        rgb = cv2.cvtColor(frames[i],cv2.COLOR_BGR2RGB)
        boxes = [np.asarray(b[:4],float) for b in detector.detect_faces(rgb,conf_th=.8,scales=[.5])
                 if min(b[2]-b[0], b[3]-b[1]) > 35]
        samples.append((i, boxes))
    multi = sum(len(b)>=2 for _,b in samples)
    sides = ['left','right'] if layout=='pair' or (layout=='auto' and multi) else ['single']
    for side in sides:
        chosen = []
        ambiguous = False
        for i, boxes in samples:
            if side != 'single':
                boxes = [r for r in boxes if ((r[0]+r[2])/2 < 320) == (side=='left')]
            if len(boxes)>1:
                ambiguous = True
            if boxes:
                box = max(boxes,key=lambda r:(r[2]-r[0])*(r[3]-r[1]))
                if chosen:
                    old = chosen[-1][1]
                    jump = np.linalg.norm((box[:2]+box[2:]-old[:2]-old[2:])/2)
                    if jump > max(45,old[2]-old[0]):
                        ambiguous = True
                chosen.append((i,box))
        yield side, chosen, len(samples), ambiguous


def crops_for(frames, track):
    indices = np.array([i for i,_ in track])
    boxes = np.stack([box for _,box in track])
    data, valid = [], np.zeros(len(frames),bool)
    for (a,_),(b,_) in zip(track,track[1:]):
        if b-a <= 12:
            valid[a:b+1] = True
    for i,frame in enumerate(frames):
        x,y,r,b = [np.interp(i,indices,boxes[:,k]) for k in range(4)]
        cx,cy,half = (x+r)/2,(y+b)/2,max(r-x,b-y)/2
        pad = math.ceil(1.8*half)
        f = cv2.copyMakeBorder(frame,pad,pad,pad,pad,cv2.BORDER_CONSTANT,value=(110,110,110))
        cx,cy = cx+pad,cy+pad
        crop = f[int(cy-half):int(cy+1.8*half),int(cx-1.4*half):int(cx+1.4*half)]
        data.append(cv2.resize(crop,(224,224)))
    return np.stack(data),np.convolve(valid.astype(int),np.ones(5,int),'valid')==5


def image_features(model, crops):
    batches = []
    for start in range(0,len(crops)-4,8):
        images = [crops[i:i+5].transpose(3,0,1,2) for i in range(start,min(start+8,len(crops)-4))]
        batches.append(model.forward_lip(torch.from_numpy(np.stack(images).astype('float32'))).numpy())
    return np.concatenate(batches)


def audio_features(model, audio):
    coeffs = python_speech_features.mfcc(audio,16000).T.astype('float32')
    windows = np.stack([coeffs[None,:,i:i+20] for i in range(0,coeffs.shape[1]-19,4)])
    return np.concatenate([model.forward_aud(torch.from_numpy(windows[j:j+32])).numpy()
                           for j in range(0,len(windows),32)])


def windows(a,b):
    span = min(b-a, max(16,min(30,round((b-a)*.6))))
    mid = (a+b-span)//2
    return {'cut':(a,b), 'head':(a,a+span), 'middle':(mid,mid+span), 'tail':(b-span,b)}


def search(vf, af, valid, lo, hi, radius, coverage=.85):
    # Compare a fixed audio interval to different source frames. Each feature spans five frames.
    left, right = max(0,lo-2),min(len(af),hi-2)
    if right-left < 8:
        return None
    grid = []
    for k in range(-min(radius,right-1),min(radius,len(vf)-1-left)+1):
        start,stop = max(left,-k),min(right,len(vf)-k)
        idx = np.arange(start,stop)
        idx = idx[valid[idx+k]]
        ratio = len(idx)/(right-left)
        if ratio < coverage or len(idx)<8:
            continue
        dist = np.linalg.norm(vf[idx+k]-af[idx],axis=1)
        grid.append((k,float(dist.mean()),ratio))
    if not grid:
        return None
    options = []
    for k,score,ratio in sorted(grid,key=lambda x:x[1]):
        if all(abs(k-z[0])>2 for z in options):
            options.append([k,round(score,4),round(ratio,3)])
        if len(options)==4:
            break
    k,best,ratio = options[0]
    margin = round(options[1][1]-best,3) if len(options)>1 else 0.
    return dict(lag25=k, seconds=k/25, coverage=ratio, margin=margin,
                peak=round(float(np.median([q[1] for q in grid]))-best,3),
                boundary=abs(k)==radius or k in (grid[0][0],grid[-1][0]),
                options=options, scores={str(i):round(s,4) for i,s,_ in grid})


def spectral(x,y,a,b,radius):
    def spec(z):
        freq,_,s = stft(z,16000,nperseg=640,noverlap=480,nfft=1024)
        m = np.abs(s[(freq>=120)&(freq<6100)])
        m = np.log1p(m/(m.max()*.003+1e-7))
        m -= m.mean(axis=1,keepdims=True)
        m -= m.mean(axis=0,keepdims=True)
        return (m/np.sqrt((m*m).sum(axis=0,keepdims=True)+.003)).T
    u,v = spec(x),spec(y)
    result = {}
    for name,(left,right) in dict(full=(0,len(u)),**windows(a*4,b*4)).items():
        scores = []
        for k in range(-radius*4, radius*4+1):
            i,j = max(left,-k),min(right,len(u),len(v)-k)
            if j-i>=.65*(right-left) and j-i>=20:
                scores.append((k, float((u[i:j]*v[i+k:j+k]).sum()/(j-i))))
        if scores:
            lag, score = max(scores,key=lambda z:z[1])
            result[name] = {'lag_ms':lag*10,'correlation':round(score,4)}
    return result


def decide(metrics, fps, cut, n, face_ok):
    reasons, estimates = [], []
    if not face_ok:
        reasons.append('face_coverage_or_identity')
    for track, spans in metrics.items():
        if track == 'returned':
            continue
        for label in ('cut','head','middle','tail'):
            q = spans.get(label)
            if not q or q['boundary'] or q['peak']<1.5 or q['margin']<.25 or not q['calibrated']:
                reasons.append(f'{track}.{label}.uncertain')
            if q:
                estimates.append(q['lag25'])
        if spans.get('full') and spans.get('cut') and abs(spans['full']['lag25']-spans['cut']['lag25'])>3:
            reasons.append(f'{track}.context_disagrees')
    if estimates and max(estimates)-min(estimates)>2:
        reasons.append('inconsistent_windows')
    if not estimates:
        reasons.append('insufficient_evidence')
    candidate = round(float(np.median(estimates))*float(fps)/25) if estimates else None
    if candidate is not None and not -cut[0] <= candidate <= n-cut[1]:
        reasons.append('insufficient_handles')
    return dict(status='review' if reasons else 'candidate', reasons=reasons,
                picture_advance_frames=None if reasons else candidate)


@torch.inference_mode()
def analyze(args):
    fps,n,w,h = probe(args.video)
    cut = args.cut or [0,n]
    bounds(*cut,0,n)
    a,b = [round(i*25/fps) for i in cut]
    radius = round(25*args.radius)
    model, detector = engines()
    frames = read_video(args.video,fps,n)
    if len(frames)<12:
        raise ValueError('Video too short for a valid temporal match')
    files = {'mix':args.reference}
    if args.vocal:
        files['vocal'] = args.vocal
    audio = {k:mono(v) for k,v in files.items()}
    if any(len(z)+640 < b*640 for z in audio.values()):
        raise ValueError('Reference does not cover the edit')
    meta = json.loads(run('ffprobe','-v','error','-select_streams','a:0','-show_entries','stream=start_time','-of','json',args.video))['streams']
    sound_check = {}
    if meta and abs(float(meta[0].get('start_time',0))) < .002:
        audio['returned'] = mono(args.video)
        sound_check = spectral(audio['mix'],audio['returned'],a,b,radius)
    features = {k:audio_features(model,z) for k,z in audio.items()}
    delayed = {k:audio_features(model,np.pad(z,(3*640,0))) for k,z in audio.items() if k!='returned'}
    people = []
    for side, track, samples, ambiguous in face_tracks(frames,detector,args.faces):
        metrics = {}
        person = dict(position=side, coverage=round(len(track)/samples,3), ambiguous=ambiguous, metrics=metrics)
        if len(track)>=2:
            crops,valid = crops_for(frames,track)
            vf = image_features(model,crops)
            for name,af in features.items():
                results = {}
                spans = dict(full=(0,len(af)+2),**windows(a,b))
                for key,(i,j) in spans.items():
                    minimum = .50 if key=='full' else .85
                    q = search(vf,af,valid,i,j,radius,minimum)
                    if q and name in delayed:
                        control = search(vf,delayed[name],valid,i+3,j+3,radius+3,minimum)
                        q['injected_delay_delta25'] = control['lag25']-q['lag25'] if control else None
                        q['calibrated'] = q['injected_delay_delta25']==-3
                    if q:
                        q['bounds25'] = [i,j]
                    results[key] = q
                metrics[name] = results
        person['decision'] = decide(metrics,fps,cut,n,not ambiguous and person['coverage']>=.85)
        people.append(person)
    return dict(schema='mv-lipsync/1', status='technical_only', video=str(args.video.resolve()),fps=str(fps),
                frame_count=n, size=[w,h], cut=cut, radius_seconds=args.radius, position_is_not_identity=True,
                sha256={'video':sha(args.video),**{k:sha(v) for k,v in files.items()},**WEIGHTS,
                        'scanner':sha(Path(__file__)), 'cli':sha(HERE/'lip_sync.py')},
                source_advance_limits=[-cut[0],n-cut[1]], sound_only=sound_check, people=people)
