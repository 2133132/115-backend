"""115-backend Week 4: tool registry and structured error feedback.

Use --mode success or --mode failure to make two separate submission logs.
"""

import argparse
import json
import os

import requests

API_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
MODEL = "minimaxai/minimax-m3.1-flash"
MAX_STEPS = 6

HTTP_GET_SCHEMA = {
    "type": "function",
    "function": {
        "name": "http_get",
        "description": "Fetch a URL over HTTP GET. Return the status code and a short body summary.",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Absolute http(s) URL to fetch."}
            },
            "required": ["url"],
        },
    },
}

READ_FILE_SCHEMA = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read a UTF-8 text file from the working directory. Return the first 200 characters.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File name relative to the working directory."}
            },
            "required": ["path"],
        },
    },
}


def http_get(url):
    resp = requests.get(url, timeout=10)
    return {"status_code": resp.status_code, "body_summary": resp.text[:120]}


def read_file(path):
    with open(path, encoding="utf-8") as handle:
        return {"path": path, "text": handle.read()[:200]}


TOOLS = {
    "http_get": {"schema": HTTP_GET_SCHEMA, "handler": http_get},
    "read_file": {"schema": READ_FILE_SCHEMA, "handler": read_file},
}
TOOL_SCHEMAS = [tool["schema"] for tool in TOOLS.values()]


def ok(tool, result):
    return {"ok": True, "tool": tool, "result": result}


def fail(tool, error_type, message, **extra):
    return {"ok": False, "tool": tool, "error": {"type": error_type, "message": message, **extra}}


def dispatch(name, arguments):
    tool = TOOLS.get(name)
    if tool is None:
        return fail(name, "unknown_tool", f"no tool named {name}", available=sorted(TOOLS))

    try:
        args = json.loads(arguments)
    except (json.JSONDecodeError, TypeError) as exc:
        return fail(name, "bad_arguments_json", str(exc), received=str(arguments)[:200])

    if not isinstance(args, dict):
        return fail(name, "bad_arguments_json", "arguments must be a JSON object", received=str(arguments)[:200])

    required = tool["schema"]["function"]["parameters"].get("required", [])
    missing = [key for key in required if key not in args]
    if missing:
        return fail(
            name,
            "missing_argument",
            f"missing: {', '.join(missing)}",
            expected=required,
            received=list(args),
        )

    try:
        return ok(name, tool["handler"](**args))
    except FileNotFoundError:
        return fail(name, "file_not_found", f"no file at {args.get('path')}", path=args.get("path"))
    except requests.Timeout:
        return fail(name, "timeout", "the server did not answer in time")
    except requests.RequestException as exc:
        return fail(name, "connection_error", str(exc)[:200], url=args.get("url"))
    except Exception as exc:
        return fail(name, "tool_crashed", f"{type(exc).__name__}: {exc}"[:200])


def call_model(messages):
    api_key = os.environ["NVIDIA_API_KEY"]
    resp = requests.post(
        API_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": MODEL,
            "messages": messages,
            "tools": TOOL_SCHEMAS,
            "max_tokens": 512,
            "temperature": 1,
            "top_p": 0.95,
        },
        timeout=60,
    )
    print("status:", resp.status_code)
    data = resp.json()
    if not resp.ok:
        print("error:", data.get("error", data))
        raise SystemExit(1)
    return data["choices"][0]["message"]


def run(task):
    messages = [{"role": "user", "content": task}]

    for step in range(1, MAX_STEPS + 1):
        before = len(messages)
        message = call_model(messages)
        calls = message.get("tool_calls") or []

        if not calls:
            print(f"step {step} final  messages {before}  stop: no tool_calls")
            print("reply:", message.get("content"))
            return message.get("content")

        messages.append(message)
        for call in calls:
            name = call["function"]["name"]
            args = call["function"]["arguments"]
            result = dispatch(name, args)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )
            print(f"step {step} tool_call  {name}  ok {result['ok']}  messages {before} -> {len(messages)}")
            print("tool result:", json.dumps(result, ensure_ascii=False))

    print(f"max_steps {MAX_STEPS} reached  messages {len(messages)}")
    return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["success", "failure"], default="failure")
    args = parser.parse_args()

    if args.mode == "success":
        task = "請實際使用 http_get 抓取 https://example.com，回報 status_code 與頁面內容摘要。"
    else:
        task = (
            "請先實際呼叫 read_file，讀取目前工作資料夾中不存在的 "
            "week4_missing_notes.txt。若失敗，請根據 tool result 的錯誤資訊，"
            "接著實際呼叫 http_get 抓取 https://example.com；"
            "最後說明讀檔錯誤類型，以及抓取網頁是否成功。"
            "請一次只要求一個工具。"
        )
    run(task)
