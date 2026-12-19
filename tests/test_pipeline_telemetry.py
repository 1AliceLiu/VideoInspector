import unittest

from server.pipeline.telemetry import PipelineTelemetry


class PipelineTelemetryTest(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.t = PipelineTelemetry(2, lambda: self.now)

    def test_sampled_pts_and_nearest_rank(self):
        for n in range(1, 21):
            pts = n * 80_000_000
            self.t.enter(0, pts)
            self.now += n * 1_000_000
            self.t.finish(0, pts)
        self.assertEqual(self.t.drain(), dict(matched=20, dropped=0,
                         unmatched_events=0, p95_ms=19, drop_pct=0))

    def test_confirm_only_after_newer_frame_on_same_source(self):
        for pts in (0, 100, 200):
            self.t.enter(0, pts)
        self.t.enter(1, 200)
        self.t.finish(1, 200)
        self.assertEqual(self.t.drain()["dropped"], 0)
        self.t.finish(0, 200)
        stats = self.t.drain()
        self.assertEqual((stats["dropped"], stats["matched"], stats["drop_pct"]),
                         (2, 1, 66.667))

    def test_invalid_reset_and_duplicate_do_not_inflate_drops(self):
        for pts in (500, 501, 0, 0, None, (1 << 64) - 1, 50):
            self.t.enter(0, pts)
        self.t.finish(0, 501)
        self.t.finish(0, 50)
        stats = self.t.drain()
        self.assertEqual(stats["matched"], 1)
        self.assertEqual(stats["dropped"], 0)
        self.assertGreater(stats["unmatched_events"], 0)

    def test_no_sample_and_long_gap(self):
        self.t.enter(0, 1)
        self.now = 6_000_000_000
        self.t.enter(0, 2)
        self.t.finish(0, 2)
        self.assertEqual(self.t.drain()["dropped"], 0)
        empty = self.t.drain()
        self.assertIsNone(empty["p95_ms"])
        self.assertIsNone(empty["drop_pct"])

    def test_bad_source_cannot_consume_last_source(self):
        self.t.enter(1, 0)
        for source in (-1, 2, None):
            self.t.enter(source, 1)
            self.t.finish(source, 0)
        self.t.finish(1, 0)
        stats = self.t.drain()
        self.assertEqual((stats["matched"], stats["unmatched_events"]), (1, 6))
