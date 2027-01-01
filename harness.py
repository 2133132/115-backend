"""Week 5-6: traceable CLI Agent Runtime (NVIDIA Chat Completions).

No secrets in code or trace. Offline --demo is a deterministic simulation,
not evidence that a real NVIDIA request succeeded.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

import requests

API_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"

HTTP_GET_SCHEMA = {
    "type": "function",
    "function": {
        "name": "http_get",
        "description": "Fetch a public HTTPS URL and return HTTP status and first 120 characters.",
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "Absolute public HTTPS URL."}},
            "required": ["url"],
        },
    },
}
READ_FILE_SCHEMA = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read the first 200 characters of a UTF-8 text file within the data directory.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Path relative to the data directory."}},
            "required": ["path"],
        },
    },
}
TOOL_SCHEMAS = [HTTP_GET_SCHEMA, READ_FILE_SCHEMA]
REGISTRY = {schema["function"]["name"]: schema for schema in TOOL_SCHEMAS}


def redact(value):
    """Prevent common API-key patterns from appearing in recorded text."""
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items() if k.lower() not in {"authorization", "api_key", "token"}}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        value = re.sub(r"nvapi-[A-Za-z0-9_\-]+", "[REDACTED_KEY]", value)
        value = re.sub(r"Bearer\s+\S+", "Bearer [REDACTED]", value, flags=re.I)
        return value
    return value


class Trace:
    def __init__(self, filename):
        self.path = Path(filename)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("", encoding="utf-8")

    def add(self, step, event, **data):
        record = redact({"step": step, "event": event, **data})
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def ok(name, result):
    return {"ok": True, "tool": name, "result": result}


def fail(name, error_type, message, **details):
    return {"ok": False, "tool": name, "error": {"type": error_type, "message": message, **details}}


def dispatch(name, raw_arguments, *, read_root, timeout, allowed_hosts, demo=False):
    """Validate arguments and safely dispatch a single requested tool."""
    schema = REGISTRY.get(name)
    if schema is None:
        return fail(name, "unknown_tool", f"unknown tool: {name}", available=sorted(REGISTRY))

    try:
        args = json.loads(raw_arguments)
    except (ValueError, TypeError) as exc:
        return fail(name, "bad_arguments_json", str(exc), received=str(raw_arguments)[:120])
    if not isinstance(args, dict):
        return fail(name, "bad_arguments_json", "arguments must be a JSON object")

    properties = schema["function"]["parameters"]["properties"]
    required = schema["function"]["parameters"].get("required", [])
    missing = [key for key in required if key not in args]
    if missing:
        return fail(name, "missing_argument", "missing: " + ", ".join(missing), expected=required)
    unexpected = sorted(set(args) - set(properties))
    if unexpected:
        return fail(name, "unexpected_argument", "unknown argument(s)", keys=unexpected)
    if any(not isinstance(v, str) or not v for v in args.values()):
        return fail(name, "invalid_argument", "argument must be a nonempty string")

    if name == "read_file":
        base = Path(read_root).resolve()
        target = (base / args["path"]).resolve()
        if not target.is_relative_to(base) or target == base:
            return fail(name, "path_denied", "file must remain inside read_root")
        if target.suffix.lower() not in {".txt", ".md"}:
            return fail(name, "extension_denied", "only .txt or .md is allowed")
        try:
            # Bound reading to 200 characters to avoid storing whole files in the model context.
            with target.open("r", encoding="utf-8") as f:
                data = f.read(200)
            return ok(name, {"path": str(target.relative_to(base)), "text": data})
        except FileNotFoundError:
            return fail(name, "file_not_found", f"no file at {args['path']}", path=args["path"])
        except (OSError, UnicodeError) as exc:
            return fail(name, "read_error", type(exc).__name__)

    # The HTTP tool is limited to explicitly allowed public HTTPS hostnames.
    url = args["url"]
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        valid = (
            parts.scheme == "https" and host in allowed_hosts and
            parts.username is None and parts.password is None and
            parts.port in (None, 443)
        )
    except ValueError:
        valid = False
    if not valid:
        return fail(name, "url_denied", "only HTTPS URLs on the allowed host list are permitted")
    if demo:
        return ok(name, {"status_code": 200, "body_summary": "<!doctype html><html><head><title>Example Domain</title></head>", "simulated": True})
    try:
        # Prevent a redirect from bypassing the hostname allowlist.
        resp = requests.get(url, timeout=timeout, allow_redirects=False)
        return ok(name, {"status_code": resp.status_code, "body_summary": resp.text[:120]})
    except requests.Timeout:
        return fail(name, "timeout", f"HTTP GET exceeded {timeout}s")
    except requests.RequestException as exc:
        return fail(name, "connection_error", type(exc).__name__)


def call_nvidia(messages, *, timeout):
    key = os.environ.get("NVIDIA_API_KEY", "").strip()
    if not key.startswith("nvapi-") or len(key) <= len("nvapi-"):
        raise RuntimeError("NVIDIA_API_KEY is missing or malformed; expected an nvapi- key")
    payload = {"model": MODEL, "messages": messages, "tools": TOOL_SCHEMAS,
               "max_tokens": 2048, "temperature": 1, "top_p": 0.95}
    try:
        response = requests.post(API_URL,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                                 json=payload, timeout=timeout)
    except requests.RequestException as exc:
        raise RuntimeError(f"model network error: {type(exc).__name__}") from None
    try:
        data = response.json()
    except ValueError:
        raise RuntimeError(f"model HTTP {response.status_code}: non-JSON response") from None
    if not response.ok:
        error = data.get("error", data) if isinstance(data, dict) else "unexpected error response"
        raise RuntimeError(f"model HTTP {response.status_code}: {redact(str(error)[:200])}")
    try:
        choice = data["choices"][0]
        return choice["message"], response.status_code, choice.get("finish_reason")
    except (KeyError, IndexError, TypeError):
        raise RuntimeError("model response missing choices[0].message") from None


def demo_model(messages, *, scenario):
    """Reproducible *offline simulation* used by the tests and comparison."""
    tool_count = sum(m["role"] == "tool" for m in messages)
    if scenario == "success":
        actions = [("http_get", '{"url":"https://example.com"}')]
    else:
        actions = [
            ("read_file", '{"path":"missing_notes.txt"}'),
            ("read_file", '{"path":"missing_notes.txt"}'),
            ("http_get", '{"url":"https://example.com"}'),
        ]
    if tool_count < len(actions):
        name, arguments = actions[tool_count]
        return ({"role": "assistant", "content": None,
                 "tool_calls": [{"id": f"demo_call_{tool_count+1}", "type": "function",
                                 "function": {"name": name, "arguments": arguments}}]}, 200, "tool_calls")
    return ({"role": "assistant", "content":
             ("[模擬回答] 已透過 http_get 取得示範頁面資訊。" if scenario == "success"
              else "[模擬回答] 已觀察讀檔錯誤並改用 http_get 取得示範頁面資訊。")}, 200, "stop")


def run(task, *, trace, max_steps=6, timeout=10, model_timeout=60,
        read_root="data", allowed_hosts=None, dry_run=False,
        allow_repeat=False, demo=False, scenario="recovery"):
    allowed_hosts = set(allowed_hosts or ["example.com", "example.org"])
    messages = [{"role": "user", "content": task}]
    seen = set()
    trace.add(0, "start", task=task[:300], mode="offline_simulation" if demo else "live_nvidia",
              max_steps=max_steps, timeout=timeout, model_timeout=model_timeout,
              read_root=str(read_root), allowed_hosts=sorted(allowed_hosts),
              dry_run=dry_run, allow_repeat=allow_repeat)
    for step in range(1, max_steps + 1):
        before = len(messages)
        trace.add(step, "model_request", method="POST", path="/v1/chat/completions",
                  message_count=before, tool_schemas=[x["function"]["name"] for x in TOOL_SCHEMAS])
        try:
            if demo:
                message, status, reason = demo_model(messages, scenario=scenario)
            else:
                message, status, reason = call_nvidia(messages, timeout=model_timeout)
        except RuntimeError as exc:
            trace.add(step, "stop", reason="model_error", detail=redact(str(exc)))
            print("model error:", redact(str(exc)))
            return 1

        calls = message.get("tool_calls") or []
        trace.add(step, "model_response", status_code=status,
                  finish_reason=reason, tool_count=len(calls), has_content=bool(message.get("content")))
        print(f"step {step} model status: {status}  tool_calls: {len(calls)}")
        if not calls and reason == "length":
            trace.add(step, "stop", reason="max_tokens", message_count=before)
            print("stop: max_tokens (model output was truncated)")
            return 3
        if not calls:
            text = message.get("content")
            trace.add(step, "stop", reason="no_tool_calls", message_count=before, final=text)
            print("reply:", text)
            print("stop: no_tool_calls")
            return 0

        # A dry-run stops at the proposed action, without doing any tool execution.
        if dry_run:
            for call in calls:
                function = call.get("function", {})
                trace.add(step, "dry_run", name=function.get("name"), arguments=function.get("arguments"))
                print("[dry-run] would call:", function.get("name"), function.get("arguments"))
            trace.add(step, "stop", reason="dry_run", message_count=before)
            print("stop: dry_run (no tools executed)")
            return 0

        messages.append(message)  # Append original assistant tool_calls BEFORE tool result.
        for call in calls:
            function = call.get("function", {})
            name = function.get("name", "")
            raw = function.get("arguments", "")
            tool_id = call.get("id")
            trace.add(step, "tool_proposed", name=name, arguments=raw, tool_call_id=tool_id)
            # Compare repeated calls by canonical parsed args (when possible).
            try:
                fingerprint = (name, json.dumps(json.loads(raw), sort_keys=True, ensure_ascii=False))
            except (ValueError, TypeError):
                fingerprint = (name, str(raw))
            if fingerprint in seen and not allow_repeat:
                result = fail(name, "repeated_tool_call", "same tool and arguments were already called")
                trace.add(step, "duplicate_block", name=name, tool_call_id=tool_id)
            else:
                seen.add(fingerprint)
                result = dispatch(name, raw, read_root=read_root, timeout=timeout,
                                  allowed_hosts=allowed_hosts, demo=demo)
            messages.append({"role": "tool", "tool_call_id": tool_id,
                             "content": json.dumps(result, ensure_ascii=False)})
            trace.add(step, "tool_result", tool_call_id=tool_id, name=name,
                      result=result, message_count=len(messages))
            print(f"step {step} tool_call {name} ok {result['ok']} messages {before} -> {len(messages)}")
            if not result["ok"]:
                print("  error:", result["error"]["type"])
        # Do not log raw conversation or Authorization header.
    trace.add(max_steps, "stop", reason="max_steps", message_count=len(messages))
    print(f"stop: max_steps ({max_steps})")
    return 2


def main(argv=None):
    parser = argparse.ArgumentParser(description="Week 5-6 traceable Agent Runtime")
    parser.add_argument("task", help="Task for the agent (e.g., read notes and fetch example.com)")
    parser.add_argument("--trace", default="traces/live_run.jsonl", help="JSONL trace path")
    parser.add_argument("--max-steps", type=int, default=6)
    parser.add_argument("--timeout", type=float, default=10, help="HTTP GET timeout in seconds")
    parser.add_argument("--model-timeout", type=float, default=60)
    parser.add_argument("--read-root", default="data", help="Only read within this directory")
    parser.add_argument("--allow-host", action="append", dest="hosts", help="HTTPS hostname allowlist; repeatable")
    parser.add_argument("--dry-run", action="store_true", help="Preview first model tool request, do not execute")
    parser.add_argument("--allow-repeat", action="store_true", help="Baseline: disable duplicate-call guard")
    parser.add_argument("--demo", action="store_true", help="Offline simulation, does not call real NVIDIA or websites")
    parser.add_argument("--scenario", choices=["success", "recovery"], default="recovery", help="Demo-only scenario")
    args = parser.parse_args(argv)
    if args.max_steps < 1 or args.timeout <= 0 or args.model_timeout <= 0:
        parser.error("max-steps and timeouts must be positive")
    trace = Trace(args.trace)
    return run(args.task, trace=trace, max_steps=args.max_steps, timeout=args.timeout,
               model_timeout=args.model_timeout, read_root=args.read_root,
               allowed_hosts=args.hosts, dry_run=args.dry_run, allow_repeat=args.allow_repeat,
               demo=args.demo, scenario=args.scenario)


if __name__ == "__main__":
    sys.exit(main())
