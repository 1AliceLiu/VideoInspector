"""按摄像头 algorithm_gies 变体：生成规则改用指定 GIE、默认行为不变。"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server.api.config_store import ConfigStore
from server.api.errors import ApiError
from server.config import validate_config


def _config() -> dict:
    return {
        "model": {
            "person_conf_threshold": 0.6,
            "gies": {
                "person": {"kind": "detector", "source": "models/person/yolo26n.pt", "uid": 1},
                "helmet": {"kind": "detector", "attach": "person",
                           "source": "models/helmet/best.pt", "uid": 3, "violation": "head"},
                "helmet_frame": {"kind": "detector",
                                 "source": "models/helmet/best.pt", "uid": 4, "violation": "head"},
                "smoke": {"kind": "detector", "attach": "person",
                          "source": "models/smoke/best.pt", "uid": 7, "violation": "cigarette"},
            },
        },
        "rules": {
            "no_helmet": {"gie": "helmet", "cooldown_seconds": 60,
                          "min_detection_count": 8, "attribute_threshold": 0.5},
            "smoking": {"gie": "smoke", "cooldown_seconds": 30,
                        "min_detection_count": 3, "attribute_threshold": 0.75},
        },
        "webhook": {"url": "http://example/webhook", "timeout": 10, "retries": 2},
        "cameras": [{
            "id": "c1", "name": "C1", "rtsp_url": "rtsp://u:p@host/s",
            "enabled": True, "active_rules": ["no_helmet"],
        }],
        "source": {"reconnect": {
            "attempts": 10, "timeout": 10, "interval": 10,
            "latency": 500, "stall_seconds": 180,
        }},
    }


class GieVariantTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="vi-variant-"))
        self.config_path = self.base / "config.yaml"
        self.config_path.write_text(yaml.safe_dump(_config(), sort_keys=False), encoding="utf-8")
        self.store = ConfigStore(self.config_path, self.base / "runtime")

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def test_variant_camera_generates_frame_gie_rule(self):
        raw = self.store.read()
        raw["cameras"].append({
            "id": "c2", "name": "C2", "rtsp_url": "rtsp://u:p@host/s2",
            "enabled": True, "active_rules": ["no_helmet"],
            "algorithm_gies": {"no_helmet": "helmet_frame"},
        })
        self.store.write_raw(raw)
        candidate = self.store.set_algorithms("c2", {"algorithms": [{"id": "no_helmet"}]})
        generated = [name for name in candidate["rules"] if name.startswith("__cam__")]
        self.assertEqual(len(generated), 1)
        rule_name = generated[0]
        self.assertEqual(candidate["rules"][rule_name]["gie"], "helmet_frame")
        self.assertEqual(candidate["cameras"][1]["active_rules"], [rule_name])
        self.assertEqual(candidate["api_meta"]["generated_rules"][rule_name]["algorithm"],
                         "no_helmet")
        self.store.write_raw(candidate)
        view = self.store.get_camera("c2")
        self.assertEqual([a["id"] for a in view["algorithms"]], ["no_helmet"])

        with_params = self.store.set_algorithms(
            "c2", {"algorithms": [{"id": "no_helmet", "params": {"cooldown_seconds": 30}}]})
        gen = next(v for k, v in with_params["rules"].items() if k.startswith("__cam__"))
        self.assertEqual(gen["gie"], "helmet_frame")
        self.assertEqual(gen["cooldown_seconds"], 30)

    def test_default_camera_keeps_secondary_gie(self):
        candidate = self.store.create_camera({
            "id": "c3", "rtsp_url": "rtsp://u:p@host/s3",
            "algorithms": [{"id": "no_helmet", "params": {"min_detection_count": 5}}],
        })
        gen = next(v for k, v in candidate["rules"].items() if k.startswith("__cam__"))
        self.assertEqual(gen["gie"], "helmet")

    def test_invalid_variant_rejected(self):
        raw = self.store.read()
        raw["cameras"][0]["algorithm_gies"] = {"no_helmet": "smoke"}
        with self.assertRaises(ValueError) as ctx:
            validate_config(raw, self.config_path)
        self.assertIn("algorithm_gies.no_helmet", str(ctx.exception))

        raw["cameras"][0]["algorithm_gies"] = {"no_such": "helmet_frame"}
        with self.assertRaises(ValueError):
            validate_config(raw, self.config_path)

        raw["cameras"][0]["algorithm_gies"] = {"no_helmet": "person"}
        with self.assertRaises(ValueError):
            validate_config(raw, self.config_path)

    def test_missing_variant_gie_raises_api_error(self):
        raw = self.store.read()
        raw["cameras"][0]["algorithm_gies"] = {"no_helmet": "missing_gie"}
        self.config_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
        with self.assertRaises(ApiError) as ctx:
            self.store.set_algorithms("c1", {"algorithms": [{"id": "no_helmet"}]})
        self.assertEqual(ctx.exception.status, 422)
        self.assertEqual(ctx.exception.code, "INVALID_GIE_VARIANT")


if __name__ == "__main__":
    unittest.main()
