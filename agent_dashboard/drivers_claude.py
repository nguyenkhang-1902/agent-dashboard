from agent_dashboard.drivers import AgentDriver
from agent_dashboard.types import AssistantText, TurnResult
from agent_dashboard.worker import SAFE_TOOLS


class ClaudeSdkDriver(AgentDriver):
    """Drives Claude via the Agent SDK. In team mode there is no per-turn UI, so
    tool permissions are decided headless: SAFE_TOOLS auto-allowed, the rest denied
    (never awaits a human — it would hang the turn loop)."""

    provider = "claude"

    def __init__(self, client=None):
        self._client = client
        self._connected = False

    async def _ensure(self) -> None:
        if self._client is None:
            from agent_dashboard.sdk_client import RealClient

            self._client = RealClient()
        if not self._connected:
            async def _auto(tool: str, _input: dict) -> bool:
                return tool in SAFE_TOOLS

            self._client.permission_handler = _auto
            await self._client.connect()
            self._connected = True

    async def aclose(self) -> None:
        if self._connected and self._client is not None:
            await self._client.disconnect()
            self._connected = False

    async def run(self, prompt: str) -> str:
        await self._ensure()
        await self._client.query(prompt)
        parts: list[str] = []
        async for m in self._client.receive_response():
            if isinstance(m, AssistantText):
                parts.append(m.text)
            elif isinstance(m, TurnResult):
                break
        return "".join(parts).strip()
