from dataclasses import dataclass
from enum import Enum


class AgentStatus(str, Enum):
    STARTING = "starting"
    WORKING = "working"
    WAITING_INPUT = "waiting_input"
    WAITING_PERMISSION = "waiting_permission"
    PAUSED = "paused"
    ERROR = "error"


@dataclass
class AssistantText:
    text: str


@dataclass
class ToolUse:
    name: str
    input: dict


@dataclass
class ToolResult:
    text: str


@dataclass
class TurnResult:
    session_id: str | None
    cost_usd: float
    input_tokens: int
    output_tokens: int
    subtype: str


@dataclass
class AgentView:
    agent_id: str
    task: str
    status: AgentStatus
    cost_usd: float
    tokens: int = 0
    turns: int = 0
    work_seconds: float = 0.0
    progress: int = 0
    parent_id: str | None = None  # forked-from agent/session id; None for roots


def make_event(type: str, agent_id: str, **kw) -> dict:
    return {"type": type, "agent_id": agent_id, **kw}
