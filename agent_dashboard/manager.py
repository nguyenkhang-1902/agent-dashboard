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
        self._taken_over: set[str] = set()  # real sessions resumed via takeover: hidden from the Agent roster, never persisted
        self._parent: dict[str, str] = {}  # child agent_id -> parent agent/session id (fork lineage)

    def _launch(self, agent_id: str, task: str, resume: str | None,
                cwd: str | None = None, model: str | None = None,
                fork_session: bool = False, parent_id: str | None = None,
                persist: bool = True) -> None:
        if parent_id is not None:
            self._parent[agent_id] = parent_id
        cb = None
        if persist:
            async def cb(session_id, status):
                self._record(agent_id, task, session_id, status.value)

        worker = AgentWorker(
            agent_id, task,
            self.client_factory(resume=resume, cwd=cwd, model=model, fork_session=fork_session),
            self.emit, self.cost, persist=cb)
        self._workers[agent_id] = worker
        self._tasks[agent_id] = asyncio.create_task(worker.start())

    def _record(self, agent_id: str, task: str, session_id, status: str) -> None:
        w = self._workers.get(agent_id)
        self.store.upsert({
            "agent_id": agent_id, "task_title": task,
            "session_id": session_id, "last_status": status,
            "turns": w.turns if w else 0,
            "work_seconds": w.work_seconds if w else 0.0,
            "progress": w.progress if w else 0,
            "parent_id": self._parent.get(agent_id),  # keep lineage across reload
        })

    async def set_progress(self, agent_id: str, pct: int) -> None:
        pct = max(0, min(100, int(pct)))
        w = self._workers.get(agent_id)
        if w is not None:
            w.progress = pct
            self._record(agent_id, w.task, w.client.session_id, w.status.value)
            await self.emit(make_event("status_change", agent_id, status=w.status.value, progress=pct))
            return
        for r in self.store.load():  # paused agent: update the stored record directly
            if r["agent_id"] == agent_id:
                r["progress"] = pct
                self.store.upsert(r)
                await self.emit(make_event("status_change", agent_id, status="paused", progress=pct))
                return
        raise KeyError(agent_id)

    async def create(self, task: str, model: str | None = None, cwd: str | None = None) -> str:
        if len(self._workers) >= self.max_agents:
            raise TooManyAgents(f"max {self.max_agents} agents")
        agent_id = uuid.uuid4().hex[:8]
        self._launch(agent_id, task, None, cwd=cwd, model=model)
        self._record(agent_id, task, None, self._workers[agent_id].status.value)
        await self.emit(make_event("agent_created", agent_id, task=task))
        return agent_id

    def list(self) -> list[AgentView]:
        live = [
            AgentView(w.agent_id, w.task, w.status,
                      self.cost.per_agent(w.agent_id), self.cost.tokens_for(w.agent_id),
                      w.turns, w.work_seconds, w.progress, self._parent.get(w.agent_id))
            for w in self._workers.values()
            if w.agent_id not in self._taken_over  # taken-over sessions live in the Session tab, not the roster
        ]
        paused = [
            AgentView(r["agent_id"], r["task_title"], AgentStatus.PAUSED, 0.0, 0,
                      r.get("turns", 0), r.get("work_seconds", 0.0), r.get("progress", 0),
                      r.get("parent_id"))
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
        self._taken_over.discard(agent_id)
        self._parent.pop(agent_id, None)
        self.store.remove(agent_id)  # also clears a paused crash-survivor that has no live worker

    async def takeover(self, session_id: str, text: str, cwd: str) -> str:
        """Resume a real Claude Code session and send `text` as its next turn.

        Keyed by the real session_id (not persisted, hidden from the roster). The
        caller (app layer) must refuse sessions that are still "working".
        """
        if session_id in self._workers:  # already taken over -> just send
            await self._workers[session_id].send(text)
            return session_id
        if len(self._workers) >= self.max_agents:
            raise TooManyAgents(f"max {self.max_agents} agents")
        self._launch(session_id, text, resume=session_id, cwd=cwd, persist=False)
        self._taken_over.add(session_id)  # only after launch succeeds, so a failed launch leaves no stale entry
        await self.emit(make_event("agent_created", session_id, task=text))
        return session_id

    async def fork(self, parent_id: str, text: str) -> str:
        """Branch a running agent/session into a child that continues its history.

        Uses the SDK's fork_session: the child resumes the parent's transcript but
        writes to a NEW session id, so the parent is left untouched.
        """
        parent = self._workers.get(parent_id)
        if parent is None:
            raise KeyError(parent_id)
        psid = parent.client.session_id
        if not psid:  # nothing to branch from until the parent has produced a session
            raise ValueError("phiên cha chưa chạy xong lượt nào, chưa có gì để fork")
        if len(self._workers) >= self.max_agents:
            raise TooManyAgents(f"max {self.max_agents} agents")
        child_id = uuid.uuid4().hex[:8]
        self._launch(child_id, text, resume=psid, fork_session=True,
                     cwd=parent.client.cwd, parent_id=parent_id)
        self._record(child_id, text, None, self._workers[child_id].status.value)
        await self.emit(make_event("agent_created", child_id, task=text, parent_id=parent_id))
        return child_id

    async def resume(self, agent_id: str) -> str:
        if len(self._workers) >= self.max_agents:
            raise TooManyAgents(f"max {self.max_agents} agents")
        rec = next((r for r in self.store.load() if r["agent_id"] == agent_id), None)
        if rec is None:
            raise KeyError(agent_id)
        self._launch(agent_id, rec["task_title"], rec["session_id"], parent_id=rec.get("parent_id"))
        w = self._workers[agent_id]  # restore accumulated metrics onto the new worker
        w.turns = rec.get("turns", 0)
        w.work_seconds = rec.get("work_seconds", 0.0)
        w.progress = rec.get("progress", 0)
        self._record(agent_id, rec["task_title"], rec["session_id"], "starting")
        await self.emit(make_event("agent_created", agent_id, task=rec["task_title"]))
        return agent_id
