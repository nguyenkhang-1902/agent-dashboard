from abc import ABC, abstractmethod


class AgentDriver(ABC):
    """One agent backend. `run(prompt)` does one turn and returns its raw text reply."""

    provider: str

    @abstractmethod
    async def run(self, prompt: str) -> str: ...

    async def aclose(self) -> None:
        """Release any long-lived resources (connections, processes). No-op by default."""


class FakeDriver(AgentDriver):
    """Test seam: returns scripted replies in order, ignoring the prompt."""

    def __init__(self, provider: str, scripted: list[str]):
        self.provider = provider
        self._scripted = list(scripted)
        self._i = 0

    async def run(self, prompt: str) -> str:
        out = self._scripted[self._i]
        self._i += 1
        return out


def build_driver(provider: str) -> AgentDriver:
    if provider == "claude":
        from agent_dashboard.drivers_claude import ClaudeSdkDriver

        return ClaudeSdkDriver()
    if provider == "gemini":
        from agent_dashboard.drivers_gemini import GeminiCliDriver

        return GeminiCliDriver()
    if provider == "codex":
        from agent_dashboard.drivers_codex import CodexCliDriver

        return CodexCliDriver()
    raise ValueError(f"unknown provider {provider}")
