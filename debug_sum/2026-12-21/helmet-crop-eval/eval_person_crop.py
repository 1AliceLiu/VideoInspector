#!/usr/bin/env python3
"""离线评估：把 helmet 1107 从整帧检测改为先 person 裁剪再检测，在平台 12-01 至今
isFalseAlarm=1 的 no_helmet 记录上检查误报消除率。

仅使用平台存档证据帧和本地模型，不修改生产配置/容器/平台数据。
"""
from __future__ import annotations
import argparse, json, os, time
from pathlib import Path
import cv2
import numpy as np
from ultralytics import YOLO

ROOT = Path('/home/pzq/projects/VideoInspector')
OUT = ROOT / 'temp/helmet-crop-eval-20261221'
MODEL_HELMET = ROOT / 'deploy/models/helmet/1107-update/best.pt'
MODEL_PERSON = ROOT / 'deploy/models/person/yolo26n.pt'

# 与 server/pipeline/probe.py 一致
VIOLATION_LABEL = 'head'
ATTR_THRESHOLD = 0.5
COMPLIANT_OVERRIDE_CONF = 0.5
COMPLIANT_COVER = 0.5


def cover_ratio(inner, outer):
    ix = max(0.0, min(inner[2], outer[2]) - max(inner[0], outer[0]))
    iy = max(0.0, min(inner[3], outer[3]) - max(inner[1], outer[1]))
    area = (inner[2] - inner[0]) * (inner[3] - inner[1])
    return (ix * iy / area) if area > 0 else 0.0


def match_violation(person_bbox, boxes, violation=VIOLATION_LABEL,
                    threshold=ATTR_THRESHOLD):
    """复刻 SafetyProbe._match_violation（boxes 为源图坐标的 label/conf/rect）。"""
    px1, py1, px2, py2 = person_bbox
    best = None
    compliant = [b for b in boxes
                 if b['label'] != violation and b['conf'] >= COMPLIANT_OVERRIDE_CONF]
    for b in boxes:
        if b['label'] != violation or b['conf'] < threshold:
            continue
        x1, y1, x2, y2 = b['bbox']
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        if px1 <= cx <= px2 and py1 <= cy <= py2:
            if any(cover_ratio(b['bbox'], c['bbox']) >= COMPLIANT_COVER for c in compliant):
                continue
            if best is None or b['conf'] > best:
                best = b['conf']
    return best


def label_rect(x1, y1, x2, y2, w, h):
    (tw, th), _ = cv2.getTextSize('no_helmet', cv2.FONT_HERSHEY_SIMPLEX, 0.7, 2)
    ty = y1 - 8
    if ty - th - 8 >= 0:
        return (max(0, x1 - 6), max(0, ty - th - 10), min(w - 1, x1 + tw + 10), min(h - 1, ty + 8))
    return (max(0, x1 - 6), min(h - 1, y2 + 8), min(w - 1, x1 + tw + 10), min(h - 1, y2 + th + 16))


def clean_osd(img, bboxes):
    """仅擦除 OSD 红框边线和红色标签像素，尽量保留帽子/衣服本身。"""
    h, w = img.shape[:2]
    b, g, r = img[:, :, 0].astype(int), img[:, :, 1].astype(int), img[:, :, 2].astype(int)
    red = ((r > 120) & (r - g > 45) & (r - b > 45)).astype(np.uint8)
    mask = np.zeros((h, w), np.uint8)
    for x1, y1, x2, y2 in bboxes:
        x1, y1, x2, y2 = [int(round(v)) for v in (x1, y1, x2, y2)]
        x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w - 1, x2), min(h - 1, y2)
        # 边线附近 6px 内的红色像素（不整条带全擦，保护紧贴 bbox 的帽/衣）
        band = np.zeros((h, w), np.uint8)
        cv2.rectangle(band, (max(0, x1 - 4), max(0, y1 - 4)),
                      (min(w - 1, x2 + 4), min(h - 1, y2 + 4)), 255, -1)
        cv2.rectangle(band, (min(w - 1, x1 + 4), min(h - 1, y1 + 4)),
                      (max(0, x2 - 4), max(0, y2 - 4)), 0, -1)
        mask[(band > 0) & (red > 0)] = 255
        lx1, ly1, lx2, ly2 = label_rect(x1, y1, x2, y2, w, h)
        label_region = np.zeros((h, w), np.uint8)
        cv2.rectangle(label_region, (max(0, lx1), max(0, ly1)), (min(w - 1, lx2), min(h - 1, ly2)), 255, -1)
        mask[(label_region > 0) & (red > 0)] = 255
    if mask.any():
        mask = cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=2)
    return cv2.inpaint(img, mask, 3, cv2.INPAINT_TELEA)


def letterbox_square(im, size=960, fill=114):
    h, w = im.shape[:2]
    s = min(size / w, size / h)
    nw, nh = max(1, round(w * s)), max(1, round(h * s))
    rz = cv2.resize(im, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((size, size, 3), fill, np.uint8)
    ox, oy = (size - nw) // 2, (size - nh) // 2
    canvas[oy:oy + nh, ox:ox + nw] = rz
    return canvas, s, ox, oy


def predict_helmet(model, im, device, size=960):
    canvas, s, ox, oy = letterbox_square(im, size)
    r = model.predict(canvas, imgsz=size, conf=0.05, iou=0.7, device=device,
                      half=str(device) != 'cpu', rect=False, verbose=False)[0]
    out = []
    for b in r.boxes:
        x1, y1, x2, y2 = [float(v) for v in b.xyxy[0]]
        # 映射回 im 源图坐标
        out.append({
            'label': model.names[int(b.cls)],
            'conf': float(b.conf),
            'bbox': [(x1 - ox) / s, (y1 - oy) / s, (x2 - ox) / s, (y2 - oy) / s],
            'canvas_bbox': [x1, y1, x2, y2],
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--device', default='2')
    ap.add_argument('--out', default=str(OUT / 'eval_results.json'))
    args = ap.parse_args()
    device = args.device
    recs = json.loads((OUT / 'false_alarms_63.json').read_text(encoding='utf-8'))
    helmet = YOLO(str(MODEL_HELMET))
    person = YOLO(str(MODEL_PERSON))
    t0 = time.time()
    results = []
    for i, r in enumerate(recs, 1):
        img_path = OUT / 'evidence' / f"{r['id']}_{r['cameraId']}_{r['eventTime'].replace(':','').replace(' ','_')}.jpg"
        img = cv2.imread(str(img_path))
        dets = json.loads(r.get('detectionsJson') or '[]')
        person_dets = [d for d in dets if d.get('class') == 'person' and d.get('bbox')]
        pboxes = [[int(round(v)) for v in d['bbox']] for d in person_dets]
        clean = clean_osd(img, pboxes)

        # A. 整帧基线（复刻生产整帧 helmet + probe 关联）
        whole_boxes = predict_helmet(helmet, clean, device)
        baseline_persons = []
        for d, pb in zip(person_dets, pboxes):
            conf = match_violation(pb, whole_boxes)
            baseline_persons.append({
                'bbox': pb,
                'recorded_attr_conf': next((a.get('confidence') for a in d.get('attributes', [])
                                            if a.get('class') == 'no_helmet'), None),
                'whole_violation_conf': conf,
                'whole_max_head': max([b['conf'] for b in whole_boxes if b['label'] == 'head'], default=0.0),
                'whole_max_helmet': max([b['conf'] for b in whole_boxes if b['label'] == 'helmet'], default=0.0),
            })

        # B. 修改版：按平台记录 person 框逐一裁剪后跑 helmet
        crop_persons = []
        for pb in pboxes:
            x1, y1, x2, y2 = pb
            h, w = clean.shape[:2]
            x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w - 1, x2), min(h - 1, y2)
            crop = clean[y1:y2 + 1, x1:x2 + 1]
            boxes_c = predict_helmet(helmet, crop, device)
            # 映射回原图坐标系，再走与生产一致的 probe 关联/合规覆盖
            boxes_src = []
            for b in boxes_c:
                bx1, by1, bx2, by2 = b['bbox']
                boxes_src.append({**b, 'bbox': [bx1 + x1, by1 + y1, bx2 + x1, by2 + y1]})
            conf = match_violation([x1, y1, x2, y2], boxes_src)
            crop_persons.append({
                'bbox': [x1, y1, x2, y2],
                'violation_conf': conf,
                'max_head': max([b['conf'] for b in boxes_c if b['label'] == 'head'], default=0.0),
                'max_helmet': max([b['conf'] for b in boxes_c if b['label'] == 'helmet'], default=0.0),
                'head_boxes': [b for b in boxes_c if b['label'] == 'head' and b['conf'] >= ATTR_THRESHOLD],
                'helmet_boxes': [b for b in boxes_c if b['label'] == 'helmet' and b['conf'] >= COMPLIANT_OVERRIDE_CONF],
            })
        # C. 附加：用 person 模型在擦除 OSD 后重新框出全部 person，再裁剪 helmet
        pr = person.predict(clean, imgsz=640, conf=0.6, classes=[0], device=device,
                            half=str(device) != 'cpu', verbose=False)[0]
        all_persons = [[int(round(float(v))) for v in b.xyxy[0]] for b in pr.boxes]
        redetect_persons = []
        for pb in all_persons:
            x1, y1, x2, y2 = pb
            h, w = clean.shape[:2]
            x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w - 1, x2), min(h - 1, y2)
            crop = clean[y1:y2 + 1, x1:x2 + 1]
            boxes_c = predict_helmet(helmet, crop, device)
            boxes_src = []
            for b in boxes_c:
                bx1, by1, bx2, by2 = b['bbox']
                boxes_src.append({**b, 'bbox': [bx1 + x1, by1 + y1, bx2 + x1, by2 + y1]})
            conf = match_violation([x1, y1, x2, y2], boxes_src)
            redetect_persons.append({'bbox': [x1, y1, x2, y2], 'violation_conf': conf,
                                     'max_head': max([b['conf'] for b in boxes_c if b['label'] == 'head'], default=0.0),
                                     'max_helmet': max([b['conf'] for b in boxes_c if b['label'] == 'helmet'], default=0.0)})

        rec = {
            'id': r['id'], 'cameraId': r['cameraId'], 'eventTime': r['eventTime'],
            'framePath': r['framePath'], 'recorded_topConfidence': r.get('topConfidence'),
            'n_persons': len(pboxes),
            'baseline_persons': baseline_persons,
            'crop_persons': crop_persons,
            'redetect_persons': redetect_persons,
            'baseline_would_alert': any(p['whole_violation_conf'] is not None for p in baseline_persons),
            'crop_would_alert': any(p['violation_conf'] is not None for p in crop_persons),
            'redetect_would_alert': any(p['violation_conf'] is not None for p in redetect_persons),
        }
        results.append(rec)
        if i % 10 == 0 or i == len(recs):
            print(f'[{i}/{len(recs)}] {time.time()-t0:.1f}s', flush=True)
    Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')

    n = len(results)
    base_alert = sum(x['baseline_would_alert'] for x in results)
    crop_alert = sum(x['crop_would_alert'] for x in results)
    redetect_alert = sum(x['redetect_would_alert'] for x in results)
    print(f'\n=== SUMMARY n={n} ===')
    print(f'whole-frame baseline still alert: {base_alert}/{n} ({base_alert/n:.1%})')
    print(f'person-crop modified still alert: {crop_alert}/{n} ({crop_alert/n:.1%}) => correctly suppressed {n-crop_alert}/{n} ({(n-crop_alert)/n:.1%})')
    print(f'person-redetect+crop still alert: {redetect_alert}/{n} ({redetect_alert/n:.1%}) => correctly suppressed {n-redetect_alert}/{n} ({(n-redetect_alert)/n:.1%})')
    # per-person accuracy on recorded person boxes
    tot_p = sum(len(x['crop_persons']) for x in results)
    viol_p = sum(1 for x in results for p in x['crop_persons'] if p['violation_conf'] is not None)
    print(f'recorded persons: {tot_p}, modified violation (still flagged): {viol_p}, correctly cleared: {tot_p-viol_p} ({(tot_p-viol_p)/tot_p:.1%})')
    print('\nstill-alert records (crop):')
    for x in results:
        if x['crop_would_alert']:
            print(' ', x['id'], x['cameraId'], x['eventTime'], x['recorded_topConfidence'],
                  [(p['bbox'], p['violation_conf'], round(p['max_head'],3), round(p['max_helmet'],3)) for p in x['crop_persons']])
    print('\nbaseline misses (whole-frame no longer reproduces alarm):')
    for x in results:
        if not x['baseline_would_alert']:
            print(' ', x['id'], x['cameraId'], x['eventTime'])


if __name__ == '__main__':
    main()
