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
    def factory(resume=None):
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


def test_message_to_busy_agent_returns_409():
    from agent_dashboard.types import AgentStatus
    mgr=AgentManager(lambda resume=None: FakeClient([]), MemStore(), None, CostAggregator())
    with TestClient(create_app(mgr)) as cl:
        aid=cl.post("/agents", json={"task":"x"}).json()["agent_id"]
        mgr.get(aid).status=AgentStatus.WORKING
        assert cl.post(f"/agents/{aid}/message", json={"text":"y"}).status_code==409
