"""Measure a near-capacity chat request and check recall at three depths."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import random
import re
import threading
import time
import urllib.request

import retest


def make_prompt(request, target):
    rng = random.Random(262144)
    locations = ("warehouse", "harbor", "workshop", "archive", "depot", "terminal")
    categories = ("electrical", "shipping", "inventory", "maintenance", "returns", "inspection")
    records = [
        f"Ledger entry {i:05d}. The {rng.choice(locations)} team reviewed {rng.randrange(12, 950)} "
        f"{rng.choice(categories)} items under batch {rng.randrange(1000000, 9999999)}. "
        f"Ticket {rng.randrange(10000, 99999)} was assigned for the next shift.\n"
        for i in range(1, 16001)
    ]
    expected = {"ORCHID": "KM7Q-2849", "LANTERN": "TF3V-6915", "GLACIER": "BX8N-4372"}
    instruction = (
        "After reading the ledger, return the exact verification codes for ORCHID, LANTERN, and GLACIER. "
        "Answer in three lines, each containing the label and its code. Use the ledger only.\n"
    )

    def build(rows):
        markers = {rows // 100: "ORCHID", rows // 2: "LANTERN", rows * 99 // 100: "GLACIER"}
        chunks = [instruction, "\n--- Ledger begins ---\n"]
        for i in range(rows):
            if label := markers.get(i):
                chunks.append(f"Verification record for {label}: {expected[label]}.\n")
            chunks.append(records[i])
        chunks.extend(("\n--- Ledger ends ---\n", instruction))
        return "".join(chunks)

    def count(prompt):
        return len(request("/tokenize", {"content": prompt, "add_special": False})["tokens"])

    low, high = 101, len(records)
    best = None
    while low <= high:
        rows = (low + high) // 2
        prompt = build(rows)
        size = count(prompt)
        if size <= target:
            best = prompt, size, rows
            low = rows + 1
        else:
            high = rows - 1
    if best is None or best[1] < target - 80:
        raise RuntimeError(f"Could not size the ledger to {target} tokens")
    return *best, expected


def run(url, output, prompt_tokens=None, restore_snapshot=None, expect_cached=False):
    import sys

    sys.path.insert(0, str(retest.speedtest.parent))
    from benchmark import sample_resources

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def open_request(path, body=None, timeout=60):
        data = json.dumps(body).encode() if body is not None else None
        return opener.open(urllib.request.Request(
            url + path, data=data, headers={"Content-Type": "application/json"},
        ), timeout=timeout)

    def request(path, body=None):
        with open_request(path, body) as response:
            return json.load(response)

    model = request("/v1/models")["data"][0]
    context = model["meta"]["n_ctx"]
    if context != 262144 or request("/health")["status"] != "ok":
        raise RuntimeError(f"Expected a ready 262144-token server, found {context}")

    target = context - 512 if prompt_tokens is None else prompt_tokens
    if not 8192 <= target <= context - 512:
        raise ValueError(f"Prompt target must be between 8192 and {context - 512} tokens")
    reply_limit = 128
    print(f"Calibrating a ledger to {target} content tokens", flush=True)
    prompt, size, rows, expected = make_prompt(request, target)
    print(f"Sending {size} content tokens across {rows} rows", flush=True)
    payload = {
        "model": model["id"], "temperature": 0, "seed": 42,
        "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False},
        "max_tokens": reply_limit, "stream": True, "stream_options": {"include_usage": True},
        "messages": [{"role": "user", "content": prompt}],
    }
    result = {
        "started_at": datetime.now().astimezone().isoformat(), "model": model,
        "target_content_tokens": target, "content_tokens": size, "ledger_rows": rows,
        "reply_limit": reply_limit, "record_depth_percent": {"ORCHID": 1, "LANTERN": 50, "GLACIER": 99},
        "expected": expected, "resources": [], "usage": {}, "timings": {},
        "first_output_s": None, "finish_reason": None,
    }
    if restore_snapshot is not None:
        print(f"Restoring slot 0 from {restore_snapshot}", flush=True)
        restore_started = time.monotonic()
        with open_request("/slots/0?action=restore", {"filename": restore_snapshot}, timeout=120) as response:
            result["snapshot_restore"] = json.load(response)
        result["snapshot_restore_s"] = time.monotonic() - restore_started
        print(f"Snapshot restored in {result['snapshot_restore_s']:.2f} s", flush=True)

    parts = []
    done = threading.Event()
    watcher = threading.Thread(target=sample_resources, args=(done, result["resources"]), daemon=True)
    watcher.start()
    result["request_started_monotonic_ns"] = time.monotonic_ns()
    started = time.monotonic()
    try:
        with open_request("/v1/chat/completions", payload, timeout=3600) as response:
            for line in response:
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    break
                event = json.loads(data)
                if event.get("error"):
                    raise RuntimeError(event["error"])
                result["usage"] = event.get("usage") or result["usage"]
                result["timings"] = event.get("timings") or result["timings"]
                for choice in event.get("choices", []):
                    result["finish_reason"] = choice.get("finish_reason") or result["finish_reason"]
                    if content := choice.get("delta", {}).get("content"):
                        if result["first_output_s"] is None:
                            result["first_output_monotonic_ns"] = time.monotonic_ns()
                            result["first_output_s"] = time.monotonic() - started
                            print(f"First visible output at {result['first_output_s']:.2f} s", flush=True)
                        parts.append(content)
    except Exception as error:
        result["error"] = str(error)
        if isinstance(error, urllib.error.HTTPError):
            result["error_body"] = error.read().decode("utf-8", errors="replace")
        raise
    finally:
        result["request_ended_monotonic_ns"] = time.monotonic_ns()
        result["wall_s"] = time.monotonic() - started
        done.set()
        watcher.join(6)
        reply = "".join(parts)
        result["response"] = reply
        result["recall"] = {
            label: bool(re.search(rf"\b{label}\b[^\n]{{0,24}}\b{re.escape(code)}\b", reply, re.IGNORECASE))
            for label, code in expected.items()
        }
        usage = result["usage"]
        result["window_fraction"] = usage.get("prompt_tokens", 0) / context
        result["cached_prompt_tokens"] = (usage.get("prompt_tokens_details") or {}).get(
            "cached_tokens", result["timings"].get("cache_n"),
        )
        output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "resources"}, indent=2))
    cached = result["cached_prompt_tokens"]
    if expect_cached or restore_snapshot is not None:
        cache_ok = cached is not None and cached >= size * 0.99
    else:
        cache_ok = cached == 0
    if (result["usage"].get("prompt_tokens", 0) < size or not cache_ok
            or result["finish_reason"] != "stop" or not all(result["recall"].values())):
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--prompt-tokens", type=int, help="Target content tokens (default: near full context)")
    cache = parser.add_mutually_exclusive_group()
    cache.add_argument("--restore-snapshot", help="Restore a saved slot file and verify prefix reuse")
    cache.add_argument("--expect-cached", action="store_true", help="Verify prefix reuse without restoring a slot")
    args = parser.parse_args()
    run(args.url.rstrip("/"), args.output, args.prompt_tokens, args.restore_snapshot, args.expect_cached)
