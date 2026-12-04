"""Replay continuous prefix hits and HBM-to-DRAM writes on ordered KV block IDs."""

import argparse
from collections import OrderedDict
import heapq
import json
from pathlib import Path


def read_trace(path):
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def select_block(resident, marked_heap, marks, prioritize):
    if prioritize:
        while marked_heap:
            timestamp, block = heapq.heappop(marked_heap)
            if block in marks and resident.get(block) == timestamp:
                del resident[block]
                return block
    return resident.popitem(last=False)[0]


def replay(trace, hbm_capacity, dram_capacity, block_tokens, policy):
    if min(hbm_capacity, dram_capacity, block_tokens) <= 0:
        raise ValueError("Capacities and block size must be positive")
    if policy not in {"lru", "old-first", "lru-filter", "immediate"}:
        raise ValueError(f"Unknown policy: {policy}")
    hbm, dram = OrderedDict(), OrderedDict()
    marked_hbm, marked_dram = [], []
    marks = set()
    prior = {}
    totals = dict(requests=0, input_tokens=0, hbm_hits=0, dram_hits=0,
                  dram_writes=0, hbm_skips=0, dram_evictions=0, prefix_hit_pct=0.0)
    for slot, row in enumerate(trace):
        scope = row.get("scope", "")
        prompt = [(scope, block) for block in row["blocks"]]
        if len(prompt) > hbm_capacity:
            raise ValueError(f"Request {slot + 1} exceeds HBM capacity")
        tokens = row.get("input_tokens", len(prompt) * block_tokens)
        if not len(prompt) * block_tokens <= tokens < (len(prompt) + 1) * block_tokens:
            raise ValueError(f"Unexpected input length at request {slot + 1}")

        if policy != "lru":
            candidates = [(scope, block) for block in row.get("old_blocks", [])]
            if row.get("context_changed") and "old_blocks" not in row:
                previous = prior.get((scope, row.get("stream", "")), [])
                common = 0
                for old, new in zip(previous, prompt):
                    if old != new:
                        break
                    common += 1
                candidates = previous[common:]
            for block in candidates:
                if policy == "immediate":
                    if not row.get("event_only"):
                        raise ValueError("Immediate reclaim requires an explicit event-only record")
                    hbm.pop(block, None)
                    dram.pop(block, None)
                    continue
                if block in marks:
                    continue
                if block in hbm:
                    heapq.heappush(marked_hbm, (hbm[block], block))
                elif block in dram:
                    heapq.heappush(marked_dram, (dram[block], block))
                else:
                    continue
                marks.add(block)
        if row.get("event_only"):
            if prompt or tokens:
                raise ValueError(f"Event at record {slot + 1} contains a model input")
            continue
        prior[scope, row.get("stream", "")] = prompt

        continuous = True
        for block in prompt:
            if hbm.pop(block, None) is not None:
                totals["hbm_hits"] += int(continuous)
            elif dram.pop(block, None) is not None:
                totals["dram_hits"] += int(continuous)
            else:
                continuous = False
            marks.discard(block)

        needed = max(0, len(hbm) + len(prompt) - hbm_capacity)
        for _ in range(needed):
            victim = select_block(hbm, marked_hbm, marks, policy == "old-first")
            if victim in marks:
                marks.remove(victim)
                totals["hbm_skips"] += 1
                continue
            if len(dram) == dram_capacity:
                removed = select_block(dram, marked_dram, marks, policy == "old-first")
                marks.discard(removed)
                totals["dram_evictions"] += 1
            dram[victim] = slot
            totals["dram_writes"] += 1
        for index, block in enumerate(prompt):
            hbm[block] = slot * hbm_capacity + index
        totals["requests"] += 1
        totals["input_tokens"] += tokens
    if totals["input_tokens"]:
        hits = totals["hbm_hits"] + totals["dram_hits"]
        totals["prefix_hit_pct"] = 100 * hits * block_tokens / totals["input_tokens"]
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--hbm-blocks", type=int, default=5425)
    parser.add_argument("--dram-blocks", type=int, default=16954)
    parser.add_argument("--block-tokens", type=int, default=128)
    parser.add_argument("--policy", choices=("lru", "old-first", "lru-filter", "immediate", "all"), default="all")
    args = parser.parse_args()
    policies = ("lru", "old-first", "lru-filter") if args.policy == "all" else (args.policy,)
    result = {
        policy: replay(read_trace(args.trace), args.hbm_blocks, args.dram_blocks, args.block_tokens, policy)
        for policy in policies
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
