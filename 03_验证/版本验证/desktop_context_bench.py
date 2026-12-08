"""Run the desktop probe with the existing 256K recall benchmark."""

import argparse
from pathlib import Path
import subprocess
import sys

import long_context_bench


def run(output, idle_seconds, prompt_tokens):
    output.parent.mkdir(parents=True, exist_ok=True)
    probe = [sys.executable, str(Path(__file__).with_name("desktop_probe.py"))]
    csv = output.with_suffix(".csv")
    if csv.exists() or output.exists():
        raise FileExistsError(output)
    if idle_seconds:
        idle = output.with_name(output.stem + "-idle.csv")
        if idle.exists():
            raise FileExistsError(idle)
        subprocess.run([*probe, str(idle), "--seconds", str(idle_seconds)], check=True)
    stop = output.with_suffix(".stop")
    if stop.exists():
        raise FileExistsError(stop)
    capture = subprocess.Popen([*probe, str(csv), "--seconds", "3600", "--stop-file", str(stop)])
    try:
        long_context_bench.run("http://127.0.0.1:8080", output, prompt_tokens)
    finally:
        stop.touch()
        try:
            if capture.wait(timeout=8) != 0:
                raise RuntimeError("Desktop probe failed")
        except subprocess.TimeoutExpired:
            capture.terminate()
            capture.wait()
            raise
        finally:
            stop.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--idle-seconds", type=float, default=0)
    parser.add_argument("--prompt-tokens", type=int)
    args = parser.parse_args()
    run(args.output, args.idle_seconds, args.prompt_tokens)
