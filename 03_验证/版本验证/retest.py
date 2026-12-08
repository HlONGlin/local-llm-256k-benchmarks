import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

project = Path(__file__).resolve().parents[2]
deployment = project / "02_部署"
records = Path(__file__).resolve().parent
speedtest = records.parent / "llama.cpp基线" / "benchmark.py"
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
python = sys.executable
env = {**os.environ, "PYTHONUTF8": "1"}

def health(proc):
    deadline = time.monotonic() + 115
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"server exited: {proc.returncode}")
        try:
            with opener.open("http://127.0.0.1:8080/health", timeout=2) as response:
                if json.load(response).get("status") == "ok":
                    return
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError("health check timed out")


def run(name, engine, flags, rounds):
    print(f"Starting {name}", flush=True)
    with (records / f"{name}.log").open("wb") as log:
        proc = subprocess.Popen([str(engine), *flags], cwd=engine.parent, env=env, stdout=log,
                                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        health(proc)
        if rounds:
            subprocess.run([python, str(speedtest), "--rounds", str(rounds),
                            "--output", str(records / f"{name}.json")], check=True, timeout=240)
        subprocess.run([python, str(records / "verify.py"), "--output",
                        str(records / f"{name}-quality.json")], check=True, timeout=180)
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(15)
        time.sleep(2)


def llama_flags(quant, cpu, extra):
    directory = deployment / "models" / quant
    prefix = f"Qwen4-35B-A3B-{quant}"
    first = directory / f"{prefix}-00001-of-00002.gguf"
    second = directory / f"{prefix}-00002-of-00002.gguf"
    for file in (first, second):
        if not file.is_file():
            raise FileNotFoundError(file)
    return ["-m", str(first), "--no-mmproj", "-c", "8192", "-np", "1", "-fa", "on",
            "--jinja", "--fit", "off", "-ngl", "99", "-ncmoe", str(cpu), "--load-mode",
            "mmap", "--lazy-mode", "on", "-ot", "per_layer_token_embd=CPU", "--no-cache-prompt",
            "--host", "127.0.0.1", "--port", "8080", "--metrics", "--spec-type", "draft-mtp",
            "--spec-draft-n-max", "3", *extra]


def main():
    variants = {
        "iq4-reference": ("UD-IQ4_XS", 26, [], 3),
        "iq4-cache1024": ("UD-IQ4_XS", 26, ["--moe-cache-mib", "1024", "--moe-cache-cpu-share", "0.85"], 3),
        "iq3-cpu23": ("UD-IQ3_S", 23, [], 3),
        "iq3-cpu21": ("UD-IQ3_S", 21, [], 3),
        "iq3-cpu20": ("UD-IQ3_S", 20, [], 1),
        "iq3-cpu19": ("UD-IQ3_S", 19, [], 1),
        "iq3-cpu22": ("UD-IQ3_S", 22, [], 1),
        "iq3-cpu21-ub256": ("UD-IQ3_S", 21, ["-ub", "256"], 1),
    }
    binary = deployment / "llama.cpp-b13070" / "llama-server.exe"
    for name in sys.argv[1:]:
        quant, cpu, extra, rounds = variants[name]
        try:
            run(name, binary, llama_flags(quant, cpu, extra), rounds)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            print(f"{name} failed: {error}", flush=True)


if __name__ == "__main__":
    main()
