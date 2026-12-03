import asyncio
import time
from typing import Awaitable, Callable

from agent_dashboard.types import (
    AgentStatus, AssistantText, ToolResult, ToolUse, TurnResult, make_event,
)

class AgentBusy(Exception):
    pass


# "mcp__image__generate_image": the in-process Gemini image tool, auto-allowed per user request
# (literal string keeps worker.py free of the SDK import so tests run without claude_agent_sdk)
SAFE_TOOLS = {"Read", "Edit", "Write", "Glob", "Grep", "TodoWrite", "Skill", "mcp__image__generate_image"}


class AgentWorker:
    def __init__(self, agent_id: str, task: str, client, emit, cost,
                 persist: Callable[[str | None, AgentStatus], Awaitable[None]] | None = None):
        self.agent_id = agent_id
        self.task = task
        self.client = client
        self.emit = emit
        self.cost = cost
        self._persist = persist
        self.status = AgentStatus.STARTING
        self.transcript: list[dict] = []
        self.error: str | None = None
        self.turns = 0            # completed turns (tasks done)
        self.work_seconds = 0.0   # cumulative time spent WORKING
        self.progress = 0         # user-set completion %, 0-100
        self._work_t0: float | None = None
        self._perm_future: asyncio.Future | None = None
        self._perm_lock = asyncio.Lock()
        self.auto_approve = False  # "Tự chạy": bỏ qua mọi lời xin phép, không ngắt người dùng
        self.client.permission_handler = self._on_permission

    async def _set_status(self, status: AgentStatus) -> None:
        # accumulate WORKING time: clock runs only while status is WORKING
        if self._work_t0 is not None and status is not AgentStatus.WORKING:
            self.work_seconds += time.monotonic() - self._work_t0
            self._work_t0 = None
        elif status is AgentStatus.WORKING and self._work_t0 is None:
            self._work_t0 = time.monotonic()
        self.status = status
        await self.emit(make_event("status_change", self.agent_id, status=status.value))

    async def _fail(self, exc: Exception) -> None:
        self.error = str(exc)
        await self._set_status(AgentStatus.ERROR)
        await self.emit(make_event("error", self.agent_id, message=self.error))

    async def _on_permission(self, tool: str, input: dict) -> bool:
        if self.auto_approve or tool in SAFE_TOOLS:
            return True
        async with self._perm_lock:  # queue concurrent requests: one prompt at a time
            fut = self._perm_future = asyncio.get_running_loop().create_future()
            await self._set_status(AgentStatus.WAITING_PERMISSION)
            await self.emit(make_event("permission_request", self.agent_id, tool=tool, input=input))
            return await fut

    async def resolve_permission(self, allow: bool) -> None:
        fut, self._perm_future = self._perm_future, None
        if fut is None or fut.done():
            return
        fut.set_result(allow)
        await self._set_status(AgentStatus.WORKING)

    async def start(self) -> None:
        try:
            await self._set_status(AgentStatus.STARTING)
            await self.client.connect()
            await self.client.query(self.task)
            await self._run()
        except Exception as e:
            await self._fail(e)

    async def send(self, text: str) -> None:
        if self.status not in (AgentStatus.WAITING_INPUT, AgentStatus.ERROR):
            raise AgentBusy(f"agent {self.agent_id} is {self.status.value}")
        # flip to WORKING before the first await: no yield point between the guard check
        # and this assignment, so a concurrent send() sees WORKING and is rejected
        await self._set_status(AgentStatus.WORKING)
        try:
            await self.client.query(text)
            await self._run()
        except Exception as e:
            await self._fail(e)

    async def stop(self) -> None:
        if self._perm_future is not None and not self._perm_future.done():
            self._perm_future.set_result(False)  # fail-closed so the awaiter doesn't leak
            self._perm_future = None
        await self.client.interrupt()
        await self.client.disconnect()

    async def _run(self) -> None:
        try:
            # consume to the end: never break mid-iteration (breaks async-gen cleanup)
            async for m in self.client.receive_response():
                await self._handle(m)
        except Exception as e:
            await self._fail(e)

    async def _handle(self, m) -> None:
        if isinstance(m, AssistantText):
            self.transcript.append({"type": "text", "text": m.text})
            if self.status != AgentStatus.WORKING:
                await self._set_status(AgentStatus.WORKING)
            await self.emit(make_event("text_delta", self.agent_id, text=m.text))
        elif isinstance(m, ToolUse):
            self.transcript.append({"type": "tool_use", "name": m.name, "input": m.input})
            await self.emit(make_event("tool_use", self.agent_id, name=m.name, input=m.input))
        elif isinstance(m, ToolResult):
            # only surface image results (they carry a /generated/ path) so the UI can render
            # the picture reliably; other tool results stay out of the chat to avoid noise
            if "/generated/" in m.text:
                self.transcript.append({"type": "text", "text": m.text})
                await self.emit(make_event("text_delta", self.agent_id, text=m.text))
        elif isinstance(m, TurnResult):
            ok = m.subtype == "success"
            await self.emit(make_event(
                "result", self.agent_id, subtype=m.subtype, cost_usd=m.cost_usd,
                input_tokens=m.input_tokens, output_tokens=m.output_tokens,
            ))
            if ok:
                self.turns += 1
                self.cost.add(self.agent_id, m)
                await self._set_status(AgentStatus.WAITING_INPUT)
            else:
                await self._set_status(AgentStatus.ERROR)
            if self._persist is not None:
                await self._persist(self.client.session_id, self.status)
