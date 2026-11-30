import asyncio
from agent_dashboard.worker import AgentWorker
from agent_dashboard.client import FakeClient
from agent_dashboard.types import AgentStatus


async def test_permission_allow():
    events = []

    async def emit(ev):
        events.append(ev)

    class Cost:
        def add(self, *a): ...

    w = AgentWorker("a1", "t", FakeClient([]), emit, Cost())
    fut = asyncio.ensure_future(w._on_permission("Bash", {"cmd": "ls"}))
    await asyncio.sleep(0)
    assert w.status == AgentStatus.WAITING_PERMISSION
    assert any(e["type"] == "permission_request" for e in events)
    await w.resolve_permission(True)
    assert await fut is True


async def test_safe_tool_auto_allows():
    async def emit(ev): ...

    class Cost:
        def add(self, *a): ...

    w = AgentWorker("a1", "t", FakeClient([]), emit, Cost())
    assert await w._on_permission("Read", {"p": "x"}) is True
    assert w.status != AgentStatus.WAITING_PERMISSION
