"""VLM 安全带检测：复用现有 DeepStream 管线的 person 框与证据帧，不另建管线。

算法与 /home/lsb/harness_detection/live_harness.py 一致：
  - 每路每 sample_every 帧、该帧有人时取一帧，按 person 置信度取前 max_persons 人；
  - 每人裁剪整人 + 躯干，问 Qwen2.5-VL 三个 yes/no：
    橙色织带（整人/躯干各一问，取较大概率）+ 全身后扣式；
  - p_compliant = min(p_color, p_style)，>= wear_threshold 判 wearing，否则 no_harness；
  - no_harness 结果交给既有 AlertManager 规则状态机/冷却/Webhook（alert_type=no_harness），
    证据帧沿用现有 FrameCache 原始帧，由 AlertManager 补画红框与标签。
"""

from __future__ import annotations

import queue
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import cv2
from loguru import logger

from server.alert import vlm_review
from server.alert.regions import ZoneMatcher, anchor_point
from server.alert.rules import TRIGGER_VLM
from server.metadata import AttributeMeta, ObjectMeta

COLOR = ("Look only at the safety harness webbing/straps worn by the worker. Are the "
         "harness straps bright orange? Ignore the color of the shirt, vest, helmet and "
         "background. If the worker is not wearing a safety harness, answer no. "
         "Answer with exactly one word: yes or no.")
STYLE = ("Does the worker wear a fall-arrest safety harness with straps over both shoulders "
         "and around the waist or thighs? The harness may be worn over a high-visibility "
         "vest; judge the harness straps, not the vest. A vest or belt alone does not count. "
         "Answer with exactly one word: yes or no.")


def resolve_config(config: dict) -> dict:
    """harness 配置缺省值；url/model 缺省复用 vlm 节（同一 GPU3 Qwen 服务）。"""
    vlm = config.get("vlm") or {}
    harness = config.get("harness") or {}
    return {
        "enabled": bool(harness.get("enabled")),
        "url": harness.get("url") or vlm.get("url", ""),
        "model": harness.get("model") or vlm.get("model", ""),
        "wear_threshold": float(harness.get("wear_threshold", 0.65)),
        "sample_every": int(harness.get("sample_every", 12)),
        "max_persons": int(harness.get("max_persons", 3)),
        "workers": int(harness.get("workers", 4)),
        "timeout": float(harness.get("timeout", 15.0)),
    }


def crop_full(frame, bbox, pad: float = 0.12):
    """bbox 为 (x1, y1, x2, y2)，向外扩 pad 比例。"""
    x1, y1, x2, y2 = bbox
    bw, bh = x2 - x1, y2 - y1
    xa = max(0, int(x1 - pad * bw))
    ya = max(0, int(y1 - pad * bh))
    xb = min(frame.shape[1], int(x2 + pad * bw))
    yb = min(frame.shape[0], int(y2 + pad * bh))
    if xb - xa < 8 or yb - ya < 8:
        return None
    return frame[ya:yb, xa:xb].copy()


def crop_torso(frame, bbox):
    """与 live_harness.crop_torso 相同：横向外扩 10%，纵向取 -5%~80%。"""
    x1, y1, x2, y2 = bbox
    bw, bh = x2 - x1, y2 - y1
    xa = max(0, int(x1 - 0.10 * bw))
    ya = max(0, int(y1 - 0.05 * bh))
    xb = min(frame.shape[1], int(x2 + 0.10 * bw))
    yb = min(frame.shape[0], int(y1 + 0.80 * bh))
    if xb - xa < 8 or yb - ya < 8:
        return None
    return frame[ya:yb, xa:xb].copy()


def resize_max(img, max_side: int = 640):
    h, w = img.shape[:2]
    s = max_side / max(h, w)
    if s < 1.0:
        img = cv2.resize(img, (max(1, int(w * s)), max(1, int(h * s))),
                         interpolation=cv2.INTER_AREA)
    return img


def encode_jpeg(img, quality: int = 90) -> bytes:
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError("cv2.imencode failed")
    return buf.tobytes()


def _ask_p_yes(url: str, model: str, jpeg: bytes, prompt: str, timeout: float) -> float:
    for attempt in range(2):
        verdict, p_yes = vlm_review.ask_score(url, model, jpeg, prompt, timeout=timeout)
        if verdict is not None and p_yes is not None:
            return float(p_yes)
        if attempt == 0:
            time.sleep(0.3)
    raise RuntimeError("vlm request failed")


def judge_person(url: str, model: str, frame, bbox,
                 wear_threshold: float = 0.65, timeout: float = 15.0) -> dict | None:
    """对单个 person 框跑颜色(整人+躯干)与款式两问，返回判定记录；裁剪无效返回 None。"""
    t0 = time.monotonic()
    full = crop_full(frame, bbox)
    torso = crop_torso(frame, bbox)
    if full is None or torso is None:
        return None
    jpeg_full = encode_jpeg(resize_max(full))
    jpeg_torso = encode_jpeg(resize_max(torso))
    p_color_full = _ask_p_yes(url, model, jpeg_full, COLOR, timeout)
    p_color_torso = _ask_p_yes(url, model, jpeg_torso, COLOR, timeout)
    p_color = max(p_color_full, p_color_torso)
    p_style = _ask_p_yes(url, model, jpeg_full, STYLE, timeout)
    p_compliant = min(p_color, p_style)
    return {
        "verdict": "wearing" if p_compliant >= wear_threshold else "no_harness",
        "confidence_no": round(1.0 - p_compliant, 4),
        "p_compliant": round(p_compliant, 4),
        "p_color": round(p_color, 4),
        "p_color_full": round(p_color_full, 4),
        "p_color_torso": round(p_color_torso, 4),
        "p_style": round(p_style, 4),
        "wear_threshold": wear_threshold,
        "elapsed_ms": round((time.monotonic() - t0) * 1000),
    }


class HarnessSampler:
    """从既有 FrameCache + SafetyProbe 观测结果采样并异步调用 VLM。"""

    def __init__(self, frame_cache, managers, rules, active_rules_by_source,
                 cfg: dict, executor=None, mux_width: int = 1920,
                 mux_height: int = 1080):
        self._cache = frame_cache
        self._managers = managers
        self._rules = rules
        self._executor = executor
        self._url = cfg["url"]
        self._model = cfg["model"]
        self._wear_threshold = cfg["wear_threshold"]
        self._sample_every = max(1, cfg["sample_every"])
        self._max_persons = max(1, cfg["max_persons"])
        self._workers = max(1, cfg["workers"])
        self._timeout = cfg["timeout"]

        self._vlm_rules: dict[int, list[str]] = {}
        for sid in managers:
            names = sorted(
                name for name in active_rules_by_source.get(sid, set())
                if name in rules and rules[name].trigger == TRIGGER_VLM
            )
            if names:
                self._vlm_rules[sid] = names
        self._matchers = {
            name: ZoneMatcher(rule.zones, mux_width, mux_height)
            for name, rule in rules.items()
            if rule.trigger == TRIGGER_VLM and rule.zones
        }
        self._history: dict[int, deque] = {
            sid: deque(maxlen=16) for sid in self._vlm_rules
        }
        self._last_sampled: dict[int, float] = {}
        self._last_time: dict[int, float] = {}
        self._lock = threading.Lock()
        self._jobs: queue.Queue = queue.Queue(maxsize=4)
        self._stop = threading.Event()
        self._pool = ThreadPoolExecutor(max_workers=self._workers,
                                        thread_name_prefix="harness-vlm")

    def start(self):
        if not self._vlm_rules:
            logger.info("harness-vlm 已启用但无激活的 vlm 规则，跳过采样")
            return self
        threading.Thread(target=self._loop, daemon=True,
                         name="harness-sampler").start()
        threading.Thread(target=self._dispatch, daemon=True,
                         name="harness-dispatch").start()
        logger.info("harness-vlm 已启用 rules={} sample_every={} max_persons={} "
                    "wear_threshold={} url={}",
                    self._vlm_rules, self._sample_every, self._max_persons,
                    self._wear_threshold, self._url)
        return self

    def observe(self, source_id: int, frame_no, objects) -> None:
        """SafetyProbe 每帧调用：记录该帧有效 person 框，供采样线程按帧号对齐。"""
        if source_id not in self._vlm_rules:
            return
        try:
            fn = int(frame_no)
        except (TypeError, ValueError):
            fn = -1
        persons = tuple(o for o in (objects or ()) if o.class_name == "person")
        with self._lock:
            self._history[source_id].append((fn, persons))

    def _persons_for(self, source_id: int, frame_no: int):
        with self._lock:
            hist = self._history[source_id]
            if frame_no < 0:
                return hist[-1][1] if hist else None
            for fn, persons in reversed(hist):
                if fn == frame_no:
                    return persons
            return None

    def _loop(self):
        while not self._stop.is_set():
            try:
                self._sample_once()
            except Exception:
                logger.exception("harness-vlm 采样异常")
            self._stop.wait(0.1)

    def _sample_once(self):
        for sid in list(self._vlm_rules):
            entry = self._cache.latest_with_meta(sid)
            if entry is None:
                continue
            ef, frame_no, _ts = entry
            try:
                fn = int(frame_no)
            except (TypeError, ValueError):
                fn = -1
            persons = self._persons_for(sid, fn)
            if not persons:
                continue
            if fn >= 0:
                last = self._last_sampled.get(sid, -10**9)
                if last >= 0 and fn < last:
                    last = -10**9          # 断流重连后帧号可能回退
                if fn - last < self._sample_every:
                    continue
                self._last_sampled[sid] = fn
            else:
                now = time.monotonic()
                if now - self._last_time.get(sid, -10**9) < self._sample_every / 12.0:
                    continue
                self._last_time[sid] = now
            ranked = sorted(persons, key=lambda o: -o.confidence)[:self._max_persons]
            try:
                frame = ef.bgr()
            except Exception:
                logger.exception("harness-vlm 取帧失败 source={}", sid)
                continue
            job = (sid, fn, tuple(ranked), frame)
            try:
                self._jobs.put_nowait(job)
            except queue.Full:
                try:
                    self._jobs.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self._jobs.put_nowait(job)
                except queue.Full:
                    pass

    def _dispatch(self):
        while not self._stop.is_set():
            try:
                job = self._jobs.get(timeout=0.5)
            except queue.Empty:
                continue
            if job is None:
                break
            sid, fn, persons, frame = job
            for rule_name in self._vlm_rules.get(sid, ()):
                self._submit_frame(sid, rule_name, fn, persons, frame)

    def _submit_frame(self, sid, rule_name, fn, persons, frame):
        state = {"done": 0, "results": []}
        lock = threading.Lock()
        expected = len(persons)
        mgr = self._managers[sid]

        def run_person(pidx, obj):
            rec = None
            try:
                rec = judge_person(self._url, self._model, frame, obj.bbox,
                                   self._wear_threshold, self._timeout)
                if rec is None:
                    logger.warning("harness-vlm camera={} frame={} p{} invalid crops bbox={}",
                                   mgr.camera_name, fn, pidx, obj.bbox)
                else:
                    logger.info("harness-vlm camera={} frame={} p{} det={:.2f} -> {} "
                                "(p_compliant={:.3f}, color={:.2f}, style={:.2f}, {}ms)",
                                mgr.camera_name, fn, pidx, obj.confidence,
                                rec["verdict"], rec["p_compliant"], rec["p_color"],
                                rec["p_style"], rec["elapsed_ms"])
            except Exception as exc:
                logger.warning("harness-vlm camera={} frame={} p{} VLM error: {!r}",
                               mgr.camera_name, fn, pidx, exc)
            with lock:
                state["results"].append((pidx, obj, rec))
                state["done"] += 1
                finish = state["done"] == expected
                results = list(state["results"]) if finish else None
            if finish:
                self._finish_frame(sid, rule_name, fn, frame, results)

        for pidx, obj in enumerate(persons):
            self._pool.submit(run_person, pidx, obj)

    def _finish_frame(self, sid, rule_name, fn, frame, results):
        mgr = self._managers.get(sid)
        rule = self._rules.get(rule_name)
        if mgr is None or rule is None:
            return
        valid = [(pidx, obj, rec) for pidx, obj, rec in results if rec is not None]
        if not valid:
            return
        matcher = self._matchers.get(rule_name)
        hits = []
        best = None
        for pidx, obj, rec in valid:
            if rec["verdict"] != "no_harness":
                continue
            zone_id = None
            if matcher is not None:
                zone = matcher.hit(anchor_point(*obj.bbox, "feet"),
                                   anchor_point(*obj.bbox, "center"))
                if zone is None:
                    continue
                zone_id = zone.id
            hits.append(ObjectMeta(
                class_name="person",
                confidence=obj.confidence,
                bbox=obj.bbox,
                attributes=(AttributeMeta(rule_name, rec["confidence_no"],
                                          zone=zone_id),),
            ))
            if best is None or rec["confidence_no"] > best[2]["confidence_no"]:
                best = (pidx, obj, rec)
        if not hits:
            mgr.handle_vlm_frame(rule_name, [], executor=self._executor)
            return
        pidx, obj, rec = best
        review = {
            "verdict": "no_harness",
            "model": self._model,
            "p_compliant": rec["p_compliant"],
            "p_color": rec["p_color"],
            "p_color_full": rec["p_color_full"],
            "p_color_torso": rec["p_color_torso"],
            "p_style": rec["p_style"],
            "confidence_no": rec["confidence_no"],
            "wear_threshold": self._wear_threshold,
        }
        mgr.handle_vlm_frame(rule_name, hits, snapshot=frame, review=review,
                             executor=self._executor)


def start(frame_cache, managers, rules, active_rules_by_source, config,
          executor=None, mux_width: int = 1920, mux_height: int = 1080):
    """若 harness.enabled 则启动采样与判定线程，返回 HarnessSampler；否则返回 None。"""
    cfg = resolve_config(config)
    if not cfg["enabled"]:
        return None
    sampler = HarnessSampler(
        frame_cache, managers, rules, active_rules_by_source, cfg,
        executor=executor, mux_width=mux_width, mux_height=mux_height,
    )
    return sampler.start()
