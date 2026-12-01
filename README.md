# Agent Dashboard

Dashboard local để chạy 2–3 agent Claude ("nhân viên") song song: giao task, theo dõi trạng thái, đọc hội thoại và nhắn thêm việc — **chạy bằng tài khoản Claude đăng nhập (subscription), không bắt buộc API key**. Xây trên Claude Agent SDK; backend FastAPI + WebSocket; frontend vanilla JS.

## Tính năng

- **Nhiều agent song song** — mỗi agent là một session Claude riêng, nhớ ngữ cảnh qua các lượt chat (resume cùng session).
- **Giám sát session Claude Code thật** — tab "👁 Session thật" đọc `~/.claude/projects/*.jsonl` (chỉ-đọc, local), nhóm theo trạng thái, click để xem lại transcript.
- **Skills** — agent dùng được skill cá nhân của bạn (`ask-nk`, `nk-feature`...).
- **Đính kèm file** — nút 📎 upload file vào thư mục local rồi báo đường dẫn cho agent đọc.
- **Chỉ số** — tổng thời gian làm việc, số task đã xong, % hoàn thành (tự đặt) mỗi agent.
- **UI đa panel** — mở nhiều khung chat, kéo-thả sắp xếp, resize, lưu layout; theme + hover animation.
- **Extension VSCode** — mở dashboard ngay trong VSCode (xem [vscode-extension/](vscode-extension/)).

## Yêu cầu

- Python ≥ 3.10
- Đã đăng nhập Claude (gói subscription) — xem [Đăng nhập](#đăng-nhập) bên dưới. *(Hoặc dùng `ANTHROPIC_API_KEY` nếu muốn trả theo API.)*

## Cài đặt

```bash
pip install -e .            # runtime: fastapi, uvicorn, claude-agent-sdk
pip install -e ".[dev]"     # thêm dev/test: pytest, pytest-asyncio, httpx
pytest                      # 40 unit test (không cần đăng nhập / API key)
```

## Đăng nhập

Mặc định app **không đọc `ANTHROPIC_API_KEY`** → SDK chạy bằng tài khoản Claude đã đăng nhập. SDK dùng bản `claude` binary **đóng gói riêng**, không dùng chung login của Claude desktop app, nên phải đăng nhập 1 lần cho binary đó:

```bash
# đường dẫn tới binary bundled trong site-packages (chạy 1 lần)
python -c "import claude_agent_sdk,os;print(os.path.join(os.path.dirname(claude_agent_sdk.__file__),'_bundled'))"
# rồi: <đường-dẫn-vừa-in>/claude auth login   (Windows: claude.exe auth login)
```

> Đăng nhập trên Claude desktop app **không** tự áp cho binary này — phải `auth login` riêng.

Muốn trả theo API thay vì subscription thì export `ANTHROPIC_API_KEY` (xem [Cấu hình](#cấu-hình)).

## Chạy

```bash
python -m agent_dashboard
```

Mở `http://localhost:8787`. Server chỉ bind `127.0.0.1` (không ra LAN). Trạng thái agent lưu vào `state.json` ở thư mục chạy lệnh; file đính kèm lưu vào `agent_uploads/`.

## Cấu hình

App chỉ đọc **biến môi trường của shell**, không tự nạp file `.env`. `.env.example` chỉ là template tên biến.

| Biến | Bắt buộc | Mặc định | Ý nghĩa |
|---|---|---|---|
| `ANTHROPIC_API_KEY` | Không | — | Có thì trả theo API; không có thì chạy bằng subscription đã đăng nhập |
| `MAX_AGENTS` | Không | `3` | Số agent tối đa chạy cùng lúc (quá số này → HTTP 409) |
| `COST_WARN` | Không | `1.0` | Dự phòng — UI đang cố định ngưỡng cảnh báo $1.0, biến này chưa có tác dụng |
| `PORT` | Không | `8787` | Cổng HTTP |

```powershell
$env:MAX_AGENTS = "2"              # PowerShell
```
```bash
export ANTHROPIC_API_KEY="sk-..."  # bash — chỉ khi muốn dùng API thay subscription
```

> ⚠️ Không commit key thật. `.env` đã có trong `.gitignore`, nhưng app **không đọc** `.env` — đặt key vào đó là vô tác dụng.

## Cách dùng

**Tab 🤖 Agent**

- **+ Nhân viên mới**: nhập task → agent bắt đầu làm.
- **Trạng thái**: working · tới lượt bạn · đang xin phép · lỗi · paused.
- **Click card**: đọc hội thoại; gõ vào ô chat để giao thêm việc; 📎 để đính kèm file.
- **Allow / Deny**: khi agent xin chạy tool ngoài nhóm tự-cho-phép.
  Tự cho phép: `Read`, `Edit`, `Write`, `Glob`, `Grep`, `TodoWrite`, `Skill`. Còn lại (vd `Bash`) phải bạn duyệt.
- **Stop / Resume**: dừng, hoặc tiếp tục agent đang paused.
- Tổng chi phí ở góc trên; mỗi card có cost + thời gian làm việc + số task riêng.

**Tab 👁 Session thật** — liệt kê session Claude Code gần đây (cửa sổ 48h), nhóm theo trạng thái; click để mở panel đọc transcript. Chỉ-đọc: không tạo/sửa session nào.

## ⚠️ Ranh giới dữ liệu

- Mỗi agent gọi Claude cloud → **nội dung task và file agent đọc được gửi lên server Anthropic** (dù qua subscription hay API key).
- Chỉ dùng với dự án **không nhạy cảm**. Không mở code nội bộ, dữ liệu khách hàng, secret, thông tin cá nhân.
- Mỗi agent tốn token/quota. Giới hạn cứng `MAX_AGENTS` (mặc định 3); theo dõi cost trên UI.
- Tab "Session thật" đọc file local trên máy bạn, **không** gửi gì lên cloud.

## Kiểm thử

- **Unit test**: `pytest` — 40 test, không cần đăng nhập.
- **Smoke thủ công (đã chạy, 6/6 đạt)**: tạo 1 agent; 3 agent song song không lẫn event; agent thứ 4 → HTTP 409; nhắn thêm việc; Allow/Deny tool; resume đúng session (agent nhớ ngữ cảnh cũ qua lần restart).

## Phát triển

```
agent_dashboard/     # server: app.py, manager.py, worker.py, sdk_client.py, session_monitor.py, static/
vscode-extension/    # extension VSCode (webview bọc dashboard)
tests/               # 40 unit test
docs/                # spec + plan
```
