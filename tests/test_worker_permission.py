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
    assert w.status == AgentStatus.WORKING


async def test_safe_tool_auto_allows():
    events = []

    async def emit(ev):
        events.append(ev)

    class Cost:
        def add(self, *a): ...

    w = AgentWorker("a1", "t", FakeClient([]), emit, Cost())
    assert await w._on_permission("Read", {"p": "x"}) is True
    assert w.status != AgentStatus.WAITING_PERMISSION
    assert not any(e["type"] == "permission_request" for e in events)


def _worker():
    async def emit(ev): ...

    class Cost:
        def add(self, *a): ...

    return AgentWorker("a1", "t", FakeClient([]), emit, Cost())


async def test_permission_deny():
    w = _worker()
    fut = asyncio.ensure_future(w._on_permission("Bash", {}))
    await asyncio.sleep(0)
    await w.resolve_permission(False)
    assert await fut is False
    assert w.status == AgentStatus.WORKING


async def test_concurrent_permissions_queue():
    w = _worker()
    f1 = asyncio.ensure_future(w._on_permission("Bash", {"n": 1}))
    f2 = asyncio.ensure_future(w._on_permission("Bash", {"n": 2}))
    await asyncio.sleep(0)
    await w.resolve_permission(True)
    assert await asyncio.wait_for(f1, 1) is True
    await asyncio.sleep(0)
    await w.resolve_permission(False)
    assert await asyncio.wait_for(f2, 1) is False


async def test_stop_resolves_pending_permission():
    w = _worker()
    fut = asyncio.ensure_future(w._on_permission("Bash", {}))
    await asyncio.sleep(0)
    await w.stop()
    assert await asyncio.wait_for(fut, 1) is False
