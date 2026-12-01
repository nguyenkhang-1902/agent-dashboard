import asyncio
import uuid

from agent_dashboard.types import AgentStatus, AgentView, make_event
from agent_dashboard.worker import AgentWorker


class TooManyAgents(Exception):
    pass


class AgentManager:
    def __init__(self, client_factory, store, emit, cost, max_agents: int = 3):
        self.client_factory = client_factory
        self.store = store
        self.emit = emit  # app layer may reassign before first create()
        self.cost = cost
        self.max_agents = max_agents
        self._workers: dict[str, AgentWorker] = {}
        self._tasks: dict[str, asyncio.Task] = {}  # strong refs so tasks aren't GC'd

    def _launch(self, agent_id: str, task: str, resume: str | None) -> None:
        async def persist(session_id, status):
            self._record(agent_id, task, session_id, status.value)

        worker = AgentWorker(agent_id, task, self.client_factory(resume=resume),
                             self.emit, self.cost, persist=persist)
        self._workers[agent_id] = worker
        self._tasks[agent_id] = asyncio.create_task(worker.start())

    def _record(self, agent_id: str, task: str, session_id, status: str) -> None:
        self.store.upsert({
            "agent_id": agent_id, "task_title": task,
            "session_id": session_id, "last_status": status,
        })

    async def create(self, task: str) -> str:
        if len(self._workers) >= self.max_agents:
            raise TooManyAgents(f"max {self.max_agents} agents")
        agent_id = uuid.uuid4().hex[:8]
        self._launch(agent_id, task, None)
        self._record(agent_id, task, None, self._workers[agent_id].status.value)
        await self.emit(make_event("agent_created", agent_id, task=task))
        return agent_id

    def list(self) -> list[AgentView]:
        live = [
            AgentView(w.agent_id, w.task, w.status, self.cost.per_agent(w.agent_id))
            for w in self._workers.values()
        ]
        paused = [
            AgentView(r["agent_id"], r["task_title"], AgentStatus.PAUSED, 0.0)
            for r in self.store.load()
            if r["agent_id"] not in self._workers
        ]
        return live + paused

    def get(self, agent_id: str) -> AgentWorker | None:
        return self._workers.get(agent_id)

    async def stop(self, agent_id: str) -> None:
        worker = self._workers.pop(agent_id, None)
        if worker is not None:
            await worker.stop()
            task = self._tasks.pop(agent_id, None)
            if task is not None:
                task.cancel()
        self.store.remove(agent_id)  # also clears a paused crash-survivor that has no live worker

    async def resume(self, agent_id: str) -> str:
        if len(self._workers) >= self.max_agents:
            raise TooManyAgents(f"max {self.max_agents} agents")
        rec = next((r for r in self.store.load() if r["agent_id"] == agent_id), None)
        if rec is None:
            raise KeyError(agent_id)
        self._launch(agent_id, rec["task_title"], rec["session_id"])
        self._record(agent_id, rec["task_title"], rec["session_id"], "starting")
        await self.emit(make_event("agent_created", agent_id, task=rec["task_title"]))
        return agent_id
