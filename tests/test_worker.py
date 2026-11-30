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
    w = AgentWorker("a1", "do X", c, emit, CostStub())
    await w.start()
    return w, events


async def test_happy_path_transitions():
    w, events = await run_worker([AssistantText("hi"), ToolUse("Read", {"p": "x"}),
                                  TurnResult("s1", 0.02, 5, 7, "success")])
    types = [e["type"] for e in events]
    assert "text_delta" in types and "tool_use" in types and "result" in types
    assert w.status == AgentStatus.WAITING_INPUT


async def test_error_subtype_sets_error():
    w, _ = await run_worker([TurnResult(None, 0.0, 0, 0, "limit")])
    assert w.status == AgentStatus.ERROR
