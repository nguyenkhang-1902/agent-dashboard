from agent_dashboard.worker import AgentWorker
from agent_dashboard.client import FakeClient
from agent_dashboard.types import AgentStatus, AssistantText, ToolUse, TurnResult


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


async def test_send_while_busy_raises_agent_busy():
    import pytest
    from agent_dashboard.worker import AgentBusy
    async def emit(ev): ...
    w = AgentWorker("a1", "do X", FakeClient([]), emit, CostStub())
    w.status = AgentStatus.WORKING
    with pytest.raises(AgentBusy):
        await w.send("hi")
