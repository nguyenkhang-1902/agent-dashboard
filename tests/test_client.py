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

async def test_fakeclient_second_query_streams_queued_turn():
    c = FakeClient([AssistantText("one")])
    c.queue_turn([AssistantText("two")])
    await c.query("a")
    assert (await collect(c))[0].text == "one"
    await c.query("b")
    assert (await collect(c))[0].text == "two"
