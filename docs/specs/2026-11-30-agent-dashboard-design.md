# Agent Dashboard — Design Spec

- **Ngày:** 2026-11-30
- **Trạng thái:** Draft (chờ duyệt → rồi sang implementation plan)
- **Loại:** Dự án mới, độc lập (sẽ đẩy lên GitHub repo riêng)

---

## 1. Mục tiêu & phạm vi

Web dashboard **tự host nhiều Claude agent** dạng "nhân viên": xem agent nào đang làm /
chờ / kẹt, bấm vào **mở hội thoại để đọc**, và **gõ giao việc tiếp** — tất cả trong 1 trang,
chạy local trên Windows.

**Quyết định đã chốt (từ brainstorming):**

| Chiều | Chốt |
|---|---|
| Mục tiêu v1 | **Công cụ dùng thật hằng ngày** (bền, tiện, chịu tải — không phải demo) |
| Loại dự án chạy | **Chỉ cá nhân / public** (portfolio, web public, nk-baiviet) — KHÔNG data nội bộ NK |
| Quy mô | **2–3 agent song song** |
| Kiến trúc | **Hướng A**: 1 process Python tối giản + persist nhẹ (`session_id`) |

**Non-goals (YAGNI — cố ý KHÔNG làm ở v1):**
- Persist đầy đủ qua session-storage + DB (để dành "Hướng B" khi mất-agent-lúc-restart thật sự vướng).
- Dựa framework chat có sẵn (Chainlit/Streamlit) — không hợp board đa-agent.
- Framework test frontend.
- Chạy code/dữ liệu nội bộ Nhân Kiệt (ràng buộc data residency — agent SDK = Claude cloud).
- Queue / quản lý tài nguyên cho >6 agent.

---

## 2. Ràng buộc nền

- **Data residency:** mỗi agent gọi **Claude cloud** qua `ANTHROPIC_API_KEY` → chỉ việc KHÔNG nhạy cảm.
- **Máy:** Windows, 16GB RAM → trần `MAX_AGENTS=3`; token nhân theo số agent → có đồng hồ cost.
- **Stack:** Python-first (hợp nền tảng của tác giả). SDK: `claude-agent-sdk` (Python) **≥ 0.2.137** (cần option resume/fork).

---

## 3. Kiến trúc & component

1 process **FastAPI** + 1 trang web; nói chuyện qua **WebSocket** (stream event) + vài REST nhỏ.

| Component | Việc duy nhất | Phụ thuộc |
|---|---|---|
| **AgentManager** | Giữ dict `{agent_id → AgentWorker}`; create/list/stop; chặn `MAX_AGENTS` | AgentWorker |
| **AgentWorker** | Bọc **1 `ClaudeSDKClient`** + state (status, task, `session_id`, transcript đệm). Chạy vòng nhận message, phát event. Hàm `start(task)` · `send(text)` · `stop()` | claude-agent-sdk (qua seam) |
| **EventHub (WS)** | Phát event mọi AgentWorker ra trình duyệt; định tuyến message user → đúng AgentWorker | AgentManager |
| **StateStore** | File `state.json`: `[{agent_id, task_title, session_id, last_status}]`. Ghi khi đổi, đọc lúc start → hiện card resume được | — |
| **Frontend** | 1 trang: board card nhân viên (badge) + panel chi tiết (transcript stream + ô chat). JS thuần + WS client | — |

**Bề mặt API tối thiểu:**
- `POST /agents {task}` → tạo + start
- `POST /agents/{id}/message {text}` → reply
- `POST /agents/{id}/stop`
- `POST /agents/{id}/resume` → nối lại từ `session_id`
- `POST /agents/{id}/permission {allow|deny}` → trả lời "xin phép"
- `GET /agents` → list + status
- `WS /ws` → stream: `agent_created · text_delta · tool_use · status_change · result · permission_request · cost_update`

**Nguyên tắc tách bạch:** AgentWorker không biết WebSocket (chỉ phát event); EventHub không biết SDK;
frontend chỉ nói qua WS/REST. Đổi ruột từng phần không vỡ phần khác, test riêng từng cái.

---

## 4. Luồng dữ liệu

**L1 — Tạo + chạy:** `POST /agents` → AgentManager kiểm trần → tạo AgentWorker (`agent_id`) →
`ClaudeSDKClient.connect()` + `client.query(task)` → spawn asyncio task chạy
`async for msg in client.receive_response()` → mỗi msg → event → EventHub → WS → UI.
StateStore ghi `session_id` (lấy từ `SystemMessage`/`ResultMessage`).

**L2 — Stream khi chạy:** `TextBlock`→`text_delta`; `ToolUseBlock`→`tool_use`; `ResultMessage`→`result`+đổi status.
⚠️ **Tiêu thụ hết vòng tới `ResultMessage`, KHÔNG `break` giữa chừng** (vỡ cleanup asyncio).

**L3 — Reply:** bấm card → panel transcript (từ đệm) → gõ → `POST /agents/{id}/message` →
EventHub → `worker.send()` → `client.query(text)` **trên cùng client** (tự nối phiên) → stream lại.

**L4 — Resume (restart):** start → StateStore đọc `state.json` → card "tạm dừng" → bấm Resume →
AgentWorker mới `ClaudeAgentOptions(resume=session_id)` → nối phiên cũ.

---

## 5. Máy trạng thái agent

| Trạng thái | Badge | Suy ra từ |
|---|---|---|
| `starting` | đang vào việc | Vừa tạo, chưa có message |
| `working` | đang làm 🟠 | Đang nhận `AssistantMessage`/`ToolUseBlock`, chưa `ResultMessage` |
| `waiting_input` | tới lượt bạn ✅ | Nhận `ResultMessage` — agent còn sống, chờ anh gõ |
| `waiting_permission` | đang xin phép ⏸ | Callback `can_use_tool` bắn |
| `paused` | tạm dừng 💤 | Nạp từ `state.json`, chưa resume |
| `error` | lỗi ✗ | Exception / `ResultMessage` subtype lỗi/limit |

**Chuyển:** tạo→`starting`; msg đầu→`working`; `can_use_tool`→`waiting_permission`(Allow/Deny→`working`);
`ResultMessage`→`waiting_input`; reply→`working`; exception/limit→`error`; Resume→`starting`; Stop→xóa.

**Chính sách xin phép (chốt phương án b):** auto cho phần an toàn (đọc/sửa file), **chặn Bash + lệnh
nguy hiểm → hiện card "đang xin phép" cho anh Allow/Deny** (đúng kỷ luật an toàn: không xóa bừa, xác nhận phá hủy).
Cài qua `permission_mode` + callback `can_use_tool`.

---

## 6. Xử lý lỗi

Nguyên tắc: **cô lập** — 1 agent chết không giết process/agent khác. Mỗi vòng AgentWorker bọc `try/except` → lỗi thành event `status=error`.

| Lỗi | Xử lý |
|---|---|
| Hết hạn mức token (limit/429) | `error` + "hết hạn mức" + cost đã tiêu; **không retry đập** |
| SDK exception giữa vòng | `try/except` → agent `error` + text lỗi thật; agent khác vẫn sống |
| WebSocket rớt | Agent **vẫn chạy server-side**; mở lại → `GET /agents` + replay đệm. **Backend là nguồn sự thật** |
| Agent treo (tool chạy lâu) | Timeout mềm → "đang chạy lâu", **không auto-kill**; anh bấm Stop |
| Crash/restart app | Resume từ `session_id` lượt xong gần nhất; lượt đang dở mất (chấp nhận v1) |
| Thiếu/sai `ANTHROPIC_API_KEY` | **Fail fast** lúc start, không tạo agent |
| Vượt `MAX_AGENTS` | Từ chối tạo, báo rõ |

**Đồng hồ token/cost (chốt có trong v1):** cộng dồn token/cost từ `ResultMessage` (mỗi agent + tổng),
hiện trên board; **cảnh báo mềm** khi tổng vượt `COST_WARN` (không tự cắt).

---

## 7. Chiến lược test

**Seam client giả (hạt nhân):** AgentWorker nhận client qua **injection** (không `new` cứng `ClaudeSDKClient`).
Test bơm **FakeClient** phát chuỗi message kịch bản → kiểm toàn bộ logic **không tốn token**.

| Loại | Kiểm | Mạng |
|---|---|---|
| Unit — AgentWorker | Chuỗi message giả → assert chuyển trạng thái (gồm luồng xin phép, error). **Check bắt buộc cho máy trạng thái** | ❌ |
| Unit — map event | `TextBlock`→text_delta, `ToolUseBlock`→tool_use, `ResultMessage`→result | ❌ |
| Unit — AgentManager | Chặn `MAX_AGENTS`, create/stop/list | ❌ |
| Unit — StateStore | Ghi/đọc `state.json` round-trip; resume dựng card | ❌ |
| Unit — cost | Cộng dồn + cảnh báo ngưỡng | ❌ |
| Integration (client giả) | Full flow create→WS stream→reply→đổi trạng thái; hợp đồng WS | ❌ |
| Smoke THẬT (chạy tay) | 1 agent thật, task vứt đi, xác nhận SDK nối đầu-cuối | ✅ |

**Cố ý không test:** frontend (lớp mỏng, verify bằng smoke); chính SDK Anthropic.
**Tooling:** `pytest` + `pytest-asyncio`.
**Khớp Định nghĩa XONG:** sau build → agent `nk-test` (xanh) → `/code-review`.

---

## 8. Tech stack & config

- **Backend:** Python 3.10+, FastAPI, `uvicorn`, WebSocket, `claude-agent-sdk ≥ 0.2.137`, `anyio`.
- **Frontend:** HTML + JS thuần + WebSocket client (không framework ở v1).
- **Test:** pytest, pytest-asyncio.
- **Config (env):** `ANTHROPIC_API_KEY` · `MAX_AGENTS=3` · `COST_WARN` (ngưỡng cảnh báo) · `PORT`.

---

## 9. Nguồn (đã verify qua nghiên cứu)

- Agent SDK Python reference — https://docs.claude.com/en/docs/agent-sdk/python
- Repo chính thức — https://github.com/anthropics/claude-agent-sdk-python
- Agent loop (messages & permission `can_use_tool`) — https://code.claude.com/docs/en/agent-sdk/agent-loop
- Sessions (resume / continue / fork / `session_id`) — https://code.claude.com/docs/en/agent-sdk/sessions
- Persist sessions to external storage — https://code.claude.com/docs/en/agent-sdk/session-storage
- Hosting (sizing RAM theo số phiên) — https://code.claude.com/docs/en/agent-sdk/hosting.md

---

## 10. Câu hỏi mở (plan phải quyết / smoke test sớm)

1. **Mô hình phiên:** v1 chốt **1 agent = 1 `ClaudeSDKClient`** (cô lập sạch, hợp AgentWorker).
   Official docs chưa khẳng định rõ cách chạy nhiều client cùng process → **smoke test 2–3 agent song song SỚM** để xác nhận trước khi xây tiếp.
2. **Vị trí content block:** `message.content` vs `message.message.content` lệch theo version →
   **check `types.py` của đúng bản SDK** khi bắt đầu code.
3. **Persist:** v1 chỉ lưu `session_id`+task ra `state.json` (resume được); session-storage đầy đủ = Hướng B, để sau.
