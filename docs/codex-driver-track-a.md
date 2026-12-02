# Track A — Codex provider: nghiên cứu + scaffold

Ngày: 2026-12-02 · nhánh `feat/codex-driver` (chưa push). Mục tiêu: thêm OpenAI Codex
làm provider thứ 3 cho Team mode. Track A = **scaffold + test (fake)**; build đầy đủ +
smoke thật để sau khi user cài + login Codex.

## (a) Đánh giá repo `codex-plugin-cc`

- **Repo đúng:** `openai/codex-plugin-cc` (chính chủ OpenAI). Có nhiều fork trùng tên
  (XenoCoreGiger31, andyli953…) — bỏ qua. Chiều ngược lại: `claude-in-codex` (để Codex
  gọi Claude).
- **Nó làm gì:** plugin cho **Claude Code CLI** (cài qua plugin marketplace của Claude
  Code) để gọi Codex ngay trong terminal — code review, adversarial analysis, delegate
  task. Kiến trúc: một "companion script" (dispatcher) + lifecycle hooks quản một broker
  nói chuyện với **binary Codex cài sẵn trên máy**. Yêu cầu: Node ≥ 18.18, ChatGPT sub
  (kể cả Free) hoặc OpenAI API key.
- **Dùng được cho dashboard này không?** **Không trực tiếp.** Nó bám hệ plugin/hooks của
  Claude Code CLI (runtime Node), còn dashboard của ta là FastAPI driver `codex exec` qua
  subprocess. Không drop-in được, không có code để mượn nguyên.
- **Đáng mượn (về mặt thiết kế):** nó xác nhận đúng hướng tích hợp của ta —
  (1) **gọi binary Codex cài sẵn làm subprocess**, (2) **ủy quyền auth cho `codex login`
  của user** (ChatGPT sub hoặc API key), dashboard KHÔNG tự quản credential. Thiết kế
  `drivers_codex.py` đã theo đúng 2 điểm này.

## (b) `codex exec` — facts đã chốt (nguồn: developers.openai.com/codex)

- `codex exec "<prompt>"`: chạy headless. **In final message ra stdout**, progress ra
  **stderr** → stdout đã là reply sạch, **KHÔNG có envelope** như gemini `-o json`.
  `team.py._parse` tự lọc JSON từ text đó. (Khác hẳn gemini: không cần unwrap `.response`.)
- `--json`: đổi stdout thành JSONL events (thread.started/turn.completed/…) — **KHÔNG
  dùng** cho driver hội thoại (ta cần text thường, không phải event log).
- `-o/--output-last-message <file>`, `--output-schema <file>`: ghi final message / ép JSON
  Schema ra file. Chưa cần ở v1.
- `--sandbox read-only|workspace-write|danger-full-access`: docs mâu thuẫn về default →
  **pin tường minh**. Ta chọn `read-only` (reviewer đọc repo, không ghi/chạy — giống posture
  "default never auto-approves" của gemini).
- `--skip-git-repo-check`: chạy được ngoài git repo. Flag khác: `-C/--cd`, `-m/--model`.
  (Không dùng `--color`: stdout qua PIPE không phải TTY nên Codex đã không in ANSI; thêm flag
  chỉ rủi ro nếu tên flag khác trên `exec`.)
- `resume`: `codex exec resume --last "..."` hoặc `codex exec resume <SESSION_ID>`. (v1 chưa
  dùng — mỗi team turn là one-shot như gemini.)
- **Auth:** `codex login` (Sign in with ChatGPT) hoặc API key (`... | codex login
  --with-api-key`). `codex exec` tái dùng login đã lưu ở `~/.codex/auth.json`.
  `codex login status` exit 0 khi đã đăng nhập.
- **Windows:** codex thường là `.cmd` shim → **phải dùng full path `shutil.which`**
  (bare name → WinError 2), **y hệt bẫy gemini** đã ghi trong memory. `stdin=DEVNULL` vì
  `codex exec` đọc stdin khi thiếu prompt arg.
- Exit code / text lỗi quota/auth **không có trong docs** → `clean_err` map theo keyword
  best-effort, cần **smoke thật để chỉnh lại** khi có output thật.

## (c) Đã làm (scaffold)

- `agent_dashboard/drivers_codex.py` — `CodexCliDriver(provider="codex")`, copy mẫu
  `drivers_gemini.py`, áp các bẫy Windows: full-path `shutil.which`, `stdin=DEVNULL`,
  timeout + kill + reap, `clean_err` (auth/quota/not-installed), `extract_text` = strip
  stdout (không envelope). `DEFAULT_MODEL=None` (để Codex dùng model cấu hình — chưa verify
  được model id từ đây).
- `agent_dashboard/drivers.py` — thêm nhánh `provider == "codex"` vào `build_driver`.
- `tests/test_drivers_codex.py` — 10 test bằng seam giả (monkeypatch `shutil.which`,
  không gọi CLI thật). Full suite: **96 passed**.

## Các bước còn lại (để sau khi user cài + login)

1. **Cài + login (user tự chạy, đừng auto):**
   - `npm i -g @openai/codex` (hoặc `irm https://chatgpt.com/codex/install.ps1 | iex` trên Win)
   - `codex login` → Sign in with ChatGPT (hoặc API key). Kiểm: `codex login status`.
2. **Smoke thật:** `python -c "import asyncio; from agent_dashboard.drivers_codex import
   CodexCliDriver; print(asyncio.run(CodexCliDriver(timeout=60).run('Trả đúng hai chữ: OK')))"`
   → chỉnh `clean_err` theo text lỗi thật (quota/auth), xác nhận không dính ANSI/thừa dòng.
3. **Ghép Team UI (màu riêng cho Codex):**
   - `app.py`: `_available_providers()` thêm `"codex": shutil.which("codex") is not None`;
     `check_providers` thêm block live-check codex (copy mẫu gemini, map label đăng
     nhập/quota/chưa cài).
   - `static/app.js`: `PROVIDER_COLORS` thêm `codex: "#10a37f"` (teal OpenAI);
     `PROVIDER_LABEL` thêm `codex: "Codex"`; các vòng lặp `["claude","gemini"]`
     (dòng ~469, ~489) thêm `"codex"`.
4. **Test sau khi ghép:** `tests/test_app.py` cho `/providers` + `/providers/check` có codex.
