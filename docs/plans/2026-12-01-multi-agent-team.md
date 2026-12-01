# Multi-Agent Team Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development hoặc executing-plans để thực thi từng task. Bước dùng checkbox `- [ ]`.

**Goal:** Thêm chế độ "Nhóm" cho Agent Dashboard: Claude + Gemini nói chuyện với nhau qua turn loop để cùng làm 1 task, hiển thị hội thoại màu theo provider.

**Architecture:** `AgentDriver` ABC (1 method `run`) + 2 impl (Claude SDK, Gemini CLI arg-mode) + `TeamRuntime` (turn loop: route theo `to_role`, chỉ lead `finalize`, loop-guard, max_turns). UI tab mới stream `team_step`. Windows-safe, không PTY/bash.

**Tech Stack:** Python 3.10+, FastAPI, `claude-agent-sdk`, `@google/gemini-cli` (subprocess), vanilla JS.

**Spec:** [docs/specs/2026-12-01-multi-agent-team.md](../specs/2026-12-01-multi-agent-team.md)

## Global Constraints

- **Windows-safe:** subprocess qua **argv list** (`["gemini","-p",prompt,...]`), KHÔNG `shell=True`, KHÔNG `bash -c`. Chống injection + chạy trên win32.
- **Gemini read-only:** luôn `--approval-mode plan` ở v1.
- **max_turns cứng** (mặc định 6) + loop-guard → không đốt token vô hạn.
- **Fail-safe:** parse fail / driver lỗi → biến thành message gửi lead, KHÔNG sập nhóm.
- Test không được gọi CLI/SDK thật → dùng `FakeDriver` + mock subprocess.
- Tiếng Việt cho UI/chuỗi người đọc; tên hàm/biến tiếng Anh.

---

## Task 0: Probe shape JSON của Gemini CLI (grounding, không code sản phẩm)

**Mục đích:** chốt envelope thật của `gemini -o json` trước khi viết parser.

- [ ] **Step 1:** Chạy (cần `gemini` đã login):
```bash
gemini -p 'Reply with ONLY this JSON on one line: {"action":"finalize","final_response":"hi"}' -o json --approval-mode plan
```
- [ ] **Step 2:** Ghi lại shape thật vào đầu `drivers.py` dạng comment (vd envelope `{"response":"...","stats":{...}}` → lấy `.response` rồi parse JSON lồng; hoặc nếu `-o json` trả thẳng text → parse 1 lớp). **Parser ở Task 2 bám theo kết quả thật này**, không đoán.

> Nếu Gemini chưa login/chưa chạy được: dừng, báo người dùng login `gemini` 1 lần. KHÔNG tự nhập credential.

---

## Task 1: `AgentDriver` ABC + `FakeDriver` + `build_driver`

**Files:**
- Create: `agent_dashboard/drivers.py`
- Test: `tests/test_drivers.py`

**Interfaces:**
- Produces: `class AgentDriver(ABC)` với `provider: str`, `async run(self, prompt: str) -> str`. `FakeDriver(provider, scripted: list[str])` trả lần lượt từng phần tử. `build_driver(provider: str) -> AgentDriver`.

- [ ] **Step 1: Test trước**
```python
# tests/test_drivers.py
import pytest
from agent_dashboard.drivers import FakeDriver, AgentDriver

async def test_fake_driver_returns_scripted_in_order():
    d = FakeDriver("claude", ['{"action":"message","to_role":"reviewer","message":"a"}',
                              '{"action":"finalize","final_response":"done"}'])
    assert d.provider == "claude"
    assert await d.run("x") == '{"action":"message","to_role":"reviewer","message":"a"}'
    assert await d.run("y") == '{"action":"finalize","final_response":"done"}'

def test_fake_driver_is_agentdriver():
    assert isinstance(FakeDriver("g", []), AgentDriver)
```
- [ ] **Step 2: Chạy → FAIL** (`pytest tests/test_drivers.py -v`, expected: ImportError).
- [ ] **Step 3: Implement**
```python
# agent_dashboard/drivers.py
from abc import ABC, abstractmethod

class AgentDriver(ABC):
    provider: str
    @abstractmethod
    async def run(self, prompt: str) -> str: ...

class FakeDriver(AgentDriver):
    def __init__(self, provider: str, scripted: list[str]):
        self.provider = provider
        self._scripted = list(scripted)
        self._i = 0
    async def run(self, prompt: str) -> str:
        out = self._scripted[self._i]
        self._i += 1
        return out

def build_driver(provider: str) -> AgentDriver:
    if provider == "claude":
        from agent_dashboard.drivers_claude import ClaudeSdkDriver  # Task 3
        return ClaudeSdkDriver()
    if provider == "gemini":
        from agent_dashboard.drivers_gemini import GeminiCliDriver  # Task 2
        return GeminiCliDriver()
    raise ValueError(f"unknown provider {provider}")
```
- [ ] **Step 4: Chạy → PASS.**
- [ ] **Step 5: Commit** `feat(team): add AgentDriver abstraction + FakeDriver`.

---

## Task 2: `GeminiCliDriver` (build argv thuần + chạy subprocess + parse envelope)

**Files:**
- Create: `agent_dashboard/drivers_gemini.py`
- Test: `tests/test_drivers_gemini.py`

**Interfaces:**
- Consumes: `AgentDriver` (Task 1).
- Produces: `GeminiCliDriver(model="gemini-2.5-flash", timeout=120)`. Hàm thuần `build_argv(prompt, model) -> list[str]` và `extract_text(raw_stdout: str) -> str` (bóc envelope `-o json` theo Task 0) tách riêng để test không cần subprocess.

- [ ] **Step 1: Test build_argv + extract_text (thuần, không subprocess)**
```python
# tests/test_drivers_gemini.py
from agent_dashboard.drivers_gemini import build_argv, extract_text

def test_build_argv_uses_arg_mode_plan_json():
    argv = build_argv("hãy review", "gemini-2.5-flash")
    assert argv[0] == "gemini"
    assert "-p" in argv and "hãy review" in argv          # prompt là 1 phần tử riêng (chống injection)
    assert "--approval-mode" in argv and "plan" in argv    # read-only
    assert "-o" in argv and "json" in argv

def test_extract_text_unwraps_envelope():
    # shape chốt ở Task 0 (ví dụ envelope {"response": "..."} )
    raw = '{"response":"{\\"action\\":\\"finalize\\",\\"final_response\\":\\"ok\\"}","stats":{}}'
    assert '"action":"finalize"' in extract_text(raw)

def test_extract_text_passthrough_when_not_enveloped():
    raw = '{"action":"message","to_role":"worker","message":"hi"}'
    assert extract_text(raw) == raw
```
- [ ] **Step 2: Chạy → FAIL.**
- [ ] **Step 3: Implement** (parser bám shape thật từ Task 0; dưới là khung — chỉnh theo probe):
```python
# agent_dashboard/drivers_gemini.py
import asyncio, json, shutil
from agent_dashboard.drivers import AgentDriver

def build_argv(prompt: str, model: str) -> list[str]:
    return ["gemini", "-p", prompt, "-m", model, "-o", "json", "--approval-mode", "plan"]

def extract_text(raw_stdout: str) -> str:
    raw = raw_stdout.strip()
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return raw                      # không phải JSON envelope → trả thô
    if isinstance(obj, dict) and "response" in obj:   # envelope -o json (chốt ở Task 0)
        return str(obj["response"]).strip()
    return raw

class GeminiCliDriver(AgentDriver):
    provider = "gemini"
    def __init__(self, model: str = "gemini-2.5-flash", timeout: float = 120.0):
        self.model = model
        self.timeout = timeout
    async def run(self, prompt: str) -> str:
        if shutil.which("gemini") is None:
            raise RuntimeError("gemini CLI chưa cài / chưa trên PATH")
        proc = await asyncio.create_subprocess_exec(
            *build_argv(prompt, self.model),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), self.timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise RuntimeError(f"gemini timeout sau {self.timeout}s")
        if proc.returncode != 0:
            raise RuntimeError(f"gemini lỗi: {err.decode(errors='replace')[:300]}")
        return extract_text(out.decode(errors="replace"))
```
- [ ] **Step 4: Chạy → PASS** (3 test thuần).
- [ ] **Step 5: Commit** `feat(team): gemini CLI driver (arg-mode, read-only, json unwrap)`.

---

## Task 3: `ClaudeSdkDriver` (bọc sdk_client một-phát)

**Files:**
- Create: `agent_dashboard/drivers_claude.py`
- Test: gộp vào `tests/test_drivers.py` (mock sdk_client).

**Interfaces:**
- Consumes: `AgentDriver`; `sdk_client.RealClient` (connect/query/receive_response).
- Produces: `ClaudeSdkDriver()` — `run(prompt)` = connect (nếu chưa) → query → gom text các `AssistantText` tới `TurnResult`, trả chuỗi nối.

- [ ] **Step 1: Test với fake client** (inject client giả trả AssistantText + TurnResult):
```python
async def test_claude_driver_concatenates_assistant_text():
    from agent_dashboard.drivers_claude import ClaudeSdkDriver
    from agent_dashboard.types import AssistantText, TurnResult
    class FakeC:
        async def connect(self): ...
        async def query(self, t): self._t = t
        async def receive_response(self):
            yield AssistantText(text='{"action":"finalize",')
            yield AssistantText(text='"final_response":"ok"}')
            yield TurnResult(subtype="success", cost_usd=0, input_tokens=0, output_tokens=0)
    d = ClaudeSdkDriver(client=FakeC())
    assert await d.run("x") == '{"action":"finalize","final_response":"ok"}'
```
- [ ] **Step 2: Chạy → FAIL.**
- [ ] **Step 3: Implement** — `__init__(self, client=None)`; lazy tạo `RealClient` nếu None; `run` connect-once (cờ `_connected`), gom `m.text` của `AssistantText`, dừng ở `TurnResult`. (Tái dùng type từ `agent_dashboard/types.py`.)
- [ ] **Step 4: Chạy → PASS.**
- [ ] **Step 5: Commit** `feat(team): claude SDK driver (one-shot run)`.

---

## Task 4: `TeamRuntime` — turn loop (CORE)

**Files:**
- Create: `agent_dashboard/team.py`
- Test: `tests/test_team.py`

**Interfaces:**
- Consumes: `AgentDriver` (map `role -> driver`), `FakeDriver` cho test.
- Produces: `TeamStep` dataclass (`turn, action, from_role, to_role, message, provider, final_response`). `TeamRuntime(members: dict[str,AgentDriver], providers: dict[str,str], lead: str, max_turns=6, repeat_route_limit=2)`. `async run(task, on_step) -> list[TeamStep]` — `on_step` callback stream mỗi bước.

- [ ] **Step 1: Test route + finalize gate + loop-guard + parse-fail** (FakeDriver kịch bản):
```python
# tests/test_team.py
import pytest
from agent_dashboard.drivers import FakeDriver
from agent_dashboard.team import TeamRuntime

def mk(members_scripts, lead="worker", **kw):
    members = {r: FakeDriver(p, s) for r,(p,s) in members_scripts.items()}
    providers = {r: p for r,(p,s) in members_scripts.items()}
    return TeamRuntime(members, providers, lead=lead, **kw)

async def test_worker_to_reviewer_then_lead_finalize():
    rt = mk({
        "worker":   ("claude", ['{"action":"message","to_role":"reviewer","message":"review it"}',
                                 '{"action":"finalize","final_response":"shipped"}']),
        "reviewer": ("gemini", ['{"action":"message","to_role":"worker","message":"lgtm"}']),
    })
    steps = await rt.run("làm X", on_step=lambda s: None)
    assert steps[-1].action == "finalize"
    assert steps[-1].final_response == "shipped"
    assert [s.from_role for s in steps] == ["worker","reviewer","worker"]

async def test_nonlead_finalize_is_routed_to_lead_not_accepted():
    rt = mk({
        "worker":   ("claude", ['{"action":"finalize","final_response":"ok"}']),
        "reviewer": ("gemini", ['{"action":"finalize","final_response":"I(reviewer) try finalize"}']),
    }, lead="worker")
    # lead gửi reviewer trước? -> điều chỉnh kịch bản: worker msg reviewer, reviewer finalize (bị chặn -> về lead)
    rt = mk({
        "worker":   ("claude", ['{"action":"message","to_role":"reviewer","message":"go"}',
                                 '{"action":"finalize","final_response":"done"}']),
        "reviewer": ("gemini", ['{"action":"finalize","final_response":"nope"}']),
    }, lead="worker")
    steps = await rt.run("t", on_step=lambda s: None)
    assert steps[-1].from_role == "worker" and steps[-1].final_response == "done"

async def test_loop_guard_breaks_pingpong():
    rt = mk({
        "worker":   ("claude", ['{"action":"message","to_role":"reviewer","message":"same"}']*5),
        "reviewer": ("gemini", ['{"action":"message","to_role":"worker","message":"same"}']*5),
    }, lead="worker", max_turns=10, repeat_route_limit=2)
    steps = await rt.run("t", on_step=lambda s: None)
    assert len(steps) <= 10                       # không vượt max_turns
    assert any(s.to_role == "worker" and s.from_role != "reviewer" for s in steps) or len(steps) < 10

async def test_parse_fail_falls_back_to_lead_message():
    rt = mk({
        "worker":   ("claude", ['this is not json at all',
                                 '{"action":"finalize","final_response":"recovered"}']),
        "reviewer": ("gemini", ['{"action":"message","to_role":"worker","message":"x"}']),
    }, lead="worker")
    steps = await rt.run("t", on_step=lambda s: None)
    assert steps[0].action == "message"           # non-json coi là message
    assert steps[-1].action == "finalize"
```
- [ ] **Step 2: Chạy → FAIL.**
- [ ] **Step 3: Implement** turn loop:
```python
# agent_dashboard/team.py
import json
from collections import Counter
from dataclasses import dataclass, field

@dataclass
class TeamStep:
    turn: int; action: str; from_role: str; to_role: str | None
    message: str; provider: str; final_response: str | None = None

def _parse(raw: str) -> dict:
    raw = raw.strip()
    # bóc ```json ... ``` nếu có
    if raw.startswith("```"):
        raw = raw.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        if raw.startswith("json"): raw = raw[4:].strip()
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict) and "action" in obj:
            return obj
    except json.JSONDecodeError:
        pass
    return {"action": "message", "message": raw}   # fail-safe: coi là message

class TeamRuntime:
    def __init__(self, members, providers, lead, max_turns=6, repeat_route_limit=2):
        self.members = members; self.providers = providers; self.lead = lead
        self.max_turns = max_turns; self.repeat_route_limit = max(2, repeat_route_limit)

    async def run(self, task, on_step):
        steps: list[TeamStep] = []
        current = self.lead
        incoming = f"TASK: {task}"
        sender = "user"
        routes = Counter()
        for turn in range(self.max_turns):
            prompt = self._build_prompt(task, steps, sender, current)
            try:
                raw = await self.members[current].run(prompt)
            except Exception as e:
                raw = json.dumps({"action":"message","to_role":self.lead,"message":f"[lỗi {current}] {e}"})
            d = _parse(raw)
            action = d.get("action","message")
            to_role = d.get("to_role")
            msg = d.get("message","") or d.get("final_response","")
            prov = self.providers[current]

            # chỉ lead được finalize
            if action == "finalize" and current == self.lead:
                step = TeamStep(turn, "finalize", current, None, msg, prov, d.get("final_response",""))
                steps.append(step); on_step(step); return steps
            if action == "finalize":                      # non-lead finalize -> message về lead
                action, to_role = "message", self.lead

            # route hợp lệ?
            if to_role not in self.members or to_role == current:
                to_role = self.lead if current != self.lead else self._other(current)

            # loop-guard
            fp = f"{current}->{to_role}:{msg[:240]}"
            routes[fp] += 1
            if routes[fp] >= self.repeat_route_limit and current != self.lead:
                to_role = self.lead

            step = TeamStep(turn, "message", current, to_role, msg, prov)
            steps.append(step); on_step(step)
            sender, current, incoming = current, to_role, msg
        return steps                                       # hết max_turns, dừng sạch

    def _other(self, role):
        return next((r for r in self.members if r != role), role)

    def _build_prompt(self, task, steps, sender, current):
        hist = "\n".join(f"[{s.from_role}→{s.to_role}] {s.message}" for s in steps)
        return (
            f"Bạn là '{current}' trong một nhóm. TASK gốc: {task}\n"
            f"Lịch sử trao đổi:\n{hist or '(chưa có)'}\n"
            f"Người gửi lượt này: {sender}.\n"
            f'CHỈ trả JSON 1 dòng: {{"action":"message"|"finalize","to_role":"<role>","message":"...","final_response":"..."}}. '
            f'Chỉ lead ({self.lead}) được "finalize".'
        )
```
- [ ] **Step 4: Chạy → PASS** (sửa vòng lặp cho tới khi 4 test xanh).
- [ ] **Step 5: Commit** `feat(team): TeamRuntime turn loop with finalize gate + loop-guard`.

---

## Task 5: API — `POST /team` + WS `team_step`

**Files:**
- Modify: `agent_dashboard/app.py`
- Test: `tests/test_app.py` (thêm 1 test dùng monkeypatch `build_driver` → FakeDriver).

**Interfaces:**
- Consumes: `TeamRuntime`, `build_driver`.
- Produces: `POST /team` body `{task, members: {role: provider}, lead, max_turns}` → chạy nền, mỗi `TeamStep` broadcast WS event `{"type":"team_step", ...asdict(step)}`; trả `{"ok": true}` khi nhận.

- [ ] **Step 1: Test** — monkeypatch `app.build_driver` trả `FakeDriver` kịch bản finalize nhanh; POST `/team`; assert nhận 200 + (nếu dễ) 1 event team_step qua TestClient WS. Nếu WS khó test đồng bộ → assert runtime được gọi + trả ok.
- [ ] **Step 2: Chạy → FAIL.**
- [ ] **Step 3: Implement** route: build `members = {role: build_driver(p)}`, `providers`, tạo `TeamRuntime`, chạy `asyncio.create_task(rt.run(task, on_step=lambda s: asyncio.create_task(hub.broadcast({"type":"team_step", **asdict(s)}))))`. Validate `lead in members`, `max_turns` clamp 1..12.
- [ ] **Step 4: Chạy → PASS.**
- [ ] **Step 5: Commit** `feat(team): POST /team endpoint streaming team_step over WS`.

---

## Task 6: UI — tab "👥 Nhóm"

**Files:**
- Modify: `agent_dashboard/static/index.html`, `agent_dashboard/static/app.js` (bump `?v=`)

- [ ] **Step 1:** Thêm tab "👥 Nhóm" vào header (cạnh Agent / Session thật); `switchTab` hiện `#team` (display flex/block), ẩn khác.
- [ ] **Step 2:** Form nhóm: checkbox thành viên (Claude luôn có; Gemini — gọi `GET /providers` hoặc hardcode + disable nếu backend báo thiếu), radio chọn lead, input `max_turns` (default 6), textarea task, nút "Giao cho nhóm" → `POST /team`.
- [ ] **Step 3:** Khung hội thoại `#team-convo`: handle WS `team_step` → append bong bóng; màu theo `PROVIDER_COLORS = {claude:"#a78bfa", gemini:"#4285f4"}` dựa `step.provider`; nhãn `from_role (provider) → to_role`; bước `finalize` tô nổi bật hiện `final_response`.
- [ ] **Step 4:** Trạng thái nhóm: "đang chạy turn k", "✓ xong", "dừng (hết lượt)", "lỗi".
- [ ] **Step 5: Commit** `feat(team): UI tab for multi-agent team conversation`.

> Không có framework test frontend (non-goal) → verify UI ở Task 7 smoke thật.

---

## Task 7: Smoke thật + test + review (Definition of Done)

- [ ] **Step 1:** `pytest` — toàn bộ xanh (cũ + mới). Gọi agent **`nk-test`** đảm bảo phủ turn loop + driver.
- [ ] **Step 2: Smoke thật** (cần `gemini` đã login): chạy server, tab Nhóm, giao task nhỏ "viết hàm cộng 2 số rồi nhờ reviewer soi". Kỳ vọng: ≥1 vòng Claude↔Gemini, lead finalize, bong bóng đúng màu, dừng sạch. Ghi kết quả vào spec §7.
- [ ] **Step 3:** `/code-review` mức **medium** — soi kỹ **subprocess** (argv không shell, prompt không nối chuỗi lệnh), loop-guard thật sự chặn, không rò lỗi làm sập nhóm.
- [ ] **Step 4:** Sửa finding (nếu có), chạy lại test xanh.
- [ ] **Step 5: Commit** `test(team): smoke + review fixes` + báo DONE.

---

## Self-review (đã rà)

- **Spec coverage:** turn loop (T4), 2 driver (T2,T3), API (T5), UI (T6), an toàn Gemini read-only + argv (Global Constraints, T2), probe JSON (T0). ✅
- **Type nhất quán:** `AgentDriver.run`, `TeamStep` fields, `build_driver` dùng xuyên suốt T1→T5. ✅
- **Placeholder:** code lõi (turn loop, parse, argv, driver) có thật; parser Gemini chốt theo T0 (đã nêu rõ là bám probe, không đoán). ✅
