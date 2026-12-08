"""Measure the same coding request through both engines' streaming chat API."""

import argparse
import json
from pathlib import Path
from statistics import median
import threading
import time
import urllib.request

import retest

PROMPT = Path(__file__).with_name("测速提示.txt")


def run(url, rounds):
    import sys
    sys.path.insert(0, str(retest.speedtest.parent))
    from benchmark import sample_resources

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url + "/v1/models", timeout=10) as response:
        model = json.load(response)["data"][0]["id"]
    user = PROMPT.read_text(encoding="utf-8").split("<|im_start|>user\n", 1)[1].split("<|im_end|>", 1)[0].strip()
    labels = ("Maple", "Harbor", "Cedar", "Flint", "Cloud")
    results = {"model": model, "rounds": [], "resources": []}
    finished = threading.Event()
    watcher = threading.Thread(target=sample_resources, args=(finished, results["resources"]), daemon=True)
    watcher.start()
    try:
        for label in labels[:rounds + 1]:
            payload = {
                "model": model, "temperature": 0, "seed": 42, "cache_prompt": False,
                "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False},
                "max_tokens": 512, "stream": True, "stream_options": {"include_usage": True},
                "messages": [
                    {"role": "system", "content": f"{label} is the request label. Return code directly without explanation."},
                    {"role": "user", "content": user},
                ],
            }
            request = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(payload).encode(),
                                             headers={"Content-Type": "application/json"})
            started = time.monotonic()
            first = None
            timings, usage, stop = {}, {}, None
            with opener.open(request, timeout=120) as response:
                for raw in response:
                    if not raw.startswith(b"data:"):
                        continue
                    data = raw[5:].strip()
                    if data == b"[DONE]":
                        break
                    event = json.loads(data)
                    if event.get("error"):
                        raise RuntimeError(event["error"])
                    timings = event.get("timings") or timings
                    usage = event.get("usage") or usage
                    for choice in event.get("choices", []):
                        stop = choice.get("finish_reason") or stop
                        if first is None and choice.get("delta", {}).get("content"):
                            first = time.monotonic() - started
            elapsed = time.monotonic() - started
            output_tokens = usage.get("completion_tokens") or timings.get("predicted_n")
            if first is None or not output_tokens:
                raise RuntimeError(f"Missing visible output or timing for {label}: {timings}, {usage}, {stop}")
            cached_tokens = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", timings.get("cache_n"))
            result = {
                "label": label, "first_output_s": first, "wall_s": elapsed,
                "output_tokens": output_tokens, "output_tokens_per_wall_s": output_tokens / elapsed,
                "cached_prompt_tokens": cached_tokens,
                "finish_reason": stop, "timings": timings, "usage": usage,
            }
            if label == labels[0]:
                results["warmup"] = result
            else:
                results["rounds"].append(result)
            print(json.dumps(result), flush=True)
    finally:
        finished.set()
        watcher.join(6)
    samples = results["rounds"]
    results["median"] = {key: median(row[key] for row in samples)
                         for key in ("first_output_s", "wall_s", "output_tokens_per_wall_s")}
    if all("predicted_per_second" in row["timings"] for row in samples):
        results["median"]["generation_tokens_per_s"] = median(row["timings"]["predicted_per_second"] for row in samples)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--rounds", type=int, choices=range(1, 5), default=3)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = run(args.url.rstrip("/"), args.rounds)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(result["median"])


if __name__ == "__main__":
    main()
