"""Post-sampling decoded frames to completed detection, in per-source PTS order."""
from collections import OrderedDict, deque
from math import ceil
from threading import Lock
from time import monotonic_ns


class PipelineTelemetry:
    """Only a later matching output confirms that an earlier input was skipped."""

    def __init__(self, sources, clock=monotonic_ns):
        self._clock = clock
        self._lock = Lock()
        self._pending = [OrderedDict() for _ in range(sources)]
        self._last = [None] * sources
        self._samples = deque(maxlen=65536)
        self._drops = self._unknown = 0

    def enter(self, source, pts):
        with self._lock:
            if not isinstance(source, int) or not 0 <= source < len(self._pending):
                self._unknown += 1
                return
            now = self._clock()
            queue = self._pending[source]
            last = self._last[source]
            valid = isinstance(pts, int) and 0 <= pts < (1 << 64) - 1
            # Do not charge reset, discontinuity or overflow to the drop rate.
            if not valid or (last and (pts <= last[0] or now - last[1] > 5_000_000_000)):
                self._unknown += len(queue) + 1
                queue.clear()
                self._last[source] = None
                if not valid or (last and pts == last[0]):
                    return
            if len(queue) >= 512:
                queue.popitem(last=False)
                self._unknown += 1
            queue[pts] = now
            self._last[source] = pts, now

    def finish(self, source, pts):
        with self._lock:
            if not isinstance(source, int) or not 0 <= source < len(self._pending):
                self._unknown += 1
                return
            queue = self._pending[source]
            if pts not in queue:
                self._unknown += 1
                return
            while True:
                key, start = queue.popitem(last=False)
                if key == pts:
                    break
                self._drops += 1
            if len(self._samples) == self._samples.maxlen:
                self._unknown += 1
            self._samples.append(self._clock() - start)

    def drain(self):
        with self._lock:
            samples, drops, unknown = self._samples, self._drops, self._unknown
            self._samples = deque(maxlen=samples.maxlen)
            self._drops = self._unknown = 0
        samples = sorted(samples)
        n = len(samples)
        return {
            "matched": n, "dropped": drops, "unmatched_events": unknown,
            "p95_ms": round(samples[ceil(n * .95) - 1] / 1e6, 2) if n else None,
            "drop_pct": round(100 * drops / (n + drops), 3) if n else None,
        }


def attach_input(pipeline, upstream, source, telemetry):
    # nvurisrcbin has a dynamic pad. A plain identity provides a static src pad
    # before the optional leaky queue without adding a worker or copying pixels.
    from pyservicemaker import BufferOperator, Probe

    class Input(BufferOperator):
        def handle_buffer(self, buffer):
            telemetry.enter(source, buffer.timestamp)
            return True

    name = f"timing-input-{source}"
    pipeline.add("identity", name)
    pipeline.link(upstream, name)
    pipeline.attach(name, Probe(f"timing-probe-{source}", Input()))
    return name
