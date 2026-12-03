import pytest
from fastapi.testclient import TestClient

from agent_dashboard import profiles
from agent_dashboard.profiles import DEFAULT, ProfileStore
from agent_dashboard.app import create_app
from agent_dashboard.manager import AgentManager
from agent_dashboard.client import FakeClient
from agent_dashboard.cost import CostAggregator
from agent_dashboard.types import AssistantText, TurnResult


def store(tmp_path) -> ProfileStore:
    return ProfileStore(path=tmp_path / "profiles.json", root=tmp_path / "root")


# ---------- ProfileStore unit ----------

def test_create_derives_three_dirs_and_persists(tmp_path):
    s = store(tmp_path)
    s.create("work")
    dirs = s.dirs("work")
    assert set(dirs) == {"claude", "codex", "gemini"}
    for p in dirs.values():
        assert (tmp_path / "root" / "work") == __import__("pathlib").Path(p).parent
    # reload from disk → persisted
    assert "work" in ProfileStore(path=tmp_path / "profiles.json", root=tmp_path / "root")._data["profiles"]


def test_slug_reject_blocks_traversal(tmp_path):
    s = store(tmp_path)
    for bad in ["../x", "a/b", "", "has space", "x" * 41]:
        with pytest.raises(ValueError):
            s.create(bad)
    with pytest.raises(ValueError):
        s.create(DEFAULT)  # reserved


def test_active_env_default_empty_named_three(tmp_path):
    s = store(tmp_path)
    assert s.active_env() == {}  # starts on default
    s.create("work")
    s.activate("work")
    env = s.active_env()
    assert env["CLAUDE_CONFIG_DIR"].endswith("work" + __import__("os").sep + "claude")
    assert env["CODEX_HOME"].endswith("codex")
    assert env["GEMINI_CLI_HOME"].endswith("gemini")
    assert s.active_env_for("codex") == {"CODEX_HOME": env["CODEX_HOME"]}


def test_delete_blocks_default_and_active(tmp_path):
    s = store(tmp_path)
    with pytest.raises(ValueError):
        s.delete(DEFAULT)
    s.create("work")
    s.activate("work")
    with pytest.raises(ValueError):
        s.delete("work")  # active
    s.activate(DEFAULT)
    s.delete("work")  # now allowed
    assert "work" not in s._data["profiles"]


def test_activate_unknown_raises(tmp_path):
    with pytest.raises(KeyError):
        store(tmp_path).activate("ghost")


def test_status_reads_creds_file(tmp_path):
    s = store(tmp_path)
    s.create("work")
    assert s.status("work") == {"claude": False, "codex": False, "gemini": False}
    # drop a codex creds file where the store looks for it
    codex_dir = tmp_path / "root" / "work" / "codex"
    (codex_dir / "auth.json").write_text("{}", encoding="utf-8")
    assert s.status("work")["codex"] is True


def test_login_hint_default_has_no_env_prefix(tmp_path):
    s = store(tmp_path)
    assert "$env:" not in s.login_hint(DEFAULT, "claude")
    s.create("work")
    assert '$env:CODEX_HOME=' in s.login_hint("work", "codex")


# ---------- API endpoints ----------

def _app():
    def factory(resume=None, cwd=None, model=None, fork_session=False):
        return FakeClient([AssistantText("hi"), TurnResult("s1", 0.01, 1, 1, "success")])
    return create_app(AgentManager(factory, _MemStore(), None, CostAggregator(), max_agents=3))


class _MemStore:
    def __init__(self): self.recs = []
    def load(self): return self.recs
    def upsert(self, r): self.recs = [x for x in self.recs if x["agent_id"] != r["agent_id"]] + [r]
    def remove(self, aid): self.recs = [x for x in self.recs if x["agent_id"] != aid]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(profiles, "STORE", store(tmp_path))
    with TestClient(_app()) as cl:
        yield cl


def test_api_create_activate_delete_flow(client):
    assert client.get("/profiles").json()["active"] == DEFAULT
    assert client.post("/profiles", json={"name": "work"}).status_code == 200
    assert "work" in client.get("/profiles").json()["profiles"]
    assert client.post("/profiles/work/activate").status_code == 200
    assert client.get("/profiles").json()["active"] == "work"
    # can't delete the active one
    assert client.delete("/profiles/work").status_code == 400
    client.post("/profiles/default/activate")
    assert client.delete("/profiles/work").status_code == 200


def test_api_errors(client):
    assert client.post("/profiles", json={"name": "../x"}).status_code == 400  # bad slug
    assert client.delete("/profiles/default").status_code == 400  # reserved
    assert client.post("/profiles/ghost/activate").status_code == 404  # unknown
    assert client.get("/profiles/ghost/login-hint").status_code == 404


def test_api_login_hint_lists_all_providers(client):
    hint = client.get("/profiles/default/login-hint").json()
    assert set(hint) == {"claude", "codex", "gemini"}


# ---------- env injection into drivers / SDK ----------

class _FakeProc:
    returncode = 0

    async def communicate(self):
        return b'{"response": "ok"}', b""


@pytest.mark.parametrize("provider, mod, exe", [
    ("gemini", "drivers_gemini", "resolve_gemini_exe"),
    ("codex", "drivers_codex", "resolve_codex_exe"),
])
async def test_cli_driver_merges_active_env(monkeypatch, provider, mod, exe):
    import importlib
    m = importlib.import_module(f"agent_dashboard.{mod}")
    seen = {}

    async def fake_exec(*argv, **kw):
        seen["env"] = kw["env"]
        return _FakeProc()

    monkeypatch.setattr(m, exe, lambda: "x")
    monkeypatch.setattr(m.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(profiles.STORE, "active_env_for",
                        lambda p: {"PROFILE_MARK": p})
    driver = m.GeminiCliDriver() if provider == "gemini" else m.CodexCliDriver()
    await driver.run("hi")
    assert seen["env"]["PROFILE_MARK"] == provider


async def test_sdk_client_passes_active_env(monkeypatch):
    from agent_dashboard import sdk_client
    captured = {}

    class FakeOpts:
        def __init__(self, **kw):
            captured.update(kw)

    class FakeSDK:
        def __init__(self, options):
            pass

        async def connect(self):
            pass

    monkeypatch.setattr(sdk_client, "ClaudeAgentOptions", FakeOpts)
    monkeypatch.setattr(sdk_client, "ClaudeSDKClient", FakeSDK)
    monkeypatch.setattr(sdk_client.PROFILES, "active_env_for",
                        lambda p: {"CLAUDE_CONFIG_DIR": "/p/" + p})
    await sdk_client.RealClient().connect()
    assert captured["env"] == {"CLAUDE_CONFIG_DIR": "/p/claude"}
