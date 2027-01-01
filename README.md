# 115-backend｜Agent Runtime 六週整合

這份作業將 Week 1～6 的概念整理成一套可由命令列啟動的 Agent Runtime。使用者提供任務後，程式向 NVIDIA 的 Chat Completions API 送出請求，接受模型建議的工具呼叫，執行工具，將結果回填至 `messages`，直到模型不再要求工具或達到執行上限。

課程教材：[從模型 API 到執行迴圈：六週實作](https://gloomcheng.github.io/115-backend/agent-runtime/)。Week 1～4 的個別練習檔與測試 log 保留在儲存庫；期末整合入口為 **`harness.py`**。

## 1. 安裝與啟動（Windows PowerShell）

### 模型設定

本專題使用 NVIDIA 提供的 Chat Completions API。

- Week 1～4：`minimaxai/minimax-m3.1-flash`
- Week 5～6 期末整合：`nvidia/nemotron-3.5-lightning-30b-a3b`

期末整合初期使用 MiniMax 時，模型 API 持續發生 `ReadTimeout`。經過基本 API 測試與更換模型後，確認 Nemotron 可以正常回傳 HTTP 200，並成功完成完整的 Agent Runtime 工具呼叫流程。

```powershell
cd C:\Users\user\115-backend
..\backend-venv\bin\python.exe -m pip install -r requirements.txt
```

若是另一台有標準 Python 的電腦，可在儲存庫建立新的虛擬環境並安裝套件：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

執行**真實 NVIDIA API** 前，先在目前的 PowerShell 設定 API Key；請使用自己產生的完整金鑰，避免把它貼進聊天、檔案或 GitHub：

```powershell
$env:NVIDIA_API_KEY = Read-Host '請貼上 NVIDIA API Key'
$env:NVIDIA_API_KEY.Length
$env:NVIDIA_API_KEY.StartsWith('nvapi-')
```

> 輸入時會顯示金鑰，請勿截圖或公開該畫面。也可以改用 PowerShell 安全輸入（SecureString）方式儲存。若長度為 1，代表貼入失敗，需要重新設定；之前的 Week 3 曾遇過這個問題。

### A. 老師可以直接執行的整合範例

```powershell
..\backend-venv\bin\python.exe .\harness.py "First use read_file to read missing_notes.txt. If the file is missing, use http_get to fetch https://example.com. Then explain the results of both tools." --model-timeout 90 --trace traces/verified_nemotron.jsonl
```

預期過程：`read_file` 產生 `file_not_found` → 錯誤以 `role: "tool"` 回填 → 模型呼叫 `http_get` → 得到 HTTP 狀態碼與網頁前 120 個字元 → 模型產生最後回覆。模型每次決策不完全固定，**請以實際輸出與 trace 為準**。

另一個沒有錯誤的成功範例：

```powershell
..\backend-venv\bin\python.exe .\harness.py "用 http_get 抓取 https://example.com，再用一句話描述回傳狀態與 HTML 開頭。" --trace traces/verified_success.jsonl
```

如果是在 Linux／macOS，改用 `python3 harness.py "任務描述"`，並在 shell 中設定 `NVIDIA_API_KEY`。

### B. 不需要 API Key 的離線展示

```powershell
..\backend-venv\bin\python.exe .\harness.py "先讀筆記，失敗就抓網頁" --demo --scenario recovery --trace traces/demo_after_guard.jsonl
```

`--demo` 使用固定劇本模擬模型回應，`http_get` 回傳**模擬的 HTTP 200 與 HTML**；它用於測試迴圈、錯誤回填及護欄。**離線展示不等於已成功呼叫 NVIDIA API**，不能把它當成真實模型輸出的證據。

## 2. 六週功能對照

| 週次 | 已整合功能 | 原始練習／驗證 |
| --- | --- | --- |
| Week 1 | `requests.post()` 向 NVIDIA API 傳送 `model`、`messages`，讀取 HTTP status 與模型回應 | `week1_single_call.py`；曾觀察認證錯誤 401 和成功 200 |
| Week 2 | 用 `tools` schema 宣告 `http_get`，解析 `tool_calls` 的 `name` 與 JSON 字串 `arguments` | `week2_tool_dispatch.py`、`week2_tool_use_log.md` |
| Week 3 | Agent Loop：原樣加入 assistant tool call，再加入每一筆 `role: "tool"` 結果；沒有 `tool_calls` 才正常停止 | `week3_agent_loop.py`、`week3_agent_loop.log`；messages：1→3→5 |
| Week 4 | `read_file`、`http_get` 兩種工具；統一成功／錯誤回填格式 | `week4_multi_tools.py`、`week4_success.log`、`week4_failure.log` |
| Week 5 | JSONL trace、步數上限、工具逾時、讀檔範圍、網站 allowlist、`--dry-run` | `harness.py`、`traces/*.jsonl`、`tests/test_harness.py` |
| Week 6 | 一個 CLI 入口啟動整個任務，不需要手動接第二次模型呼叫 | `harness.py "任務描述"` |

資料流：

```text
user task
   └─ POST /v1/chat/completions (messages + tools)
           ├─ no tool_calls → final answer / stop
           └─ tool_calls → validate / dispatch
                    ├─ http_get → HTTP GET → status_code + body_summary
                    └─ read_file → scoped file read → text 或 error
                              ↓
                       append assistant tool_calls
                       append role=tool, tool_call_id=原始 id
                              ↓
                      下一輪 POST（帶上全部 messages）
```

## 3. 工具與限制

| 工具 | 輸入參數 | 輸出結果 | 限制 |
| --- | --- | --- | --- |
| `http_get` | `{"url": "https://example.com"}` | `status_code`、`body_summary`（前 120 字元） | 只能用 HTTPS，預設允許 `example.com` 與 `example.org`；不跟隨轉址；預設 10 秒逾時 |
| `read_file` | `{"path": "notes.txt"}` | `path`、`text`（前 200 字元） | 限定在 `data/` 目錄及其子目錄；只能讀取 `.txt`、`.md`；阻擋 `..`、絕對路徑及跳出目錄的 symlink |

`dispatch()` 會先檢查工具名稱、JSON 參數、必填欄位及參數型別；失敗時回傳 JSON：

```json
{"ok": false, "tool": "read_file", "error": {"type": "file_not_found", "message": "no file at missing_notes.txt", "path": "missing_notes.txt"}}
```

成功結果也有一致的外層結構：

```json
{"ok": true, "tool": "http_get", "result": {"status_code": 200, "body_summary": "<!doctype html>..."}}
```

HTTP GET 回傳 404 仍表示工具成功取得 HTTP 回應：`ok: true`、`status_code: 404`，模型可自行根據狀態碼處理。`timeout`、`file_not_found`、`unknown_tool`、`bad_arguments_json` 等情況則以 `ok: false` 回填，不讓整個迴圈因工具錯誤而中斷。

### 參數與護欄

```powershell
# 最多 3 輪，每次網站 GET 最多等待 5 秒
..\backend-venv\bin\python.exe .\harness.py "用 http_get 抓取 https://example.com" --max-steps 3 --timeout 5

# dry-run：只預覽模型提出的第一次工具呼叫，不執行工具（真實模式仍會呼叫模型 API）
..\backend-venv\bin\python.exe .\harness.py "先用 read_file 讀取 notes.txt" --dry-run --trace traces/verified_dry_run.jsonl

# 無需金鑰的 dry-run（模擬模型）
..\backend-venv\bin\python.exe .\harness.py "讀筆記" --demo --dry-run --trace traces/demo_dry_run.jsonl
```

`--read-root` 可設定允許讀取的目錄（預設 `data/`）；`--allow-host` 可明確指定 HTTPS 主機名稱（例如 `--allow-host example.com`），如設定此選項會使用指定清單。模型請求本身預設 `--model-timeout 60` 秒。每次最多 `--max-steps 6` 輪；達到上限會以 `stop: max_steps` 結束。

安全提醒：金鑰只從 `NVIDIA_API_KEY` 讀取，不會印出或存進 trace。Trace 使用基本敏感字串遮蔽，但**無法保證辨識所有私人資料**。請自行檢查即將上傳的 trace；不要讀取含有密碼、Token、個資的文字檔，也不要把 `.env` 上傳。

## 4. Step / Trace（Week 5）

每次執行會把事件依序寫入 UTF-8 的 JSONL 檔案（一行一個 JSON）。每一行帶有 `step` 與 `event`，可觀察：

- `start`：執行模式、`max_steps`、timeout、可讀檔案根目錄。
- `model_request`：POST 路徑、送出前的 `messages` 數量、提供的工具名稱。
- `model_response`：HTTP status、`finish_reason`、回傳幾筆 tool call。
- `tool_proposed`：模型選擇的工具、參數與 `tool_call_id`。
- `tool_result`：`ok` 成功／失敗及工具結果、回填後的訊息數。
- `duplicate_block`：自訂設計阻擋重複工具呼叫。
- `stop`：`no_tool_calls`（正常完成）、`max_steps`（上限）、`max_tokens`（模型輸出被截斷）、`dry_run`、`model_error` 等。

Trace 不記錄 Authorization Header，也不寫完整對話歷史；`read_file` 與 HTTP 回應皆截斷。工具回傳仍可能含私人資訊，送交前應人工檢查。

## 5. 自己增加的設計：阻止重複工具呼叫

設計動機：模型可能反覆呼叫**同一個工具、相同參數**，造成不必要的 GET 或重複讀檔。本專題預設儲存已呼叫過的 `(tool name, canonical JSON arguments)`，如果再次看到完全相同的呼叫，就不再次執行，而回填：

```json
{"ok": false, "tool": "read_file", "error": {"type": "repeated_tool_call", "message": "same tool and arguments were already called"}}
```

為了用**相同任務**比較修改前／後，程式提供 `--allow-repeat`：關閉防重複規則，作為「修改前」。離線展示使用固定劇本，模型先兩次要求讀取 `missing_notes.txt`，再要求抓取 `https://example.com`。測試指令：

```powershell
# 修改前：允許兩次 read_file 真的執行
..\backend-venv\bin\python.exe .\harness.py "先讀筆記，失敗就抓網頁" --demo --scenario recovery --allow-repeat --trace traces/demo_before_guard.jsonl

# 修改後：第二次相同 read_file 被擋下
..\backend-venv\bin\python.exe .\harness.py "先讀筆記，失敗就抓網頁" --demo --scenario recovery --trace traces/demo_after_guard.jsonl
```

兩份模擬 trace 的差異如下：

| 觀察位置 | 修改前：`--allow-repeat` | 修改後：預設防重複 |
| --- | --- | --- |
| Step 1 `read_file` | `file_not_found` | `file_not_found` |
| **Step 2 `read_file`** | **再次真正執行**，仍得到 `file_not_found` | **`duplicate_block`**，回填 `repeated_tool_call`；沒有重讀 |
| Step 3 `http_get` | 模擬成功 | 模擬成功 |
| Step 4 `stop` | `no_tool_calls` | `no_tool_calls` |

辨識差異的證據：`traces/demo_after_guard.jsonl` 的 **`step: 2, event: "duplicate_block"`** 與緊接的 `tool_result.error.type: "repeated_tool_call"`。對照 `traces/demo_before_guard.jsonl` 的 Step 2，只有 `file_not_found`，沒有 `duplicate_block`。

上述「修改前後比較」是離線**可重現的模擬測試**，並非宣稱 NVIDIA 模型必定提出兩次重複呼叫；真實模型的工具決策可能不同。

## 6. 測試資料、測試方式與繳交檔案

- 測試資料：`data/notes.txt`（可安全讀取的示範文字）。
- 單元測試：`tests/test_harness.py`（讀檔成功、路徑限制、參數錯誤、錯誤回填、重複呼叫、dry-run、步數上限等）。
- 測試輸出：`tests/test_results.txt`。本次本機執行 **14 項測試均通過**。
- 離線範例：`traces/demo_success.jsonl`、`demo_before_guard.jsonl`、`demo_after_guard.jsonl`、`demo_dry_run.jsonl`、`demo_max_steps.jsonl`。
### 真實 NVIDIA API 整合測試

已使用 `nvidia/nemotron-3.5-lightning-30b-a3b` 完成真實模型整合測試，執行紀錄為 `traces/verified_nemotron.jsonl`。

實際執行結果：

```text
step 1 model status: 200  tool_calls: 1
step 1 tool_call read_file ok False messages 1 -> 3
  error: file_not_found

step 2 model status: 200  tool_calls: 1
step 2 tool_call http_get ok True messages 3 -> 5

step 3 model status: 200  tool_calls: 0
stop: no_tool_calls
```

**測試分析：**

第一次工具呼叫嘗試讀取不存在的 `missing_notes.txt`，程式回傳 `file_not_found`。模型取得錯誤資訊後，第二次呼叫 `http_get`，成功抓取 `https://example.com`，取得 HTTP 200 與網頁內容摘要。

第三次模型呼叫沒有產生新的 `tool_calls`，因此 Agent 正常停止並輸出最終回答。

此測試證明 Agent Runtime 可以完成工具呼叫、錯誤處理、結果回填與多輪執行。實際執行紀錄與離線模擬紀錄分開保存，方便驗收。

本機測試指令：

```powershell
..\backend-venv\bin\python.exe -m unittest discover -s tests -v
```

GitHub 儲存庫應包含：既有的 Week 1～4 檔案、`harness.py`、`requirements.txt`、`.gitignore`、`data/notes.txt`、`tests/test_harness.py`、`tests/test_results.txt`、`traces/` 的示範與實際執行紀錄、這份 `README.md`。請勿上傳 `.env`、虛擬環境、API Key 或個人資料。
期末整合已使用 Nemotron 模型完成驗證，成功執行的 trace 為 `traces/verified_nemotron.jsonl`。此檔案需經過敏感資訊檢查後上傳 GitHub，供老師確認真實模型呼叫、工具執行、錯誤回填及正常停止的完整流程。

### 已知限制

1. 本程式只支援同步兩種工具（HTTP GET 與文字檔讀取），不支援寫檔或執行系統指令。
2. 網頁摘要只留前 120 字元；模型若提出超出摘要可驗證的細節，應再次查證。
3. `--dry-run` 只預覽第一輪工具呼叫即停止；真實模式仍需一次模型 API 請求。
4. `--demo` 只模擬模型及網頁 GET；真正 NVIDIA API 是否可用，須以使用者電腦上的 `verified_*.jsonl` 為準。
5. 若設定過於寬鬆的 `--allow-host` 或讀取範圍，仍可能帶來安全風險，應維持最小權限。

## 7. 繳交

本課的期末繳交只需貼上個人 GitHub **儲存庫首頁網址**：

**https://github.com/2133132/115-backend**

截止：**2027 年 1 月 8 日（五）23:59**。上傳並確認全部檔案後，再到學校作業區貼連結並按下繳交。
