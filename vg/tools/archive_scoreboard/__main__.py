"""Read one numeric field family from a local, authorized scoreboard image."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys


# Reproduce only the reviewed checkout path. A different dependency needs
# separate validation before its observations can be compared to this cohort.
HERE = Path(__file__).resolve().parent
SOURCES = {
    HERE / "archived_kda.py": "42be5da02b790a72911e680f9effae1e07c774f2d46ca989d3598facaf78144d",
    HERE / "read_archive.py": "aadc30fcd33169d977564912714d833a051fa29e9f52bb1937a6e82fb399ed51",
    HERE / "read_totals.py": "68b2e7913ca980edb9fe1b0dcd01d520a4fc6ac767071f52b90c10282f25f777",
    HERE / "read_cs.py": "d650bd2cfd96b69fe5cad3096c7e67718f30bf2000da7a4686fb10093b3d0c94",
    HERE.parent / "native_frames.py": "04e8072d41491414ca26411840d471c0a5ff27bd50c99f01314e016be3b78234",
    HERE.parent / "native_replay_pixels.py": "631932fa88cdbf4329d2119dc73e914c3dd841723d2bd50c0736f3255512e084",
}
TESS = "66b27d857aa90bb7a31059c65bb624e918e96a7c276699bd5ac5dca4cf1ba322"
ENG = "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"
EXIT = {"rows": 0, "both": 0, "complete": 0, "held": 3, "partial": 4}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Never quote a private filename on malformed arguments.
        self.exit(2, '{"state": "rejected", "reason": "arguments"}\n')


def matches(path, expected):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def supported():
    return sys.platform == "linux" and all(
        hasattr(os, flag) for flag in ("O_NONBLOCK", "O_NOFOLLOW", "O_CLOEXEC")
    )


def runtime():
    if not supported() or not all(
        not path.is_symlink() and matches(path, pin) for path, pin in SOURCES.items()
    ):
        return None
    from . import read_cs

    pixels = read_cs.A.V
    if not (matches(pixels.LIB, TESS) and matches(pixels.LANG, ENG)):
        return None
    return read_cs


def observe(module, reader, image, field, rows):
    if field == "kda":
        result = module.A.analyze(reader, image).summary(include_rows=True)
        items = result["cells"]
        key = "kda"
    elif field == "team-kills":
        result = module.T.summary(reader, image)
        items = result["observations"]
        key = "team_kills"
    elif field == "cs":
        result = module.summary(reader, image)
        items = result["observations"]
        key = "cs"
    else:
        raise ValueError("unknown field")
    summary = {
        "field": field,
        "state": result["state"],
        "layout": result["layout"],
        "source_size": result["source_size"],
        "observed": sum(item[key] is not None for item in items),
        "slots": len(items),
        "account_identified": False,
        "team_identity_confirmed": False,
        "accepted_for_index": False,
    }
    if rows:
        summary["observations"] = items
        if field == "kda":
            summary["analysis_size"] = result["analysis_size"]
    return summary


def main(argv=None):
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("field", choices=("kda", "team-kills", "cs"))
    parser.add_argument("image", type=Path, help="one local upright RGB PNG or JPEG")
    parser.add_argument("--rows", action="store_true",
                        help="include anonymous values and pixel boxes in local JSON")
    args = parser.parse_args(argv)
    try:
        module = runtime()
    except (ImportError, OSError, ValueError, RuntimeError):
        module = None
    if module is None:
        print(json.dumps({"state": "unavailable", "reason": "runtime"}))
        return 5
    try:
        with module.A.load(args.image) as image, module.A.V.Pixels() as reader:
            summary = observe(module, reader, image, args.field, args.rows)
    except module.A.Rejected:
        print(json.dumps({"state": "rejected", "reason": "input"}))
        return 2
    except (OSError, ValueError, ArithmeticError, RuntimeError, SyntaxError):
        print(json.dumps({"state": "held", "reason": "reader"}))
        return 3
    print(json.dumps(summary, sort_keys=True))
    return EXIT[summary["state"]]


if __name__ == "__main__":
    raise SystemExit(main())
