"""Two distinct measurements. A logical schedule is never a measured frame rate."""
from __future__ import annotations

from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import math
import statistics
import time

from vg.tools.native_frames import need, png_bytes, sha, uint
from . import demo
from .engine import Frame, HUD, Limits, Observer, Pin
from .series import Series, open_reader
from .vision import StockReader, Templates


def stats(samples):
    times = sorted(samples)
    return dict(n=len(times), p50_ms=round(statistics.median(times)/1e6, 3),
                p95_ms=round(times[math.ceil(len(times)*.95)-1]/1e6, 3),
                images_per_wall_second=round(len(times)*1e9/sum(times), 3))


def benchmark_images(images, rounds, *, profile=None):
    """Predecoded, same acquisition order, fresh readers each pass, alternating order."""
    need(uint(rounds, 10) and rounds > 0 and 1 <= len(images) <= 128, "benchmark_size")
    variants = ["template"] if profile else ["original", "cached"]
    times = {name: [] for name in variants}
    init = {name: [] for name in variants}
    changes = []
    for n in range(rounds):
        reads = {}
        for label in variants[::(-1 if n % 2 else 1)]:
            with ExitStack() as stack:
                start = time.perf_counter_ns()
                if profile:
                    reader, _ = open_reader(profile)
                else:
                    reader = StockReader(cached=label == "cached")
                    stack.callback(reader.close)
                init[label].append(time.perf_counter_ns()-start)
                values = []
                for image in images:
                    start = time.perf_counter_ns()
                    value = reader.inspect(image)
                    times[label].append(time.perf_counter_ns()-start)
                    values.append(value)
                reads[label] = values
        if not profile:
            changes.append(sum(a != b for a, b in zip(reads["original"], reads["cached"])))
    return dict(measurement="perf_counter_ns_predecoded_classifier_only", rounds=rounds,
                images=len(images), unique_images=len({sha(img.tobytes()) for img in images}),
                setup_median_ms={k: round(statistics.median(v)/1e6, 3) for k, v in init.items()},
                classifier={k: stats(v) for k, v in times.items()},
                differing_readings_by_pass=changes if not profile else None,
                live_fps_verified=False, independent_accuracy_verified=False)


def measure(manifest, profile, rounds):
    series = Series(manifest)
    need(len(series.rows) <= 128 and math.prod(series.pin.size)*len(series.rows) <= 90_000_000,
         "benchmark_size")
    frames = [series.take(180_001) for _ in series.rows]
    need(all(frame.image.size == series.pin.size for frame in frames), "wrong_image")
    return benchmark_images([f.image for f in frames], rounds, profile=profile)


def schedules():
    # One visible transition per schedule. The historic shot is ONE shot. We
    # neither invent a retry nor charge any unobserved human/model latency.
    refs = dict.fromkeys(demo.CUES, True) | dict(hud_second=41, playhead_second=41,
                                               panel_second=41, scrubber_total=60)
    profile = dict(schema="vg.window-templates.v1", size=list(demo.SIZE), boxes=demo.BOXES,
                   references=[dict(filename="fixture.png", sha256="unused", labels=refs)])
    reader = Templates(profile, lambda *_: demo.render(refs, "reference"))
    pin = Pin(1, 2, 3, demo.SCOPE, demo.SIZE)
    result = []
    for arrival in (200, 1800, 2600, 4200):
        frames = []
        for i in range(61):
            at = i*100
            image = demo.render(demo.labels(HUD if at >= arrival else "loading"), i)
            wall = datetime(2000, 1, 1, tzinfo=timezone.utc)+timedelta(milliseconds=at)
            frames.append(Frame(i, pin, at, wall.isoformat(), image,
                                sha(png_bytes(image))))

        class Schedule:
            index = now = 0

            def now_ms(self):
                return self.now

            def take(self, deadline_ms):
                if self.index == len(frames):
                    return None
                sample = frames[self.index]
                self.index += 1
                self.now = sample.at_ms
                return sample

        source = Schedule()
        trace = Observer(pin, Limits(stall_ms=10_000)).run(source, source, reader)
        rows = trace["frames"]
        need(len(rows) == len(frames) and trace["stop"] == "eof_without_terminal",
             "schedule_incomplete")
        confirmed = next(e["at_ms"] for e in trace["events"]
                         if e.get("stage") == HUD and e["event"] == "stable")
        fixed = [r["at_ms"] for r in rows if r["at_ms"] >= 3000
                 and r["at_ms"] % 1000 == 0 and r["stage"] == HUD]
        result.append(dict(visible_at_ms=arrival, event_confirm_latency_ms=confirmed-arrival,
                           desktop_example_single_2s_ms=2000-arrival if rows[20]["stage"] == HUD else None,
                           series_default_first_ms=fixed[0]-arrival,
                           series_two_observations_ms=fixed[1]-arrival))
    return dict(measurement="synthetic_schedule_latency_from_visibility",
                interval_ms=100, settle_ms=120, null_means="single_shot_missed",
                includes_cpu_time=False, observed_live_speedup=False, schedules=result)
