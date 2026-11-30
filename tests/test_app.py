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


def test_message_to_busy_agent_returns_409():
    from agent_dashboard.types import AgentStatus
    mgr=AgentManager(lambda resume=None: FakeClient([]), MemStore(), None, CostAggregator())
    with TestClient(create_app(mgr)) as cl:
        aid=cl.post("/agents", json={"task":"x"}).json()["agent_id"]
        mgr.get(aid).status=AgentStatus.WORKING
        assert cl.post(f"/agents/{aid}/message", json={"text":"y"}).status_code==409
