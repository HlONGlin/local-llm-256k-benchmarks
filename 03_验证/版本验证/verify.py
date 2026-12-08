"""Verify the local OpenAI-compatible endpoint against a code fix and a tool round trip."""

import argparse
import ast
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

CODE_TASK = """Fix the following Python function. Return only the complete function, optionally inside one Python code block. Use built-ins only. The returned list must contain the first occurrence of each string, preserving input order. Comparison must use casefold(), so Straße and STRASSE are equivalent. Preserve each retained spelling. Neither mutate the input nor discard empty strings.

def unique_labels(labels):
    return sorted(set(labels))
"""
CASES = [
    ([], []),
    (["Z", "b", "z", "A", "B", ""], ["Z", "b", "A", ""]),
    (["Straße", "STRASSE", "İ", "i\u0307", "", ""], ["Straße", "İ", ""]),
    ([" a", "a", " A"], [" a", "a"]),
]
TOOL = {
    "type": "function",
    "function": {
        "name": "replace_text",
        "description": "Replace exactly the specified text in the named file.",
        "parameters": {
            "type": "object",
            "properties": {key: {"type": "string"} for key in ("path", "old_string", "new_string")},
            "required": ["path", "old_string", "new_string"],
            "additionalProperties": False,
        },
    },
}
EXPECTED = {"path": "sample.txt", "old_string": "obsolete", "new_string": ""}


def check_code(content):
    fenced = re.search(r"\x60{3}(?:python)?\s*\n(.*?)\x60{3}", content, re.DOTALL)
    source = fenced[1] if fenced else content.strip()
    tree = ast.parse(source)
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise ValueError("expected exactly one top-level function")
    if tree.body[0].name != "unique_labels" or tree.body[0].decorator_list:
        raise ValueError("unexpected function declaration")
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            raise ValueError("imports are unavailable in this fixture")
        if isinstance(node, ast.Attribute) and node.attr not in {"casefold", "add", "append", "get", "setdefault", "keys"}:
            raise ValueError("attribute is unavailable in this fixture")
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            raise ValueError("dunder names are unavailable in this fixture")
    scope = {"__builtins__": {"set": set, "list": list, "dict": dict, "str": str, "len": len,
                              "enumerate": enumerate, "tuple": tuple, "sorted": sorted}}
    exec(compile(tree, "<model response>", "exec"), scope)
    count = 0
    for labels, expected in CASES:
        original = labels.copy()
        actual = scope["unique_labels"](labels)
        if actual != expected or labels != original:
            raise ValueError(f"input {original!r}: expected {expected!r}, got {actual!r}, remaining {labels!r}")
        count += 1
    print(count)


def verify(base_url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(path, body=None):
        data = json.dumps(body, ensure_ascii=False).encode() if body else None
        req = urllib.request.Request(base_url + path, data=data, headers={"Content-Type": "application/json"})
        with opener.open(req, timeout=120) as response:
            return json.load(response)

    model = request("/v1/models")["data"][0]["id"]
    defaults = {
        "model": model, "temperature": 0, "seed": 42, "cache_prompt": False,
        "max_tokens": 500, "chat_template_kwargs": {"enable_thinking": False},
    }
    results = {}
    try:
        message = request("/v1/chat/completions", {
            **defaults, "messages": [{"role": "user", "content": CODE_TASK}],
        })["choices"][0]["message"]
        content = message.get("content") or ""
        checked = subprocess.run([sys.executable, "-I", "-X", "utf8", __file__, "--check-code"], input=content,
                                 encoding="utf-8", capture_output=True, timeout=5)
        results["code"] = {"passed": checked.returncode == 0,
                           "cases_passed": int(checked.stdout) if checked.returncode == 0 else 0,
                           "response": content, "error": checked.stderr.strip()}
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        results["code"] = {"passed": False, "error": str(error)}

    messages = [{"role": "user", "content": (
        'Use replace_text to delete "obsolete" from sample.txt. Supply the empty string as new_string. '
        'Once the tool reports success, reply exactly DONE.'
    )}]
    try:
        answer = request("/v1/chat/completions", {
            **defaults, "messages": messages, "tools": [TOOL], "tool_choice": "auto",
        })["choices"][0]["message"]
        calls = answer.get("tool_calls") or []
        arguments = json.loads(calls[0]["function"]["arguments"]) if len(calls) == 1 else None
        passed = bool(arguments == EXPECTED and calls[0]["function"]["name"] == "replace_text")
        results["tool"] = {"passed": passed, "response": answer}
        if passed:
            with tempfile.TemporaryDirectory() as temporary:
                fixture = Path(temporary) / arguments["path"]
                fixture.write_text("keep obsolete text", encoding="utf-8")
                before = fixture.read_text(encoding="utf-8")
                fixture.write_text(before.replace(arguments["old_string"], arguments["new_string"], 1),
                                   encoding="utf-8")
                results["tool"]["passed"] = fixture.read_text(encoding="utf-8") == "keep  text"
            messages += [{"role": "assistant", "content": answer.get("content"), "tool_calls": calls},
                         {"role": "tool", "tool_call_id": calls[0]["id"], "content": '{"ok": true}'}]
            followup = request("/v1/chat/completions", {
                **defaults, "messages": messages, "tools": [TOOL], "tool_choice": "auto",
            })["choices"][0]["message"]
            results["tool_round_trip"] = {
                "passed": (followup.get("content") or "").strip() == "DONE" and not followup.get("tool_calls"),
                "response": followup,
            }
    except (OSError, ValueError, KeyError, TypeError) as error:
        results["tool"] = {"passed": False, "error": str(error)}
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check-code", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.check_code:
        check_code(sys.stdin.buffer.read().decode("utf-8"))
        return
    results = verify(args.url.rstrip("/"))
    report = json.dumps(results, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(report, encoding="utf-8")
    for test, result in results.items():
        print(f"{test}: {'PASS' if result['passed'] else 'FAIL'}")
    if len(results) != 3 or not all(result["passed"] for result in results.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
