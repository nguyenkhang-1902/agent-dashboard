import pytest
from agent_dashboard.manager import AgentManager, TooManyAgents
from agent_dashboard.client import FakeClient
from agent_dashboard.cost import CostAggregator

class MemStore:
    def __init__(self): self.recs=[]
    def load(self): return self.recs
    def upsert(self, r): self.recs=[x for x in self.recs if x["agent_id"]!=r["agent_id"]]+[r]

async def test_create_enforces_max():
    async def emit(ev): ...
    mgr=AgentManager(lambda resume=None: FakeClient([]), MemStore(), emit, CostAggregator(), max_agents=2)
    await mgr.create("t1"); await mgr.create("t2")
    with pytest.raises(TooManyAgents):
        await mgr.create("t3")
    assert len(mgr.list())==2
