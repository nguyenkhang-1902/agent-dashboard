"""Read-only monitor of real Claude Code sessions.

Claude Code writes every session to ~/.claude/projects/<slug>/<session-id>.jsonl
(one JSON event per line). We read those files locally — nothing leaves the
machine — to show the sessions the user is actually working in. We never write
to these files directly; to continue a finished session the dashboard resumes
it through the SDK (see manager.takeover), which blocks while it is "working".
"""
import json
import time
from dataclasses import dataclass
from pathlib import Path

PROJECTS_DIR = Path.home() / ".claude" / "projects"


@dataclass
class SessionView:
    session_id: str
    project: str          # real cwd of the session
    title: str
    status: str           # working | waiting | idle
    last_activity: float  # epoch seconds (file mtime)


def _read_bytes(path: Path, n: int, from_end: bool) -> list[str]:
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            if from_end and size > n:
                f.seek(size - n)
                f.readline()  # drop the partial first line
                data = f.read()
            else:
                data = f.read(n)
        return [ln for ln in data.decode("utf-8", "replace").splitlines() if ln.strip()]
    except OSError:
        return []


def _text_of(message: dict) -> str:
    c = message.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        parts = [b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text"]
        return " ".join(p for p in parts if p)
    return ""


def _parse(path: Path) -> "SessionView | None":
    head = _read_bytes(path, 65536, from_end=False)
    tail = _read_bytes(path, 32768, from_end=True)
    if not head:
        return None

    cwd = custom = ai = agent = first_user = ""
    for ln in head:
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        t = ev.get("type")
        if t == "custom-title" and ev.get("customTitle"):
            custom = ev["customTitle"]
        elif t == "ai-title" and ev.get("aiTitle"):
            ai = ev["aiTitle"]
        elif t == "agent-name" and ev.get("agentName"):
            agent = ev["agentName"]
        if not cwd and ev.get("cwd"):
            cwd = ev["cwd"]
        if not first_user and t == "user":
            tx = _text_of(ev.get("message", {})).strip().replace("\n", " ")
            if tx and not tx.startswith("<"):  # skip tool-result / system-injected user turns
                first_user = tx[:80]
    if not cwd:  # cwd lives on message events, which may be past the head window
        for ln in tail:
            try:
                ev = json.loads(ln)
            except ValueError:
                continue
            if ev.get("cwd"):
                cwd = ev["cwd"]
                break
    title = str(custom or ai or agent or first_user or "(không tiêu đề)")[:80]

    last_type = ""
    for ln in reversed(tail):
        try:
            last_type = json.loads(ln).get("type", "")
        except ValueError:
            continue
        if last_type:
            break

    mtime = path.stat().st_mtime
    age = time.time() - mtime
    if age < 90 and last_type != "assistant":
        status = "working"              # fresh write, not an assistant turn-end
    elif last_type == "assistant" and age < 36 * 3600:
        status = "waiting"              # assistant spoke last -> your turn
    elif age < 300:
        status = "working"
    else:
        status = "idle"

    return SessionView(path.stem, cwd or path.parent.name, title or "(không tiêu đề)", status, mtime)


def list_sessions(window_hours: float = 48, limit: int = 40) -> list[SessionView]:
    if not PROJECTS_DIR.is_dir():
        return []
    cutoff = time.time() - window_hours * 3600
    out: list[SessionView] = []
    for proj in PROJECTS_DIR.iterdir():
        if not proj.is_dir():
            continue
        for f in proj.glob("*.jsonl"):
            try:
                if f.stat().st_mtime < cutoff:
                    continue
            except OSError:
                continue
            sv = _parse(f)
            if sv:
                out.append(sv)
    out.sort(key=lambda s: s.last_activity, reverse=True)
    return out[:limit]


def get_session(session_id: str) -> "SessionView | None":
    """Look up one real session by id (for takeover: need its cwd + live status)."""
    if not PROJECTS_DIR.is_dir():
        return None
    for proj in PROJECTS_DIR.iterdir():
        f = proj / (session_id + ".jsonl")
        if f.is_file():
            return _parse(f)
    return None


def read_transcript(session_id: str, max_events: int = 300) -> "list[dict] | None":
    if not PROJECTS_DIR.is_dir():
        return None
    for proj in PROJECTS_DIR.iterdir():
        f = proj / (session_id + ".jsonl")
        if not f.is_file():
            continue
        events: list[dict] = []
        for ln in _read_bytes(f, 400000, from_end=True)[-max_events:]:
            try:
                ev = json.loads(ln)
            except ValueError:
                continue
            t = ev.get("type")
            if t == "user":
                txt = _text_of(ev.get("message", {})).strip()
                if txt and not txt.startswith("<"):
                    events.append({"role": "user", "text": txt})
            elif t == "assistant":
                msg = ev.get("message", {})
                txt = _text_of(msg).strip()
                if txt:
                    events.append({"role": "assistant", "text": txt})
                for b in (msg.get("content") or []):
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        events.append({"role": "tool", "text": "▶ " + str(b.get("name", ""))})
        return events
    return None
