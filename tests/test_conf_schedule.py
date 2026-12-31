"""相机 person 阈值时段表（北京时间）单测。"""

import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import server.config as config_mod
from server.config import parse_conf_schedule, resolve_conf_threshold, validate_config
from server.pipeline.probe import SafetyProbe
from tests.test_zones import (
    _Batch, _Frame, _Manager, _Obj, _gies_and_rules, MUX_W, MUX_H,
)

SCHEDULE = [{"start": "18:00", "end": "06:00", "conf_threshold": 0.7}]


def _bj_ts(h, m, s=0):
    """北京时间 -> epoch 秒（测试用 2026-12-23）。"""
    return datetime(2026, 12, 23, h, m, s,
                    tzinfo=timezone(timedelta(hours=8))).timestamp()


class TestConfSchedule(unittest.TestCase):
    def test_overnight_window_boundaries_beijing_time(self):
        windows = parse_conf_schedule({"conf_threshold_schedule": SCHEDULE})
        self.assertEqual(resolve_conf_threshold(windows, 0.6, _bj_ts(17, 59, 59)), 0.6)
        self.assertEqual(resolve_conf_threshold(windows, 0.6, _bj_ts(18, 0, 0)), 0.7)
        self.assertEqual(resolve_conf_threshold(windows, 0.6, _bj_ts(0, 0, 0)), 0.7)
        self.assertEqual(resolve_conf_threshold(windows, 0.6, _bj_ts(5, 59, 59)), 0.7)
        self.assertEqual(resolve_conf_threshold(windows, 0.6, _bj_ts(6, 0, 0)), 0.6)
        self.assertEqual(resolve_conf_threshold(windows, 0.6, _bj_ts(12, 0, 0)), 0.6)

    def test_daytime_window_and_empty_fallback(self):
        windows = parse_conf_schedule({"conf_threshold_schedule": [
            {"start": "08:30", "end": "17:00", "conf_threshold": 0.65}]})
        self.assertEqual(resolve_conf_threshold(windows, 0.6, _bj_ts(8, 29, 59)), 0.6)
        self.assertEqual(resolve_conf_threshold(windows, 0.6, _bj_ts(8, 30, 0)), 0.65)
        self.assertEqual(resolve_conf_threshold(windows, 0.6, _bj_ts(17, 0, 0)), 0.6)
        self.assertEqual(resolve_conf_threshold([], 0.5, _bj_ts(12, 0, 0)), 0.5)

    def test_invalid_schedule_rejected(self):
        for bad in (
            [{"start": "24:00", "end": "06:00", "conf_threshold": 0.7}],
            [{"start": "18:00", "end": "18:00", "conf_threshold": 0.7}],
            [{"start": "18:00", "end": "06:00", "conf_threshold": 1.2}],
        ):
            with self.assertRaises(ValueError):
                parse_conf_schedule({"conf_threshold_schedule": bad})
        with self.assertRaises(ValueError) as ctx:
            validate_config({
                "model": {"gies": {
                    "person": {"kind": "detector", "source": "models/person/a.pt", "uid": 1},
                }},
                "rules": {},
                "cameras": [{"id": "1", "rtsp_url": "rtsp://a", "enabled": True,
                             "conf_threshold_schedule": "not-a-list"}],
            }, Path("<test>"))
        self.assertIn("conf_threshold_schedule", str(ctx.exception))

    def test_probe_applies_schedule_by_beijing_time(self):
        gies, rules = _gies_and_rules({
            "no_helmet": {"gie": "helmet", "cooldown_seconds": 10,
                          "min_detection_count": 3, "attribute_threshold": 0.5},
        })
        mgr = {0: _Manager("0")}
        probe = SafetyProbe(
            mgr, gies=gies, rules=rules, person_uid=1,
            person_conf_threshold=0.6,
            person_conf_by_source={0: 0.6},
            person_conf_schedule_by_source={
                0: parse_conf_schedule({"conf_threshold_schedule": SCHEDULE}),
            },
            active_rules_by_source={0: {"no_helmet"}},
            mux_width=MUX_W, mux_height=MUX_H,
        )
        old_time = config_mod.time
        try:
            config_mod.time = types.SimpleNamespace(time=lambda: _bj_ts(17, 59, 59))
            probe.handle_metadata(_Batch([_Frame(0, [_Obj(1, 0, 10, 80, 100, conf=0.65)])]))
            config_mod.time = types.SimpleNamespace(time=lambda: _bj_ts(18, 0, 0))
            probe.handle_metadata(_Batch([_Frame(0, [_Obj(1, 0, 10, 80, 100, conf=0.65)])]))
        finally:
            config_mod.time = old_time
        self.assertEqual(len(mgr[0].received[0]), 1)   # 17:59:59 阈值 0.6 → 保留
        self.assertEqual(mgr[0].received[1], [])       # 18:00:00 阈值 0.7 → 过滤


if __name__ == "__main__":
    unittest.main()
