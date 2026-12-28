"""Offline review or explicit capture of one foreground game window. Never sends input."""
import argparse
import json
from pathlib import Path

from vg.tools.native_frames import Blocked
from .engine import Limits
from .series import observe


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="generate and observe a declared synthetic series")
    demo.add_argument("new_directory", type=Path)
    run = sub.add_parser("run", help="observe an existing window PNG manifest")
    run.add_argument("manifest", type=Path)
    run.add_argument("new_directory", type=Path)
    run.add_argument("--profile", type=Path, help="explicit local ROI atlas (default stock Linux OCR)")
    run.add_argument("--replay", type=Path, help="optional exact .0.vgr for review-only receipts")
    run.add_argument("--open-at", type=int, help="suggest opening at this visible second")
    run.add_argument("--capture-at", type=int, help="retain a board at this visible second")
    run.add_argument("--limit-ms", type=int, default=30_000)
    bench = sub.add_parser("benchmark", help="measure a series locally or compare synthetic schedules")
    bench.add_argument("--manifest", type=Path)
    bench.add_argument("--profile", type=Path)
    bench.add_argument("--rounds", type=int, default=3)
    from .capture import add_capture_arguments, capture_command
    add_capture_arguments(sub)
    args = parser.parse_args(argv)
    try:
        if args.command == "capture-only":
            result = capture_command(args)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0 if result["series_committed"] else 2
        if args.command == "benchmark":
            from .benchmark import measure, schedules
            if args.manifest is None and args.profile is not None:
                parser.error("--profile needs --manifest")
            result = (measure(args.manifest, args.profile, args.rounds)
                      if args.manifest else schedules())
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.command == "demo":
            from .demo import write_demo
            series, profile = write_demo(args.new_directory)
            result = observe(series, args.new_directory/"review",
                             Limits(open_at=42, capture_at=45), profile=profile)
        else:
            limits = Limits(total_ms=args.limit_ms, open_at=args.open_at, capture_at=args.capture_at)
            result = observe(args.manifest, args.new_directory, limits,
                             profile=args.profile, replay=args.replay)
        print(json.dumps(dict(stop=result["stop"], frames=len(result["frames"]),
                              selected=result["selected"], input_sent=False,
                              receipts=list(result["receipts"]), source=result["source"],
                              elapsed_ms=result["elapsed_ms"], runtime_us=result["runtime_us"],
                              events=result["events"], accepted_for_index=False), indent=2))
        return 0 if result["stop"] == "terminal_candidate" else 2
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, IndexError, AttributeError,
            OverflowError, SyntaxError) as exc:
        print(json.dumps(dict(stop=exc.code if isinstance(exc, Blocked) else "invalid_or_unavailable",
                              input_sent=False, accepted_for_index=False)))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
