from agent_dashboard.drivers import FakeDriver
from agent_dashboard.team import TeamRuntime, _parse


def mk(members_scripts, lead="worker", **kw):
    members = {r: FakeDriver(p, s) for r, (p, s) in members_scripts.items()}
    providers = {r: p for r, (p, s) in members_scripts.items()}
    return TeamRuntime(members, providers, lead=lead, **kw)


async def test_worker_to_reviewer_then_lead_finalize():
    rt = mk(
        {
            "worker": ("claude", ['{"action":"message","to_role":"reviewer","message":"review it"}',
                                   '{"action":"finalize","final_response":"shipped"}']),
            "reviewer": ("gemini", ['{"action":"message","to_role":"worker","message":"lgtm"}']),
        }
    )
    steps = await rt.run("làm X", on_step=lambda s: None)
    assert steps[-1].action == "finalize"
    assert steps[-1].final_response == "shipped"
    assert [s.from_role for s in steps] == ["worker", "reviewer", "worker"]
    assert steps[0].provider == "claude" and steps[1].provider == "gemini"


async def test_nonlead_finalize_is_routed_to_lead_not_accepted():
    rt = mk(
        {
            "worker": ("claude", ['{"action":"message","to_role":"reviewer","message":"go"}',
                                   '{"action":"finalize","final_response":"done"}']),
            "reviewer": ("gemini", ['{"action":"finalize","final_response":"nope"}']),
        },
        lead="worker",
    )
    steps = await rt.run("t", on_step=lambda s: None)
    assert steps[1].from_role == "reviewer" and steps[1].to_role == "worker"  # reviewer's finalize → lead
    assert steps[-1].from_role == "worker" and steps[-1].final_response == "done"


async def test_maxturns_caps_pingpong_without_false_finalize():
    rt = mk(
        {
            "worker": ("claude", ['{"action":"message","to_role":"reviewer","message":"same"}'] * 8),
            "reviewer": ("gemini", ['{"action":"message","to_role":"worker","message":"same"}'] * 8),
        },
        lead="worker",
        max_turns=6,
    )
    steps = await rt.run("t", on_step=lambda s: None)
    assert len(steps) == 6  # hard cap, no infinite loop
    assert all(s.action == "message" for s in steps)  # never falsely finalized


async def test_loop_guard_escalates_to_lead_in_three_member_team():
    # reviewer keeps pinging qa with the same message; guard should redirect to the lead (worker)
    rt = mk(
        {
            "worker": ("claude", ['{"action":"message","to_role":"reviewer","message":"start"}',
                                   '{"action":"finalize","final_response":"end"}']),
            "reviewer": ("gemini", ['{"action":"message","to_role":"qa","message":"dup"}',
                                     '{"action":"message","to_role":"qa","message":"dup"}']),
            "qa": ("gemini", ['{"action":"message","to_role":"reviewer","message":"back"}']),
        },
        lead="worker",
        max_turns=8,
        repeat_route_limit=2,
    )
    steps = await rt.run("t", on_step=lambda s: None)
    # reviewer's 2nd identical "reviewer->qa:dup" trips the guard → routed to worker (lead)
    assert any(s.from_role == "reviewer" and s.to_role == "worker" for s in steps)
    assert steps[-1].action == "finalize"


async def test_parse_fail_falls_back_to_lead_message():
    rt = mk(
        {
            "worker": ("claude", ['this is not json at all',
                                   '{"action":"finalize","final_response":"recovered"}']),
            "reviewer": ("gemini", ['{"action":"message","to_role":"worker","message":"x"}']),
        },
        lead="worker",
    )
    steps = await rt.run("t", on_step=lambda s: None)
    assert steps[0].action == "message"  # non-json treated as a message
    assert steps[-1].action == "finalize"


async def test_driver_exception_becomes_message_not_crash():
    class Boom(FakeDriver):
        async def run(self, prompt):
            raise RuntimeError("cli died")

    members = {"worker": FakeDriver("claude", ['{"action":"message","to_role":"reviewer","message":"go"}',
                                               '{"action":"finalize","final_response":"ok"}']),
               "reviewer": Boom("gemini", [])}
    providers = {"worker": "claude", "reviewer": "gemini"}
    rt = TeamRuntime(members, providers, lead="worker", max_turns=4)
    steps = await rt.run("t", on_step=lambda s: None)
    assert "[lỗi reviewer]" in steps[1].message  # exception captured as a message, not a crash
    assert steps[-1].action == "finalize"


def test_parse_strips_json_fence():
    d = _parse('```json\n{"action":"finalize","final_response":"ok"}\n```')
    assert d["action"] == "finalize"


def test_parse_non_json_is_message():
    d = _parse("hello there")
    assert d == {"action": "message", "message": "hello there"}
