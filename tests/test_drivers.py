import pytest

from agent_dashboard.drivers import AgentDriver, FakeDriver, build_driver


async def test_fake_driver_returns_scripted_in_order():
    d = FakeDriver(
        "claude",
        [
            '{"action":"message","to_role":"reviewer","message":"a"}',
            '{"action":"finalize","final_response":"done"}',
        ],
    )
    assert d.provider == "claude"
    assert await d.run("x") == '{"action":"message","to_role":"reviewer","message":"a"}'
    assert await d.run("y") == '{"action":"finalize","final_response":"done"}'


def test_fake_driver_is_agentdriver():
    assert isinstance(FakeDriver("g", []), AgentDriver)


def test_build_driver_unknown_raises():
    with pytest.raises(ValueError):
        build_driver("nope")


async def test_claude_driver_concatenates_assistant_text():
    from agent_dashboard.drivers_claude import ClaudeSdkDriver
    from agent_dashboard.types import AssistantText, TurnResult

    class FakeC:
        async def connect(self):
            ...

        async def query(self, t):
            self._t = t

        async def receive_response(self):
            yield AssistantText(text='{"action":"finalize",')
            yield AssistantText(text='"final_response":"ok"}')
            yield TurnResult(session_id=None, cost_usd=0, input_tokens=0, output_tokens=0, subtype="success")

    d = ClaudeSdkDriver(client=FakeC())
    assert d.provider == "claude"
    assert await d.run("x") == '{"action":"finalize","final_response":"ok"}'
