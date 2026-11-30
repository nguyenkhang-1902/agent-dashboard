from agent_dashboard.cost import CostAggregator
from agent_dashboard.types import TurnResult
def test_accumulates_and_warns():
    c=CostAggregator()
    c.add("a1",TurnResult("s",0.6,1,1,"success"))
    c.add("a1",TurnResult("s",0.6,1,1,"success"))
    assert round(c.per_agent("a1"),2)==1.20
    assert round(c.total(),2)==1.20
    assert c.over_warn(1.0) is True
    assert c.over_warn(2.0) is False
