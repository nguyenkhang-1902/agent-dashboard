import asyncio
import json
import os
import shutil

from agent_dashboard.drivers import AgentDriver

# Probe (Task 0, 2026-12-01): `gemini -p <prompt> -o json` returns an envelope
#   {"session_id": "...", "response": "<agent text>", "stats": {...}}
# so the agent's own JSON lives inside .response. Headless runs need
# GEMINI_CLI_TRUST_WORKSPACE=true, else the CLI forces approval-mode back to
# "default" (interactive) and hangs. v1 keeps Gemini read-only via plan mode.


def build_argv(prompt: str, model: str | None = None) -> list[str]:
    argv = ["gemini", "-p", prompt, "-o", "json", "--approval-mode", "plan"]
    if model:
        argv += ["-m", model]
    return argv


def _loads_loose(s: str):
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        if "{" in s and "}" in s:  # tolerate warning lines printed before the JSON
            try:
                return json.loads(s[s.index("{") : s.rindex("}") + 1])
            except json.JSONDecodeError:
                return None
    return None


def extract_text(raw_stdout: str) -> str:
    raw = raw_stdout.strip()
    obj = _loads_loose(raw)
    if isinstance(obj, dict) and "response" in obj:
        return str(obj["response"]).strip()
    return raw


class GeminiCliDriver(AgentDriver):
    provider = "gemini"

    def __init__(self, model: str | None = None, timeout: float = 120.0):
        self.model = model
        self.timeout = timeout

    async def run(self, prompt: str) -> str:
        if shutil.which("gemini") is None:
            raise RuntimeError("gemini CLI chưa cài / chưa trên PATH")
        env = {**os.environ, "GEMINI_CLI_TRUST_WORKSPACE": "true"}
        proc = await asyncio.create_subprocess_exec(
            *build_argv(prompt, self.model),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), self.timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise RuntimeError(f"gemini timeout sau {self.timeout}s")
        if proc.returncode != 0:
            raise RuntimeError(f"gemini lỗi: {err.decode(errors='replace')[:300]}")
        return extract_text(out.decode(errors="replace"))
