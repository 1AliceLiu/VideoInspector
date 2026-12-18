"""VLM 安全带检测单测：三问打分/阈值、采样对齐、既有状态机与 Webhook 推送。

不依赖 DeepStream/GPU：帧用假对象，大模型用本机假 HTTP 服务模拟 vLLM；
在容器内运行：
    docker exec -w /tmp/vi-check safety-detector-b python3 tests/test_vlm_harness.py
"""

from __future__ import annotations

import json
import math
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server.alert import vlm_harness
from server.alert.manager import AlertManager
from server.alert.rules import parse_rules
from server.config import validate_config
from server.metadata import AttributeMeta, ObjectMeta


def _serve_scores(scores):
    """按调用顺序返回 p_yes 的假 OpenAI chat completions 服务（带 logprobs）。"""
    state = {"i": 0}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            p = score = scores[min(state["i"], len(scores) - 1)]
            state["i"] += 1
            word = "yes" if score >= 0.5 else "no"
            top = [
                {"token": "yes", "logprob": math.log(max(p, 1e-9))},
                {"token": "no", "logprob": math.log(max(1.0 - p, 1e-9))},
            ]
            body = json.dumps({"choices": [{
                "message": {"content": word},
                "logprobs": {"content": [{
                    "token": word,
                    "logprob": math.log(max(score if word == "yes" else 1 - score, 1e-9)),
                    "top_logprobs": top,
                }]},
            }]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}/v1/chat/completions"


class _FakeWebhook:
    def __init__(self):
        self.payloads = []
        self.lock = threading.Lock()

    def send(self, payload):
        with self.lock:
            self.payloads.append(payload)
        return True


class _Snap:
    def __init__(self, fn=0):
        self._img = np.full((720, 1280, 3), fn % 200, np.uint8)

    def bgr(self):
        return self._img


class _Cache:
    def __init__(self):
        self.entry = None

    def set(self, snap, fn):
        self.entry = (snap, fn, 0)

    def latest_with_meta(self, sid):
        return self.entry


def _rule(**extra):
    cfg = {"gie": "person", "trigger": "vlm", "cooldown_seconds": 30,
           "min_detection_count": 1, "attribute_threshold": 0.35}
    cfg.update(extra)
    return parse_rules({"no_harness": cfg})["no_harness"]


def _harness_cfg(url):
    return {"enabled": True, "url": url, "model": "m", "wear_threshold": 0.65,
            "sample_every": 12, "max_persons": 3, "workers": 2, "timeout": 5}


def _manager(rule, wh, cache=None):
    return AlertManager(
        camera_id="2485", camera_name="AI Camera2485",
        rules=[rule], webhook=wh, frame_cache=cache, source_id=0,
    )


class TestJudge(unittest.TestCase):
    frame = staticmethod(lambda: np.full((720, 1280, 3), 30, np.uint8))
    bbox = (300, 100, 420, 500)

    def test_wearing_uses_best_color_and_style(self):
        srv, url = _serve_scores([0.2, 0.9, 0.8])   # 整人低、躯干高、款式高
        self.addCleanup(srv.shutdown)
        rec = vlm_harness.judge_person(url, "m", self.frame(), self.bbox)
        self.assertEqual(rec["verdict"], "wearing")
        self.assertAlmostEqual(rec["p_color"], 0.9, places=3)
        self.assertAlmostEqual(rec["p_style"], 0.8, places=3)
        self.assertAlmostEqual(rec["p_compliant"], 0.8, places=3)

    def test_no_harness_below_threshold(self):
        srv, url = _serve_scores([0.4, 0.2, 0.9])
        self.addCleanup(srv.shutdown)
        rec = vlm_harness.judge_person(url, "m", self.frame(), self.bbox)
        self.assertEqual(rec["verdict"], "no_harness")
        self.assertAlmostEqual(rec["confidence_no"], 0.6, places=3)
        self.assertAlmostEqual(rec["p_compliant"], 0.4, places=3)

    def test_boundary_065_is_wearing(self):
        srv, url = _serve_scores([0.65, 0.65, 0.65])
        self.addCleanup(srv.shutdown)
        rec = vlm_harness.judge_person(url, "m", self.frame(), self.bbox)
        self.assertEqual(rec["verdict"], "wearing")

    def test_invalid_crop_returns_none(self):
        rec = vlm_harness.judge_person("http://127.0.0.1:1/x", "m",
                                       self.frame(), (10, 10, 12, 12))
        self.assertIsNone(rec)


class TestManagerAndSampler(unittest.TestCase):
    frame = staticmethod(lambda: np.full((720, 1280, 3), 30, np.uint8))
    obj = ObjectMeta("person", 0.9, (300, 100, 420, 500))

    def _wait_payload(self, wh, seconds=2.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            with wh.lock:
                if wh.payloads:
                    return wh.payloads[0]
            time.sleep(0.01)
        return None

    def test_vlm_hit_triggers_existing_webhook_payload(self):
        rule = _rule()
        wh = _FakeWebhook()
        manager = _manager(rule, wh)
        pool = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(pool.shutdown, wait=False, cancel_futures=True)
        review = {"verdict": "no_harness", "model": "m", "p_compliant": 0.2,
                  "p_color": 0.2, "p_style": 0.3, "confidence_no": 0.8,
                  "wear_threshold": 0.65}
        hit = ObjectMeta("person", 0.9, self.obj.bbox,
                         (AttributeMeta("no_harness", 0.8),))
        self.assertFalse(manager.handle_vlm_frame("no_harness", [], executor=pool))
        self.assertTrue(manager.handle_vlm_frame(
            "no_harness", [hit], snapshot=self.frame(), review=review, executor=pool))
        payload = self._wait_payload(wh)
        self.assertIsNotNone(payload)
        self.assertEqual(payload["alert_type"], "no_harness")
        self.assertEqual(payload["camera_id"], "2485")
        self.assertEqual(payload["objects"][0]["attributes"][0]["class"], "no_harness")
        self.assertAlmostEqual(payload["objects"][0]["attributes"][0]["confidence"], 0.8)
        self.assertEqual(payload["vlm"]["verdict"], "no_harness")
        self.assertAlmostEqual(payload["vlm"]["p_compliant"], 0.2)
        self.assertIsNotNone(payload["frame_base64"])

    def test_normal_pipeline_frames_do_not_decay_vlm_hits(self):
        rule = _rule(min_detection_count=3)
        wh = _FakeWebhook()
        manager = _manager(rule, wh)
        pool = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(pool.shutdown, wait=False, cancel_futures=True)
        hit = ObjectMeta("person", 0.9, self.obj.bbox,
                         (AttributeMeta("no_harness", 0.8),))
        for i in range(3):
            # 普通视频帧不带 no_harness 属性，不得衰减 VLM 采样计数
            self.assertFalse(manager.handle([self.obj], executor=pool))
            fired = manager.handle_vlm_frame("no_harness", [hit], executor=pool)
            self.assertEqual(fired, i == 2)
        self.assertIsNotNone(self._wait_payload(wh))

    def test_min_detection_count_requires_consecutive_hits(self):
        rule = _rule(min_detection_count=2)
        wh = _FakeWebhook()
        manager = _manager(rule, wh)
        pool = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(pool.shutdown, wait=False, cancel_futures=True)
        hit = ObjectMeta("person", 0.9, self.obj.bbox,
                         (AttributeMeta("no_harness", 0.8),))
        review = {"verdict": "no_harness", "model": "m", "confidence_no": 0.8}
        self.assertFalse(manager.handle_vlm_frame("no_harness", [hit], executor=pool))
        self.assertFalse(manager.handle_vlm_frame("no_harness", [], executor=pool))
        self.assertFalse(manager.handle_vlm_frame("no_harness", [hit], executor=pool))
        self.assertTrue(manager.handle_vlm_frame("no_harness", [hit], executor=pool))
        self.assertIsNotNone(self._wait_payload(wh))

    def test_sampler_aligns_frame_and_finishes_alert(self):
        srv, url = _serve_scores([0.1, 0.2, 0.3])   # no_harness, confidence_no=0.8
        self.addCleanup(srv.shutdown)
        rule = _rule()
        wh = _FakeWebhook()
        cache = _Cache()
        manager = _manager(rule, wh, cache=cache)
        pool = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(pool.shutdown, wait=False, cancel_futures=True)
        sampler = vlm_harness.HarnessSampler(
            cache, {0: manager}, {"no_harness": rule}, {0: {"no_harness"}},
            vlm_harness.resolve_config({"harness": _harness_cfg(url)}),
            executor=pool,
        )
        # 观察与缓存帧号对不上时不能采样；对上后每 12 帧才采一次
        cache.set(_Snap(1), 11)
        sampler.observe(0, 12, [self.obj])
        sampler._sample_once()
        self.assertEqual(sampler._jobs.qsize(), 0)
        cache.set(_Snap(1), 12)
        sampler._sample_once()
        self.assertEqual(sampler._jobs.qsize(), 1)
        sampler.observe(0, 13, [self.obj])
        cache.set(_Snap(2), 13)
        sampler._sample_once()
        self.assertEqual(sampler._jobs.qsize(), 1)
        # 取出队列里的真实 frame 与 persons 走一次完整判定
        sid, fn, persons, frame = sampler._jobs.get_nowait()
        self.assertEqual(fn, 12)
        sampler._submit_frame(sid, "no_harness", fn, persons, frame)
        payload = self._wait_payload(wh)
        self.assertIsNotNone(payload)
        self.assertEqual(payload["vlm"]["verdict"], "no_harness")
        self.assertAlmostEqual(payload["vlm"]["confidence_no"], 0.8)
        self.addCleanup(sampler._pool.shutdown, wait=False, cancel_futures=True)


class TestConfig(unittest.TestCase):
    @staticmethod
    def _config(harness):
        return {
            "model": {
                "person_conf_threshold": 0.6,
                "gies": {
                    "person": {"kind": "detector",
                               "source": "models/person/yolo26n.pt", "uid": 1},
                    "harness_cls": {"kind": "classifier",
                                    "source": "models/harness/best.pt",
                                    "uid": 5, "violation": "no_harness"},
                },
            },
            "rules": {"no_harness": {
                "gie": "harness_cls", "trigger": "vlm",
                "cooldown_seconds": 30, "min_detection_count": 1,
                "attribute_threshold": 0.35,
            }},
            "webhook": {"url": "http://example/webhook"},
            "vlm": {"url": "http://vllm:8013/v1/chat/completions", "model": "m"},
            "harness": harness,
            "cameras": [{
                "id": "2485", "rtsp_url": "rtsp://u:p@h/s",
                "enabled": True, "active_rules": ["no_harness"],
            }],
        }

    def test_vlm_rule_requires_harness_enabled(self):
        with self.assertRaises(ValueError) as ctx:
            validate_config(self._config({"enabled": False}), Path("<test>"))
        self.assertIn("harness.enabled", str(ctx.exception))

    def test_vlm_rule_with_harness_enabled_passes(self):
        validate_config(self._config({"enabled": True}), Path("<test>"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
