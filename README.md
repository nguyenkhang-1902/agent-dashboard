# Agent Dashboard

Dashboard local để chạy 2–3 agent Claude ("nhân viên") song song: giao task, theo dõi trạng thái, đọc hội thoại và nhắn thêm việc. Xây trên Claude Agent SDK, backend FastAPI + WebSocket, frontend vanilla JS.

## Yêu cầu

- Python ≥ 3.10
- Một `ANTHROPIC_API_KEY`

## Cài đặt

```bash
pip install -e .            # runtime: fastapi, uvicorn, claude-agent-sdk
pip install -e ".[dev]"     # thêm dev/test: pytest, pytest-asyncio, httpx
pytest                      # chạy unit test (không cần API key)
```

## Cấu hình

App chỉ đọc **biến môi trường của shell**. Không có cơ chế nạp file `.env` tự động. File `.env.example` ở root chỉ là template để tham khảo tên biến; bạn phải export giá trị trong shell trước khi chạy.

| Biến | Bắt buộc | Mặc định | Ý nghĩa |
|---|---|---|---|
| `ANTHROPIC_API_KEY` | Có | — | Thiếu thì app dừng ngay khi khởi động (fail-fast) |
| `MAX_AGENTS` | Không | `3` | Số agent tối đa chạy cùng lúc |
| `COST_WARN` | Không | `1.0` | Dự phòng — hiện UI cố định ngưỡng cảnh báo ở $1.0, biến này chưa có tác dụng |
| `PORT` | Không | `8787` | Cổng HTTP |

Ví dụ export trong shell:

```powershell
$env:ANTHROPIC_API_KEY = "sk-..."   # PowerShell
```

```bash
export ANTHROPIC_API_KEY="sk-..."   # bash
```

> ⚠️ Không commit key thật vào repo. File `.env` đã được liệt kê trong `.gitignore`, nhưng app không đọc nó, nên đừng tin rằng đặt key vào `.env` là đủ.

## Chạy

```bash
python -m agent_dashboard
```

Mở `http://localhost:8787`. Server chỉ bind `127.0.0.1`, không mở ra mạng LAN. Trạng thái các agent được lưu vào `state.json` ở thư mục chạy lệnh.

## Cách dùng

- **+ Nhân viên mới**: nhập task → agent bắt đầu làm việc.
- **Trạng thái**: working · tới lượt bạn (agent đã xong lượt, đang chờ bạn) · đang xin phép · lỗi · paused.
- **Click card**: đọc hội thoại; gõ vào ô chat để giao thêm việc.
- **Allow / Deny**: khi agent xin chạy tool không thuộc nhóm tự động. Đọc/sửa/tìm file (`Read`, `Edit`, `Write`, `Glob`, `Grep`, `TodoWrite`) được tự cho phép; còn lại (vd `Bash`) phải bạn duyệt.
- **Stop**: dừng agent đang chọn.
- **Resume**: tiếp tục agent đang ở trạng thái paused.
- Tổng chi phí hiển thị ở góc trên; mỗi card có cost riêng.

## ⚠️ Ranh giới dữ liệu

- Mỗi agent gọi Claude cloud bằng API key → **nội dung task và file agent đọc sẽ được gửi lên server Anthropic**.
- Chỉ dùng với dự án **không nhạy cảm / public**. Không mở code nội bộ, dữ liệu khách hàng, secret hay thông tin cá nhân.
- Mỗi agent tốn token. Giới hạn cứng: `MAX_AGENTS` (mặc định 3). Theo dõi cost trên UI.

## Verification (manual smoke — chưa chạy)

> **Trạng thái: To run — not yet executed.** Cần API key thật; maintainer sẽ chạy sau.

1. Set `ANTHROPIC_API_KEY`, chạy `python -m agent_dashboard`, mở `http://localhost:8787`.
2. Tạo 1 agent với task dùng một lần, ví dụ "liệt kê file trong thư mục hiện tại". Kỳ vọng: output stream về UI, trạng thái đạt "tới lượt bạn", cost hiển thị.
3. Tạo 3 agent cùng lúc. Kỳ vọng: cả 3 chạy song song, event không lẫn giữa các agent, không có lỗi cleanup asyncio trong log.
4. Tạo agent thứ 4. Kỳ vọng: API trả HTTP 409 với thông báo "đủ 3 agent" (theo `MAX_AGENTS`).

Kết quả smoke sẽ được ghi vào mục này sau khi chạy.
