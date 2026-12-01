from agent_dashboard.config import Config
def test_missing_key_uses_subscription(monkeypatch):
    # No API key -> key is None so the SDK falls back to the claude subscription login
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert Config.from_env().anthropic_api_key is None
def test_defaults(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY","sk-x")
    c=Config.from_env()
    assert c.max_agents==3 and c.cost_warn==1.0
