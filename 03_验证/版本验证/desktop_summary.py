"""Summarize frame intervals for idle, prompt prefill and output generation."""

import argparse
import csv
import json
from pathlib import Path
import statistics


def read_frames(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return [(int(row["started_ns"]), int(row["ended_ns"]), float(row["frame_ms"]))
                for row in csv.DictReader(stream)]


def summarize(rows):
    if not rows:
        return None
    frames = [row[2] for row in rows]
    seconds = (rows[-1][1] - rows[0][0]) / 1e9
    p = statistics.quantiles(frames, n=100, method="inclusive") if len(frames) > 1 else frames * 99
    counts = {str(limit): sum(frame > limit for frame in frames)
              for limit in (8, 10, 16.7, 33.3, 50, 100)}
    return {
        "seconds": round(seconds, 3), "frames": len(frames),
        "p50_ms": round(p[49], 3), "p95_ms": round(p[94], 3),
        "p99_ms": round(p[98], 3), "max_ms": max(frames), "counts_over_ms": counts,
        "per_minute_over_ms": {key: round(count * 60 / seconds, 2) for key, count in counts.items()},
    }


def analyze(path):
    if path.suffix.lower() == ".csv":
        return summarize(read_frames(path))
    runs = json.loads(path.read_text(encoding="utf-8"))
    rows = read_frames(path.with_suffix(".csv"))
    start = runs["request_started_monotonic_ns"]
    first = runs.get("first_output_monotonic_ns")
    end = runs["request_ended_monotonic_ns"]
    if first is None:
        raise ValueError(f"No output timing in {path}")

    def phase(lower, upper):
        return summarize([row for row in rows if lower <= (row[0] + row[1]) // 2 < upper])

    # Subtract engine prefill time from the client's first-output timestamp to
    # approximate when the server started prefill.
    prefill_start = first - round(runs["timings"]["prompt_ms"] * 1e6)
    return {
        "request_to_first_output": phase(start, first),
        "request_overhead_estimate": phase(start, prefill_start),
        "prefill_estimate": phase(prefill_start, first),
        "first_20s_of_prefill": phase(prefill_start, min(first, prefill_start + 20_000_000_000)),
        "last_60s_of_prefill": phase(max(prefill_start, first - 60_000_000_000), first),
        "generation_after_first_output": phase(first, end),
        "first_output_s": runs["first_output_s"], "wall_s": runs["wall_s"],
        "prompt_tokens": runs["usage"]["prompt_tokens"], "cached_tokens": runs["cached_prompt_tokens"],
        "prefill_tps": runs["timings"]["prompt_per_second"],
        "decode_tps": runs["timings"]["predicted_per_second"],
        "min_free_gpu_mib": min(row["gpu_free_MiB"] for row in runs["resources"]),
        "min_available_ram_gib": round(min(row["ram_available_bytes"] for row in runs["resources"]) / 2**30, 2),
        "recall": runs["recall"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path, nargs="+")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    results = {path.stem: analyze(path) for path in args.inputs}
    report = json.dumps(results, indent=2) + "\n"
    if args.output:
        args.output.write_text(report, encoding="utf-8")
    print(report, end="")
