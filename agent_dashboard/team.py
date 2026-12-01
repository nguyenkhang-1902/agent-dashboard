import inspect
import json
from collections import Counter
from dataclasses import dataclass


@dataclass
class TeamStep:
    turn: int
    action: str  # "message" | "finalize"
    from_role: str
    to_role: str | None
    message: str
    provider: str
    final_response: str | None = None


def _parse(raw: str) -> dict:
    """Extract the agent's decision JSON. Fail-safe: anything unparseable becomes a
    plain message (routed to the lead by the caller), so one bad reply never stops
    the loop."""
    raw = raw.strip()
    if raw.startswith("```"):  # strip a ```json ... ``` fence
        body = raw.strip("`")
        if body.lower().startswith("json"):
            body = body[4:]
        raw = body.rsplit("```", 1)[0].strip()
    if "{" in raw and "}" in raw:
        try:
            obj = json.loads(raw[raw.index("{") : raw.rindex("}") + 1])
            if isinstance(obj, dict) and "action" in obj:
                return obj
        except json.JSONDecodeError:
            pass
    return {"action": "message", "message": raw}


class TeamRuntime:
    """Runs a team as a turn loop. Each turn an agent replies with JSON
    {action, to_role, message, final_response}; the next speaker is `to_role`.
    Only the lead may `finalize`. A hard `max_turns` cap and a route-repetition
    guard keep it from looping forever."""

    def __init__(self, members, providers, lead, max_turns: int = 6, repeat_route_limit: int = 2):
        self.members = members  # role -> AgentDriver
        self.providers = providers  # role -> provider name
        self.lead = lead
        self.max_turns = max_turns
        self.repeat_route_limit = max(2, repeat_route_limit)

    def _other(self, role):
        return next((r for r in self.members if r != role), role)

    def _build_prompt(self, task, steps, sender, current):
        hist = "\n".join(f"[{s.from_role}→{s.to_role}] {s.message}" for s in steps)
        roles = ", ".join(self.members)
        return (
            f"Bạn là '{current}' trong một nhóm AI (các vai: {roles}). "
            f"TASK gốc: {task}\n"
            f"Lịch sử trao đổi:\n{hist or '(chưa có)'}\n"
            f"Người gửi lượt này: {sender}.\n"
            'Không dùng bất kỳ tool nào; chỉ suy luận rồi trả JSON một dòng, không giải thích ngoài JSON: '
            '{"action":"message"|"finalize","to_role":"<role nhận>","message":"<gửi agent kia>",'
            '"final_response":"<kết quả cuối, chỉ khi finalize>"}. '
            f'Chỉ lead ("{self.lead}") được "finalize" để kết thúc.'
        )

    async def run(self, task, on_step) -> list[TeamStep]:
        async def emit(step):
            res = on_step(step)  # on_step may be sync (tests) or async (WS broadcast)
            if inspect.isawaitable(res):
                await res

        steps: list[TeamStep] = []
        current = self.lead
        sender = "user"
        routes: Counter = Counter()
        for turn in range(self.max_turns):
            prompt = self._build_prompt(task, steps, sender, current)
            try:
                raw = await self.members[current].run(prompt)
            except Exception as e:  # driver crash/timeout -> report to lead, keep going
                raw = json.dumps(
                    {"action": "message", "to_role": self.lead, "message": f"[lỗi {current}] {e}"}
                )
            d = _parse(raw)
            action = d.get("action", "message")
            to_role = d.get("to_role")
            msg = d.get("message") or d.get("final_response") or ""
            prov = self.providers[current]

            if action == "finalize" and current == self.lead:
                step = TeamStep(turn, "finalize", current, None, msg, prov, d.get("final_response", msg))
                steps.append(step)
                await emit(step)
                return steps
            if action == "finalize":  # non-lead cannot end; treat as a nudge to the lead
                to_role = self.lead

            if to_role not in self.members or to_role == current:
                to_role = self.lead if current != self.lead else self._other(current)

            fp = f"{current}->{to_role}:{msg[:240]}"
            routes[fp] += 1
            if routes[fp] >= self.repeat_route_limit and current != self.lead:
                to_role = self.lead  # escalate a repeated exchange (helps teams of 3+)

            step = TeamStep(turn, "message", current, to_role, msg, prov)
            steps.append(step)
            await emit(step)
            sender, current = current, to_role
        return steps  # hit max_turns: stop cleanly, no false finalize
