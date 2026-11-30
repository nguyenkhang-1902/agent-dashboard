# Agent Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Dựng web dashboard Python tự host 2–3 Claude agent ("nhân viên"): xem trạng thái, mở hội thoại đọc, gõ giao việc tiếp.

**Architecture:** 1 process FastAPI + frontend web; mỗi agent = 1 `ClaudeSDKClient` bọc trong `AgentWorker`, giữ trong `AgentManager`. Event stream ra trình duyệt qua WebSocket. Logic agent tách khỏi SDK qua **seam `AgentClient`** (prod = `RealClient`, test = `FakeClient`) → test không gọi cloud.

**Tech Stack:** Python 3.10+, FastAPI, uvicorn, WebSocket, `claude-agent-sdk ≥ 0.2.137`, anyio; test: pytest + pytest-asyncio; frontend: HTML + JS thuần.

**Spec:** `docs/specs/2026-11-30-agent-dashboard-design.md`

## Global Constraints

- Python ≥ 3.10; `claude-agent-sdk ≥ 0.2.137` (cần `resume`/`fork_session`).
- `AgentWorker` và logic nghiệp vụ **KHÔNG import `claude_agent_sdk`** — chỉ qua seam `AgentClient` + normalized message types. Chỉ `sdk_client.py` được import SDK.
- Trần đồng thời: `MAX_AGENTS = 3` (env override).
- Secrets: `ANTHROPIC_API_KEY` chỉ từ env; `.env` và `state.json` nằm trong `.gitignore`, KHÔNG commit.
- Vòng nhận message: **tiêu thụ hết tới `TurnResult`, KHÔNG `break` giữa chừng** (vỡ cleanup asyncio).
- Chính sách permission (b): auto cho đọc/sửa file; Bash + lệnh nguy hiểm → `waiting_permission`, chờ user Allow/Deny.
- Commit: Conventional Commits, tiếng Anh. Commit local, KHÔNG push (chờ lệnh người dùng).

---

## File Structure

```
agent_dashboard/
  __init__.py
  types.py          # AgentStatus, normalized messages, event factories, AgentView
  client.py         # AgentClient protocol + FakeClient (test double)
  worker.py         # AgentWorker: receive loop, mapping, state machine, permission
  cost.py           # CostAggregator
  state_store.py    # StateStore (state.json round-trip)
  manager.py        # AgentManager (dict, MAX_AGENTS, create/list/stop/resume)
  sdk_client.py     # RealClient: bọc ClaudeSDKClient (ONLY file importing the SDK)
  config.py         # Config.from_env(), fail-fast nếu thiếu API key
  app.py            # FastAPI + EventHub (WS) + REST routes + startup wiring
  static/
    index.html
    app.js
tests/
  conftest.py
  test_types.py test_client.py test_worker.py test_worker_permission.py
  test_cost.py test_state_store.py test_manager.py test_app.py test_config.py
pyproject.toml
README.md
.env.example
```

---

## Locked Interfaces (dùng xuyên suốt — type consistency)

```python
# types.py
class AgentStatus(str, Enum):
    STARTING="starting"; WORKING="working"; WAITING_INPUT="waiting_input"
    WAITING_PERMISSION="waiting_permission"; PAUSED="paused"; ERROR="error"

@dataclass
class AssistantText: text: str
@dataclass
class ToolUse: name: str; input: dict
@dataclass
class TurnResult:
    session_id: str | None; cost_usd: float; input_tokens: int
    output_tokens: int; subtype: str   # "success" | "error_max_turns" | "limit" | ...

# event factory -> dict {"type":..., "agent_id":..., ...}; types:
# agent_created, status_change, text_delta, tool_use, result, permission_request, cost_update

@dataclass
class AgentView:
    agent_id: str; task: str; status: AgentStatus; cost_usd: float
```

```python
# client.py
class AgentClient(Protocol):
    session_id: str | None
    permission_handler: Callable[[str, dict], Awaitable[bool]] | None
    async def connect(self) -> None: ...
    async def query(self, prompt: str) -> None: ...
    def receive_response(self) -> AsyncIterator[object]: ...   # yields AssistantText|ToolUse|TurnResult
    async def interrupt(self) -> None: ...
    async def disconnect(self) -> None: ...
```

```python
# worker.py
class AgentWorker:
    def __init__(self, agent_id: str, task: str, client: AgentClient,
                 emit: Callable[[dict], Awaitable[None]], cost: "CostAggregator"): ...
    status: AgentStatus
    transcript: list[dict]
    async def start(self) -> None: ...            # connect + query(task) + spawn loop
    async def send(self, text: str) -> None: ...  # query(text) on same client
    async def stop(self) -> None: ...             # interrupt + disconnect
    async def resolve_permission(self, allow: bool) -> None: ...
```

```python
# manager.py
class AgentManager:
    def __init__(self, client_factory, store, emit, cost, max_agents=3): ...
    async def create(self, task: str) -> str: ...         # returns agent_id; raises TooManyAgents
    def list(self) -> list[AgentView]: ...
    def get(self, agent_id: str) -> AgentWorker | None: ...
    async def stop(self, agent_id: str) -> None: ...
    async def resume(self, agent_id: str) -> str: ...
```

---

### Task 1: Project scaffold + pytest harness

**Files:**
- Create: `pyproject.toml`, `agent_dashboard/__init__.py`, `tests/conftest.py`, `tests/test_smoke.py`, `.env.example`

**Interfaces:** Produces: chạy được `pytest`.

- [ ] **Step 1: `pyproject.toml`** — deps: `fastapi`, `uvicorn[standard]`, `claude-agent-sdk>=0.2.137`; dev: `pytest`, `pytest-asyncio`, `httpx`. Thêm `[tool.pytest.ini_options] asyncio_mode="auto"`.
- [ ] **Step 2:** tạo `agent_dashboard/__init__.py` (rỗng) và `.env.example` với `ANTHROPIC_API_KEY=` `MAX_AGENTS=3` `COST_WARN=1.0` `PORT=8787`.
- [ ] **Step 3: test harness**

```python
# tests/test_smoke.py
def test_import_package():
    import agent_dashboard  # noqa: F401
```

- [ ] **Step 4:** Run `pytest -q` → PASS (1 test).
- [ ] **Step 5:** Commit `chore: scaffold agent-dashboard project`.

---

### Task 2: types.py — status, messages, events

**Files:** Create `agent_dashboard/types.py`, `tests/test_types.py`
**Interfaces:** Produces: `AgentStatus`, `AssistantText`, `ToolUse`, `TurnResult`, `AgentView`, event factory `make_event(...)`.

- [ ] **Step 1: Failing test**

```python
# tests/test_types.py
from agent_dashboard.types import AgentStatus, TurnResult, make_event
def test_status_values():
    assert AgentStatus.WAITING_INPUT.value == "waiting_input"
def test_event_shape():
    ev = make_event("text_delta", "a1", text="hi")
    assert ev == {"type": "text_delta", "agent_id": "a1", "text": "hi"}
def test_turn_result_fields():
    r = TurnResult("sess-1", 0.01, 10, 20, "success")
    assert r.session_id == "sess-1" and r.cost_usd == 0.01
```

- [ ] **Step 2:** Run → FAIL (module missing).
- [ ] **Step 3: Implement** `types.py` với enum + dataclasses ở "Locked Interfaces" + `make_event(type, agent_id, **kw)` trả `{"type":type,"agent_id":agent_id,**kw}`.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat: add core types and event factory`.

---

### Task 3: client.py — AgentClient protocol + FakeClient

**Files:** Create `agent_dashboard/client.py`, `tests/test_client.py`
**Interfaces:** Consumes: types từ Task 2. Produces: `AgentClient` Protocol; `FakeClient(scripted: list)` phát lần lượt các normalized message khi `receive_response()`; ghi `session_id` khi gặp `TurnResult`; `query()` cho phép nạp script lượt kế qua `queue_turn(list)`.

- [ ] **Step 1: Failing test**

```python
# tests/test_client.py
import pytest
from agent_dashboard.client import FakeClient
from agent_dashboard.types import AssistantText, TurnResult

async def collect(client):
    out = []
    async for m in client.receive_response():
        out.append(m)
    return out

async def test_fakeclient_streams_and_sets_session():
    c = FakeClient([AssistantText("hello"), TurnResult("sess-9", 0.0, 1, 1, "success")])
    await c.connect(); await c.query("task")
    msgs = await collect(c)
    assert [type(m).__name__ for m in msgs] == ["AssistantText", "TurnResult"]
    assert c.session_id == "sess-9"
```

- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3: Implement** `FakeClient`: giữ `self._turns: list[list]` (lượt đầu = scripted); `receive_response()` là async generator yield từng item của lượt hiện tại, cập nhật `session_id` khi gặp `TurnResult`; `query()` nạp lượt kế nếu có; `queue_turn(items)` thêm lượt; `connect/interrupt/disconnect` no-op; `permission_handler=None`. Định nghĩa `AgentClient(Protocol)` như Locked Interfaces.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat: add AgentClient protocol and FakeClient test double`.

---

### Task 4: worker.py — receive loop, mapping, state machine

**Files:** Create `agent_dashboard/worker.py`, `tests/test_worker.py`; depends cost placeholder (dùng `CostAggregator` thật ở Task 6 — ở đây inject 1 stub nhỏ trong test).
**Interfaces:** Consumes: `AgentClient`, types. Produces: `AgentWorker` (Locked Interfaces). Phát event qua `emit`; đổi `status`; nối `transcript`.

Mapping: `AssistantText`→`text_delta` + status WORKING; `ToolUse`→`tool_use`; `TurnResult(success)`→`result` + status WAITING_INPUT + `cost.add`; `TurnResult(subtype!=success)` hoặc exception→status ERROR.

- [ ] **Step 1: Failing test**

```python
# tests/test_worker.py
from agent_dashboard.worker import AgentWorker
from agent_dashboard.client import FakeClient
from agent_dashboard.types import AgentStatus, AssistantText, ToolUse, TurnResult

class CostStub:
    def __init__(self): self.added=[]
    def add(self, agent_id, r): self.added.append(r)

async def run_worker(script):
    events=[]
    async def emit(ev): events.append(ev)
    c=FakeClient(script)
    w=AgentWorker("a1","do X",c,emit,CostStub())
    await w.start()
    return w, events

async def test_happy_path_transitions():
    w, events = await run_worker([AssistantText("hi"), ToolUse("Read",{"p":"x"}),
                                  TurnResult("s1",0.02,5,7,"success")])
    types=[e["type"] for e in events]
    assert "text_delta" in types and "tool_use" in types and "result" in types
    assert w.status == AgentStatus.WAITING_INPUT

async def test_error_subtype_sets_error():
    w,_ = await run_worker([TurnResult(None,0.0,0,0,"limit")])
    assert w.status == AgentStatus.ERROR
```

- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3: Implement** `AgentWorker`:
  - `start()`: set STARTING, emit status_change; `await client.connect()`; `await client.query(self.task)`; `await self._run()`.
  - `_run()`: `async for m in client.receive_response():` → `isinstance` dispatch; append transcript; emit tương ứng; **không break**. Bọc `try/except Exception` → set ERROR + emit. Sau loop nếu chưa WAITING_INPUT/ERROR giữ nguyên.
  - `send(text)`: `await client.query(text)`; set WORKING; `await self._run()`.
  - `stop()`: `await client.interrupt()`; `await client.disconnect()`.
  - helper `_set_status(s)` emit `status_change`.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat: add AgentWorker state machine and message mapping`.

---

### Task 5: worker permission flow (chính sách b)

**Files:** Modify `agent_dashboard/worker.py`; Create `tests/test_worker_permission.py`
**Interfaces:** Produces: `AgentWorker.resolve_permission(allow)`; worker gán `client.permission_handler = self._on_permission`. `_on_permission(tool,input)` set WAITING_PERMISSION + emit `permission_request`, await `asyncio.Future` → trả bool. SAFE_TOOLS auto-allow (Read/Edit/Write/Glob/Grep…); còn lại (Bash…) đi qua handler.

- [ ] **Step 1: Failing test**

```python
# tests/test_worker_permission.py
import asyncio
from agent_dashboard.worker import AgentWorker
from agent_dashboard.client import FakeClient
from agent_dashboard.types import AgentStatus

async def test_permission_allow():
    events=[]
    async def emit(ev): events.append(ev)
    class Cost:  # minimal
        def add(self,*a): ...
    w=AgentWorker("a1","t",FakeClient([]),emit,Cost())
    fut=asyncio.ensure_future(w._on_permission("Bash",{"cmd":"ls"}))
    await asyncio.sleep(0)
    assert w.status==AgentStatus.WAITING_PERMISSION
    assert any(e["type"]=="permission_request" for e in events)
    await w.resolve_permission(True)
    assert await fut is True

async def test_safe_tool_auto_allows():
    async def emit(ev): ...
    class Cost:
        def add(self,*a): ...
    w=AgentWorker("a1","t",FakeClient([]),emit,Cost())
    assert await w._on_permission("Read",{"p":"x"}) is True
    assert w.status!=AgentStatus.WAITING_PERMISSION
```

- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3: Implement**: `SAFE_TOOLS={"Read","Edit","Write","Glob","Grep","TodoWrite"}`. `_on_permission`: nếu tool trong SAFE_TOOLS → return True. Else: tạo `self._perm_future=asyncio.get_event_loop().create_future()`, set WAITING_PERMISSION, emit `permission_request` (kèm tool,input), `return await self._perm_future`. `resolve_permission(allow)`: `self._perm_future.set_result(allow)`; nếu allow set WORKING, nếu deny giữ WORKING (SDK sẽ nhận deny). Clear future.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat: add permission gating (auto-safe, gate Bash) to worker`.

---

### Task 6: cost.py — CostAggregator

**Files:** Create `agent_dashboard/cost.py`, `tests/test_cost.py`
**Interfaces:** Produces: `CostAggregator`: `add(agent_id, TurnResult)`, `per_agent(agent_id)->float`, `total()->float`, `over_warn(threshold)->bool`. Emit `cost_update` do manager/app lo, không ở đây.

- [ ] **Step 1: Failing test**

```python
# tests/test_cost.py
from agent_dashboard.cost import CostAggregator
from agent_dashboard.types import TurnResult
def test_accumulates_and_warns():
    c=CostAggregator()
    c.add("a1",TurnResult("s",0.6,1,1,"success"))
    c.add("a1",TurnResult("s",0.6,1,1,"success"))
    assert round(c.per_agent("a1"),2)==1.20
    assert round(c.total(),2)==1.20
    assert c.over_warn(1.0) is True
    assert c.over_warn(2.0) is False
```

- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3: Implement**: dict `_by_agent: dict[str,float]`; `add` cộng `r.cost_usd`; `total` = sum values; `over_warn` = total()>threshold.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat: add cost aggregator with warn threshold`.

---

### Task 7: state_store.py — persist session_id

**Files:** Create `agent_dashboard/state_store.py`, `tests/test_state_store.py`
**Interfaces:** Produces: `StateStore(path)`: `load()->list[dict]`, `save(records: list[dict])`, `upsert(record: dict)` (key = `agent_id`). Record: `{agent_id, task_title, session_id, last_status}`.

- [ ] **Step 1: Failing test**

```python
# tests/test_state_store.py
from agent_dashboard.state_store import StateStore
def test_upsert_and_reload(tmp_path):
    p=tmp_path/"state.json"
    s=StateStore(p)
    s.upsert({"agent_id":"a1","task_title":"X","session_id":"s1","last_status":"waiting_input"})
    s.upsert({"agent_id":"a1","task_title":"X","session_id":"s2","last_status":"paused"})
    s2=StateStore(p)
    recs=s2.load()
    assert len(recs)==1 and recs[0]["session_id"]=="s2"
```

- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3: Implement**: `load` đọc JSON (file thiếu → `[]`); `save` ghi JSON indent=2; `upsert` load→thay record cùng `agent_id` hoặc append→save. Bọc đọc lỗi JSON → `[]`.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat: add StateStore for session persistence`.

---

### Task 8: manager.py — AgentManager

**Files:** Create `agent_dashboard/manager.py`, `tests/test_manager.py`
**Interfaces:** Consumes: AgentWorker, StateStore, CostAggregator, `client_factory(resume: str|None)->AgentClient`. Produces: `AgentManager` (Locked Interfaces) + exception `TooManyAgents`.

- [ ] **Step 1: Failing test**

```python
# tests/test_manager.py
import pytest
from agent_dashboard.manager import AgentManager, TooManyAgents
from agent_dashboard.client import FakeClient
from agent_dashboard.cost import CostAggregator

class MemStore:
    def __init__(self): self.recs=[]
    def load(self): return self.recs
    def upsert(self, r): self.recs=[x for x in self.recs if x["agent_id"]!=r["agent_id"]]+[r]

async def test_create_enforces_max():
    async def emit(ev): ...
    mgr=AgentManager(lambda resume=None: FakeClient([]), MemStore(), emit, CostAggregator(), max_agents=2)
    await mgr.create("t1"); await mgr.create("t2")
    with pytest.raises(TooManyAgents):
        await mgr.create("t3")
    assert len(mgr.list())==2
```

- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3: Implement**: dict `_workers`; `create`: nếu `len>=max_agents` raise `TooManyAgents`; sinh `agent_id` (uuid4 hex[:8]); `client=client_factory(resume=None)`; `worker=AgentWorker(...)`; lưu; `asyncio.create_task(worker.start())`; emit `agent_created`; `store.upsert(...)`; return id. `list`: map worker→`AgentView`. `get`. `stop`: `await worker.stop()`, xóa dict, cập nhật store status. `resume`: đọc `session_id` từ store record, `client_factory(resume=session_id)`, tạo worker mới, start.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat: add AgentManager with MAX_AGENTS enforcement`.

---

### Task 9: app.py — FastAPI + EventHub + REST + WS (integration)

**Files:** Create `agent_dashboard/app.py`, `tests/test_app.py`
**Interfaces:** Consumes: AgentManager + FakeClient (qua factory tiêm lúc test). Produces: `create_app(manager)->FastAPI`; `EventHub` (giữ set WS, `broadcast(ev)`); routes: `POST /agents`, `POST /agents/{id}/message`, `POST /agents/{id}/stop`, `POST /agents/{id}/resume`, `POST /agents/{id}/permission`, `GET /agents`, `WS /ws`, mount `static/`.

- [ ] **Step 1: Failing test**

```python
# tests/test_app.py
from fastapi.testclient import TestClient
from agent_dashboard.app import create_app
from agent_dashboard.manager import AgentManager
from agent_dashboard.client import FakeClient
from agent_dashboard.cost import CostAggregator
from agent_dashboard.types import AssistantText, TurnResult

class MemStore:
    def __init__(self): self.recs=[]
    def load(self): return self.recs
    def upsert(self,r): self.recs=[x for x in self.recs if x["agent_id"]!=r["agent_id"]]+[r]

def build():
    hub_events=[]
    def factory(resume=None):
        return FakeClient([AssistantText("hi"), TurnResult("s1",0.01,1,1,"success")])
    mgr=AgentManager(factory, MemStore(), None, CostAggregator(), max_agents=3)
    app=create_app(mgr)
    return app

def test_create_and_list():
    app=build()
    with TestClient(app) as cl:
        r=cl.post("/agents", json={"task":"do X"})
        assert r.status_code==200 and "agent_id" in r.json()
        lst=cl.get("/agents").json()
        assert len(lst)==1 and lst[0]["task"]=="do X"
```

> Lưu ý: EventHub `emit` phải nối vào manager — ở test trên manager được tạo với `emit=None`; khi `create_app` chạy, nó gán `manager.emit = hub.broadcast`. Điều chỉnh `AgentManager` để `emit` settable sau khởi tạo (attribute, không chỉ ctor).

- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3: Implement**: `EventHub` giữ `set[WebSocket]`, `async broadcast(ev)` gửi JSON tới mọi WS (bỏ cái lỗi). `create_app(manager)`: gán `manager.emit=hub.broadcast`; routes gọi manager tương ứng (`/message`→`worker.send`, `/permission`→`worker.resolve_permission`, `/resume`→`manager.resume`); `GET /agents`→`[asdict(v) for v in manager.list()]`; `WS /ws`: accept, thêm vào hub, gửi snapshot list, giữ tới disconnect. Mount `StaticFiles` ở `/`.
- [ ] **Step 4:** Run → PASS (+ thêm 1 test WS nhận được event bằng `with cl.websocket_connect("/ws") as ws:`).
- [ ] **Step 5:** Commit `feat: add FastAPI app with EventHub, REST and WebSocket`.

---

### Task 10: config.py + sdk_client.py (RealClient) + startup wiring

**Files:** Create `agent_dashboard/config.py`, `agent_dashboard/sdk_client.py`, `tests/test_config.py`; Modify `agent_dashboard/app.py` (startup).
**Interfaces:** Produces: `Config.from_env()` (fields: `anthropic_api_key`, `max_agents`, `cost_warn`, `port`; raise `RuntimeError` nếu thiếu key). `RealClient(resume: str|None)` implement `AgentClient` bọc `ClaudeSDKClient`, convert SDK messages→normalized, wire `can_use_tool`→`permission_handler`. `main()` dựng Config→StateStore→CostAggregator→AgentManager(client_factory=RealClient)→`create_app`→uvicorn; load StateStore → hiện agent cũ dạng `paused`.

- [ ] **Step 1: Failing test (config, no network)**

```python
# tests/test_config.py
import pytest
from agent_dashboard.config import Config
def test_missing_key_fails(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        Config.from_env()
def test_defaults(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY","sk-x")
    c=Config.from_env()
    assert c.max_agents==3 and c.cost_warn==1.0
```

- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3: Implement** `config.py` (`from_env` đọc env, default `MAX_AGENTS=3`,`COST_WARN=1.0`,`PORT=8787`, raise nếu thiếu `ANTHROPIC_API_KEY`).
- [ ] **Step 4:** Run config test → PASS.
- [ ] **Step 5: Implement `sdk_client.py`** (chỉ file này import `claude_agent_sdk`):
  - `RealClient.connect()`: tạo `ClaudeSDKClient(options=ClaudeAgentOptions(resume=self._resume, can_use_tool=self._bridge, permission_mode="default"))`; `await client.connect()`.
  - `receive_response()`: `async for msg in self._c.receive_response():` → convert: `AssistantMessage` content blocks → `TextBlock`→`AssistantText`, `ToolUseBlock`→`ToolUse`; `ResultMessage`→`TurnResult(session_id, cost_usd, tokens..., subtype)`; `SystemMessage` init → set `self.session_id`. ⚠️ check `message.content` vs `message.message.content` theo `types.py` của bản SDK thực tế.
  - `_bridge(tool_name, input, ctx)`: `allow = await self.permission_handler(tool_name, input)` → trả `PermissionResultAllow()`/`PermissionResultDeny()`.
  - `query/interrupt/disconnect` ủy quyền SDK.
- [ ] **Step 6: Wire startup** trong `app.py`/`main()`; sau khi `create_app`, load `store.load()` → với mỗi record tạo card `paused` (chưa client). Chạy `uvicorn.run(app, port=config.port)`.
- [ ] **Step 7:** Commit `feat: add config, RealClient SDK adapter and startup wiring`.

---

### Task 11: Frontend — board + detail panel + WS client

**Files:** Create `agent_dashboard/static/index.html`, `agent_dashboard/static/app.js`
**Interfaces:** Consumes: REST + `WS /ws` events từ Task 9. Produces: UI; không có test tự động (verify bằng smoke Task 12).

- [ ] **Step 1:** `index.html`: khung — nút "+ Nhân viên mới" (prompt task → `POST /agents`), `#board` (các card), `#detail` (transcript + ô chat + nút Allow/Deny), `#cost` (tổng). Link `app.js`.
- [ ] **Step 2:** `app.js`:
  - `GET /agents` lúc load → render card (tên task + badge status + cost).
  - `new WebSocket(...)`; onmessage theo `ev.type`: `agent_created`/`status_change`→cập nhật card; `text_delta`/`tool_use`→append transcript panel đang mở; `result`→badge "tới lượt bạn"; `permission_request`→hiện nút Allow/Deny (gọi `POST /agents/{id}/permission`); `cost_update`→cập nhật `#cost`.
  - Click card → mở `#detail`, render transcript; ô chat gửi `POST /agents/{id}/message`.
  - Badge màu theo status (working cam, waiting_input xanh, waiting_permission vàng, error đỏ, paused xám).
- [ ] **Step 3: Verify tay:** chạy app, mở trình duyệt, tạo 1 agent giả (tạm trỏ factory về FakeClient) → thấy card + transcript stream. (Smoke thật ở Task 12.)
- [ ] **Step 4:** Commit `feat: add frontend board, detail panel and WS client`.

---

### Task 12: README + manual smoke + concurrency validation

**Files:** Create `README.md`; không code test tự động.
**Interfaces:** Xác nhận end-to-end thật + trả lời câu hỏi mở "1 agent = 1 client" với 2–3 agent song song.

- [ ] **Step 1:** `README.md`: mô tả, cài (`pip install -e .`), set `.env` (`ANTHROPIC_API_KEY`), chạy (`python -m agent_dashboard.app`), mở `localhost:8787`, cảnh báo data residency (chỉ việc public), trần `MAX_AGENTS`.
- [ ] **Step 2: Smoke thật** (chạy tay, task vứt đi): tạo 1 agent "liệt kê file trong thư mục hiện tại" → xác nhận stream + `waiting_input` + cost hiện. Ghi kết quả vào README mục "Verified".
- [ ] **Step 3: Validate concurrency:** tạo **3 agent** cùng lúc (task nhẹ) → xác nhận cả 3 chạy song song, event không lẫn giữa agent, không lỗi cleanup asyncio. Nếu lỗi → ghi lại, cân nhắc mô hình "1 client nhiều session_id" (câu hỏi mở #1 của spec).
- [ ] **Step 4:** Chạy `nk-test` (đảm bảo test xanh) rồi `/code-review` (mức medium). Sửa phát hiện.
- [ ] **Step 5:** Commit `docs: add README and record smoke + concurrency verification`.

---

## Self-Review (đã chạy)

- **Spec coverage:** ①kiến trúc→Task 2–10; ②luồng→Task 4,8,10; ③trạng thái→Task 4,5; ④lỗi→Task 4 (isolation), 8 (WS rớt), 10 (fail-fast), 6 (cost); ⑤test→seam Task 3 + unit mỗi task + integration Task 9 + smoke Task 12. Resume→Task 8/10. Permission (b)→Task 5. Cost clock→Task 6 + UI Task 11. ✓ không thiếu mục.
- **Placeholder scan:** mỗi code step có test/impl thật, không "TODO". ✓
- **Type consistency:** `AgentClient`, `AgentWorker(agent_id,task,client,emit,cost)`, `AgentManager(client_factory,store,emit,cost,max_agents)`, `TurnResult(session_id,cost_usd,input_tokens,output_tokens,subtype)`, `make_event` — dùng nhất quán mọi task. ✓
- **Open risk (ghi rõ):** vị trí content block + mô hình đa-client chưa chắc theo docs → Task 10 ghi chú check `types.py`; Task 12 validate sớm.
