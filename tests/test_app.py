from fastapi.testclient import TestClient
from agent_dashboard.app import create_app
from agent_dashboard.manager import AgentManager
from agent_dashboard.client import FakeClient
from agent_dashboard.cost import CostAggregator
from agent_dashboard.types import AssistantText, TurnResult


class MemStore:
    def __init__(self): self.recs=[]
    def load(self): return self.recs
    def upsert(self,r): self.recs=[x for x in self.recs if x["agent_id"]!=r["agent_id"]]+[r]
    def remove(self,aid): self.recs=[x for x in self.recs if x["agent_id"]!=aid]


def build(max_agents=3):
    def factory(resume=None, cwd=None, model=None, fork_session=False):
        return FakeClient([AssistantText("hi"), TurnResult("s1",0.01,1,1,"success")])
    mgr=AgentManager(factory, MemStore(), None, CostAggregator(), max_agents=max_agents)
    return create_app(mgr)


def test_create_and_list():
    app=build()
    with TestClient(app) as cl:
        r=cl.post("/agents", json={"task":"do X"})
        assert r.status_code==200 and "agent_id" in r.json()
        lst=cl.get("/agents").json()
        assert len(lst)==1 and lst[0]["task"]=="do X"


def test_too_many_agents_returns_409():
    with TestClient(build(max_agents=1)) as cl:
        assert cl.post("/agents", json={"task":"a"}).status_code==200
        assert cl.post("/agents", json={"task":"b"}).status_code==409


def test_unknown_agent_returns_404():
    with TestClient(build()) as cl:
        assert cl.post("/agents/nope/message", json={"text":"x"}).status_code==404
        assert cl.post("/agents/nope/permission", json={"allow":True}).status_code==404
        assert cl.post("/agents/nope/resume").status_code==404


def test_stop_removes_agent():
    with TestClient(build()) as cl:
        aid=cl.post("/agents", json={"task":"a"}).json()["agent_id"]
        assert cl.post(f"/agents/{aid}/stop").status_code==200
        assert cl.get("/agents").json()==[]


def test_websocket_snapshot_then_events():
    with TestClient(build()) as cl:
        with cl.websocket_connect("/ws") as ws:
            assert ws.receive_json()=={"type":"snapshot","agents":[]}
            aid=cl.post("/agents", json={"task":"do X"}).json()["agent_id"]
            ev=ws.receive_json()
            assert ev["type"]=="agent_created" and ev["agent_id"]==aid


def test_providers_endpoint_reports_claude_and_gemini():
    with TestClient(build()) as cl:
        pv = cl.get("/providers").json()
        assert pv["claude"] is True and "gemini" in pv


def test_providers_check_classifies_gemini(monkeypatch):
    from agent_dashboard import app as app_mod
    import agent_dashboard.drivers_gemini as dg

    # gemini present
    monkeypatch.setattr(app_mod, "_available_providers", lambda: {"claude": True, "gemini": True})

    async def ok_run(self, prompt):
        return "OK"

    monkeypatch.setattr(dg.GeminiCliDriver, "run", ok_run)
    with TestClient(build()) as cl:
        js = cl.get("/providers/check").json()
        assert js["claude"]["ok"] is True
        assert js["gemini"] == {"ok": True, "label": "đã đăng nhập"}

    async def quota_run(self, prompt):
        raise RuntimeError("gemini lỗi: Gemini hết quota ngày (model gemini-2.5-flash)")

    monkeypatch.setattr(dg.GeminiCliDriver, "run", quota_run)
    with TestClient(build()) as cl:
        assert cl.get("/providers/check").json()["gemini"]["label"] == "hết quota ngày"


def test_providers_check_gemini_not_installed(monkeypatch):
    from agent_dashboard import app as app_mod

    monkeypatch.setattr(app_mod, "_available_providers", lambda: {"claude": True, "gemini": False})
    with TestClient(build()) as cl:
        assert cl.get("/providers/check").json()["gemini"] == {"ok": False, "label": "chưa cài CLI"}


def test_providers_endpoint_reports_codex():
    with TestClient(build()) as cl:
        assert "codex" in cl.get("/providers").json()


def test_providers_check_classifies_codex(monkeypatch):
    from agent_dashboard import app as app_mod
    import agent_dashboard.drivers_codex as dc

    # gemini off, codex on: proves gemini-not-installed no longer early-returns past codex
    monkeypatch.setattr(app_mod, "_available_providers",
                        lambda: {"claude": True, "gemini": False, "codex": True})

    async def ok_run(self, prompt):
        return "OK"

    monkeypatch.setattr(dc.CodexCliDriver, "run", ok_run)
    with TestClient(build()) as cl:
        js = cl.get("/providers/check").json()
        assert js["codex"] == {"ok": True, "label": "đã đăng nhập"}
        assert js["gemini"] == {"ok": False, "label": "chưa cài CLI"}

    async def quota_run(self, prompt):
        raise RuntimeError("codex lỗi: Codex hết quota / usage limit — thử lại sau.")

    monkeypatch.setattr(dc.CodexCliDriver, "run", quota_run)
    with TestClient(build()) as cl:
        assert cl.get("/providers/check").json()["codex"]["label"] == "hết quota / usage limit"


def test_providers_check_codex_not_installed(monkeypatch):
    from agent_dashboard import app as app_mod

    monkeypatch.setattr(app_mod, "_available_providers",
                        lambda: {"claude": True, "gemini": False, "codex": False})
    with TestClient(build()) as cl:
        assert cl.get("/providers/check").json()["codex"] == {"ok": False, "label": "chưa cài CLI"}


def test_team_three_way_routes_through_codex(monkeypatch):
    # 3 distinct roles (worker/reviewer/coder) must not collide in members[role]=provider
    from agent_dashboard import app as app_mod
    from agent_dashboard.drivers import FakeDriver

    scripts = {
        "claude": ['{"action":"message","to_role":"coder","message":"codex xem"}',
                   '{"action":"finalize","final_response":"done"}'],
        "gemini": ['{"action":"message","to_role":"worker","message":"ok"}'],
        "codex": ['{"action":"message","to_role":"worker","message":"xong"}'],
    }
    monkeypatch.setattr(app_mod, "build_driver", lambda prov: FakeDriver(prov, scripts[prov]))

    with TestClient(build()) as cl:
        with cl.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "snapshot"
            r = cl.post("/team", json={"task": "X",
                        "members": {"worker": "claude", "reviewer": "gemini", "coder": "codex"},
                        "lead": "worker", "max_turns": 6})
            assert r.status_code == 200
            evs = []
            while True:
                e = ws.receive_json()
                evs.append(e)
                if e["type"] == "team_done":
                    break
            steps = [e for e in evs if e["type"] == "team_step"]
            assert any(s["provider"] == "codex" for s in steps)
            assert steps[-1]["action"] == "finalize"


def test_team_bad_lead_returns_400():
    with TestClient(build()) as cl:
        r = cl.post("/team", json={"task": "x", "members": {"worker": "claude"}, "lead": "ghost"})
        assert r.status_code == 400


def test_team_streams_steps_and_done(monkeypatch):
    from agent_dashboard import app as app_mod
    from agent_dashboard.drivers import FakeDriver

    scripts = {
        "claude": ['{"action":"message","to_role":"reviewer","message":"look"}',
                   '{"action":"finalize","final_response":"done"}'],
        "gemini": ['{"action":"message","to_role":"worker","message":"ok"}'],
    }
    monkeypatch.setattr(app_mod, "build_driver", lambda prov: FakeDriver(prov, scripts[prov]))

    with TestClient(build()) as cl:
        with cl.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "snapshot"
            r = cl.post("/team", json={"task": "X", "members": {"worker": "claude", "reviewer": "gemini"},
                                       "lead": "worker", "max_turns": 6})
            assert r.status_code == 200
            evs = []
            while True:
                e = ws.receive_json()
                evs.append(e)
                if e["type"] == "team_done":
                    break
            steps = [e for e in evs if e["type"] == "team_step"]
            assert steps[-1]["action"] == "finalize" and steps[-1]["final_response"] == "done"
            assert any(s["provider"] == "gemini" for s in steps)
            assert evs[-1]["reason"] == "finalized"


def test_team_auto_routes_task_to_members(monkeypatch):
    # /team/auto: route() dựng members từ task -> chạy y hệt /team
    from agent_dashboard import app as app_mod
    from agent_dashboard.drivers import FakeDriver

    monkeypatch.setattr(app_mod, "_available_providers",
                        lambda: {"claude": True, "gemini": True, "codex": True})
    scripts = {
        "claude": ['{"action":"message","to_role":"researcher","message":"go"}',
                   '{"action":"finalize","final_response":"done"}'],
        "gemini": ['{"action":"message","to_role":"lead","message":"ok"}'],
    }
    monkeypatch.setattr(app_mod, "build_driver", lambda prov: FakeDriver(prov, scripts[prov]))

    with TestClient(build()) as cl:
        with cl.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "snapshot"
            r = cl.post("/team/auto", json={"task": "tìm và tổng hợp dữ liệu nhiều nguồn"})
            assert r.status_code == 200
            evs = []
            while True:
                e = ws.receive_json()
                evs.append(e)
                if e["type"] == "team_done":
                    break
            steps = [e for e in evs if e["type"] == "team_step"]
            assert any(s["provider"] == "gemini" for s in steps)  # researcher routed to gemini
            assert evs[-1]["reason"] == "finalized"


def test_set_auto_toggles_worker_flag():
    with TestClient(build()) as cl:
        aid = cl.post("/agents", json={"task": "x"}).json()["agent_id"]
        assert cl.post(f"/agents/{aid}/auto", json={"on": True}).json() == {"ok": True, "auto": True}
        assert cl.post(f"/agents/nope/auto", json={"on": True}).status_code == 404


def test_message_to_busy_agent_returns_409():
    from agent_dashboard.types import AgentStatus
    mgr=AgentManager(lambda resume=None, cwd=None, model=None, fork_session=False: FakeClient([]), MemStore(), None, CostAggregator())
    with TestClient(create_app(mgr)) as cl:
        aid=cl.post("/agents", json={"task":"x"}).json()["agent_id"]
        mgr.get(aid).status=AgentStatus.WORKING
        assert cl.post(f"/agents/{aid}/message", json={"text":"y"}).status_code==409


def _takeover_app(monkeypatch, session):
    from agent_dashboard import session_monitor
    monkeypatch.setattr(session_monitor, "get_session", lambda sid: session)
    calls=[]
    def factory(resume=None, cwd=None, model=None, fork_session=False):
        calls.append((resume, cwd)); return FakeClient([])
    mgr=AgentManager(factory, MemStore(), None, CostAggregator())
    return create_app(mgr), calls


def _sv(status):
    from agent_dashboard.session_monitor import SessionView
    return SessionView("s1", "/real/cwd", "title", status, 0.0)


def test_takeover_unknown_session_404(monkeypatch):
    app,calls=_takeover_app(monkeypatch, None)
    with TestClient(app) as cl:
        assert cl.post("/sessions/s1/takeover", json={"text":"x"}).status_code==404
    assert calls==[]


def test_takeover_working_session_409_no_launch(monkeypatch):
    app,calls=_takeover_app(monkeypatch, _sv("working"))
    with TestClient(app) as cl:
        assert cl.post("/sessions/s1/takeover", json={"text":"x"}).status_code==409
    assert calls==[]


def test_takeover_idle_session_200_uses_project_as_cwd(monkeypatch):
    app,calls=_takeover_app(monkeypatch, _sv("idle"))
    with TestClient(app) as cl:
        r=cl.post("/sessions/s1/takeover", json={"text":"x"})
        assert r.status_code==200 and r.json()=={"ok":True}
        assert cl.get("/agents").json()==[]
    assert calls==[("s1","/real/cwd")]


def test_create_with_model_and_cwd_passes_through(tmp_path):
    seen={}
    def factory(resume=None, cwd=None, model=None, fork_session=False):
        seen.update(cwd=cwd, model=model); return FakeClient([])
    mgr=AgentManager(factory, MemStore(), None, CostAggregator())
    with TestClient(create_app(mgr)) as cl:
        r=cl.post("/agents", json={"task":"x","model":"sonnet","cwd":str(tmp_path)})
        assert r.status_code==200
    assert seen=={"cwd":str(tmp_path),"model":"sonnet"}


def test_create_bad_cwd_returns_400():
    with TestClient(build()) as cl:
        assert cl.post("/agents", json={"task":"x","cwd":"/no/such/dir/xyz123"}).status_code==400


def test_fork_unknown_agent_returns_404():
    with TestClient(build()) as cl:
        assert cl.post("/agents/nope/fork", json={"text":"x"}).status_code==404


def test_fork_parent_without_session_returns_409():
    # FakeClient([]) never yields a TurnResult -> session_id stays None -> nothing to branch from
    mgr=AgentManager(lambda resume=None, cwd=None, model=None, fork_session=False: FakeClient([]), MemStore(), None, CostAggregator())
    with TestClient(create_app(mgr)) as cl:
        aid=cl.post("/agents", json={"task":"x"}).json()["agent_id"]
        assert cl.post(f"/agents/{aid}/fork", json={"text":"y"}).status_code==409
