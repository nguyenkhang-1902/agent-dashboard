import json
import re
from pathlib import Path

# Multi-account profiles: each profile is a set of per-provider config-dirs, so
# switching the active profile points NEW agents/drivers at a different login.
# The dashboard only ever builds the shell + shows the user a login command to
# run themselves — it never enters a password / API key / token.

VALID_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,40}$")  # blocks "..", slashes -> no escaping the root
DEFAULT = "default"  # reserved: uses the current login (~/.claude, ~/.codex, ~/.gemini), no config-dir

# env = the config-dir env var each CLI/SDK honors (verified against each tool's source).
# creds = candidate files whose presence hints "this config-dir is logged in" (heuristic,
# no subprocess). gemini has several auth modes (OAuth creds, API-key .env, cached account),
# so any of them counts; this can't see an API key passed purely via an env var.
PROVIDERS = {
    "claude": {"env": "CLAUDE_CONFIG_DIR", "home": ".claude", "creds": [".credentials.json"]},
    "codex": {"env": "CODEX_HOME", "home": ".codex", "creds": ["auth.json"]},
    # gemini reads GEMINI_CLI_HOME then appends ".gemini"; default is ~/.gemini
    "gemini": {"env": "GEMINI_CLI_HOME", "home": ".gemini",
               "creds": ["oauth_creds.json", ".env", "google_accounts.json"]},
}


class ProfileStore:
    def __init__(self, path="profiles.json", root=None):
        self.path = Path(path)
        self.root = Path(root) if root else Path.home() / ".agent-dashboard" / "profiles"
        self._data = self._load()

    def _load(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("profiles"), dict):
                d.setdefault("active", DEFAULT)
                return d
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        return {"active": DEFAULT, "profiles": {}}

    def _save(self) -> None:
        self.path.write_text(json.dumps(self._data, indent=2), encoding="utf-8")

    @property
    def active(self) -> str:
        return self._data.get("active", DEFAULT)

    def _config_dir(self, name: str, provider: str) -> Path:
        return self.root / name / provider  # named profiles only; never called for DEFAULT

    def _creds_base(self, name: str, provider: str) -> Path:
        """Dir where `provider`'s creds live for this profile."""
        if name == DEFAULT:
            return Path.home() / PROVIDERS[provider]["home"]
        d = self._config_dir(name, provider)
        return d / ".gemini" if provider == "gemini" else d  # CLI appends ".gemini" to the home

    def names(self) -> list[str]:
        return [DEFAULT] + sorted(self._data["profiles"])

    def dirs(self, name: str) -> dict:
        if name == DEFAULT:
            return {}
        return {prov: str(self._config_dir(name, prov)) for prov in PROVIDERS}

    def status(self, name: str) -> dict:
        def logged_in(prov: str) -> bool:
            base = self._creds_base(name, prov)
            return any((base / f).exists() for f in PROVIDERS[prov]["creds"])
        return {prov: logged_in(prov) for prov in PROVIDERS}

    def list(self) -> dict:
        return {
            "active": self.active,
            "profiles": {name: self.dirs(name) for name in self._data["profiles"]},
            "status": {name: self.status(name) for name in self.names()},
        }

    def create(self, name: str) -> None:
        if name == DEFAULT or not VALID_NAME.match(name):
            raise ValueError(f"tên profile không hợp lệ: {name!r}")
        if name in self._data["profiles"]:
            raise ValueError(f"profile đã tồn tại: {name}")
        for prov in PROVIDERS:
            self._config_dir(name, prov).mkdir(parents=True, exist_ok=True)
        self._data["profiles"][name] = self.dirs(name)
        self._save()

    def activate(self, name: str) -> None:
        if name != DEFAULT and name not in self._data["profiles"]:
            raise KeyError(name)
        self._data["active"] = name
        self._save()

    def delete(self, name: str) -> None:
        if name == DEFAULT:
            raise ValueError("không xóa được profile mặc định")
        if name == self.active:
            raise ValueError("không xóa được profile đang dùng — đổi active trước")
        if name not in self._data["profiles"]:
            raise KeyError(name)
        self._data["profiles"].pop(name)  # keep the creds dir on disk so a login isn't lost
        self._save()

    def active_env_for(self, provider: str) -> dict:
        """Env vars pointing `provider` at the active profile's config-dir. {} for DEFAULT."""
        name = self.active
        if name == DEFAULT or name not in self._data["profiles"]:
            return {}
        return {PROVIDERS[provider]["env"]: str(self._config_dir(name, provider))}

    def active_env(self) -> dict:
        env: dict = {}
        for prov in PROVIDERS:
            env.update(self.active_env_for(prov))
        return env

    def login_hint(self, name: str, provider: str) -> str:
        """A PowerShell command the USER runs to log this profile's provider in."""
        env_var = PROVIDERS[provider]["env"]
        prefix = "" if name == DEFAULT else f'$env:{env_var}="{self._config_dir(name, provider)}"; '
        cmd = {"claude": "claude   # rồi gõ /login",
               "codex": "codex login",
               "gemini": "gemini   # lần đầu sẽ mở OAuth"}[provider]
        return prefix + cmd


STORE = ProfileStore()  # shared singleton: drivers/sdk read active_env; app serves endpoints
