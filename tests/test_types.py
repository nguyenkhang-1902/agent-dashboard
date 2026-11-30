from agent_dashboard.types import AgentStatus, TurnResult, make_event
def test_status_values():
    assert AgentStatus.WAITING_INPUT.value == "waiting_input"
def test_event_shape():
    ev = make_event("text_delta", "a1", text="hi")
    assert ev == {"type": "text_delta", "agent_id": "a1", "text": "hi"}
def test_turn_result_fields():
    r = TurnResult("sess-1", 0.01, 10, 20, "success")
    assert r.session_id == "sess-1" and r.cost_usd == 0.01
