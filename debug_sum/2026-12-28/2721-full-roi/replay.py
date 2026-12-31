#!/usr/bin/env python3
"""对本地视频用生产 no_helmet 检测链跑 A/B/C/D 四模型，导出指定时段的
person 框与四模型在 person 框内的 head/helmet 置信度。

链路与生产一致：PipelineBuilder（person uid=1 -> helmet_a/b/c/d uid=3/4/5/6，
全部 attach person，FP16 TensorRT）-> SafetyProbe._match_violation 口径。

用法示例：
  python3 video_segment_abcd.py --config /deploy/config.2721_video.yaml \
    --out /out --video-start-time '2026-12-28 11:00:45' \
    --start-time '2026-12-28 11:03:20' --end-time '2026-12-28 11:03:26'
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import queue
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, "/app")
import cv2
from loguru import logger
from pyservicemaker import BatchMetadataOperator, Probe
from server.config import load_config
from server.model_spec import KIND_DETECTOR
from server.pipeline.builder import PipelineBuilder
from server.pipeline.probe import SafetyProbe

MODEL_KEYS = ("A", "B", "C", "D")
BOX_KEYS = {k: f"{k.lower()}_boxes" for k in MODEL_KEYS}
UID_TO_MODEL = {3: "A", 4: "B", 5: "C", 6: "D"}
COLORS = {"A": (0, 255, 255), "B": (0, 165, 255), "C": (255, 0, 255), "D": (0, 255, 0)}
PERSON_COLOR = (220, 220, 220)
VIOLATION_LABEL = "head"
HELMET_LABEL = "helmet"
ATTR_THRESHOLD = 0.5


def _label_str(v):
    return v.decode("utf-8", errors="replace") if isinstance(v, bytes) else str(v or "")


def _bbox_list(rect):
    x1, y1 = float(rect.left), float(rect.top)
    w, h = float(rect.width), float(rect.height)
    return [round(x1, 2), round(y1, 2), round(x1 + w, 2), round(y1 + h, 2)]


def _center_in(bbox, box_bbox):
    cx = (box_bbox[0] + box_bbox[2]) / 2.0
    cy = (box_bbox[1] + box_bbox[3]) / 2.0
    return bbox[0] <= cx <= bbox[2] and bbox[1] <= cy <= bbox[3]


def _max_box(boxes):
    if not boxes:
        return None, None
    b = max(boxes, key=lambda x: x["conf"])
    return b["conf"], b["bbox"]


def _put_label(img, text, x, y, color, scale=0.5, thickness=1):
    h, w = img.shape[:2]
    (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)
    x = max(0, min(int(x), max(0, w - tw - 6)))
    y = max(th + 4, min(int(y), h - 4))
    cv2.rectangle(img, (x - 2, y - th - 3), (x + tw + 4, y + base + 2), (0, 0, 0), -1)
    cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, float(scale),
                color, int(thickness), cv2.LINE_AA)


def annotate_frame(frame_bgr, event, rule_meta):
    vis = frame_bgr.copy()
    h, w = vis.shape[:2]
    lines = [
        (f"cam 2721 | {event['wall_time_hkt']} HKT | video_pts={event['video_pts_s']:.3f}s "
         f"| fn={event['frame_number']} | persons={len(event['persons'])}", (255, 255, 255), 0.72),
        (f"production no_helmet chain: person(uid1) -> helmet_a/b/c/d(uid3/4/5/6, attach person); "
         f"person_conf={rule_meta['person_conf']} head_threshold={rule_meta['attribute_threshold']}",
         (220, 220, 220), 0.52),
        ("boxes: person=white | A=yellow B=orange C=magenta D=green | thin=head, thick=helmet | "
         "label: P# person_conf | helmet max A/B/C/D", (210, 210, 210), 0.50),
    ]
    band_h = 16 + 27 * len(lines) + 8
    cv2.rectangle(vis, (0, 0), (w, band_h), (0, 0, 0), -1)
    y = 24
    for text, color, scale in lines:
        cv2.putText(vis, text, (12, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)
        y += 27
    for p in event["persons"]:
        x1, y1, x2, y2 = [int(round(v)) for v in p["bbox"]]
        cv2.rectangle(vis, (x1, y1), (x2, y2), PERSON_COLOR, 2)
        vals = []
        for k in MODEL_KEYS:
            c = p["models"][k]["helmet_conf"]
            vals.append(f"{k}:{c:.3f}" if c is not None else f"{k}:-")
        _put_label(vis, f"P{p['person_idx']} person {p['conf']:.3f} | helmet " + " ".join(vals),
                   x1, max(4, y1 - 5), PERSON_COLOR, 0.48, 1)
    for k in MODEL_KEYS:
        color = COLORS[k]
        for det in event["raw_boxes"][k]:
            x1, y1, x2, y2 = [int(round(v)) for v in det["bbox"]]
            is_head = det["class"] == VIOLATION_LABEL
            cv2.rectangle(vis, (x1, y1), (x2, y2), color, 2 if is_head else 3)
            _put_label(vis, f"{k} {det['class']} {det['conf']:.3f}",
                       x1, max(4, y1 - 5 if is_head else y2 + 17),
                       color, 0.48, 2 if not is_head else 1)
    return vis


class SegmentProbe(BatchMetadataOperator):
    def __init__(self, state, source_id=0):
        super().__init__()
        self.state = state
        self.source_id = source_id

    def handle_metadata(self, batch_meta):
        for fm in batch_meta.frame_items:
            sid = int(getattr(fm, "source_id", 0))
            if sid != self.source_id:
                continue
            fn = int(getattr(fm, "frame_number", -1))
            pts_ns = int(getattr(fm, "buffer_pts", 0) or 0)
            pts_s = pts_ns / 1e9
            self.state.note_frame(fn, pts_s)
            if fn in (100, 1900, 1937, 2012):
                print("TIMING", fn, time.time(), time.monotonic(), time.process_time(), flush=True)
            with self.state.lock:
                in_window = self.state.start_offset <= pts_s <= self.state.end_offset
                if pts_s > self.state.end_offset and not self.state.after_end:
                    self.state.after_end = True
                    self.state.after_end_mono = time.monotonic()
            if not in_window:
                continue
            persons = []
            raw = {k: [] for k in MODEL_KEYS}
            rule_boxes = {k: [] for k in MODEL_KEYS}
            for o in fm.object_items:
                uid = int(o.unique_component_id)
                bbox = _bbox_list(o.rect_params)
                conf = float(o.confidence)
                label = _label_str(getattr(o, "label", ""))
                if uid == 1:
                    persons.append({"conf": conf, "bbox": bbox, "label": label})
                elif uid in UID_TO_MODEL:
                    key = UID_TO_MODEL[uid]
                    r = o.rect_params
                    rect = (r.left, r.top, r.left + r.width, r.top + r.height)
                    rule_boxes[key].append((label, conf, r.left + r.width / 2,
                                            r.top + r.height / 2, rect))
                    raw[key].append(
                        {"class": label, "conf": round(conf, 4), "bbox": bbox})
            persons.sort(key=lambda p: (p["bbox"][0], p["bbox"][1]))
            wall_dt = self.state.video_start_dt + timedelta(seconds=pts_s)
            event = {
                "wall_time_hkt": wall_dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
                "video_pts_s": round(pts_s, 6),
                "frame_number": fn,
                "raw_boxes": raw,
                "persons": [],
            }
            pconf_min = self.state.person_conf
            for idx, p in enumerate(persons, 1):
                p_bbox = p["bbox"]
                pobj = SimpleNamespace(rect_params=SimpleNamespace(
                    left=p_bbox[0], top=p_bbox[1], width=p_bbox[2] - p_bbox[0],
                    height=p_bbox[3] - p_bbox[1]))
                model_info = {}
                for k in MODEL_KEYS:
                    boxes = raw[k]
                    helmet_in = [b for b in boxes if b["class"] == HELMET_LABEL
                                 and _center_in(p_bbox, b["bbox"])]
                    head_in = [b for b in boxes if b["class"] == VIOLATION_LABEL
                               and _center_in(p_bbox, b["bbox"])]
                    hc, hb = _max_box(helmet_in)
                    hdc, hdb = _max_box(head_in)
                    vconf = SafetyProbe._match_violation(
                        pobj, rule_boxes[k], VIOLATION_LABEL, ATTR_THRESHOLD)
                    model_info[k] = {
                        "helmet_conf": hc,
                        "helmet_bbox": hb,
                        "helmet_boxes": helmet_in,
                        "head_conf": hdc,
                        "head_bbox": hdb,
                        "head_boxes": head_in,
                        "violation_conf": vconf,
                    }
                event["persons"].append({
                    "person_idx": idx,
                    "conf": round(p["conf"], 4),
                    "bbox": p_bbox,
                    "used_by_rule": bool(p["conf"] >= pconf_min),
                    "models": model_info,
                })
            with self.state.lock:
                self.state.events.append(event)
                self.state.events_by_fn[fn] = event
                self.state.events_by_pts[pts_ns] = event
                self.state.target_count = len(self.state.events)


class Writer(threading.Thread):
    def __init__(self, out_dir, images, queue, state, rule_meta):
        super().__init__(daemon=True, name="frame-writer")
        self.out_dir = out_dir
        self.images = images
        self.queue = queue
        self.state = state
        self.rule_meta = rule_meta
        self.saved = 0
        self.failed = 0

    def run(self):
        while True:
            item = self.queue.get()
            if item is None:
                break
            event, frame = item
            try:
                frame_bgr = frame.bgr()
                vis = annotate_frame(frame_bgr, event, self.rule_meta)
                path = self.images / f"frame_{event['frame_number']:05d}_{event['wall_time_hkt'][-12:].replace(':', '').replace('.', '_')}.jpg"
                ok = cv2.imwrite(str(path), vis, [cv2.IMWRITE_JPEG_QUALITY, 88])
                event["image_file"] = str(path.relative_to(self.out_dir))
                if ok:
                    self.saved += 1
                else:
                    self.failed += 1
            except Exception:
                logger.exception("annotate/save failed fn={}", event.get("frame_number"))
                self.failed += 1
        logger.info("images saved={} failed={}", self.saved, self.failed)


class RunState:
    def __init__(self, video_start_dt, start_offset, end_offset, person_conf):
        self.lock = threading.Lock()
        self.video_start_dt = video_start_dt
        self.start_offset = start_offset
        self.end_offset = end_offset
        self.person_conf = person_conf
        self.events = []
        self.events_by_fn = {}
        self.events_by_pts = {}
        self.target_count = 0
        self.after_end = False
        self.after_end_mono = None
        self.frames_seen = 0
        self.first_pts = None
        self.last_pts = None
        self.max_pts = 0.0
        self.captured_fns = set()
        self.captured_count = 0

    def note_frame(self, fn, pts_s):
        with self.lock:
            self.frames_seen += 1
            if self.first_pts is None:
                self.first_pts = pts_s
            self.last_pts = pts_s
            if pts_s > self.max_pts:
                self.max_pts = pts_s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--video-start-time", required=True,
                    help="视频 PTS=0 对应的墙上时间 YYYY-MM-DD HH:MM:SS")
    ap.add_argument("--start-time", required=True)
    ap.add_argument("--end-time", required=True)
    ap.add_argument("--prefix", default="helmet_abcd_20261228_110320-110326")
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    images = out_dir / f"annotated_{args.prefix}"
    images.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / f"{args.prefix}_run.log"

    logger.remove()
    logger.add(sys.stderr, level="INFO", colorize=False)
    logger.add(str(log_path), level="INFO",
               format="{time:YYYY-MM-DD HH:mm:ss.SSS} {level} {message}")

    fmt = "%Y-%m-%d %H:%M:%S"
    video_start_dt = datetime.strptime(args.video_start_time, fmt)
    start_dt = datetime.strptime(args.start_time, fmt)
    end_dt = datetime.strptime(args.end_time, fmt)
    start_offset = (start_dt - video_start_dt).total_seconds()
    end_offset = (end_dt - video_start_dt).total_seconds()
    if start_offset < 0 or end_offset < start_offset:
        raise SystemExit("invalid time range")

    cfg = load_config(args.config)
    root = Path(args.config).resolve().parent
    cam = next(c for c in cfg["cameras"] if str(c.get("id")) == "2721")
    pconf = float(cam.get("conf_threshold", cfg["model"].get("person_conf_threshold", 0.6)))
    rules = cfg.get("rules") or {}
    nh_rule = next((r for r in cam["active_rules"] if "no_helmet" in r), None)
    rcfg = rules.get(nh_rule) if nh_rule else {}
    rule_meta = {
        "person_conf": pconf,
        "attribute_threshold": float(rcfg.get("attribute_threshold", 0.5)),
        "min_detection_count": int(rcfg.get("min_detection_count", 8)),
        "cooldown_seconds": float(rcfg.get("cooldown_seconds", 60)),
        "drop_frame_interval": int((cfg.get("source") or {}).get("drop_frame_interval", 2)),
    }
    logger.info("START config={} video_start={} range={}..{} offsets={}..{}s "
                "rule={} models=A/B/C/D", args.config, video_start_dt, start_dt, end_dt,
                start_offset, end_offset, rule_meta)

    state = RunState(video_start_dt, start_offset, end_offset, pconf)
    builder = PipelineBuilder(cfg, root)
    runtime = builder.build(logger)
    pipeline = runtime["pipeline"]
    frame_cache = runtime["frame_cache"]

    active = builder._active_rules_by_source()
    active_models = next(iter(builder._inference_groups(active).keys()))
    ordered = [s for s in builder.gies.values()
               if s.kind == KIND_DETECTOR and not s.is_secondary]
    ordered += [s for s in builder.gies.values() if s.is_secondary]
    ordered = [s.name for s in ordered if s.name in active_models]
    last_model = ordered[-1]
    logger.info("inference models order={} probe_attach={}", ordered, last_model)

    probe = SegmentProbe(state, source_id=0)
    pipeline.attach(last_model, Probe("segment-abcd-probe", probe))

    writer_q = queue.Queue()
    writer = Writer(out_dir, images, writer_q, state, rule_meta)
    writer.start()
    orig_set = frame_cache.set

    def set_and_capture(source_id, frame, frame_number=-1, timestamp=0):
        orig_set(source_id, frame, frame_number, timestamp)
        if source_id != 0:
            return
        ev = None
        with state.lock:
            ev = state.events_by_fn.get(int(frame_number))
            if ev is None:
                ev = state.events_by_pts.get(int(timestamp))
            if ev is not None and int(frame_number) not in state.captured_fns:
                state.captured_fns.add(int(frame_number))
                state.captured_count += 1
        if ev is not None:
            writer_q.put((ev, frame))

    frame_cache.set = set_and_capture
    t0 = time.monotonic()
    try:
        pipeline.start()
        logger.info("pipeline started")
        last_progress = 0.0
        while True:
            time.sleep(0.2)
            with state.lock:
                after = state.after_end
                after_mono = state.after_end_mono
                target_count = state.target_count
                captured = state.captured_count
                max_pts = state.max_pts
                seen = state.frames_seen
            now = time.monotonic()
            if now - last_progress >= 15.0:
                last_progress = now
                logger.info("progress elapsed={:.0f}s seen_frames={} max_pts={:.3f}s target_events={} captured={}",
                            now - t0, seen, max_pts, target_count, captured)
            if after:
                done_capture = captured >= target_count and target_count > 0
                timed_out = after_mono is not None and time.monotonic() - after_mono >= 4.0
                if done_capture or timed_out:
                    logger.info("target window ended: target_events={} captured={} max_pts={:.3f}s",
                                target_count, captured, max_pts)
                    break
            if now - t0 > 900:
                logger.error("timeout waiting target window; max_pts={:.3f}s", max_pts)
                break
    finally:
        try:
            pipeline.stop()
        except Exception:
            logger.exception("pipeline.stop failed")
        writer_q.put(None)
        writer.join(timeout=30)
        with state.lock:
            events = list(state.events)
            stats = {
                "frames_seen": state.frames_seen,
                "first_pts_s": state.first_pts,
                "last_pts_s": state.last_pts,
                "max_pts_s": state.max_pts,
                "events_recorded": len(events),
                "captured_frames": state.captured_count,
            }

    # write outputs
    events.sort(key=lambda e: (e["video_pts_s"], e["frame_number"]))
    csv_path = out_dir / f"{args.prefix}_person_boxes_abcd_conf.csv"
    frame_csv_path = out_dir / f"{args.prefix}_frames.csv"
    json_path = out_dir / f"{args.prefix}_details.json"
    model_meta = {}
    bypass_meta = cfg.get("bypass") or {}
    for k in MODEL_KEYS:
        bm = bypass_meta.get(f"model_{k.lower()}", {})
        model_meta[k] = bm.get("original")
    # CSV fields
    p_fields = ["wall_time_hkt", "video_pts_s", "frame_number", "person_idx", "person_conf",
                "person_bbox_x1", "person_bbox_y1", "person_bbox_x2", "person_bbox_y2",
                "person_used_by_rule"]
    for k in MODEL_KEYS:
        kl = k.lower()
        p_fields += [f"{kl}_helmet_conf", f"{kl}_helmet_count", f"{kl}_helmet_bbox",
                     f"{kl}_head_conf", f"{kl}_head_count", f"{kl}_head_bbox",
                     f"{kl}_violation_conf"]
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=p_fields)
        w.writeheader()
        for e in events:
            for p in e["persons"]:
                row = {
                    "wall_time_hkt": e["wall_time_hkt"],
                    "video_pts_s": f"{e['video_pts_s']:.6f}",
                    "frame_number": e["frame_number"],
                    "person_idx": p["person_idx"],
                    "person_conf": p["conf"],
                    "person_bbox_x1": p["bbox"][0], "person_bbox_y1": p["bbox"][1],
                    "person_bbox_x2": p["bbox"][2], "person_bbox_y2": p["bbox"][3],
                    "person_used_by_rule": int(p["used_by_rule"]),
                }
                for k in MODEL_KEYS:
                    kl = k.lower()
                    mi = p["models"][k]
                    hc = mi["helmet_conf"]
                    hd = mi["head_conf"]
                    vb = mi["violation_conf"]
                    row[f"{kl}_helmet_conf"] = "" if hc is None else f"{hc:.4f}"
                    row[f"{kl}_helmet_count"] = len(mi["helmet_boxes"])
                    row[f"{kl}_helmet_bbox"] = "" if mi["helmet_bbox"] is None else ";".join(map(str, mi["helmet_bbox"]))
                    row[f"{kl}_head_conf"] = "" if hd is None else f"{hd:.4f}"
                    row[f"{kl}_head_count"] = len(mi["head_boxes"])
                    row[f"{kl}_head_bbox"] = "" if mi["head_bbox"] is None else ";".join(map(str, mi["head_bbox"]))
                    row[f"{kl}_violation_conf"] = "" if vb is None else f"{vb:.4f}"
                w.writerow(row)

    with open(frame_csv_path, "w", newline="", encoding="utf-8-sig") as f:
        ffields = ["wall_time_hkt", "video_pts_s", "frame_number", "person_count",
                   "person_ge_rule_conf", "a_helmet_max", "b_helmet_max", "c_helmet_max",
                   "d_helmet_max", "image_file"]
        w = csv.DictWriter(f, fieldnames=ffields)
        w.writeheader()
        for e in events:
            row = {
                "wall_time_hkt": e["wall_time_hkt"], "video_pts_s": f"{e['video_pts_s']:.6f}",
                "frame_number": e["frame_number"], "person_count": len(e["persons"]),
                "person_ge_rule_conf": sum(1 for p in e["persons"] if p["used_by_rule"]),
                "image_file": e.get("image_file", ""),
            }
            for k in MODEL_KEYS:
                vals = [p["models"][k]["helmet_conf"] for p in e["persons"]
                        if p["models"][k]["helmet_conf"] is not None]
                row[f"{k.lower()}_helmet_max"] = "" if not vals else f"{max(vals):.4f}"
            w.writerow(row)

    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_video": str(cfg["cameras"][0].get("rtsp_url")),
        "video_start_time_hkt": video_start_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "requested_start_time_hkt": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "requested_end_time_hkt": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "start_offset_s": start_offset,
        "end_offset_s": end_offset,
        "rule_meta": rule_meta,
        "models": model_meta,
        "filter": "person(uid1) + A/B/C/D(uid3/4/5/6, attach person); person boxes raw >=0.25 "
                  "with used_by_rule marking conf>=person_conf; head/helmet boxes matched center-in-person; "
                  "violation_conf uses SafetyProbe._match_violation(threshold=0.5)",
        "stats": stats,
        "events": events,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("DONE events={} persons_rows={} images_saved={} images_failed={} files={}, {}, {}",
                len(events), sum(len(e["persons"]) for e in events), writer.saved, writer.failed,
                csv_path.name, frame_csv_path.name, json_path.name)
    try:
        sys.stdout.flush(); sys.stderr.flush()
    except Exception:
        pass
    os._exit(0)


if __name__ == "__main__":
    main()
