from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    ResultMessage,
    SystemMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from agent_dashboard.profiles import STORE as PROFILES
from agent_dashboard.tools_image import image_server
from agent_dashboard.types import AssistantText, ToolResult, ToolUse, TurnResult


def _result_text(content) -> str:
    # ToolResultBlock.content is str | list[{"type":"text","text":...}] | None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict))
    return ""


class RealClient:
    def __init__(self, resume: str | None = None, cwd: str | None = None,
                 model: str | None = None, fork_session: bool = False):
        self._resume = resume
        self.cwd = cwd  # real project dir when taking over a session, so tools run in the right repo
        self._model = model  # None -> CLI default model
        self._fork_session = fork_session  # with resume, branch to a NEW session id (parent untouched)
        self._client: ClaudeSDKClient | None = None
        self.session_id: str | None = None
        self.permission_handler = None

    async def connect(self) -> None:
        options = ClaudeAgentOptions(
            resume=self._resume,
            cwd=self.cwd,
            model=self._model,  # None -> SDK/CLI default
            fork_session=self._fork_session,  # resume into a new session id instead of the parent's
            env=PROFILES.active_env_for("claude"),  # {} on default profile -> current ~/.claude login
            permission_mode="default",
            skills="all",  # enable the user's skills for the agent (SDK wires Skill tool + setting_sources)
            mcp_servers={"image": image_server},  # in-process Gemini image tool; gated by the PreToolUse hook below
            # Gate tools via a PreToolUse hook: unlike can_use_tool it fires for EVERY tool
            # call regardless of the user's settings. A permissions.allow rule (e.g. Claude
            # Code "Auto mode") would otherwise auto-approve Bash and shadow can_use_tool,
            # letting it run un-gated. Long timeout so the user has time to click Allow/Deny.
            # on_failure="block": fail CLOSED — if the callback raises/cancels, block the
            # tool instead of letting it fall through to the user's permissive settings.
            hooks={"PreToolUse": [HookMatcher(hooks=[self._pre_tool_use], timeout=3600, on_failure="block")]},
        )
        self._client = ClaudeSDKClient(options=options)
        await self._client.connect()

    async def _pre_tool_use(self, input_data, tool_use_id, context):
        tool = input_data.get("tool_name", "")
        tool_input = input_data.get("tool_input", {})
        allow = await self.permission_handler(tool, tool_input) if self.permission_handler else False
        decision = "allow" if allow else "deny"
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision}}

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
            elif isinstance(msg, UserMessage):  # SDK echoes tool results here
                blocks = getattr(msg, "content", None) or []
                if not isinstance(blocks, list):
                    continue
                for block in blocks:
                    if isinstance(block, ToolResultBlock):
                        text = _result_text(block.content)
                        if text:
                            yield ToolResult(text)
            elif isinstance(msg, ResultMessage):
                self.session_id = msg.session_id
                usage = msg.usage or {}
                # count newly-processed input: live input + cache creation. Exclude
                # cache_read (re-reading the same cached context each turn would inflate
                # the cumulative total far past actual usage).
                input_tokens = (usage.get("input_tokens", 0)
                                + usage.get("cache_creation_input_tokens", 0))
                yield TurnResult(
                    session_id=msg.session_id,
                    cost_usd=msg.total_cost_usd or 0.0,
                    input_tokens=input_tokens,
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
