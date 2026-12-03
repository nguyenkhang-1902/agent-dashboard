from agent_dashboard.worker import AgentWorker
from agent_dashboard.client import FakeClient
from agent_dashboard.types import AgentStatus, AssistantText, ToolResult, ToolUse, TurnResult


class CostStub:
    def __init__(self): self.added = []
    def add(self, agent_id, r): self.added.append(r)


async def run_worker(script):
    events = []
    async def emit(ev): events.append(ev)
    c = FakeClient(script)
    cost = CostStub()
    w = AgentWorker("a1", "do X", c, emit, cost)
    await w.start()
    return w, events, cost


async def test_happy_path_transitions():
    w, events, cost = await run_worker([AssistantText("hi"), ToolUse("Read", {"p": "x"}),
                                  TurnResult("s1", 0.02, 5, 7, "success")])
    types = [e["type"] for e in events]
    assert "text_delta" in types and "tool_use" in types and "result" in types
    assert w.status == AgentStatus.WAITING_INPUT
    assert len(cost.added) == 1


async def test_image_tool_result_surfaces_as_text_but_other_results_do_not():
    w, events, _ = await run_worker([
        ToolResult("grep output: 400 lines of noise"),       # non-image: stays silent
        ToolResult("Đã tạo ảnh: /generated/abc.png\nxong"),  # image: surfaced for rendering
        TurnResult("s1", 0.01, 1, 1, "success"),
    ])
    texts = [e["text"] for e in events if e["type"] == "text_delta"]
    assert any("/generated/abc.png" in t for t in texts)
    assert not any("grep output" in t for t in texts)


async def test_error_subtype_sets_error():
    w, _, cost = await run_worker([TurnResult(None, 0.0, 0, 0, "limit")])
    assert w.status == AgentStatus.ERROR
    assert len(cost.added) == 0


class RaisingClient(FakeClient):
    async def connect(self):
        raise RuntimeError("cli missing")


async def test_connect_failure_sets_error():
    events = []
    async def emit(ev): events.append(ev)
    w = AgentWorker("a1", "do X", RaisingClient([]), emit, CostStub())
    await w.start()
    assert w.status == AgentStatus.ERROR
    assert any(e["type"] == "error" for e in events)


async def test_auto_approve_bypasses_permission_for_unsafe_tool():
    async def emit(ev): ...
    w = AgentWorker("a1", "do X", FakeClient([]), emit, CostStub())
    assert await w._on_permission("Read", {}) is True  # safe tool allowed even without auto
    w.auto_approve = True
    assert await w._on_permission("Bash", {"cmd": "rm"}) is True  # unsafe tool auto-allowed when on


async def test_send_while_busy_raises_agent_busy():
    import pytest
    from agent_dashboard.worker import AgentBusy
    async def emit(ev): ...
    w = AgentWorker("a1", "do X", FakeClient([]), emit, CostStub())
    w.status = AgentStatus.WORKING
    with pytest.raises(AgentBusy):
        await w.send("hi")
