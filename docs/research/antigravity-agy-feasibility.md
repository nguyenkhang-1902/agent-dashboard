# Track B — Antigravity `agy` headless: khả thi làm executor cho agent-dashboard?

**Ngày:** 2026-12-02 · **Máy:** Windows 11 (laptop NK) · **Verdict:** ✅ **KHẢ THI** (có headless CLI) — **nhưng vướng 3 rào:** chưa cài, bug Windows piping, và **chính sách Google cấm wrap vào agent khác ở gói consumer**.

> ⚠️ Kết luận này **lật** phân tích trước ("Antigravity chỉ là IDE GUI, không có CLI headless"). Phân tích đó đúng với bản IDE đã cài, nhưng Google có **CLI riêng tên `agy`** (cài tách), và `agy` **có** chế độ headless `-p`.

---

## 1. Bằng chứng trên máy

| Kiểm tra | Kết quả |
|---|---|
| `command -v agy` / `where agy` | ❌ **Không có** — `agy` CLI **chưa cài** |
| `Get-Command *antigravity*` | ✅ `antigravity-ide.cmd` tại `…\AppData\Local\Programs\Antigravity IDE\bin` |
| Bản chất `antigravity-ide.cmd` | Launcher VS Code chuẩn: `"Antigravity IDE.exe" "…\resources\app\out\cli.js" %*` + `ELECTRON_RUN_AS_NODE=1` → **chỉ mở GUI / cài extension / tunnel**, KHÔNG orchestrate |
| `package.json` | `Antigravity IDE` **v1.107.0**, author **Google**, Electron + `@vscode/*`, agent chạy in-IDE qua `@exa/agent-ui-toolkit` + connectrpc |
| `product.json` | `applicationName: antigravity-ide`, `serverApplicationName: antigravity-ide-server`, `tunnelApplicationName: antigravity-tunnel` |

**Kết:** IDE đã cài = fork VS Code, `antigravity-ide` là CLI-launcher GUI (giống `code.cmd`), **không** phải cái ta cần. Cái ta cần là **`agy`** — binary khác, **chưa có trên máy**.

---

## 2. `agy` CLI — chế độ headless (tra web, nhiều nguồn)

- **Cài** (Windows): `irm https://antigravity.google/cli/install.ps1 | iex` hoặc `winget install Google.AntigravityCLI`. Binary vào `C:\Users\<you>\AppData\Local\agy\bin`, config `~/.gemini/antigravity-cli/`.
- **Headless (print mode):**
  ```
  agy -p "prompt" --output-format json [--json-schema <file>]
  ```
  `--output-format` ∈ `text|json|stream-json`. Status JSON: `SUCCESS|ERROR|CANCELED|INTERRUPTED|INVALID|WAITING|RUNNING`; exit 0 = success.
- **Flags hữu ích cho driver:** `--mode accept-edits|auto|plan`, `--model`, `--effort`, `--continue`/`-c` + `--conversation` (multi-turn!), `--add-dir <workdir>`, `--print-timeout`, `--dangerously-skip-permissions`.
- **Auth:** đọc system keyring → fallback Google Sign-In qua browser **1 lần**; headless **tái dùng cred cache**. "Access rides on your Google account and AI plan" (Pro/Ultra tăng limit). → Khớp mô hình dashboard "chạy bằng subscription, không dùng API key".
- **Model account này có thể gọi:** `agy models` liệt kê (vd `gemini-3.x-flash`, có cả Claude Sonnet/Opus, GPT-OSS tùy account).

---

## 3. 3 cái bẫy phải biết TRƯỚC khi code driver

1. **🐛 Bug piping Windows (#76):** `agy` gate stdout bằng `isatty()`. Khi stdout **bị pipe** (subprocess thường thế) → **in rỗng, exit 0**, mất sạch output. Fix quanh **agy 1.2.11** (self-report, Sep 2026); bản cũ vẫn lỗi. → Driver subprocess ngây thơ sẽ nhận chuỗi rỗng mà tưởng OK.
   - **Cách né:** (a) ép agy ≥ 1.2.11 rồi pipe thẳng + `--output-format json`; hoặc (b) chạy qua **ConPTY** (pseudo-tty). Có sẵn lib cộng đồng **`agy-headless-bridge`** (pip, MIT): `from agy_headless_bridge import run; run(prompt, model=…, add_dirs=…)` → trả text; kèm luôn **MCP server** (`agy-mcp-server`, tools `agy_ask`/`agy_research`). Khỏi tự viết ConPTY.
2. **🔒 Headless không trả lời được prompt duyệt tool:** agent cần sửa file/chạy lệnh → headless **soft-deny, im lặng, vẫn exit 0** (chả làm gì mà báo SUCCESS). Muốn executor thật sự ghi code phải `--mode auto` + `--dangerously-skip-permissions`. ⚠️ Flag này **bỏ hết hàng rào an toàn** — phải chạy trong sandbox/workdir giới hạn (`--add-dir`), cân nhắc kỹ.
3. **⚖️ CHÍNH SÁCH Google (quan trọng nhất):** FAQ (qua forum ai.google.dev) nói **gói consumer KHÔNG hỗ trợ**: "wrapping agy inside third-party coding agents or applications", và "delegating tasks to `agy -p`/`agy acp` from another AI coding agent (e.g. Claude/Codex invoke agy as a worker)". **Dùng agy trong script/CI của CHÍNH BẠN cho task bạn tự khởi động** thì **được**.
   → Dashboard cho agent **tự chạy turn-loop gọi agy** nằm đúng vùng xám "wrap agy vào app/agent khác". Rủi ro: vi phạm ToS → khóa/limit account. **Phải tự quyết/hỏi Google trước khi phụ thuộc.** *(Chưa verify trực tiếp FAQ — nên tự đọc lại tại antigravity.google.)*

> `agy remote-control start` = daemon nền (systemd/LaunchAgent/Scheduled Task) nhưng là **remote-UI tunnel** (drive từ browser), **KHÔNG** phải prompt-in/JSON-out → không dùng làm driver.

---

## 4. Đường "được phép chính thức": Gemini API Antigravity Agent

Nếu ngại vùng xám ToS: Google có **"Antigravity agent" qua Interactions API** (`generativelanguage.googleapis.com/v1beta/interactions`), chạy trong sandbox Linux của Google, stream SSE, hủy được. **Nhưng** = **API key + pay-as-you-go theo token** (khác hẳn chạy bằng subscription). Preview, schema còn đổi.

**Trade-off:**
| Hướng | Auth/Chi phí | Hợp dashboard? | Rủi ro |
|---|---|---|---|
| **A. Local `agy -p`** (giống `drivers_gemini.py`) | Subscription, 1 lần sign-in | Rất hợp mô hình hiện tại | Bug Windows + **ToS vùng xám** |
| **B. `agy-headless-bridge`** (pip) | Như A | Hợp, né bug sẵn + có MCP | Như A + thêm dep bên thứ 3 |
| **C. Gemini Interactions API** | API key, tính tiền token | Phải sửa mô hình "no API key" | ToS sạch, nhưng tốn tiền + preview |

**Khuyến nghị:** nếu làm, bắt đầu **B** (dùng `agy-headless-bridge` để né bug Windows + có sẵn `run()`), trong môi trường test, **sau khi đã quyết xong câu ToS**. Nếu cần "đúng luật" tuyệt đối cho prod → **C**.

---

## 5. Phác thảo driver (nếu quyết làm hướng A/B — giống `drivers_gemini.py`)

```python
# ponytail: dùng lib agy-headless-bridge thay vì tự viết ConPTY/parse
# Cần: user `agy` interactive 1 lần để cache cred; agy >= 1.2.11
def run_agy_turn(prompt: str, workdir: str, model: str | None = None) -> dict:
    # Option B: from agy_headless_bridge import run; text = run(prompt, add_dirs=[workdir], model=model)
    # Option A (agy >= 1.2.11, pipe thẳng):
    cmd = ["agy", "-p", prompt, "--output-format", "json",
           "--mode", "auto", "--add-dir", workdir]
    if model: cmd += ["--model", model]
    # --dangerously-skip-permissions nếu cần agent ghi file (CÂN NHẮC an toàn)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    data = json.loads(out.stdout)           # {status, text, ...}
    return {"ok": data["status"] == "SUCCESS", "text": data.get("text", "")}
```
- Multi-turn (turn-loop của dashboard): giữ `--conversation <id>` + `--continue` giữa các turn.
- **Checklist trước khi tin driver:** (1) `agy --version` ≥ 1.2.11; (2) test `agy -p "hi" --output-format json | cat` ra JSON không rỗng; (3) xác nhận agent **thật sự** ghi được file (không soft-deny im lặng).

---

## RÀNG BUỘC đã giữ
- ❌ **Không cài gì** — `agy` CLI vẫn chưa cài; chỉ đọc file IDE có sẵn + tra web. Muốn thử thật phải cài `agy` (hỏi user trước).
- ❌ **Không push.** File này commit local trong worktree.

## Nguồn
- https://github.com/rhishi99/agy-headless-bridge (bug #76 + ConPTY + MCP)
- https://antigravity.google/docs/remote-control/ (daemon remote-UI, không phải headless prompt)
- https://continuumcode.ai/guides/antigravity-cli/ (install + flags headless)
- https://discuss.ai.google.dev/t/clarifying-headless-agy-cli-usage-with-gemini-subs-not-api/203835 (giới hạn ToS consumer)
- https://ai.google.dev/gemini-api/docs/antigravity-agent (Interactions API chính thức)
