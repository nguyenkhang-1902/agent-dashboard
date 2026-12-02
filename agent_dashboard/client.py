from typing import AsyncIterator, Awaitable, Callable, Protocol

from agent_dashboard.types import TurnResult


class AgentClient(Protocol):
    session_id: str | None
    permission_handler: Callable[[str, dict], Awaitable[bool]] | None

    async def connect(self) -> None: ...
    async def query(self, prompt: str) -> None: ...
    def receive_response(self) -> AsyncIterator[object]: ...
    async def interrupt(self) -> None: ...
    async def disconnect(self) -> None: ...


class FakeClient:
    def __init__(self, scripted: list, cwd: str | None = None,
                 model: str | None = None, fork_session: bool = False):
        self.cwd = cwd  # accepted so the manager's client_factory(resume=, cwd=) signature matches
        self.model = model
        self.fork_session = fork_session
        self._turns: list[list] = [scripted]
        self._turn_index = 0
        self._queried = False
        self.session_id: str | None = None
        self.permission_handler: Callable[[str, dict], Awaitable[bool]] | None = None

    def queue_turn(self, items: list) -> None:
        self._turns.append(items)

    async def connect(self) -> None:
        pass

    async def query(self, prompt: str) -> None:
        if self._queried and self._turn_index + 1 < len(self._turns):
            self._turn_index += 1
        self._queried = True

    async def receive_response(self) -> AsyncIterator[object]:
        for item in self._turns[self._turn_index]:
            if isinstance(item, TurnResult):
                self.session_id = item.session_id
            yield item

    async def interrupt(self) -> None:
        pass

    async def disconnect(self) -> None:
        pass
