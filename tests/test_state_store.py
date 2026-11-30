from agent_dashboard.state_store import StateStore


def test_load_missing_file_returns_empty(tmp_path):
    assert StateStore(tmp_path / "nope.json").load() == []


def test_load_corrupt_json_returns_empty(tmp_path):
    p = tmp_path / "state.json"
    p.write_text("{not json", encoding="utf-8")
    assert StateStore(p).load() == []


def test_upsert_and_reload(tmp_path):
    p = tmp_path / "state.json"
    s = StateStore(p)
    s.upsert({"agent_id": "a1", "task_title": "X", "session_id": "s1", "last_status": "waiting_input"})
    s.upsert({"agent_id": "a1", "task_title": "X", "session_id": "s2", "last_status": "paused"})
    s2 = StateStore(p)
    recs = s2.load()
    assert len(recs) == 1 and recs[0]["session_id"] == "s2"
