import pytest
from agent_dashboard.config import Config
def test_missing_key_fails(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        Config.from_env()
def test_defaults(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY","sk-x")
    c=Config.from_env()
    assert c.max_agents==3 and c.cost_warn==1.0
