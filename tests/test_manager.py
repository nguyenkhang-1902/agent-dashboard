import pytest
from agent_dashboard.manager import AgentManager, TooManyAgents
from agent_dashboard.client import FakeClient
from agent_dashboard.cost import CostAggregator

class MemStore:
    def __init__(self): self.recs=[]
    def load(self): return self.recs
    def upsert(self, r): self.recs=[x for x in self.recs if x["agent_id"]!=r["agent_id"]]+[r]
    def remove(self, aid): self.recs=[x for x in self.recs if x["agent_id"]!=aid]

async def test_create_enforces_max():
    async def emit(ev): ...
    mgr=AgentManager(lambda resume=None, cwd=None: FakeClient([]), MemStore(), emit, CostAggregator(), max_agents=2)
    await mgr.create("t1"); await mgr.create("t2")
    with pytest.raises(TooManyAgents):
        await mgr.create("t3")
    assert len(mgr.list())==2


async def test_create_emits_agent_created():
    events=[]
    async def emit(ev): events.append(ev)
    mgr=AgentManager(lambda resume=None, cwd=None: FakeClient([]), MemStore(), emit, CostAggregator())
    aid=await mgr.create("t1")
    created=[e for e in events if e["type"]=="agent_created"]
    assert len(created)==1 and created[0]["agent_id"]==aid and created[0]["task"]=="t1"


async def test_resume_uses_stored_session_id():
    async def emit(ev): ...
    calls=[]
    def factory(resume=None, cwd=None):
        calls.append(resume); return FakeClient([])
    store=MemStore()
    store.upsert({"agent_id":"old1","task_title":"t1","session_id":"sess-1","last_status":"working"})
    mgr=AgentManager(factory, store, emit, CostAggregator())
    assert await mgr.resume("old1")=="old1"
    assert calls==["sess-1"]
    assert mgr.get("old1") is not None


async def test_resume_unknown_id_raises_keyerror():
    async def emit(ev): ...
    mgr=AgentManager(lambda resume=None, cwd=None: FakeClient([]), MemStore(), emit, CostAggregator())
    with pytest.raises(KeyError):
        await mgr.resume("nope")


async def test_list_includes_stored_agents_as_paused_without_duplicating_live():
    async def emit(ev): ...
    store=MemStore()
    store.upsert({"agent_id":"old1","task_title":"old task","session_id":"s","last_status":"working"})
    mgr=AgentManager(lambda resume=None, cwd=None: FakeClient([]), store, emit, CostAggregator())
    views=mgr.list()
    assert [(v.agent_id,v.task,v.status.value,v.cost_usd) for v in views]==[("old1","old task","paused",0.0)]
    aid=await mgr.create("t1")
    ids=[v.agent_id for v in mgr.list()]
    assert sorted(ids)==sorted(["old1",aid]) and ids.count(aid)==1


async def test_stop_removes_agent_and_record():
    async def emit(ev): ...
    store=MemStore()
    mgr=AgentManager(lambda resume=None, cwd=None: FakeClient([]), store, emit, CostAggregator())
    aid=await mgr.create("t1")
    await mgr.stop(aid)
    assert mgr.list()==[] and store.recs==[]


async def test_stop_clears_paused_crash_survivor_record():
    async def emit(ev): ...
    store=MemStore()
    store.upsert({"agent_id":"old1","task_title":"t","session_id":"s","last_status":"waiting_input"})
    mgr=AgentManager(lambda resume=None, cwd=None: FakeClient([]), store, emit, CostAggregator())
    # "old1" is paused: present in the store, no live worker
    await mgr.stop("old1")
    assert store.recs==[] and mgr.list()==[]


async def test_set_progress_clamps_and_persists():
    async def emit(ev): ...
    store=MemStore()
    mgr=AgentManager(lambda resume=None, cwd=None: FakeClient([]), store, emit, CostAggregator())
    aid=await mgr.create("t1")
    await mgr.set_progress(aid, 150)
    assert mgr.get(aid).progress==100
    assert next(r for r in store.recs if r["agent_id"]==aid)["progress"]==100
    await mgr.set_progress(aid, -5)
    assert mgr.get(aid).progress==0


async def test_turn_result_persists_real_session_id_and_status():
    import asyncio
    from agent_dashboard.types import TurnResult
    async def emit(ev): ...
    store=MemStore()
    script=[TurnResult("real-sess",0.01,1,1,"success")]
    mgr=AgentManager(lambda resume=None, cwd=None: FakeClient(script), store, emit, CostAggregator())
    aid=await mgr.create("t1")
    await mgr._tasks[aid]
    rec=next(r for r in store.recs if r["agent_id"]==aid)
    assert rec["session_id"]=="real-sess" and rec["last_status"]=="waiting_input"


async def test_takeover_keyed_by_session_id_hidden_not_persisted_cwd_passed():
    async def emit(ev): ...
    seen={}
    def factory(resume=None, cwd=None):
        seen["resume"]=resume; seen["cwd"]=cwd
        return FakeClient([])
    store=MemStore()
    mgr=AgentManager(factory, store, emit, CostAggregator())
    assert await mgr.takeover("sess-real","hello","/proj/x")=="sess-real"
    assert seen=={"resume":"sess-real","cwd":"/proj/x"}
    assert mgr.get("sess-real") is not None
    assert mgr.list()==[]
    assert store.recs==[]


async def test_takeover_enforces_max():
    async def emit(ev): ...
    mgr=AgentManager(lambda resume=None, cwd=None: FakeClient([]), MemStore(), emit, CostAggregator(), max_agents=1)
    await mgr.create("t1")
    with pytest.raises(TooManyAgents):
        await mgr.takeover("sess-real","hi","/p")


async def test_stop_clears_taken_over():
    async def emit(ev): ...
    mgr=AgentManager(lambda resume=None, cwd=None: FakeClient([]), MemStore(), emit, CostAggregator())
    await mgr.takeover("sess-real","hi","/p")
    assert "sess-real" in mgr._taken_over
    await mgr.stop("sess-real")
    assert "sess-real" not in mgr._taken_over and mgr.get("sess-real") is None
