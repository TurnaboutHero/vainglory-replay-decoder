"""Construct plainly labelled synthetic screens, without client code or assets."""
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageDraw
from vg.tools.native_frames import encode, fresh, need, png_bytes, sha
from .engine import BOARD, FINAL, HUD
from .series import EXTENDED, local
from .vision import CUES, CLOCKS, CONTROLS, BOARD_CUES

SIZE = (640, 360)
SCOPE = "sha256:" + sha(b"synthetic-observer-demo")
BOXES = {}
for i, role in enumerate(sorted(CUES | CLOCKS)):
    x, y = 12+(i % 4)*156, 39+(i//4)*43
    BOXES[role] = [x, y, x+144, y+30]


def render(labels, serial):
    image = Image.new("RGB", SIZE, (16, 25, 36))
    draw = ImageDraw.Draw(image)
    draw.text((14, 10), "OFFLINE SYNTHETIC TEST  /  NOT GAME EVIDENCE", fill="orange")
    for role, value in labels.items():
        x, y, right, bottom = BOXES[role]
        draw.rectangle((x, y, right-1, bottom-1), fill=(37, 65, 80))
        if value is True:
            draw.text((x+5, y+8), role, fill="white")
        else:
            for i, char in enumerate(f"{value//60}:{value%60:02d}"):
                draw.text((x+12+36*i, y+8), char, fill="white")
    draw.text((14, 323), f"synthetic image {serial}", fill="white")
    return image


def labels(stage, second=41):
    if stage == "home":
        return {"home_brand": True, "home_menu": True}
    if stage == "loading":
        return {"load_caption": True, "load_track": True}
    if stage == "crash":
        return {"crash_dialog": True, "crash_title": True}
    if stage == FINAL:
        return dict.fromkeys(BOARD_CUES | {"victory_banner", "rate"}, True) | {
            "panel_second": second}
    if stage == "unknown":
        return {}
    need(stage in {HUD, BOARD}, "demo_stage")
    result = dict.fromkeys(CONTROLS, True) | dict(hud_second=second,
                                                playhead_second=second, scrubber_total=60)
    if stage == HUD:
        result["show_board"] = True
    if stage == BOARD:
        result.update(dict.fromkeys(BOARD_CUES, True), panel_second=second)
    return result


def scheduled(at):
    if at < 400:
        return labels("home")
    if at < 800:
        return labels("loading")
    sec = 41 + (at-800)//1000
    if at >= 7000:
        return labels(FINAL, 47)
    return labels(BOARD if 2100 <= at < 5100 else HUD, sec)


def write_demo(directory):
    directory = local(directory)
    directory.mkdir(mode=0o700)
    references, samples = [], []
    # The run's 0:42 through 0:47 are unseen combinations of these glyphs.
    for n in (41, 52, 53, 54, 55, 56, 57):
        values = dict.fromkeys(CUES, True) | dict(hud_second=n, playhead_second=n,
                                                 panel_second=n, scrubber_total=60)
        data = png_bytes(render(values, "calibration"))
        name = f"ref-{n}.png"
        fresh(directory/name, data)
        references.append(dict(filename=name, sha256=sha(data), labels=values))
    fresh(directory/"profile.json", encode(dict(schema="vg.window-templates.v1",
          size=list(SIZE), boxes=BOXES, references=references, digit_columns=dict.fromkeys(CLOCKS, 4))))
    pin = dict(pid=1, hwnd=2, generation=3, replay_scope=SCOPE)
    for i, at in enumerate(range(0, 8001, 100)):
        data = png_bytes(render(scheduled(at), i))
        name = f"sample-{i:03}.png"
        fresh(directory/name, data)
        stamp = datetime(2000, 1, 1, tzinfo=timezone.utc)+timedelta(milliseconds=at)
        samples.append(dict(index=i, filename=name, size=list(SIZE), sha256=sha(data),
                            wall_capture_utc=stamp.isoformat(), elapsed_monotonic_seconds=at/1000,
                            foreground=True, alive=True, **pin))
    manifest = dict(schema=EXTENDED, kind="fixture", samples=samples, requested_count=len(samples),
                    accepted_for_index=False, status="completed_samples", stage="unclassified",
                    capture_clock="elapsed_monotonic_wall_seconds", continuous_video_verified=False,
                    **pin)
    fresh(directory/"series.json", encode(manifest))
    return directory/"series.json", directory/"profile.json"
