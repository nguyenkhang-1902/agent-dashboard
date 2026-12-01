from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent_dashboard.manager import TooManyAgents
from agent_dashboard.worker import AgentBusy

STATIC_DIR = Path(__file__).parent / "static"


class EventHub:
    def __init__(self):
        self.clients: set[WebSocket] = set()

    def connect(self, ws: WebSocket) -> None:
        self.clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.clients.discard(ws)

    async def broadcast(self, ev: dict) -> None:
        for ws in list(self.clients):
            try:
                await ws.send_json(ev)
            except Exception:
                self.clients.discard(ws)


class TaskBody(BaseModel):
    task: str


class MessageBody(BaseModel):
    text: str


class PermissionBody(BaseModel):
    allow: bool


class ProgressBody(BaseModel):
    progress: int


def create_app(manager) -> FastAPI:
    app = FastAPI()
    hub = EventHub()
    manager.emit = hub.broadcast

    def worker_or_404(agent_id: str):
        worker = manager.get(agent_id)
        if worker is None:
            raise HTTPException(404, f"unknown agent {agent_id}")
        return worker

    def snapshot() -> list[dict]:
        return [asdict(v) for v in manager.list()]

    @app.post("/agents")
    async def create_agent(body: TaskBody):
        try:
            return {"agent_id": await manager.create(body.task)}
        except TooManyAgents as e:
            raise HTTPException(409, str(e))

    @app.get("/agents")
    async def list_agents():
        return snapshot()

    @app.post("/agents/{agent_id}/message")
    async def send_message(agent_id: str, body: MessageBody):
        try:
            await worker_or_404(agent_id).send(body.text)
        except AgentBusy:
            raise HTTPException(409, "agent đang bận, chờ tới lượt bạn")
        return {"ok": True}

    @app.post("/agents/{agent_id}/permission")
    async def resolve_permission(agent_id: str, body: PermissionBody):
        await worker_or_404(agent_id).resolve_permission(body.allow)
        return {"ok": True}

    @app.post("/agents/{agent_id}/progress")
    async def set_progress(agent_id: str, body: ProgressBody):
        try:
            await manager.set_progress(agent_id, body.progress)
        except KeyError:
            raise HTTPException(404, f"unknown agent {agent_id}")
        return {"ok": True}

    @app.post("/agents/{agent_id}/stop")
    async def stop_agent(agent_id: str):
        await manager.stop(agent_id)
        return {"ok": True}

    @app.post("/agents/{agent_id}/resume")
    async def resume_agent(agent_id: str):
        try:
            await manager.resume(agent_id)
        except KeyError:
            raise HTTPException(404, f"unknown agent {agent_id}")
        except TooManyAgents as e:
            raise HTTPException(409, str(e))
        return {"ok": True}

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        await ws.accept()
        hub.connect(ws)
        try:
            await ws.send_json({"type": "snapshot", "agents": snapshot()})
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            hub.disconnect(ws)

    if STATIC_DIR.is_dir():
        app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


def main() -> None:
    import os

    import uvicorn

    from agent_dashboard.config import Config
    from agent_dashboard.cost import CostAggregator
    from agent_dashboard.manager import AgentManager
    from agent_dashboard.state_store import StateStore

    cfg = Config.from_env()
    if cfg.anthropic_api_key:
        os.environ["ANTHROPIC_API_KEY"] = cfg.anthropic_api_key
    # else: no key -> leave env untouched so the bundled claude binary uses the subscription login

    def client_factory(resume=None):
        from agent_dashboard.sdk_client import RealClient  # lazy: keeps SDK out of tests

        return RealClient(resume=resume)

    manager = AgentManager(
        client_factory, StateStore(Path("state.json")), None, CostAggregator(), max_agents=cfg.max_agents
    )
    uvicorn.run(create_app(manager), host="127.0.0.1", port=cfg.port)


if __name__ == "__main__":
    main()
