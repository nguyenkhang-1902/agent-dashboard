import os
from dataclasses import dataclass


@dataclass
class Config:
    anthropic_api_key: str
    max_agents: int = 3
    cost_warn: float = 1.0
    port: int = 8787

    @classmethod
    def from_env(cls) -> "Config":
        key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        return cls(
            anthropic_api_key=key,
            max_agents=int(os.environ.get("MAX_AGENTS", 3)),
            cost_warn=float(os.environ.get("COST_WARN", 1.0)),
            port=int(os.environ.get("PORT", 8787)),
        )
