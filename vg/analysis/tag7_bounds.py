"""Bound tag-7 reference counts from paired, verified v1 aggregate exports only.

This is an offline consistency check. No input rows, actor identities or game
semantics are recovered. Feed only intact measure/direct summaries from the
same ordered-companion run. Verify the export hashes before use.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re


def _require(ok):
    if not ok:
        raise ValueError("inconsistent or missing margins")


def _intersect(total, subset, low, high):
    """Enclose a count inside subset when its population count is in [low, high]."""
    _require(0 <= subset <= total and 0 <= low <= high <= total)
    return [max(0, subset + low - total), min(subset, high)]


def _counts(row):
    _require(isinstance(row, dict) and all(type(x) is int and x >= 0 for x in row.values()))
    return Counter(row)


def _one(record, audit):
    _require(record["schema"] == "vgr.ordered_companion.v1" and record["status"] == "observed")
    _require(record["game_meaning"] is None and record["layout"] in (3, 5))
    _require(re.fullmatch("[0-9a-f]{64}", record["trial_sha256"])
             and record["trial_sha256"] == audit["trial_sha256"])
    p, alt = _counts(record["counts"]), _counts(audit["counts"])
    _require(p == alt)
    c = _counts(audit["contrast"])
    _require({"targets", "roster_target", "linked_targets", "known_tag",
              "little_endian_bound", "unbound_target", "fixed_suffix"} <= p.keys())
    _require({"seen_first", "tag7", "tag8", "tag13", "previous_043e",
              "previous_same_first", "second_or_later"} <= c.keys())
    n, t = p["targets"], c["tag7"]
    a, k = p["roster_target"], p["linked_targets"]
    _require(0 < n <= record["records"] and t + k <= n)
    _require(a <= c["seen_first"] == n - p["unbound_target"])
    _require(k == p["known_tag"] == c["tag8"] + c["tag13"])

    # v1 score cells omit zero counts. No predicted hit counts enter this proof.
    scores = record["scores"]
    total = _counts(scores["overall"])
    _require(total["n"] == audit["n"] == p["candidates"] - p["cut"] - p["unbound_source"])
    _require(total["exact"] == k)
    lo = hi = 0
    arms = Counter()
    for selector, tag in (("206", "tag8"), ("806", "tag13")):
        group = _counts(scores[selector + "_all"])
        _require(group == _counts(scores[selector + "_first"]) + _counts(scores[selector + "_repeat"]))
        _require(group["n"] == group["absent"] + group["exact"] + group["other"])
        _require(group["exact"] == c[tag])
        arms.update(group)
        # Exact adjacency is injective, preserves the prefix and has no
        # intervening removal. Only disjoint, observed images are subtracted.
        x, y = _intersect(group["n"], group["exact"], group["roster"], group["roster"])
        lo += x
        hi += y
    _require(arms == total)
    base = _intersect(n, t, a, a)
    rest = n - k
    lower, upper = max(0, a - hi), min(rest, a - lo)
    roster = _intersect(rest, t, lower, upper)
    _require(base[0] <= roster[0] <= roster[1] <= base[1])
    pred = c["previous_043e"] - k
    prefix = c["previous_same_first"] - k
    bounds = {
        "roster_naive": base,
        "roster": roster,
        "other_roster_excluding_exact": _intersect(rest, rest - t, lower, upper),
        "previous_043e": _intersect(rest, t, pred, pred),
        "previous_equal_prefix": _intersect(rest, t, prefix, prefix),
        "previous_both": _intersect(rest, t, *_intersect(rest, pred, prefix, prefix)),
    }
    for label, v in (("registered", c["seen_first"]), ("suffix", p["fixed_suffix"]),
                     ("reverse", p["little_endian_bound"]), ("earlier_equal_0440", c["second_or_later"])):
        bounds[label] = _intersect(n, t, v, v)
    return dict(layout=record["layout"], targets=n, tag7=t, other=rest-t,
                status="bounded" if t else "empty", bounds=bounds, game_meaning=None)


def _unique(items):
    result = dict(items)
    _require(len(result) == len(items))
    return result


def _load(path):
    _require(not path.is_symlink() and path.is_file() and path.suffix == ".json"
             and path.stat().st_size <= 16_777_216)
    return json.loads(path.read_bytes(), object_pairs_hook=_unique)


def check(left, right):
    _require(isinstance(left, dict) and isinstance(right, dict) and left and left.keys() == right.keys())
    # Do not expose input paths, source names or per-player keys.
    return [_one(left[k], right[k]) for k in sorted(left)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("direct", type=Path)
    args = parser.parse_args(argv)
    try:
        rows = check(_load(args.summary), _load(args.direct))
    except (ValueError, KeyError, OSError, TypeError, RecursionError):
        print(json.dumps({"status": "withheld", "game_meaning": None}))
        return 2
    print(json.dumps({"schema": "vgr.tag7.bounds.v1", "rows": rows}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
