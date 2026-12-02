# Track A — Codex provider: nghiên cứu, build đầy đủ, ghép Team mode

Ngày: 2026-12-02 · nhánh `feat/codex-driver` (chưa push). Mục tiêu: thêm OpenAI Codex
làm provider thứ 3 cho Team mode. **Đã lên build đầy đủ + smoke thật** sau khi user cài +
login Codex (`codex-cli 0.173.0`, auth = ChatGPT subscription).

## Kết quả smoke thật (đã verify trên máy)

- `codex exec --sandbox read-only --skip-git-repo-check "..."` → **exit 0, flag OK**.
- **stdout = đúng final message, sạch** (vd `OK`) — xác nhận mô hình KHÔNG-envelope;
  banner/progress/`session id`/`tokens used` đổ hết ra **stderr**. `extract_text`=strip đúng.
- stderr dòng đầu: `Reading additional input from stdin...` → **`stdin=DEVNULL` là bắt buộc**
  (không có sẽ treo chờ stdin). Scaffold đã có.
- **Tiếng Việt round-trip chuẩn:** codex ghi stdout **UTF-8 hợp lệ**
  (`ăâêô` → `c4 83 c3 a2 c3 aa c3 b4`), driver `.decode()` ra str đúng, vào team._parse OK.
  (Lúc test thấy `�` chỉ là terminal cp1252 mangle khi `print` ra pipe — KHÔNG phải bug driver.)
- model mặc định của máy = `gpt-6-luna` (DEFAULT_MODEL=None để Codex tự chọn).
- **Khác gemini (vốn dính 3 bug):** codex "just worked" với scaffold — không phải sửa driver
  từ smoke. Chỉ gỡ `--color never` (thừa + rủi ro flag) từ vòng review trước.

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

## (c) Đã làm (build đầy đủ + ghép Team mode)

- `agent_dashboard/drivers_codex.py` — `CodexCliDriver(provider="codex")`, áp các bẫy
  Windows: full-path `shutil.which`, `stdin=DEVNULL`, timeout + kill + reap, `clean_err`
  (auth/quota/not-installed), `extract_text` = strip stdout (không envelope).
  `DEFAULT_MODEL=None` (Codex tự chọn model cấu hình, trên máy = `gpt-6-luna`).
- `agent_dashboard/drivers.py` — nhánh `provider == "codex"` trong `build_driver`.
- `agent_dashboard/app.py` — `_available_providers()` thêm codex; `/providers/check`
  refactor thành helper `probe` dùng chung (bỏ early-return khi gemini chưa cài), probe
  gemini + codex **chạy song song** bằng `asyncio.gather`.
- `agent_dashboard/static/app.js` — `PROVIDER_COLORS.codex="#10a37f"` (teal OpenAI),
  `PROVIDER_LABEL.codex="Codex"`, hằng `PROVIDERS` + `ROLE_FOR` (codex → role **"coder"**
  riêng, tránh collision với gemini ở members-dict), vòng lặp provider + status chip.
- Tests: `tests/test_drivers_codex.py` (helpers + `run()` subprocess qua fake proc),
  `tests/test_app.py` (`/providers` + `/providers/check` phân loại codex, 3-way team route
  qua codex). **Full suite: 103 passed.**

## Smoke thật — đã chạy (user đã login)

Xem mục "Kết quả smoke thật" ở đầu file: exit 0, stdout sạch, UTF-8 tiếng Việt chuẩn,
`stdin=DEVNULL` xác nhận cần. Driver không phải sửa gì từ smoke.

## Còn lại (tùy chọn, không chặn)

- **Checked-by-default 3-way:** mở Team mode giờ tick sẵn cả 3 provider (run mặc định 3 bên,
  tốn hơn). Nhất quán với pattern "tick tất cả cái có sẵn" của gemini — để nguyên; muốn mặc
  định 2-bên thì chỉ cần `cb.checked` cho claude+gemini trong `buildTeamSetup`.
- **app.js chưa có test tự động** (repo không có JS test harness) — đã smoke tay flow team
  3-bên qua test Python `test_team_three_way_routes_through_codex`.
- `clean_err` map lỗi quota/auth theo keyword best-effort; nếu Codex đổi text lỗi, chỉnh lại
  khi gặp output thật (chưa trigger được quota trong subscription để xem text chính xác).
