# Multi-Agent Team — Design Spec

- **Ngày:** 2026-12-01
- **Trạng thái:** Draft (chờ anh duyệt → rồi sang implementation plan)
- **Loại:** Tính năng mới, mở rộng Agent Dashboard
- **Spec nền:** [2026-11-30-agent-dashboard-design.md](2026-11-30-agent-dashboard-design.md)

---

## 1. Mục tiêu & phạm vi

Thêm chế độ **"Nhóm" (Team)**: giao **một** task cho nhiều agent **khác provider** (v1: Claude + Gemini), chúng **nói chuyện với nhau** để cùng hoàn thành, mỗi agent hiển thị **một màu** trên **một trang**. Kết quả stream thành hội thoại đọc được.

**Quyết định đã chốt (từ brainstorming):**

| Chiều | Chốt |
|---|---|
| Headline v1 | **Agent nói chuyện với nhau** (không chỉ chạy song song cạnh nhau) |
| Provider v1 | **Claude + Gemini** (2 con chắc chắn có acc; thêm Copilot/Codex sau = thêm 1 class) |
| Cơ chế giao tiếp | **Turn loop** (vòng lặp lượt) — không message bus. Port từ `hoangsonww/AI-Agents-Orchestrator`, chỉnh Windows-safe |
| Driver | `AgentDriver` ABC, 1 method `run(prompt)->text`. `ClaudeSdkDriver` (tái dùng sdk_client) + `GeminiCliDriver` (subprocess arg-mode) |
| Vai trò v1 | **Claude = worker** (sửa file, giữ cơ chế xin phép Bash); **Gemini = reviewer read-only** (`--approval-mode plan`, không sửa gì) |
| Lead | Claude (chỉ lead được `finalize`) |

**Non-goals (YAGNI — cố ý KHÔNG làm v1):**
- Copilot / Codex driver (chưa cài CLI; kiến trúc đã chừa chỗ thêm).
- Gemini làm worker ghi file (v1 read-only cho an toàn).
- Message bus / A2A protocol chuẩn, graph điều phối động.
- PTY/terminal tương tác cho CLI (dùng arg-mode một-phát, stateless mỗi lượt).
- Chạy nhiều "nhóm" song song (v1: 1 nhóm/lần).
- Persist transcript nhóm qua restart (ưu tiên sau).

---

## 2. Ràng buộc nền

- **Nền tảng:** Windows (win32). Repo gốc dùng `bash -c "cat | script -q"` cho stdin → **hỏng trên Win**. Ta dùng **arg-mode** (`gemini -p "<prompt>"`), không bash/PTY.
- **CLI thực tế trên máy:** `gemini` = `@google/gemini-cli@0.71.1` (đã cài, khác `gemini-api` review ảnh). `claude` dùng **SDK bundled binary** (đã login subscription), không cần trên PATH.
- **Data residency:** Gemini gọi Google cloud; Claude gọi Anthropic cloud → chỉ dùng task **không nhạy cảm**.
- **Token/quota:** mỗi lượt tốn token **cả 2 provider** → `max_turns` chặn cứng (mặc định 6).
- **RAM 16GB:** CLI là client mỏng, không nặng RAM; nhẹp nhất là độ trễ mạng.

---

## 3. Cơ chế giao tiếp (turn loop)

```
giao task cho NHÓM
 └─ turn 0: lead (Claude) nhận {task} → trả JSON {action, to_role, message}
 └─ turn k: agent[to_role] nhận {task + transcript đầy đủ + from_role} → trả JSON
 ...
dừng khi:  lead action="finalize"  |  đạt max_turns  |  loop-guard bắt lặp
```

**Hợp đồng JSON mỗi lượt** (agent phải trả):
```json
{ "action": "message" | "finalize",
  "to_role": "<role nhận, bỏ qua nếu finalize>",
  "message": "<nội dung gửi agent kia>",
  "final_response": "<kết quả cuối, chỉ khi finalize>" }
```

**Luật điều phối:**
- `action="message"` → route sang `to_role`. Role lạ → fallback **lead**.
- `action="finalize"` → **chỉ lead** được chốt; non-lead finalize bị coi như message về lead.
- **Loop-guard:** fingerprint `"{from}->{to}:{message[:240]}"` đếm; lặp ≥ 2 → đẩy message về lead (tránh A↔B vô tận).
- **Parse fail** (CLI trả không đúng JSON) → coi nội dung thô là message gửi lead (fail-safe, như repo gốc).
- **Driver lỗi** (CLI crash/timeout) → biến thành message báo lỗi gửi lead; không sập cả nhóm.

**Role v1** (config, không hardcode logic):
| Role | Agent | Quyền |
|---|---|---|
| `worker` (lead) | Claude (SDK) | Sửa file, xin phép Bash như hiện tại |
| `reviewer` | Gemini CLI | Read-only (`--approval-mode plan`) |

---

## 4. Kiến trúc & file

```
agent_dashboard/
  drivers.py        # MỚI: AgentDriver (ABC), ClaudeSdkDriver, GeminiCliDriver, build_driver()
  team.py           # MỚI: TeamRuntime — turn loop, route, loop-guard, finalize; TeamStep dataclass
  app.py            # +route POST /team (tạo nhóm, chạy task), WS stream team_step events
  static/           # +tab "Nhóm": form chọn thành viên+lead+max_turns, khung hội thoại màu
  types.py          # +TeamStep / event types nếu cần
tests/
  test_drivers.py   # MỚI: GeminiCliDriver build command đúng; parse JSON; fake subprocess
  test_team.py      # MỚI: turn loop route, lead-finalize gate, loop-guard, parse-fail fallback
```

**Seam test (không cần CLI/SDK thật):** `AgentDriver` là ABC → test `TeamRuntime` bằng `FakeDriver` trả JSON kịch bản sẵn. `GeminiCliDriver` tách phần **build argv** (thuần, test được) khỏi phần **chạy subprocess** (mock).

**Màu provider (UI):** Claude = tím (#a78bfa), Gemini = xanh dương (#4285f4). Map provider→màu trong app.js, bong bóng chat tô theo `from_role`'s provider.

---

## 5. UI

- Tab mới **"👥 Nhóm"** cạnh "🤖 Agent" / "👁 Session thật".
- Form: chọn thành viên (checkbox Claude/Gemini — Gemini mờ nếu `shutil.which("gemini")` fail), chọn lead, `max_turns` (mặc định 6), ô task → nút "Giao cho nhóm".
- Khung hội thoại: mỗi `team_step` là 1 bong bóng, màu theo provider, nhãn `role (provider)` + `→ to_role`, nội dung message. Bong bóng cuối `finalize` nổi bật (final_response).
- Trạng thái nhóm: đang chạy (turn k/max) · xong (finalized) · dừng (max_turns) · lỗi.

---

## 6. Ràng buộc an toàn

- **Gemini read-only v1:** `--approval-mode plan` → không ghi file, không chạy lệnh. Giảm rủi ro CLI "yolo".
- **Không nhập credential hộ:** anh tự `gemini`  login 1 lần; app chỉ gọi binary đã login. Nếu Gemini chưa login → driver trả lỗi rõ ràng, nhóm vẫn chạy với mình Claude (hoặc báo thiếu).
- **max_turns cứng** + loop-guard → chặn đốt token vô hạn.
- **Timeout mỗi lượt** (mặc định 120s) → CLI treo không kẹt cả nhóm.

---

## 7. Definition of Done

- `test_drivers.py` + `test_team.py` **xanh** (turn loop, finalize gate, loop-guard, parse-fail, build argv).
- Smoke thật: giao 1 task cho nhóm Claude+Gemini, thấy ≥1 vòng trao đổi qua lại, lead finalize, UI tô màu đúng, dừng sạch (không loop vô tận).
- `/code-review` mức **medium** sạch (không đụng tiền; có đụng subprocess → soi injection).
- Gemini chưa login / chưa cài → nhóm không sập, báo lỗi rõ.

---

## 8. Rủi ro & giảm thiểu

| Rủi ro | Giảm thiểu |
|---|---|
| CLI Gemini trả sai JSON | `-o json` + parse-fail → fallback message về lead |
| Agent lặp vô tận | loop-guard + max_turns cứng |
| Subprocess injection (prompt chứa ký tự lạ) | truyền prompt qua **argv list** (không shell string), không `shell=True` |
| Gemini chưa auth | `shutil.which` + bắt lỗi driver → báo rõ, không sập |
| Tốn token 2 bên | max_turns mặc định thấp (6) + cost hiển thị |

---

## 9. Kết quả smoke thật (2026-12-01) + phát hiện khi làm

**Verify đã đạt:**
- 65 unit test xanh (turn loop, finalize gate, loop-guard, parse-fail, driver-exception, argv, envelope, clean_err).
- UI live: tab "👥 Nhóm", form, bong bóng **màu đúng** (Claude tím / Gemini xanh), **lead finalize**, trạng thái "✓ xong sau N lượt", **dừng sạch** — verify nhiều lần.
- Fail-safe live: Gemini lỗi (timeout/quota) → biến thành message gửi lead → Claude chốt, **không sập** — verify 3 lần.
- Driver Gemini trả review thật trước khi hết quota: `{"action":"message","to_role":"worker","message":"Mã đơn giản và chính xác."}`, `totalErrors:0`.

**3 bug đã sửa khi smoke (không đoán được từ docs):**
1. **WinError 2** — `create_subprocess_exec("gemini")` không chạy trên Windows vì `gemini` là npm shim `.CMD`; `CreateProcess` không dò PATHEXT cho bare name → phải dùng **full path** từ `shutil.which`.
2. **Treo** — flag `-p` đọc cả stdin; server kế thừa stdin không EOF → `stdin=DEVNULL`.
3. **Plan mode hijack + preview 503** — `--approval-mode plan` ép Gemini vào persona "chỉ lập kế hoạch", từ chối trả lời; model preview mặc định (`gemini-3-flash-preview`) trả **503** rồi retry-backoff timeout → đổi sang **`--approval-mode default` + `-m gemini-2.5-flash`** (GA, ổn định).

**Giới hạn còn lại (ngoài code):** Gemini CLI **free-tier có quota NGÀY**; test nhiều lần hôm nay → `TerminalQuotaError: exhausted daily quota`. Không phải bug — fail-safe xử lý đúng. Multi-turn với Gemini bubble thật sẽ chạy lại khi quota reset. (Gemini Plus của user KHÔNG tự nâng quota CLI — CLI dùng auth/tier riêng.)
