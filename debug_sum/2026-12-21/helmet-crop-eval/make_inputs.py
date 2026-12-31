#!/usr/bin/env python3
"""生成 FP16 TensorRT 引擎输入 bin（person 裁剪或 whole-frame，与离线 FP32 评估同口径）。"""
import argparse, json, importlib.util
from pathlib import Path
import cv2, numpy as np

ROOT = Path('/home/pzq/projects/VideoInspector')
EVAL_OUT = ROOT / 'temp/helmet-crop-eval-20261221'
spec = importlib.util.spec_from_file_location('ev', EVAL_OUT / 'eval_person_crop.py')
ev = importlib.util.module_from_spec(spec); spec.loader.exec_module(ev)

ap = argparse.ArgumentParser()
ap.add_argument('--mode', choices=['crops', 'whole'], required=True)
ap.add_argument('--out', required=True)
a = ap.parse_args()
out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
recs = json.loads((EVAL_OUT / 'false_alarms_63.json').read_text(encoding='utf-8'))
manifest = []
if a.mode == 'crops':
    ref = {x['id']: x for x in json.loads((EVAL_OUT / 'eval_results.json').read_text(encoding='utf-8'))}
    for r in recs:
        dets = json.loads(r['detectionsJson'])
        pboxes = [[int(round(v)) for v in d['bbox']] for d in dets if d.get('class') == 'person']
        img_path = EVAL_OUT / 'evidence' / f"{r['id']}_{r['cameraId']}_{r['eventTime'].replace(':','').replace(' ','_')}.jpg"
        img = cv2.imread(str(img_path))
        clean = ev.clean_osd(img, pboxes)
        h, w = clean.shape[:2]
        for idx, pb in enumerate(pboxes):
            x1, y1, x2, y2 = pb
            x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w - 1, x2), min(h - 1, y2)
            crop = clean[y1:y2 + 1, x1:x2 + 1]
            canvas, s, ox, oy = ev.letterbox_square(crop, 960, fill=114)
            rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
            chw = np.transpose(rgb, (2, 0, 1))[None].astype(np.float32)
            name = f"{r['id']}_{idx}"
            chw.tofile(str(out / (name + '.bin')))
            rp = ref[r['id']]['crop_persons'][idx]
            manifest.append({
                'name': name, 'id': r['id'], 'cameraId': r['cameraId'],
                'eventTime': r['eventTime'], 'person_idx': idx,
                'person_bbox': [x1, y1, x2, y2],
                'eval_bbox': rp['bbox'],
                'scale': s, 'pad_left': ox, 'pad_top': oy,
                'crop_w': crop.shape[1], 'crop_h': crop.shape[0],
            })
else:
    for r in recs:
        dets = json.loads(r['detectionsJson'])
        pboxes = [[int(round(v)) for v in d['bbox']] for d in dets if d.get('class') == 'person']
        img_path = EVAL_OUT / 'evidence' / f"{r['id']}_{r['cameraId']}_{r['eventTime'].replace(':','').replace(' ','_')}.jpg"
        img = cv2.imread(str(img_path))
        clean = ev.clean_osd(img, pboxes)
        canvas, s, ox, oy = ev.letterbox_square(clean, 960, fill=114)
        rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        chw = np.transpose(rgb, (2, 0, 1))[None].astype(np.float32)
        name = str(r['id'])
        chw.tofile(str(out / (name + '.bin')))
        manifest.append({
            'name': name, 'id': r['id'], 'cameraId': r['cameraId'],
            'eventTime': r['eventTime'], 'person_bboxes': pboxes,
            'scale': s, 'pad_left': ox, 'pad_top': oy,
            'img_w': img.shape[1], 'img_h': img.shape[0],
        })
(out / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')
print('mode', a.mode, 'entries', len(manifest), 'out', out)
