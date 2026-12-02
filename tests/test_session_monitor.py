import json
from agent_dashboard import session_monitor as sm


def _write(path, events):
    path.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")


def test_parse_lists_title_cwd_status(tmp_path, monkeypatch):
    proj = tmp_path / "D--test-proj"
    proj.mkdir()
    _write(proj / "sess-1.jsonl", [
        {"type": "custom-title", "customTitle": "My Task", "sessionId": "sess-1"},
        {"type": "ai-title", "aiTitle": "ai guess"},
        {"type": "user", "cwd": "D:\\test\\proj", "message": {"content": "hello"}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "hi there"}]}},
    ])
    monkeypatch.setattr(sm, "PROJECTS_DIR", tmp_path)

    ss = sm.list_sessions(window_hours=48)
    assert len(ss) == 1
    s = ss[0]
    assert s.session_id == "sess-1"
    assert s.title == "My Task"          # custom-title wins over ai-title
    assert s.project == "D:\\test\\proj"  # real cwd, not the folder slug
    assert s.status == "waiting"          # last event is assistant -> your turn


def test_title_falls_back_to_ai_then_slug(tmp_path, monkeypatch):
    proj = tmp_path / "D--p"
    proj.mkdir()
    _write(proj / "s.jsonl", [{"type": "ai-title", "aiTitle": "only ai"}, {"type": "assistant", "message": {"content": "x"}}])
    monkeypatch.setattr(sm, "PROJECTS_DIR", tmp_path)
    assert sm.list_sessions()[0].title == "only ai"


def test_window_filter_excludes_old(tmp_path, monkeypatch):
    import os, time
    proj = tmp_path / "D--old"
    proj.mkdir()
    f = proj / "s.jsonl"
    _write(f, [{"type": "user", "cwd": "D:\\x", "message": {"content": "hi"}}])
    old = time.time() - 60 * 3600
    os.utime(f, (old, old))
    monkeypatch.setattr(sm, "PROJECTS_DIR", tmp_path)
    assert sm.list_sessions(window_hours=48) == []


def test_read_transcript_roles(tmp_path, monkeypatch):
    proj = tmp_path / "D--t"
    proj.mkdir()
    _write(proj / "abc.jsonl", [
        {"type": "user", "cwd": "D:\\t", "message": {"content": "do it"}},
        {"type": "assistant", "message": {"content": [
            {"type": "text", "text": "ok"}, {"type": "tool_use", "name": "Bash", "input": {}},
        ]}},
    ])
    monkeypatch.setattr(sm, "PROJECTS_DIR", tmp_path)
    tr = sm.read_transcript("abc")
    roles = [e["role"] for e in tr]
    assert roles == ["user", "assistant", "tool"]
    assert sm.read_transcript("nope") is None


def test_get_session_missing_returns_none(tmp_path, monkeypatch):
    from agent_dashboard import session_monitor
    monkeypatch.setattr(session_monitor, "PROJECTS_DIR", tmp_path / "nope")
    assert session_monitor.get_session("x") is None
    (tmp_path / "proj").mkdir()
    monkeypatch.setattr(session_monitor, "PROJECTS_DIR", tmp_path)
    assert session_monitor.get_session("x") is None
