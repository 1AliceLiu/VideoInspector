"""按模型集合路由，并保留全局相机身份。"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from server.alert import vlm_audit
from server.pipeline.builder import PipelineBuilder
from server.pipeline.ini_patch import anchor_ini_config
from server.pipeline.probe import SafetyProbe


class _Rect:
    def __init__(self, left, top, width, height):
        self.left, self.top, self.width, self.height = left, top, width, height
        self.border_width, self.border_color = 3, None


class _Text:
    def __init__(self):
        self.display_text, self.x_offset, self.y_offset = b"obj", 0, 0
        self.font_params = SimpleNamespace(name=None, size=None, color=None)


class _Obj:
    def __init__(self, uid, label, conf, rect, classifiers=()):
        self.unique_component_id, self.label, self.confidence = uid, label, conf
        self.rect_params = _Rect(*rect)
        self.text_params = _Text()
        self.classifier_items = list(classifiers)


class _Classifier:
    def __init__(self, uid, raw):
        self.unique_component_id, self.n_labels, self._raw = uid, 1, raw

    def get_n_label(self, _index):
        return self._raw


class _Frame:
    def __init__(self, source_id, objects):
        self.source_id, self.objects = source_id, objects
        self.frame_number, self.buffer_pts = 7, 560000000

    @property
    def object_items(self):
        return iter(self.objects)


class _CaptureManager:
    camera_name = "cam"

    def __init__(self):
        self.calls, self.last_objects, self.last_low_objects = [], [], []

    def handle(self, objects, **kwargs):
        self.calls.append(objects)
        return False

    def note_low_conf(self, objects):
        self.last_low_objects = objects


class _FakePipeline:
    def __init__(self):
        self.elements, self.links = {}, []

    def add(self, kind, name, props=None):
        self.elements[name] = (kind, props or {})

    def link(self, *args):
        self.links.append(args)


class TestRouting(unittest.TestCase):
    def setUp(self):
        models = {
            "person": dict(kind="detector", uid=1),
            "helmet": dict(kind="detector", uid=2, violation="head"),
            "smoke": dict(kind="detector", uid=3, violation="smoke", attach="person"),
            "vest": dict(kind="classifier", uid=4, violation="bare"),
        }
        rules = {"no_helmet": "helmet", "__cam__custom": "helmet", "smoking": "smoke",
                 "no_vest": "vest", "presence": "person", "harness": "vest"}
        selections = [["no_helmet"], ["smoking"], ["__cam__custom"], ["presence"],
                      ["no_vest", "smoking"], ["harness"]]
        cfg = {
            "model": {"gies": {k: dict(v, source=k + ".onnx") for k, v in models.items()}},
            "rules": {k: dict(gie=v, min_detection_count=2, cooldown_seconds=10,
                              attribute_threshold=0.5) for k, v in rules.items()},
            "cameras": [dict(id=str(i), active_rules=names, rtsp_url="file:///test")
                        for i, names in enumerate(selections)] + [dict(enabled=False)],
        }
        cfg["rules"]["presence"]["trigger"] = "presence"
        cfg["rules"]["harness"]["trigger"] = "vlm"
        self.builder = PipelineBuilder(cfg, Path("."))

    def test_groups_and_model_nodes(self):
        b = self.builder
        groups = b._inference_groups(b._active_rules_by_source())
        self.assertEqual(groups, {
            frozenset(["person", "helmet"]): [0, 2],
            frozenset(["person", "smoke"]): [1],
            frozenset(["person"]): [3, 5],
            frozenset(["person", "smoke", "vest"]): [4],
        })
        with patch("server.pipeline.builder.anchor_ini_config", return_value="config"):
            for models, ids in groups.items():
                pipeline = Mock()
                b._add_inference_chain(pipeline, "group-", models, len(ids))
                nodes = {c.args[1]: c.args[2]["batch-size"] for c in pipeline.add.call_args_list
                         if c.args[0] == "nvinfer"}
                self.assertEqual(nodes, {"group-" + m: len(ids) for m in models})

    def test_default_excludes_generated(self):
        del self.builder.cameras[0]["active_rules"]
        self.assertEqual(self.builder._active_rules_by_source()[0],
                         set(self.builder.rules) - {"__cam__custom"})

    def test_noncontiguous_sources(self):
        health, cache, sampler = Mock(), Mock(), Mock()
        cache.latest_with_meta.return_value = None
        managers = {i: Mock() for i in range(3)}
        probe = SafetyProbe(managers, health=health, frame_cache=cache,
                            harness_sampler=sampler, source_ids=(0, 2))
        frames = [SimpleNamespace(source_id=i, object_items=[], frame_number=19,
                                  buffer_pts=560000000)
                  for i in (-1, 1, 2)]
        probe.handle_metadata(SimpleNamespace(frame_items=frames))
        health.record.assert_called_once_with(2)
        health.telemetry.finish.assert_called_once_with(2, 560000000)
        cache.latest_with_meta.assert_called_once_with(2)
        sampler.observe.assert_called_once_with(2, 19, [])
        managers[2].handle.assert_called_once()
        for i in (0, 1):
            managers[i].handle.assert_not_called()

    def test_routed_groups_keep_alert_objects_identical(self):
        b = self.builder
        active = {0: {"smoking"}, 1: {"no_helmet"}, 2: {"no_vest"}}
        groups = b._inference_groups(active)
        self.assertEqual(groups, {
            frozenset(["person", "smoke"]): [0],
            frozenset(["person", "helmet"]): [1],
            frozenset(["person", "vest"]): [2],
        })

        def objects_for(models):
            person = _Obj(1, "person", 0.95, (100, 100, 100, 300))
            objs = [person]
            if "helmet" in models:
                objs.append(_Obj(2, "head", 0.80, (120, 110, 40, 40)))
            if "smoke" in models:
                objs.append(_Obj(3, "smoke", 0.90, (140, 140, 20, 20)))
            if "vest" in models:
                person.classifier_items = [_Classifier(4, "bare 0.90")]
            return objs

        def run_original():
            managers = {sid: _CaptureManager() for sid in active}
            probe = SafetyProbe(
                managers, gies=b.gies, rules=b.rules, person_uid=b.person_uid,
                active_rules_by_source=active,
            )
            batch = SimpleNamespace(frame_items=[
                _Frame(sid, objects_for({"person", "helmet", "smoke", "vest"}))
                for sid in active
            ])
            probe.handle_metadata(batch)
            return {sid: mgr.calls for sid, mgr in managers.items()}

        def run_routed():
            result = {}
            for models, ids in groups.items():
                managers = {sid: _CaptureManager() for sid in ids}
                probe = SafetyProbe(
                    managers, gies=b.gies, rules=b.rules, person_uid=b.person_uid,
                    active_rules_by_source=active, source_ids=tuple(ids),
                )
                frames = [_Frame(local, objects_for(models))
                          for local in range(len(ids))]
                probe.handle_metadata(SimpleNamespace(frame_items=frames))
                result.update({sid: managers[sid].calls for sid in ids})
            return result

        original = run_original()
        routed = run_routed()
        self.assertEqual(original, routed)
        for sid, calls in routed.items():
            self.assertEqual(len(calls), 1)
            self.assertEqual(len(calls[0]), 1)
            self.assertGreaterEqual(len(calls[0][0].attributes), 1)

    def test_telemetry_uses_global_source_ids_in_routed_sources(self):
        b = PipelineBuilder.__new__(PipelineBuilder)
        b.config = {"source": {"rtsp_protocol": 4}}
        b.cameras = [{"rtsp_url": "rtsp://invalid/0"},
                     {"rtsp_url": "rtsp://invalid/1"},
                     {"rtsp_url": "rtsp://invalid/2"}]
        b._telemetry = Mock()
        p = _FakePipeline()
        import server.pipeline.telemetry as telemetry_mod
        with patch.object(telemetry_mod, "attach_input",
                          side_effect=lambda _p, _up, i, _t: f"timing-{i}") as attach:
            b._add_sources(p, Mock(), prefix="g1-", ids=(1,), supported=None)
        attach.assert_called_once()
        self.assertEqual(attach.call_args.args[2], 1)
        self.assertIn((("timing-1", "g1-mux"), ("", "sink_%u")), p.links)

    def test_distinct_ini_paths(self):
        with TemporaryDirectory() as tmp, patch("server.pipeline.ini_patch._patched_dir", Path(tmp)):
            paths = []
            for uid in (1, 2):
                src = Path(tmp) / str(uid) / "pgie_config.txt"
                src.parent.mkdir()
                src.write_text(f"gie-unique-id={uid}")
                paths.append(Path(anchor_ini_config(src, Path(tmp))))
            self.assertEqual([p.read_text().strip() for p in paths],
                             ["gie-unique-id=1", "gie-unique-id=2"])

    def test_audit_only_asks_selected_question(self):
        with patch.object(vlm_audit, "vlm_review") as review:
            review.ask.side_effect = ["yes", "no"]
            result = vlm_audit.review_person("", "", None, (), rules={"no_vest"})
            self.assertEqual(result[3], ["no_vest"])
            review.head_crop.assert_not_called()
            self.assertEqual(review.ask.call_count, 2)
            self.assertIsNone(vlm_audit.start(None, {0: Mock()}, {}, {0: set()}))
