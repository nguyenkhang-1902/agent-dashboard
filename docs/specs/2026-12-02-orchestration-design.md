# Spec: Multi-agent orchestration cho Agent Dashboard

- **Ngày:** 2026-12-02 · **Chốt:** 2026-12-03
- **Trạng thái:** 🟢 **Chính thức** — A (Codex) đã xác nhận + tích hợp; B (Antigravity) đã **loại** vì ToS. Còn `[F?]` ChatGPT (tương lai) và `[G?]` gap nội bộ (xử lý khi implement).
- **Repo đích của thiết kế:** `agent-dashboard` (github.com/nguyenkhang-1902/agent-dashboard).
- **Phạm vi:** luật routing, giao tiếp/bàn giao giữa agent, trade-off cost/model, cách ánh xạ lên `drivers.py` / `build_driver` + Team mode đang có.
- **Người đọc:** session điều phối + người implement router.

> **Quy ước đánh dấu** (xem mục cuối để đối chiếu):
> ~~`[A?]` Codex~~ ✅ **đã xác nhận** · ~~`[B?]` Antigravity~~ ❌ **đã loại (ToS)** · `[F?]` cần feasibility riêng (ChatGPT/creative) · `[G?]` gap kỹ thuật nội bộ phải xử lý.

---

## 1. Bối cảnh & nguyên tắc

### 1.1 Cái đã có (fact, đọc từ code — cập nhật 2026-12-03)

| Thành phần | Sự thật |
|---|---|
| `team.py :: TeamRuntime` | Turn-loop. Mỗi lượt agent trả JSON `{action, to_role, message, final_response}`; speaker kế là `to_role`. **Chỉ `lead` được `finalize`**. Có `max_turns` (cap 1–12, default 6) + `repeat_route_limit` loop-guard (lặp 1 tuyến ≥ limit → escalate về lead). Driver crash/timeout → báo lead, loop vẫn chạy. |
| `drivers.py :: AgentDriver` | ABC: `async run(prompt)->str`, `aclose()`, thuộc tính `provider`. |
| `drivers.py :: build_driver(provider)` | Factory. **Hiện có `"claude"`, `"gemini"`, `"codex"`**; provider lạ → `ValueError`. |
| `drivers_claude.py` | Qua Agent SDK, headless perms (`SAFE_TOOLS` auto-allow, còn lại deny — không chờ người). Chạy bằng **subscription login** (`anthropic_api_key=None` → SDK fallback). `TurnResult` có `cost_usd` + tokens. |
| `drivers_gemini.py` | `gemini -p <prompt> -o json`, model `gemini-2.5-flash`, `--approval-mode default` ⇒ **read-only reviewer** (không auto-approve tool). Timeout 120s. Bị **quota ngày**. Không trả cost/token. |
| `drivers_codex.py` | ✅ **Đã có.** `codex exec <prompt>` headless, **stdout sạch** (không envelope như gemini — lấy text trực tiếp), `stdin=DEVNULL`, resolve full path exe. Auth qua **ChatGPT subscription** (`codex login`, "Logged in using ChatGPT" — OpenAI bao usage CLI, **không** API key). Role mặc định `coder`, màu UI `#10a37f`. Không trả cost/token (xem `[G1]`). |
| `cost.py :: CostAggregator` | Cộng `cost_usd` + tokens **từ `TurnResult`** (tức chỉ Claude-SDK path). |
| `app.py :: POST /team` | Nhận `TeamBody {task, members: dict[role→provider], lead, max_turns}`. Dựng `drivers = {role: build_driver(prov)}`, chạy `TeamRuntime`, broadcast từng step qua WS. `lead` phải ∈ `members`. |
| `app.py :: /providers`, `/providers/check` | Liệt kê provider khả dụng; probe gemini login/quota. |
| `config.py` | `max_agents=3`, `cost_warn=1.0`. |

**Hệ quả quan trọng cho thiết kế:** `TeamRuntime` + `build_driver` đã nhận **map role→provider tùy ý**. Nên **routing là lớp phụ sinh ra `members`+`lead`**, KHÔNG phải viết lại loop. Đây là điểm tựa để giữ thiết kế additive/sửa được. Smoke test 3-bên (Claude lead + Gemini researcher + Codex coder) đã chạy: cả 3 trao đổi, Codex sinh code, Claude finalize.

### 1.2 Tầm nhìn user (specialist routing)

Đẩy mỗi loại việc tới model **mạnh + rẻ nhất** cho việc đó; **Claude làm nhạc trưởng + review cuối**.

| Loại việc | Provider | Lý do |
|---|---|---|
| Bulk / lặp lại, search / xử lý dữ liệu lớn | **Gemini** | Rẻ, context lớn, flash nhanh. |
| Code nhanh | **Codex** ✅ | `codex exec` headless, ChatGPT subscription bao usage. |
| Review / verify + điều phối (lead) | **Claude** | Suy luận mạnh, đã là `lead` duy nhất được finalize. |
| Nội dung sáng tạo (thiết kế) | **ChatGPT** `[F?]` | Creative writing/ý tưởng. Chưa có driver — fallback Claude. |
| ~~Antigravity `agy`~~ | ❌ **Loại** | ToS gói consumer Google cấm AI agent khác gọi `agy` làm worker (xem §6). |

---

## 2. Mô hình khái niệm: Role ≠ Provider

Tách 2 khái niệm (code đã ngầm tách sẵn):

- **Role** = một "ghế" logic trong team (vd `lead`, `coder`, `researcher`, `designer`). Là khóa trong `members` + là cái agent dùng để `to_role`.
- **Provider** = backend chạy ghế đó (`claude` | `gemini` | `codex` | ...).

Routing = **chọn tập role cần cho task** rồi **bind mỗi role vào provider rẻ-mạnh nhất**. Output đúng bằng `TeamBody` mà `/team` đang nhận ⇒ không đụng `TeamRuntime`.

**Bất biến thiết kế (giữ qua mọi thay đổi):**
1. `lead` **luôn = Claude**. Chỉ lead `finalize` ⇒ Claude luôn là người review/verify cuối. Khớp tầm nhìn + khớp code.
2. Specialist (coder/researcher/designer) là **non-lead** ⇒ không thể tự kết thúc; loop-guard tự escalate về lead. An toàn sẵn.
3. Routing chỉ **thêm** (lớp trên + nhánh `build_driver` mới). Không sửa semantics loop.

---

## 3. Luật routing

### 3.1 Bảng routing (nguồn sự thật)

Phân loại **task-type → role → provider**. Mỗi task có thể kích hoạt nhiều role.

| Task-type (tín hiệu) | Role | Provider | Ghi chú |
|---|---|---|---|
| Tổng hợp/điều phối, review, verify, quyết định cuối | `lead` | **claude** | Luôn có mặt, luôn là lead. |
| "tìm / tra / quét / tổng hợp dữ liệu lớn / lặp lại / nhiều mục" | `researcher` | **gemini** | Context lớn, rẻ. Quota ngày `[G2]`. |
| "viết code / sửa / refactor / sinh script" | `coder` | **codex** ✅ | Fallback **claude** nếu `_available_providers()["codex"]` false. |
| "nội dung sáng tạo / thiết kế / copy / ý tưởng" | `designer` | **chatgpt** `[F?]` | Fallback **claude** — chưa có driver. |

> **Antigravity đã bỏ khỏi bảng** (trước là dòng `builder → antigravity [B?]`). Lý do: ToS — xem §6. Nếu sau cần agentic đa bước, chỉ qua API chính thức có phí (không phải `agy` local).

### 3.2 Chọn router: 3 hướng (khuyến nghị #1)

| Hướng | Cách làm | Ưu | Nhược | Khi dùng |
|---|---|---|---|---|
| **(1) Rule-based (khuyến nghị khởi đầu)** | Hàm `route(task)->TeamBody`: match keyword/tag + luật §3.1. User vẫn override được trong UI. | Rẻ, deterministic, test được bằng assert, 0 token. | Keyword thô, miss intent lắt léo. | **Bắt đầu tại đây.** |
| (2) LLM-classifier | 1 lời gọi rẻ (Gemini flash **hoặc** Claude Haiku) phân loại task → danh sách role. | Hiểu ngôn ngữ tự nhiên tốt hơn. | Tốn 1 call/chi phí, thêm độ trễ + điểm lỗi. | Chỉ khi rule-based **đo được** là miss nhiều. |
| (3) Manual (đang có) | User tự chọn `members` trong UI. | Kiểm soát tối đa, 0 logic mới. | Không "auto specialist" như tầm nhìn. | Luôn giữ làm **đường thoát/override**. |

> **Ponytail:** làm (1) trước, giữ (3) làm override. **Chưa** xây (2) tới khi (1) đo được là thiếu. Router (1) chỉ cần ~1 hàm thuần + 1 bảng từ khóa + test — không cần class/abstraction.

### 3.3 Luật an toàn & fallback (bắt buộc)

- **Provider chưa sẵn → fallback về `claude`**, không để `build_driver` ném `ValueError` giữa chừng. Router phải hỏi `_available_providers()` (mở rộng, xem §5) trước khi bind.
- **`lead` không bao giờ bị route sang provider khác.** Nếu task thuần một loại (vd chỉ bulk) → team tối thiểu = `{lead: claude, researcher: gemini}` để vẫn có review cuối.
- **`max_agents=3`** (config) ⇒ router không bind quá 3 role trừ khi nâng config. Ưu tiên: lead + 1–2 specialist liên quan nhất.
- Specialist down (crash/quota) → loop đã tự báo lead; router không cần retry. Lead tự quyết làm tiếp hay bỏ.

---

## 4. Giao tiếp & bàn giao (tái dùng turn-loop)

**Không thêm cơ chế comm mới.** Dùng nguyên `TeamRuntime`:

- Bàn giao = mỗi agent set `to_role` trong JSON reply → `TeamRuntime` chuyển lượt. Loop-guard + `max_turns` + escalate-về-lead đã lo chống loop.
- **Seed lead:** prompt mở đầu cho `lead` (Claude) liệt kê các role đang có để nó biết `to_role` nào tồn tại rồi chủ động delegate. `_build_prompt` đã nhúng `roles = ", ".join(self.members)` ⇒ **đã đủ**, chỉ cần router bơm đúng tập members. `[G3]` cân nhắc 1 câu nhắc "ủy việc X cho researcher/coder trước khi tự làm" để lead thực sự delegate thay vì ôm việc.
- **Finalize = review gate:** chỉ Claude finalize ⇒ đầu ra cuối luôn đi qua review của Claude. Khớp "review/verify cuối".

**Giới hạn đã biết của loop (ghi để không vỡ kỳ vọng):**
- Prompt hiện ép *"Không dùng bất kỳ tool nào; chỉ suy luận rồi trả JSON"* ⇒ specialist **trả code/kết quả dạng text**, KHÔNG sửa file. "Code nhanh → Codex" nghĩa là *sinh code*, không phải tự apply. (Codex `codex exec` ở chế độ team-loop chỉ dùng để sinh text; nếu sau này muốn Codex thao tác file thật → cần nhánh loop khác, ngoài scope spec này.)
- Gemini read-only (không auto-approve tool) ⇒ hợp vai researcher/reviewer, không hợp vai "làm".

---

## 5. Ánh xạ lên code hiện có

### 5.1 `drivers.py :: build_driver` — nhánh provider

```python
def build_driver(provider: str) -> AgentDriver:
    if provider == "claude":  return ClaudeSdkDriver()
    if provider == "gemini":  return GeminiCliDriver()
    if provider == "codex":   return CodexCliDriver()        # ✅ đã có
    if provider == "chatgpt": return OpenAiDriver()          # [F?] chưa làm
    raise ValueError(f"unknown provider {provider}")
```

Mỗi provider mới = 1 file `drivers_<x>.py` implement `AgentDriver.run(prompt)->str`. **Hợp đồng tối thiểu** mọi driver phải thỏa (để drop vào loop không sửa gì khác):
1. `run(prompt)` trả **text thuần** (loop tự parse JSON; reply không-JSON bị coi là message gửi lead — fail-safe sẵn).
2. Non-interactive/headless, **không chờ người**, có timeout, lỗi → raise (loop bắt).
3. `aclose()` dọn tài nguyên.

> `CodexCliDriver` là tham chiếu mẫu cho driver CLI tiếp theo: resolve full path exe (tránh WinError 2 trên Windows), `stdin=DEVNULL` (tránh treo), parse stdout thẳng.

### 5.2 `_available_providers()` — mở rộng probe

Hiện: `{"claude": True, "gemini": which("gemini"), "codex": which("codex")}`. Thêm `chatgpt` theo cách detect tương ứng `[F?]`. Router đọc hàm này để fallback.

### 5.3 Lớp router mới (nhỏ, additive) — **việc chính còn lại**

- Vị trí: 1 hàm `route(task, available)->TeamBody` (file mới `routing.py` hoặc trong `app.py`). Nhận task + `_available_providers()`, trả `members`+`lead` theo §3.
- `/team` giữ nguyên (vẫn nhận TeamBody thủ công). Thêm **endpoint/nhánh** `POST /team/auto` (hoặc cờ `auto=true`) gọi `route()` rồi chạy y hệt. ⇒ manual mode (override) và auto mode sống song song. `[G4]`
- Test: `route()` thuần hàm ⇒ assert bảng case (bulk→gemini, code→codex|fallback claude, lead luôn claude, provider thiếu→fallback). Không cần framework.

### 5.4 Cost/observability

- `CostAggregator` chỉ thấy `cost_usd` từ `TurnResult` (Claude). **Gemini/Codex không nạp cost** ⇒ tổng chi phí hiện **thiên lệch về Claude** `[G1]`. Để router "cost-aware" thật thì cần mỗi driver tự ước lượng/trả cost (hoặc map token→giá). Trước mắt: coi cost là **chỉ-báo tương đối**, không phải hóa đơn. (Cả Claude lẫn Codex chạy bằng subscription ⇒ chi phí thực tế là **phẳng theo gói**, không theo token.)

---

## 6. Trade-off cost / model

> Số liệu định tính để xếp hạng, không phải báo giá.

| Provider | Vai hợp | Chi phí (mô hình) | Điểm mạnh | Rủi ro/ràng buộc |
|---|---|---|---|---|
| **Claude** (SDK, subscription) | lead, review, verify, fallback mọi vai | **Subscription login** (không API key) ⇒ chi phí phẳng theo gói; `cost_usd` SDK trả là **chi phí quy ước**. | Suy luận mạnh nhất, tích hợp sâu, finalize gate. | Nếu đổi sang API key → tính tiền thật/token. Là nút cổ chai nếu ôm hết việc. |
| **Gemini** (`2.5-flash` CLI) | researcher, bulk, reviewer phụ | Rất rẻ; free/low tier. | Context lớn, nhanh, sẵn (PATH). | **Quota ngày** (reset mới chạy lại); read-only; không trả cost/token `[G1]`. |
| **Codex** ✅ (`codex exec`) | coder (sinh code) | **ChatGPT subscription** bao usage CLI (giống Claude Max — không API key). | Code nhanh; stdout sạch dễ parse. | Không trả cost/token `[G1]`; team-loop chỉ dùng để **sinh code text** (không auto-apply file). |
| **ChatGPT** `[F?]` | designer/creative | **Chưa xác nhận** — nhiều khả năng API key tính theo token. | Creative content. | Chưa có driver, chưa verify; cần feasibility riêng. Fallback Claude. |
| ~~**Antigravity `agy`**~~ | ❌ **loại** | — | Agentic đa bước (nếu drive được). | **ToS gói consumer Google CẤM** "để AI agent khác (Claude/Codex) gọi `agy` làm worker" — cấm theo **bản chất** nên lái qua terminal/co-work cũng không gỡ được. Rủi ro **khóa account**. Chỉ dùng được qua **Gemini API chính thức** (API key, có phí). |

**Khuyến nghị vận hành (chốt):**
- **Lead = Claude** cố định.
- Mặc định đẩy bulk/search sang **Gemini** để giảm tải Claude (rẻ nhất, sẵn nhất).
- **Code → Codex** (đã sẵn); fallback Claude khi Codex chưa login/không có PATH.
- **Creative → Claude tạm**, mở ChatGPT sau khi `[F?]` xong.
- **Antigravity: KHÔNG đưa vào routing.** Muốn năng lực đó → đi Gemini API chính thức, coi như provider mới (có phí), không phải `agy` local.

---

## 7. Trạng thái giả định (đã đối chiếu 2026-12-03)

### 7.1 ✅ Codex (session A) — **ĐÃ XÁC NHẬN + TÍCH HỢP**
- **A1.** Có CLI non-interactive: `codex exec <prompt>` trả text 1 lượt. ✅
- **A2.** Argv + lấy text: stdout **sạch** (không envelope), parse trực tiếp. ✅
- **A3.** Auth: **ChatGPT subscription** (`codex login`, "Logged in using ChatGPT"), không API key. ✅
- **A4.** Cost/token: **không trả** → ghi gap `[G1]` (chấp nhận, vì subscription phẳng giá). ✅
- **A5.** Timeout & lỗi: driver có timeout + raise khi exit≠0 (loop bắt). ✅
- **A6.** Read-only trong team-loop: chỉ **sinh code text**, không auto-ghi file. ✅
- → `drivers_codex.py` + `build_driver("codex")` + `_available_providers()["codex"]` đã có; smoke 3-bên pass.

### 7.2 ❌ Antigravity `agy` (session B) — **ĐÃ LOẠI (ToS)**
- `agy -p` **có** chạy headless thật. **Nhưng** ToS gói consumer Google **cấm** wrap `agy` trong coding agent bên thứ 3 / để AI agent khác delegate việc cho `agy -p`. Cấm theo **bản chất hành vi** ⇒ chèn bước terminal/co-work trung gian **không** gỡ được. Rủi ro **khóa account**.
- → **Loại khỏi team-mode.** Không thêm `AntigravityDriver`. Muốn năng lực agentic đa bước của Google → **Gemini API chính thức** (API key, có phí) như một provider mới, cân nhắc sau.

### 7.3 `[F?]` ChatGPT/creative (chưa có session phụ trách — **việc tương lai**)
- **F1.** Cần feasibility riêng: driver qua OpenAI API (key, model, cost/token) hay CLI?
- **F2.** Trước đó: creative route **fallback Claude**.
- → Đề xuất: mở 1 session feasibility ChatGPT **sau** khi router rule-based chạy ổn (tránh phân tán).

### 7.4 `[G?]` — Gap kỹ thuật nội bộ (phải xử lý khi implement router)
- **G1.** **Cost lệch:** `CostAggregator` chỉ nạp cost Claude ⇒ tổng không phản ánh Gemini/Codex. Cả Claude+Codex chạy subscription (phẳng giá) ⇒ cost chỉ là **chỉ-báo tương đối**; chấp nhận, hoặc mỗi driver tự ước lượng sau.
- **G2.** **Gemini quota ngày:** router/UI nên hiện trạng thái từ `/providers/check` để không route vào provider đã hết quota.
- **G3.** **Lead có thực sự delegate không:** có thể cần 1 câu trong seed-prompt nhắc lead ủy việc cho specialist trước khi tự làm (nếu quan sát thấy Claude ôm việc).
- **G4.** **Endpoint auto** (`/team/auto` hoặc cờ) + giữ `/team` manual làm override.
- **G5.** **`max_agents=3`:** nếu muốn lead + 3 specialist cùng lúc phải nâng config.

---

## 8. Việc kế tiếp (sau khi chốt spec)

1. ~~Thêm `drivers_codex.py` + nhánh `build_driver("codex")` + mở rộng `_available_providers()`~~ ✅ **xong.**
2. ~~Quyết định Antigravity~~ ✅ **loại (ToS).**
3. **Dựng `routing.py :: route()`** rule-based + test bảng case (§5.3). ← **việc chính còn lại.**
4. Thêm nhánh auto ở `/team` (`/team/auto`), giữ manual override `[G4]`.
5. (Sau) feasibility ChatGPT `[F?]`; (sau) cost thật cho non-Claude `[G1]`.

> **Context-saving (ngoài routing):** graphify đã áp cho repo (knowledge graph code, query offline, 0 token Claude). Obsidian memory server đã **bỏ** (auto-memory native làm đúng việc đó).
