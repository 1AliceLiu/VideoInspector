import unittest
from datetime import datetime
from types import SimpleNamespace as NS
from video_segment_abcd import RunState, SegmentProbe

class TestSegment(unittest.TestCase):
    def test_head_and_helmet(self):
        state = RunState(datetime(2026,12,28), 0, 1, 0.6)
        def obj(uid, label, score, y=645):
            rect = NS(left=997, top=y, width=74, height=85)
            return NS(unique_component_id=uid, label=label, confidence=score, rect_params=rect)
        person = obj(1, 'person', .7852, 522)
        person.rect_params.height = 554
        items = [person, obj(3,'head',.8433), obj(3,'helmet',.7,522),
                 obj(4,'head',.8), obj(4,'helmet',.6), obj(5,'head',.5),
                 obj(6,'head',.49999)]
        SegmentProbe(state).handle_metadata(NS(frame_items=[NS(object_items=items)]))
        models = state.events[0]['persons'][0]['models']
        self.assertEqual([models[k]['violation_conf'] for k in 'ABCD'], [.8433,None,.5,None])
