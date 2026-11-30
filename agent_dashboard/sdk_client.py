from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    SystemMessage,
    TextBlock,
    ToolUseBlock,
)

from agent_dashboard.types import AssistantText, ToolUse, TurnResult


class RealClient:
    def __init__(self, resume: str | None = None):
        self._resume = resume
        self._client: ClaudeSDKClient | None = None
        self.session_id: str | None = None
        self.permission_handler = None

    async def connect(self) -> None:
        options = ClaudeAgentOptions(
            resume=self._resume,
            can_use_tool=self._bridge,
            permission_mode="default",
        )
        self._client = ClaudeSDKClient(options=options)
        await self._client.connect()

    async def _bridge(self, tool_name, input_data, context):
        allow = await self.permission_handler(tool_name, input_data) if self.permission_handler else False
        return PermissionResultAllow() if allow else PermissionResultDeny()

    async def query(self, prompt: str) -> None:
        await self._client.query(prompt)

    async def receive_response(self):
        async for msg in self._client.receive_response():
            if isinstance(msg, AssistantMessage):
                # verify at smoke: message.content vs message.message.content may differ by SDK version
                blocks = getattr(msg, "content", None)
                if blocks is None:
                    blocks = msg.message.content
                for block in blocks:
                    if isinstance(block, TextBlock):
                        yield AssistantText(block.text)
                    elif isinstance(block, ToolUseBlock):
                        yield ToolUse(block.name, block.input)
            elif isinstance(msg, ResultMessage):
                self.session_id = msg.session_id
                usage = msg.usage or {}
                yield TurnResult(
                    session_id=msg.session_id,
                    cost_usd=msg.total_cost_usd or 0.0,
                    input_tokens=usage.get("input_tokens", 0),
                    output_tokens=usage.get("output_tokens", 0),
                    subtype=msg.subtype,
                )
            elif isinstance(msg, SystemMessage):
                # verify at smoke: init session_id location (msg.data["session_id"])
                sid = (getattr(msg, "data", None) or {}).get("session_id")
                if sid:
                    self.session_id = sid

    async def interrupt(self) -> None:
        await self._client.interrupt()

    async def disconnect(self) -> None:
        if self._client is not None:
            await self._client.disconnect()
