"""115-backend Week 3: agent loop and message state."""

import json
import os

import requests

API_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
MODEL = "minimaxai/minimax-m3.1-flash"
MAX_STEPS = 5

HTTP_GET_TOOL = {
    "type": "function",
    "function": {
        "name": "http_get",
        "description": "Fetch a URL with HTTP GET. Return status code and a short body summary.",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Absolute http(s) URL to fetch.",
                }
            },
            "required": ["url"],
        },
    },
}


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
            "tools": [HTTP_GET_TOOL],
            "max_tokens": 512,
            "temperature": 1,
            "top_p": 0.95,
        },
        timeout=60,
    )

    print("status:", resp.status_code)

    if not resp.ok:
        print("error content-type:", resp.headers.get("content-type"))
        print("error body:", repr(resp.text[:1000]))
        raise SystemExit(1)

    try:
        data = resp.json()
    except requests.exceptions.JSONDecodeError:
        print("Invalid JSON:", repr(resp.text[:1000]))
        raise SystemExit(1)

    return data["choices"][0]["message"]



def http_get(url):
    resp = requests.get(url, timeout=10)
    return {
        "status_code": resp.status_code,
        "body_summary": resp.text[:120],
    }


def dispatch(name, arguments):
    if name != "http_get":
        raise ValueError(f"unknown tool: {name}")
    args = json.loads(arguments)
    return http_get(args["url"])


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

        # Preserve the assistant's original tool_calls before appending results.
        messages.append(message)
        for call in calls:
            name = call["function"]["name"]
            args = call["function"]["arguments"]
            print(f"step {step} proposed: {name} {args}")
            result = dispatch(name, args)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )
            print(f"step {step} tool_call  {name}  messages {before} -> {len(messages)}")
            print("tool result:", json.dumps(result, ensure_ascii=False))

    print(f"max_steps {MAX_STEPS} reached  messages {len(messages)}")
    return None


if __name__ == "__main__":
    run(
        "請依序使用 http_get 抓取 https://example.com 和 https://example.org。"
        "每次只提出一個工具呼叫，拿到第一頁的結果後才抓第二頁。"
        "兩頁都抓過後，再用兩句話比較內容。"
    )
