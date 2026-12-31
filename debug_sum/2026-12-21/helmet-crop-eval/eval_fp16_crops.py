#!/usr/bin/env python3
"""解析生产 FP16 TensorRT 引擎在 69 个 person 裁剪上的输出，并按生产 probe 口径判定。"""
import json, importlib.util
from pathlib import Path

ROOT = Path('/home/pzq/projects/VideoInspector')
EVAL = ROOT / 'temp/helmet-crop-eval-20261221'
spec = importlib.util.spec_from_file_location('ev', EVAL / 'eval_person_crop.py')
ev = importlib.util.module_from_spec(spec); spec.loader.exec_module(ev)

BASE = Path('/tmp/opencode/helmet-fp16-eval')
manifest = json.loads((BASE / 'input_bin_crops/manifest.json').read_text())
fp32 = {x['id']: x for x in json.loads((EVAL / 'eval_results.json').read_text())}

persons = []
for m in manifest:
    data = json.loads((BASE / 'output_crops' / f"{m['name']}.json").read_text())
    vals = data[0]['values']
    boxes = []
    s, ox, oy = m['scale'], m['pad_left'], m['pad_top']
    x1, y1, x2, y2 = m['eval_bbox']
    for i in range(0, len(vals), 6):
        bx1, by1, bx2, by2, conf, cls = vals[i:i+6]
        if conf < 0.25:  # 与生产 parser pre-cluster-threshold=0.25 一致
            continue
        boxes.append({
            'label': 'head' if int(cls) == 0 else 'helmet',
            'conf': float(conf),
            'bbox': [(bx1 - ox) / s + x1, (by1 - oy) / s + y1,
                     (bx2 - ox) / s + x1, (by2 - oy) / s + y1],
        })
    conf = ev.match_violation(m['eval_bbox'], boxes)
    fp = fp32[m['id']]['crop_persons'][m['person_idx']]
    persons.append({
        'name': m['name'], 'id': m['id'], 'cameraId': m['cameraId'],
        'eventTime': m['eventTime'], 'person_idx': m['person_idx'],
        'bbox': m['eval_bbox'],
        'violation_conf': conf,
        'max_head': max([b['conf'] for b in boxes if b['label'] == 'head'], default=0.0),
        'max_helmet': max([b['conf'] for b in boxes if b['label'] == 'helmet'], default=0.0),
        'fp32_violation_conf': fp['violation_conf'],
        'fp32_max_head': fp['max_head'],
        'fp32_max_helmet': fp['max_helmet'],
        'head_boxes': [b for b in boxes if b['label'] == 'head' and b['conf'] >= 0.5],
        'helmet_boxes': [b for b in boxes if b['label'] == 'helmet' and b['conf'] >= 0.5],
    })

# record level
records = []
by_id = {}
for p in persons:
    by_id.setdefault(p['id'], []).append(p)
for rid, ps in by_id.items():
    records.append({
        'id': rid, 'cameraId': ps[0]['cameraId'], 'eventTime': ps[0]['eventTime'],
        'fp16_would_alert': any(p['violation_conf'] is not None for p in ps),
        'fp32_would_alert': any(p['fp32_violation_conf'] is not None for p in ps),
        'persons': ps,
    })
n = len(records)
fp16_alert = sum(r['fp16_would_alert'] for r in records)
fp32_alert = sum(r['fp32_would_alert'] for r in records)
diff = [r for r in records if r['fp16_would_alert'] != r['fp32_would_alert']]
print(f'FP16 records n={n}: still alert={fp16_alert} ({fp16_alert/n:.1%}), suppressed={n-fp16_alert} ({(n-fp16_alert)/n:.1%})')
print(f'FP32 records n={n}: still alert={fp32_alert} ({fp32_alert/n:.1%}), suppressed={n-fp32_alert} ({(n-fp32_alert)/n:.1%})')
print('verdict differences FP16 vs FP32:', [(r['id'], r['fp16_would_alert'], r['fp32_would_alert']) for r in diff])
print('FP16 still alert ids:', [r['id'] for r in records if r['fp16_would_alert']])
# per-person score diffs
md_h = max(abs(p['max_head'] - p['fp32_max_head']) for p in persons)
md_c = max(abs(p['max_helmet'] - p['fp32_max_helmet']) for p in persons)
print(f'per-person max_head max|diff|={md_h:.6f}, max_helmet max|diff|={md_c:.6f}')
print('\nTop score diffs:')
for p in sorted(persons, key=lambda p: max(abs(p['max_head']-p['fp32_max_head']), abs(p['max_helmet']-p['fp32_max_helmet'])), reverse=True)[:12]:
    print(f" {p['id']}_{p['person_idx']} cam={p['cameraId']} FP16 h={p['max_head']:.4f} c={p['max_helmet']:.4f} viol={p['violation_conf']} | FP32 h={p['fp32_max_head']:.4f} c={p['fp32_max_helmet']:.4f} viol={p['fp32_violation_conf']}")
print('\nFP16 remaining failures:')
for r in records:
    if r['fp16_would_alert']:
        print(' ', r['id'], r['cameraId'], r['eventTime'],
              [(p['bbox'], round(p['max_head'],3), round(p['max_helmet'],3), p['violation_conf']) for p in r['persons']])
out = {'records': records, 'summary': {'n': n, 'fp16_still_alert': fp16_alert, 'fp16_suppressed': n-fp16_alert,
       'fp32_still_alert': fp32_alert, 'fp32_suppressed': n-fp32_alert,
       'verdict_changes': [r['id'] for r in diff], 'max_head_diff': md_h, 'max_helmet_diff': md_c}}
Path('/tmp/opencode/helmet-fp16-eval/fp16_crop_results.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
