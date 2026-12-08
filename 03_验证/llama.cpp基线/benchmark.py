import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime
import json
from pathlib import Path
from statistics import median
import subprocess
import threading
import time
import urllib.request

BASE = "http://127.0.0.1:8080"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
FUNCTIONS = (
    "list_customers", "list_accounts", "list_invoices", "list_projects",
    "list_orders", "list_memberships", "list_products", "list_payments",
    "list_refunds", "list_events", "list_shipments", "list_locations",
    "list_subscriptions", "list_permissions", "list_audit_logs", "list_tickets",
    "list_groups", "list_reports", "list_revisions", "list_devices",
    "list_assets", "list_alerts", "list_notes", "list_messages",
    "list_plans", "list_rates", "list_addresses", "list_transfers",
    "list_teams", "list_roles", "list_tags", "list_metrics",
)


def call(route, data=None):
    request = urllib.request.Request(
        BASE + route, data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json"},
    )
    return OPENER.open(request, timeout=600)


def module_context(function):
    return f"""def {function}(client, *, account_id, created_after=None, active_only=False):
    \"\"\"Yield matching records in the order returned by the service.\"\"\"
    cursor = None
    params = {{"account_id": account_id, "page_size": 100}}
    if created_after is not None:
        params["created_after"] = created_after.isoformat()
    while True:
        response = client.get("/{function.removeprefix('list_')}", params={{**params, "cursor": cursor}})
        response.raise_for_status()
        page = response.json()
        for item in page.get("results", []):
            if active_only and not item.get("active", False):
                continue
            yield item
        cursor = page.get("next_cursor")
        if not cursor:
            return

"""


def make_prompt():
    context = "from collections.abc import Iterator\nfrom datetime import datetime\n\n"
    best = None
    for function in FUNCTIONS:
        context += module_context(function)
        task = f"""The following is an excerpt from a Python client module. Match its public API conventions.

{context}
Implement a reusable paginated iterator and pytest tests in one Python code block. The iterator accepts a client,
path, query params, and optional maximum number of items. Reject negative limits and do not request any page for
a zero limit. Preserve caller-owned params and item order. Detect repeated nonempty cursors and raise RuntimeError.
Keep response errors visible to the caller. Include fake client tests for normal pagination, exact limit boundaries,
an empty intermediate page with a continuation cursor, and a cursor cycle. Return code directly without explanation."""
        with call("/apply-template", {
            "messages": [{"role": "user", "content": task}],
            "chat_template_kwargs": {"enable_thinking": False},
        }) as response:
            prompt = json.load(response)["prompt"]
        with call("/tokenize", {"content": prompt, "add_special": True, "parse_special": True}) as response:
            tokens = json.load(response)["tokens"]
        if best is None or abs(len(tokens) - 4096) < abs(len(best[1]) - 4096):
            best = prompt, tokens
        if len(tokens) >= 4096:
            break
    return best


def completion(tokens, count, seed):
    started = time.perf_counter()
    first_output = None
    output = []
    last = None
    with call("/completion", {
        "prompt": tokens, "n_predict": count, "temperature": 0.0, "seed": seed,
        "cache_prompt": False, "ignore_eos": True, "stream": True,
    }) as response:
        for raw in response:
            line = raw.decode("utf-8").strip()
            if not line.startswith("data:"):
                continue
            payload = line.removeprefix("data:").strip()
            if payload == "[DONE]":
                break
            event = json.loads(payload)
            if "error" in event:
                raise RuntimeError(event["error"])
            content = event.get("content", "")
            if content:
                if first_output is None:
                    first_output = time.perf_counter() - started
                output.append(content)
            if event.get("stop"):
                last = event
    if last is None or "timings" not in last:
        raise RuntimeError("No final timing event from llama-server")
    return {
        "first_output_seconds": first_output,
        "wall_seconds": time.perf_counter() - started,
        "timings": last["timings"],
        "stop_type": last.get("stop_type"),
        "code": "".join(output),
    }


class MemoryStatus(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD),
                ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                ("total_page", ctypes.c_uint64), ("available_page", ctypes.c_uint64),
                ("total_virtual", ctypes.c_uint64), ("available_virtual", ctypes.c_uint64),
                ("extended_virtual", ctypes.c_uint64)]


def sample_resources(done, readings):
    while not done.is_set():
        try:
            gpu = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.used,memory.free", "--format=csv,noheader,nounits"],
                text=True, timeout=5,
            ).splitlines()[0]
            used, free = map(int, gpu.split(","))
            status = MemoryStatus()
            status.length = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                readings.append({
                    "time": datetime.now().astimezone().isoformat(),
                    "gpu_used_MiB": used,
                    "gpu_free_MiB": free,
                    "ram_available_bytes": status.available,
                })
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        done.wait(2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "基线原始结果.json")
    args = parser.parse_args()
    with call("/v1/models") as response:
        model = json.load(response)["data"][0]["id"]
    prompt, tokens = make_prompt()
    print(f"Model {model}, prompt {len(tokens)} tokens. Warming up.", flush=True)
    result = {
        "model": model,
        "started_at": datetime.now().astimezone().isoformat(),
        "prompt_tokens": len(tokens),
        "prompt": prompt,
        "settings": {"temperature": 0, "seed": 42, "response_tokens": 512,
                     "cache_prompt": False, "ignore_eos": True},
        "warmup": None, "rounds": [], "resource_samples": [],
    }
    readings = result["resource_samples"]
    done = threading.Event()
    sampler = threading.Thread(target=sample_resources, args=(done, readings), daemon=True)
    sampler.start()
    try:
        result["warmup"] = completion(tokens, 48, 42)
        print(f"Warm-up: {result['warmup']['timings']}", flush=True)
        for number in range(1, args.rounds + 1):
            run = completion(tokens, 512, 42)
            result["rounds"].append(run)
            print(f"Round {number}: {run['timings']}; TTFT {run['first_output_seconds']:.3f}s; "
                  f"wall {run['wall_seconds']:.3f}s", flush=True)
            if run["timings"]["predicted_n"] != 512:
                raise RuntimeError("Measured run ended before 512 tokens")
        if result["rounds"]:
            result["median_generation_tokens_per_second"] = median(
                run["timings"]["predicted_per_second"] for run in result["rounds"]
            )
    finally:
        done.set()
        sampler.join(6)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
