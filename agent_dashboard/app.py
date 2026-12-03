import asyncio
import re
import shutil
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent_dashboard import profiles, session_monitor
from agent_dashboard.drivers import build_driver
from agent_dashboard.manager import TooManyAgents
from agent_dashboard.routing import route
from agent_dashboard.team import TeamRuntime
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
    model: str | None = None  # SDK model alias (opus/sonnet/haiku); None -> default
    cwd: str | None = None  # working dir for the agent; None -> server cwd


class ForkBody(BaseModel):
    text: str


class MessageBody(BaseModel):
    text: str


class TakeoverBody(BaseModel):
    text: str


class PermissionBody(BaseModel):
    allow: bool


class ProgressBody(BaseModel):
    progress: int


class AutoBody(BaseModel):
    on: bool


class TeamBody(BaseModel):
    task: str
    members: dict[str, str]  # role -> provider ("claude" | "gemini" | "codex")
    lead: str
    max_turns: int = 6


class AutoTeamBody(BaseModel):
    task: str
    max_turns: int = 6


class ProfileBody(BaseModel):
    name: str


def _available_providers() -> dict[str, bool]:
    # claude runs via the bundled SDK binary (no PATH entry); gemini & codex are PATH CLIs
    return {
        "claude": True,
        "gemini": shutil.which("gemini") is not None,
        "codex": shutil.which("codex") is not None,
    }


def create_app(manager) -> FastAPI:
    app = FastAPI()
    hub = EventHub()
    manager.emit = hub.broadcast
    team_running = {"v": False}  # one team run at a time (v1)

    def worker_or_404(agent_id: str):
        worker = manager.get(agent_id)
        if worker is None:
            raise HTTPException(404, f"unknown agent {agent_id}")
        return worker

    def snapshot() -> list[dict]:
        return [asdict(v) for v in manager.list()]

    @app.post("/agents")
    async def create_agent(body: TaskBody):
        if body.cwd and not Path(body.cwd).is_dir():
            raise HTTPException(400, f"thư mục không tồn tại: {body.cwd}")
        try:
            return {"agent_id": await manager.create(body.task, model=body.model, cwd=body.cwd)}
        except TooManyAgents as e:
            raise HTTPException(409, str(e))

    @app.post("/agents/{agent_id}/fork")
    async def fork_agent(agent_id: str, body: ForkBody):
        try:
            return {"child_id": await manager.fork(agent_id, body.text)}
        except KeyError:
            raise HTTPException(404, f"unknown agent {agent_id}")
        except ValueError as e:  # parent hasn't produced a session yet
            raise HTTPException(409, str(e))
        except TooManyAgents as e:
            raise HTTPException(409, str(e))

    @app.get("/agents")
    async def list_agents():
        return snapshot()

    # --- read-only monitor of real Claude Code sessions (local file read, no cloud) ---
    @app.get("/sessions")
    def list_sessions():
        return [asdict(s) for s in session_monitor.list_sessions()]

    @app.get("/sessions/{session_id}/transcript")
    def session_transcript(session_id: str):
        events = session_monitor.read_transcript(session_id)
        if events is None:
            raise HTTPException(404, f"session {session_id} not found")
        return {"events": events}

    @app.post("/sessions/{session_id}/takeover")
    async def takeover_session(session_id: str, body: TakeoverBody):
        sv = session_monitor.get_session(session_id)
        if sv is None:
            raise HTTPException(404, f"session {session_id} not found")
        if sv.status == "working":  # two writers on one .jsonl would corrupt history
            raise HTTPException(409, "phiên đang chạy — chờ xong rồi mới nhắn được")
        try:
            await manager.takeover(session_id, body.text, sv.project)
        except TooManyAgents as e:
            raise HTTPException(409, str(e))
        except AgentBusy:
            raise HTTPException(409, "phiên đang bận, chờ tới lượt bạn")
        return {"ok": True}

    @app.get("/providers")
    def list_providers():
        return _available_providers()

    @app.get("/providers/check")
    async def check_providers():
        # claude: the bundled SDK binary is always present; login is proven when an
        # agent runs, so we don't spend a session probing it here.
        result = {"claude": {"ok": True, "label": "sẵn sàng (subscription)"}}
        avail = _available_providers()

        async def probe(make_driver, quota_label):
            # one tiny live call classifies login / quota / auth for a PATH CLI
            try:
                await make_driver().run("Trả đúng hai chữ: OK")
                return {"ok": True, "label": "đã đăng nhập"}
            except Exception as e:
                msg = str(e).lower()
                if "quota" in msg or "usage limit" in msg:
                    return {"ok": False, "label": quota_label}
                if any(k in msg for k in ("login", "đăng nhập", "auth", "credential", "unauthor")):
                    return {"ok": False, "label": "chưa đăng nhập"}
                return {"ok": False, "label": f"lỗi: {str(e)[:60]}"}

        async def classify(name, make_driver, quota_label):
            if not avail.get(name):
                return name, {"ok": False, "label": "chưa cài CLI"}
            return name, await probe(make_driver, quota_label)

        from agent_dashboard.drivers_codex import CodexCliDriver
        from agent_dashboard.drivers_gemini import GeminiCliDriver

        # gemini & codex probes are independent live subprocess calls -> run concurrently
        done = await asyncio.gather(
            classify("gemini", lambda: GeminiCliDriver(timeout=30), "hết quota ngày"),
            classify("codex", lambda: CodexCliDriver(timeout=30), "hết quota / usage limit"),
        )
        result.update(dict(done))
        return result

    async def _launch_team(body: TeamBody):
        if body.lead not in body.members:
            raise HTTPException(400, "lead phải nằm trong members")
        if team_running["v"]:
            raise HTTPException(409, "nhóm đang chạy, chờ xong rồi giao tiếp")
        try:
            drivers = {role: build_driver(prov) for role, prov in body.members.items()}
        except ValueError as e:
            raise HTTPException(400, str(e))
        providers = dict(body.members)
        max_turns = max(1, min(12, body.max_turns))
        runtime = TeamRuntime(drivers, providers, lead=body.lead, max_turns=max_turns)
        team_running["v"] = True

        async def on_step(step):
            await hub.broadcast({"type": "team_step", **asdict(step)})

        async def drive():
            try:
                steps = await runtime.run(body.task, on_step)
                reason = "finalized" if steps and steps[-1].action == "finalize" else "max_turns"
                await hub.broadcast({"type": "team_done", "reason": reason, "turns": len(steps)})
            except Exception as e:  # never leave the UI stuck without a team_done
                await hub.broadcast({"type": "team_done", "reason": "error", "turns": 0, "error": str(e)})
            finally:
                for d in drivers.values():
                    try:
                        await d.aclose()
                    except Exception:
                        pass
                team_running["v"] = False

        asyncio.create_task(drive())
        return {"ok": True}

    @app.post("/team")
    async def run_team(body: TeamBody):
        return await _launch_team(body)

    @app.post("/team/auto")
    async def run_team_auto(body: AutoTeamBody):
        r = route(body.task, _available_providers())
        team = TeamBody(task=body.task, members=r["members"], lead=r["lead"],
                        max_turns=body.max_turns)
        return await _launch_team(team)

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

    @app.post("/agents/{agent_id}/upload")
    async def upload_file(agent_id: str, file: UploadFile = File(...)):
        worker_or_404(agent_id)
        upload_dir = Path("agent_uploads")
        upload_dir.mkdir(exist_ok=True)
        safe = re.sub(r"[^\w.\-]", "_", (file.filename or "file"))[:120] or "file"
        dest = upload_dir / safe
        i = 1
        while dest.exists():
            dest = upload_dir / f"{i}_{safe}"
            i += 1
        dest.write_bytes(await file.read())
        return {"path": str(dest.resolve())}

    @app.post("/agents/{agent_id}/progress")
    async def set_progress(agent_id: str, body: ProgressBody):
        try:
            await manager.set_progress(agent_id, body.progress)
        except KeyError:
            raise HTTPException(404, f"unknown agent {agent_id}")
        return {"ok": True}

    @app.post("/agents/{agent_id}/auto")
    async def set_auto(agent_id: str, body: AutoBody):
        worker_or_404(agent_id).auto_approve = body.on  # "Tự chạy": tự cho phép mọi thao tác
        return {"ok": True, "auto": body.on}

    # --- multi-account profiles: switch which login NEW agents/drivers use ---
    @app.get("/profiles")
    def get_profiles():
        return profiles.STORE.list()

    @app.post("/profiles")
    def create_profile(body: ProfileBody):
        try:
            profiles.STORE.create(body.name)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except OSError as e:  # e.g. Windows reserved name (con/nul) or permission -> not a 500
            raise HTTPException(400, f"không tạo được thư mục profile: {e}")
        return profiles.STORE.list()

    @app.post("/profiles/{name}/activate")
    def activate_profile(name: str):
        try:
            profiles.STORE.activate(name)
        except KeyError:
            raise HTTPException(404, f"profile không tồn tại: {name}")
        return profiles.STORE.list()

    @app.delete("/profiles/{name}")
    def delete_profile(name: str):
        try:
            profiles.STORE.delete(name)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except KeyError:
            raise HTTPException(404, f"profile không tồn tại: {name}")
        return profiles.STORE.list()

    @app.get("/profiles/{name}/login-hint")
    def profile_login_hint(name: str):
        if name not in profiles.STORE.names():
            raise HTTPException(404, f"profile không tồn tại: {name}")
        return {prov: profiles.STORE.login_hint(name, prov) for prov in profiles.PROVIDERS}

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

    generated_dir = Path("generated")
    generated_dir.mkdir(exist_ok=True)
    app.mount("/generated", StaticFiles(directory=generated_dir), name="generated")
    if STATIC_DIR.is_dir():  # keep last: html=True catch-all swallows every unmatched path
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

    def client_factory(resume=None, cwd=None, model=None, fork_session=False):
        from agent_dashboard.sdk_client import RealClient  # lazy: keeps SDK out of tests

        return RealClient(resume=resume, cwd=cwd, model=model, fork_session=fork_session)

    manager = AgentManager(
        client_factory, StateStore(Path("state.json")), None, CostAggregator(), max_agents=cfg.max_agents
    )
    uvicorn.run(create_app(manager), host="127.0.0.1", port=cfg.port)


if __name__ == "__main__":
    main()
