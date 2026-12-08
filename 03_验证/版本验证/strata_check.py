"""Compare RustingStrata configurations using the saved 4,086-token prompt."""

import json
from pathlib import Path
import subprocess
import sys
import threading

import retest

BINARY = retest.deployment / "RustingStrata-v1.7.0" / "rustingstrata.exe"
MODEL = retest.deployment / "models" / "UD-IQ4_XS" / "Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf"
BENCH_ENV = {**retest.env, "STRATA_NVRTC": str(BINARY.with_name("nvrtc64_130_0.dll"))}
BENCH_ENV["PATH"] = str(BINARY.parent) + ";" + BENCH_ENV["PATH"]
COMMON = ["--model", str(MODEL), "--gpu", "--backend", "cuda", "--ctx", "8192",
          "--chunk", "2048", "--threads", "12", "--vram-margin", "1024"]


def main():
    sys.path.insert(0, str(retest.speedtest.parent))
    from benchmark import sample_resources

    cases = [("strata-f16-mtp2-retest", "f16", "2"), ("strata-q8-mtp3-retest", "q8", "3")]
    for name, kv, depth in cases:
        options = [*COMMON, "--kv", kv, "--mtp", depth, "--cache-ram", "0"]
        samples = []
        done = threading.Event()
        watcher = threading.Thread(target=sample_resources, args=(done, samples), daemon=True)
        print(f"Starting {name}", flush=True)
        watcher.start()
        try:
            with (retest.records / f"{name}.log").open("wb") as log:
                subprocess.run(
                    [str(BINARY), "bench", *options, "--pp", "4086", "--tg", "512", "--reps", "3",
                     "--prompt-file", str(retest.records / "测速提示.txt"),
                     "--json-out", str(retest.records / f"{name}.json")],
                    cwd=BINARY.parent, env=BENCH_ENV, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW, timeout=240, check=True,
                )
        except (OSError, subprocess.SubprocessError) as error:
            print(f"{name}: {error}", flush=True)
            continue
        finally:
            done.set()
            watcher.join(6)
            (retest.records / f"{name}-resources.json").write_text(json.dumps(samples), encoding="utf-8")
        try:
            retest.env.update(BENCH_ENV)
            retest.run(f"{name}-api", BINARY, ["serve", *options, "--addr", "127.0.0.1:8080",
                       "--parallel", "1", "--no-webui", "--mmproj", "none"], rounds=0)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            print(f"{name} API: {error}", flush=True)


if __name__ == "__main__":
    main()
