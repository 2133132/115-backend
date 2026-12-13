# 115-backend

後端課程 **Agent Runtime 六週實作**紀錄。這個儲存庫依照課程進度，從單次模型 API 呼叫，逐步加入工具呼叫、執行迴圈和錯誤處理。

## 執行環境與操作方式

- Python：3.12.11（Windows / MSYS2）
- 套件：`requests`
- 模型：`minimaxai/minimax-m3.1-flash`
- API：`POST https://integrate.api.nvidia.com/v1/chat/completions`
- 認證：由環境變數 `NVIDIA_API_KEY` 讀取；**金鑰不寫進程式或上傳 GitHub**。

在本機 PowerShell 進入作業資料夾：

```powershell
cd C:\Users\user\115-backend
```

若已沿用本課程建立的虛擬環境（位於上一層的 `backend-venv`），可以使用下列方式確認套件與執行程式：

```powershell
..\backend-venv\bin\python.exe -m pip show requests
```

新開 PowerShell 時，需重新設定 `NVIDIA_API_KEY`。可使用隱藏輸入方式（**不要公開金鑰或終端機輸入畫面**）：

```powershell
$secureKey = Read-Host "NVIDIA API Key" -AsSecureString
$env:NVIDIA_API_KEY = [System.Net.NetworkCredential]::new("", $secureKey).Password
Remove-Variable secureKey
```

設定後只檢查是否有值與格式，不印出完整金鑰：

```powershell
$env:NVIDIA_API_KEY.Length
$env:NVIDIA_API_KEY.StartsWith("nvapi-")
```

## Week 1：Single Call（單次模型呼叫）

### 實作內容

- 程式：[`week1_single_call.py`](week1_single_call.py)
- 使用 Python `requests.post()` 呼叫 NVIDIA Chat Completions API。
- 送出 `model`、`messages`、`max_tokens`、`temperature`、`top_p`，讀取回傳的 JSON。
- 用 `resp.status_code` 觀察 HTTP 狀態碼，模型文字在 `choices[0].message.content`。

### HTTP Request 觀察

| 欄位 | 內容 |
| --- | --- |
| Method | `POST` |
| URL | `https://integrate.api.nvidia.com/v1/chat/completions` |
| Authorization | `Bearer` + 從環境變數讀取的 API Key（不公開實際值） |
| Content-Type | `application/json` |
| Model | `minimaxai/minimax-m3.1-flash` |
| 使用者問題 | 「用一句話說明什麼是 HTTP」 |

### HTTP Response 與除錯紀錄

初次測試曾收到：

```text
status: 401
{
  "status": 401,
  "title": "Unauthorized",
  "detail": "Invalid JWT serialization: Missing dot delimiter(s)"
}
```

檢查發現當時複製的驗證憑證不符合預期格式，重新取得 NVIDIA API Key 並設定 PowerShell 環境變數後，成功取得：

```text
status: 200
```

**觀察：** 401 表示請求在認證階段遭拒；200 表示 HTTP 請求成功處理。應先讀取 Response Status Code，再看 Response Body 的錯誤內容或模型回覆。

## Week 2：Tool Dispatch（工具描述與分派）

### 實作內容

- 程式：[`week2_tool_dispatch.py`](week2_tool_dispatch.py)
- 觀察紀錄：[`week2_tool_use_log.md`](week2_tool_use_log.md)
- 在第一次模型請求的 `tools` 欄位宣告 `http_get` 工具（名稱、說明、參數 schema）。
- 模型回傳 `tool_calls`，Python 解析 `function.arguments`，再用 `requests.get()` 抓取網頁。
- Python 把工具結果加入 `messages`，其中 `role: "tool"` 的 `tool_call_id` 必須對應模型所給的 `id`，再呼叫模型取得最終回答。

### 測試結果

```text
模型建議: {"url":"https://example.com"}
程式執行: {"status_code": 200, "body_summary": "<!doctype html><html lang=en>..."}
status: 200
reply: 抓取成功（HTTP 200）...
```

**觀察：** 模型只提出呼叫工具的建議，實際 HTTP GET 是 Python 執行的；模型第二次收到工具結果後才產生最後回答。

## Week 3：Agent Loop（執行迴圈與對話狀態）

### 實作內容

- 程式：[`week3_agent_loop.py`](week3_agent_loop.py)
- 執行紀錄：[`week3_agent_loop.log`](week3_agent_loop.log)
- 將 Week 2 的兩段式請求改成迴圈，允許模型多次要求使用 `http_get`。
- 每輪把含 `tool_calls` 的 assistant 訊息與對應的 `role: "tool"` 結果依序追加至 `messages`。
- 當回應沒有 `tool_calls` 時正常停止；以 `MAX_STEPS` 防止無限呼叫。

### 實際測試：依序抓取兩個網站

```text
status: 200
step 1 proposed: http_get {"url":"https://example.com"}
step 1 tool_call  http_get  messages 1 -> 3
tool result: {"status_code": 200, "body_summary": "<!doctype html>..."}
status: 200
step 2 proposed: http_get {"url":"https://example.org"}
step 2 tool_call  http_get  messages 3 -> 5
tool result: {"status_code": 200, "body_summary": "<!doctype html>..."}
status: 200
step 3 final  messages 5  stop: no tool_calls
reply: 兩頁皆回傳 HTTP 200 ...
```

| 步驟 | 模型行為 | `messages` 數量 | 結果 |
| --- | --- | --- | --- |
| 1 | 要求 `http_get` 抓 example.com | 1 → 3 | HTTP 200 |
| 2 | 要求 `http_get` 抓 example.org | 3 → 5 | HTTP 200 |
| 3 | 沒有新的 `tool_calls` | 5 | 輸出最終回答並停止 |

**觀察：** `messages` 保存迄今的歷史，每次模型呼叫都會重新送出。每次一個工具呼叫，會增加一筆 assistant 訊息和一筆 tool 訊息。工具只回傳 HTML 前 120 個字元，因此模型回答中超出該摘要的網頁細節，不能視為已由工具完整驗證。

### 執行指令

```powershell
..\backend-venv\bin\python.exe .\week3_agent_loop.py 2>&1 | Tee-Object -FilePath .\week3_agent_loop.log
```

## Week 4：Multi-tools（多工具與錯誤回填）

### 實作內容

- 程式：[`week4_multi_tools.py`](week4_multi_tools.py)
- 成功紀錄：[`week4_success.log`](week4_success.log)
- 失敗後恢復紀錄：[`week4_failure.log`](week4_failure.log)
- 使用 `TOOLS` 註冊表管理 `http_get` 與 `read_file` 兩個工具。
- 工具回傳統一格式：成功為 `{"ok": true, ...}`；失敗為 `{"ok": false, "error": {"type": "..."}}`。
- 遇到檔案不存在等錯誤時，不讓未處理的例外中斷 Agent，而是把錯誤包裝成 tool result，交給模型決定下一步。

### 成功案例

```text
status: 200
step 1 tool_call  http_get  ok True  messages 1 -> 3
tool result: {"ok": true, "tool": "http_get", "result": {"status_code": 200, "body_summary": "<!doctype html>..."}}
status: 200
step 2 final  messages 3  stop: no tool_calls
```

Python 成功取得 `https://example.com` 的網頁摘要，模型收到工具結果後正常結束。

### 失敗後恢復案例

```text
status: 200
step 1 tool_call  read_file  ok False  messages 1 -> 3
tool result: {"ok": false, "tool": "read_file", "error": {"type": "file_not_found", "message": "no file at week4_missing_notes.txt", "path": "week4_missing_notes.txt"}}
status: 200
step 2 tool_call  http_get  ok True  messages 3 -> 5
tool result: {"ok": true, "tool": "http_get", "result": {"status_code": 200, "body_summary": "<!doctype html>..."}}
status: 200
step 3 final  messages 5  stop: no tool_calls
```

**觀察：** `read_file` 找不到 `week4_missing_notes.txt`，Python 產生 `file_not_found` 結果並回填。模型下一輪仍能要求 `http_get`，成功抓取網頁並總結前一次的錯誤。工具失敗與模型 API 成功是不同層次：即使某次工具回傳 `ok False`，對 NVIDIA API 的 HTTP 請求仍可能是 200。

### 執行指令

```powershell
..\backend-venv\bin\python.exe .\week4_multi_tools.py --mode success 2>&1 | Tee-Object -FilePath .\week4_success.log
..\backend-venv\bin\python.exe .\week4_multi_tools.py --mode failure 2>&1 | Tee-Object -FilePath .\week4_failure.log
```

> 安全提醒：這一週的 `read_file` 尚未實作完整路徑限制，僅用於受控的課堂測試；不要使用含有金鑰、密碼或個資的檔案作為讀取目標。正式路徑限制與 trace 護欄將在後續週次處理。

## 目前進度

| 週次 | 主題 | 測試狀態 |
| --- | --- | --- |
| Week 1 | Single Call | 已測試成功 |
| Week 2 | Tool Dispatch | 已測試成功 |
| Week 3 | Agent Loop | 已測試成功，具有多步執行 log |
| Week 4 | Multi-tools | 已測試成功，具有成功與失敗 log |
| Week 5 | Trace / 安全邊界 | 尚未實作 |
| Week 6 | CLI Agent 整合 | 尚未實作 |

以上為本機實際測試結果；各週程式與 log 需分別上傳到 GitHub，才會出現在儲存庫中。
