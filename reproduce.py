"""Run the 128-token comparisons from the frozen block sequences in a release."""

import argparse
import json
from pathlib import Path

import numpy as np

from replay import replay


EXPECTED = {
    "kimi": (3522, (2104435, 2102957, None, 2102957), (91.59542643187655, 91.59542643187655, None, 91.59542643187655)),
    "swe_smith_169": (2412, (281980, 280495), (81.63558585718756, 81.63558585718756)),
    "swe_smith_34": (508, (9090, 6995, 7475), (81.52209932660985,) * 3),
    "openhands_summary": (4570, (58457, 23818), (92.04368715549697,) * 2),
    "openhands_summary_10min": (4570, (58453, None, 25716), (92.04368715549697, None, 92.04368715549697)),
    "openhands_masking": (8788, (537666, 1531, 7620), (47.80859956223357, 47.80535557798135, 47.80535557798135)),
    "exgentic": (6972, (459619, 42046, 49157), (36.986376405726745, 35.10159874036934, 36.19828091389159)),
    "mixed": (8600, (2552560, 2538103), (88.5825151133346, 89.35206225811174)),
}


def run(data_dir, case):
    expected_requests, writes, hits = EXPECTED[case]
    with np.load(data_dir / (case + ".npz"), allow_pickle=False) as asset:
        blocks, rows, marks = (asset[key] for key in ("blocks", "rows", "candidates"))

    def stream():
        for start, size, tokens, offset, count, _ in rows:
            yield {"blocks": blocks[start:start + size].tolist(), "input_tokens": int(tokens),
                   "old_blocks": marks[offset:offset + count].tolist(), "event_only": not tokens}

    found = {}
    for policy, expected_write, expected_hit in zip(("lru", "old-first", "lru-filter", "immediate"), writes, hits):
        if expected_write is None:
            continue
        result = replay(stream(), 5425, 16954, 128, policy)
        assert result["requests"] == expected_requests, (case, policy, result)
        assert result["dram_writes"] == expected_write, (case, policy, result)
        assert abs(result["prefix_hit_pct"] - expected_hit) < 1e-8, (case, policy, result)
        found[policy] = result
    return found


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("cases", nargs="*", choices=tuple(EXPECTED))
    options = parser.parse_args()
    print(json.dumps({name: run(options.data_dir, name) for name in options.cases or EXPECTED}, indent=2))
