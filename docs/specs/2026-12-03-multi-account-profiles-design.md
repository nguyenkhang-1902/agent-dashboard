# Multi-account profiles (feature H) — design + plan

Status: 🟡 chờ duyệt · 2026-12-03

Cho phép giữ nhiều **profile** đăng nhập (mỗi profile = một bộ config-dir
riêng cho 3 provider claude/codex/gemini). Đổi profile active = đổi tài khoản
mà **agent/driver spawn MỚI** sẽ dùng. Agent đang chạy không đổi.

## Ranh giới bảo mật (bất biến)

Dashboard **chỉ dựng khung + chỉ cho người dùng lệnh tự login**. KHÔNG bao giờ
nhập mật khẩu / API key / token / mã xác thực hộ. UI chỉ hiển thị lệnh để người
dùng tự chạy trong terminal của họ (với env config-dir của profile đó).

## Nguồn xác minh env config-dir (source-driven)

| Provider | Env | Thư mục kết quả | Nguồn |
|---|---|---|---|
| claude | `CLAUDE_CONFIG_DIR` | chính thư mục đó | SDK merge `{**os.environ, **options.env}` (subprocess_cli.py:764-768) |
| codex | `CODEX_HOME` | chính thư mục đó | `codex doctor` in `CODEX_HOME …` + tôn trọng override |
| gemini | `GEMINI_CLI_HOME` | `<dir>/.gemini` | gemini-cli bundle `homedir()` trả `process.env["GEMINI_CLI_HOME"]` trước `os.homedir()` |

File creds để đoán trạng thái login (heuristic, không chạy subprocess):

| Provider | File creds (trong config-dir) |
|---|---|
| claude | `<dir>/.credentials.json` |
| codex | `<dir>/auth.json` |
| gemini | `<dir>/.gemini/oauth_creds.json` |

## Mô hình dữ liệu

- Profile root: `~/.agent-dashboard/profiles/` (ngoài repo).
- Mỗi profile `<name>` → 3 config-dir derive:
  `<root>/<name>/claude`, `<root>/<name>/codex`, `<root>/<name>/gemini`.
- Profile đặc biệt **`default`**: `active_env()` trả `{}` → không set env →
  agent dùng login hiện tại (`~/.claude`, `~/.codex`, `~/.gemini`). Không phải
  login lại tài khoản đang dùng. `default` không xóa được, không có config-dir derive.
- Lưu `profiles.json` (cạnh `state.json`, đã gitignore):
  ```json
  { "active": "work",
    "profiles": { "work": { "claude": "<path>", "codex": "<path>", "gemini": "<path>" } } }
  ```
  Lưu luôn map đã derive cho inspectable (khớp yêu cầu "map provider→config-dir").

### Guard bảo mật
- Tên profile ép slug `^[a-zA-Z0-9_-]{1,40}$` → chặn `..`/separator thoát root.
- Không reject tên trùng key provider; `default`/`active` không xóa được.

## Thành phần

### `agent_dashboard/profiles.py` (mới)
`ProfileStore(path="profiles.json", root=Path.home()/".agent-dashboard"/"profiles")`:
- `list() -> {"active": str, "profiles": {name: {provider: path}}}`
- `status(name) -> {provider: bool}` (file creds tồn tại chưa)
- `create(name)` — validate slug, derive 3 path, `mkdir -p`, lưu
- `activate(name)` — set active (name phải tồn tại hoặc `"default"`)
- `delete(name)` — chặn `default` & profile đang active; xóa entry (KHÔNG xóa
  thư mục creds — tránh mất login ngoài ý muốn; chỉ bỏ khỏi json)
- `active_env() -> dict` — env của profile active, `{}` nếu `default`
- `login_hint(name, provider) -> str` — lệnh PowerShell tự login

`active_env()` là 1 nguồn sự thật cho mọi điểm spawn.

### Inject env (agent/driver MỚI)
- `sdk_client.RealClient.connect`: `ClaudeAgentOptions(env=profiles.active_env_for("claude"))`.
- `drivers_gemini.GeminiCliDriver.run`: thêm `GEMINI_CLI_HOME` vào `env` sẵn có.
- `drivers_codex.CodexCliDriver.run`: thêm `env={**os.environ, **codex_env}`.
- Team drivers ăn theo tự động (cùng đọc `active_env()`).
- Module-level singleton `STORE` trong `profiles.py`; app tạo/đọc 1 instance.

### Endpoints (`app.py`)
- `GET /profiles` → `{active, profiles, status}` (status: {name: {provider: bool}})
- `POST /profiles` `{name}` → tạo (400 nếu slug sai / trùng)
- `POST /profiles/{name}/activate` → 404 nếu không tồn tại
- `DELETE /profiles/{name}` → 400 nếu `default`/đang active
- `GET /profiles/{name}/login-hint` → `{provider: command}` (hoặc gộp vào GET /profiles)

### UI (`static/app.js` + `index.html`)
- Khối "Tài khoản / Profile" trong settings pop:
  - list profile + radio chọn active (gọi activate → toast "agent mới sẽ dùng …")
  - ô nhập tên + nút Thêm; nút Xóa (ẩn ở default/active)
  - mỗi provider: chấm trạng thái login (từ status) + nút "Cách đăng nhập" xổ
    lệnh PowerShell (copy) — KHÔNG có ô nhập credential.
- Badge profile active cạnh header (tùy, nhẹ).

## Lệnh login mẫu (PowerShell, người dùng tự chạy)
```powershell
$env:CLAUDE_CONFIG_DIR="<dir>"; claude   # rồi /login
$env:CODEX_HOME="<dir>"; codex login
$env:GEMINI_CLI_HOME="<dir>"; gemini     # lần đầu kích hoạt OAuth
```

## Test (pytest, giữ 103+ xanh)
- `tests/test_profiles.py`: create/activate/delete, slug reject (`../x`, `a/b`),
  `active_env()` default={} & named=3 env đúng path, delete chặn default/active,
  status đọc đúng khi có/không file creds (dùng tmp_path).
- `app`: GET/POST/DELETE /profiles happy + lỗi (400 slug, 400 delete default,
  404 activate unknown) — FakeDriver/monkeypatch root sang tmp_path.
- Không gọi SDK/CLI thật trong test (giữ pattern lazy import sẵn có).

## DoD
nk-test xanh → `/code-review` **high** (đụng credential/bảo mật) → báo done.
KHÔNG tự push — hỏi người dùng.

## Đã cân nhắc & LOẠI (YAGNI)
- Probe sống từng profile: chậm/tốn quota → dùng heuristic file (đã chốt).
- Cho nhập config-dir tùy ý từng provider: thừa → derive + default=login hiện tại.
- Đổi account cho agent đang chạy: ngoài phạm vi (chỉ agent mới).
