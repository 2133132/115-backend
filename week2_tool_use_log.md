# Week 2 — 工具描述與分派（Tool Dispatch）執行紀錄

## 一、實作資訊

- 程式：`week2_tool_dispatch.py`
- 使用模型：`minimaxai/minimax-m3.1-flash`
- 模型 API：`POST https://integrate.api.nvidia.com/v1/chat/completions`
- 工具：`http_get`（Python 使用 `requests.get()` 實際發送 GET）
- 測試任務：用 `http_get` 抓取 `https://example.com`，再用一句話說明看到的內容。

## 二、流程與證據

| 步驟 | 模型建議 / API 訊息 | Python 實際執行 / 觀察 |
| --- | --- | --- |
| 第一次模型 API 回應 | `tool_calls` 指定 `http_get`，`arguments` 包含 `{"url":"https://example.com"}` | 此時模型只提出使用工具的建議，尚未執行 HTTP GET。 |
| 工具執行 | 呼叫 ID：`call-af8ac2e3-8838-43bc-a853-49f5fa9101a5` | `requests.get("https://example.com")`，回傳 `status_code: 200`，擷取 HTML 前 120 字元。 |
| 第二次模型 API 請求 | 程式將原本的 assistant `tool_calls` 訊息，以及 `role: "tool"` 的結果加入 `messages`；`tool_call_id` 使用相同的呼叫 ID。 | 程式碼會將工具執行結果序列化成 JSON，帶入第二次 `call_model(messages)`；第二次請求不傳 `tools`。 |
| 第二次模型 API 回應 | 終端機顯示 `status: 200` 與最終 `reply` | AI 根據回填的工具結果生成文字回答。 |

## 三、第一次回應：模型建議的工具呼叫（實際輸出）

```json
{
  "id": "call-af8ac2e3-8838-43bc-a853-49f5fa9101a5",
  "type": "function",
  "function": {
    "name": "http_get",
    "arguments": "{\"url\":\"https://example.com\"}"
  }
}
```

> `function.arguments` 是 JSON 字串，程式使用 `json.loads()` 將它解析為 Python 資料。第一筆 API 的 `status:` 行沒有包含在本次貼出的終端輸出中，但程式已成功取得並處理 `tool_calls`。

## 四、工具執行結果（實際輸出）

```text
模型建議: {"url":"https://example.com"}
程式執行: {"status_code": 200, "body_summary": "<!doctype html><html lang=en><head><meta charset=utf-8><link rel=icon href=data:,><meta name=viewport content=\"width=dev"}
```

其中 `status_code: 200` 是 Python 發出的 **HTTP GET 請求** 回傳的狀態碼，與 NVIDIA 模型 API 的 HTTP 狀態碼是不同的請求。

## 五、第二次請求的工具訊息（依程式碼還原）

```json
{
  "role": "tool",
  "tool_call_id": "call-af8ac2e3-8838-43bc-a853-49f5fa9101a5",
  "content": "{\"status_code\": 200, \"body_summary\": \"<!doctype html>...\"}"
}
```

> 上面的 `content` 用 `...` 省略部分 HTML，僅示意回填結構；不是額外擷取的終端輸出。程式先 `messages.append(first)`，再加入工具結果後，才發出第二次模型請求。

## 六、第二次回應（實際輸出）

```text
status: 200
reply: 抓取成功（HTTP 200），我看到的是 Example Domain 的標準示範頁面，包含一行「Example Domain」標題、說明文字與一個指向 iana.org 的「More information...」連結。
```

## 七、觀察心得與安全處理

1. **模型不直接執行工具：** AI 回傳 `tool_calls`，Python 透過 `dispatch()` / `http_get()` 真正執行 GET。
2. **兩次模型 API 呼叫：** 第一次取得工具建議；第二次將工具結果回填後取得最終回答。中間還有 Python 自己發出的網頁 GET 請求。
3. **ID 對應：** `role: "tool"` 的 `tool_call_id` 必須對應第一筆 `tool_calls` 的 `id`。
4. **HTTP 狀態碼：** 抓取網頁的 GET 得到 `200`；第二次模型 API 請求也得到 `200`。
5. **結果限制：** 程式只回傳 HTML 前 120 字元；最終回答提到的頁面標題與連結，未完全顯示在這段摘要裡，因此這些細節不應視為單靠工具摘要就已驗證。
6. **API Key 安全：** 程式透過 `NVIDIA_API_KEY` 環境變數取得金鑰，紀錄沒有包含金鑰明文。

