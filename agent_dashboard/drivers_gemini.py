import asyncio
import json
import os
import shutil

from agent_dashboard.drivers import AgentDriver

# Probe (Task 0, 2026-12-01): `gemini -p <prompt> -o json` returns an envelope
#   {"session_id": "...", "response": "<agent text>", "stats": {...}}
# so the agent's own JSON lives inside .response. Headless runs need
# GEMINI_CLI_TRUST_WORKSPACE=true or the CLI refuses to run non-interactively.
# Model: gemini-2.5-flash (stable GA) — the CLI's default preview model returns
# HTTP 503 under load and the retry/backoff blows past the timeout.
# Approval mode: "default" (NOT "plan"). Plan mode hijacks the model into a
# "I only make plans" persona that won't answer the review prompt. "default"
# answers normally and still never auto-approves tools (no unauthorized writes;
# a stray tool call just stalls to the timeout), so Gemini stays effectively
# read-only for a conversational reviewer.

DEFAULT_MODEL = "gemini-2.5-flash"


def build_argv(prompt: str, model: str | None = None) -> list[str]:
    argv = ["gemini", "-p", prompt, "-o", "json", "--approval-mode", "default"]
    if model:
        argv += ["-m", model]
    return argv


def resolve_gemini_exe() -> str:
    # Must use the FULL path: on Windows `gemini` is an npm shim (gemini.CMD) and
    # CreateProcess (create_subprocess_exec) won't resolve PATHEXT for a bare name.
    # The full .CMD path launches fine with no shell/cmd wrapper (keeps argv injection-safe).
    exe = shutil.which("gemini")
    if exe is None:
        raise RuntimeError("gemini CLI chưa cài / chưa trên PATH")
    return exe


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


def clean_err(stderr: str) -> str:
    # drop the CLI's cosmetic warnings so the real error reaches the user
    lines = [ln for ln in stderr.splitlines()
             if ln.strip() and not ln.startswith(("Warning:", "Ripgrep"))]
    msg = " ".join(lines).strip() or stderr.strip()
    if "quota" in msg.lower():
        return "Gemini hết quota ngày (model gemini-2.5-flash) — thử lại sau khi quota reset."
    return msg[:300]


def extract_text(raw_stdout: str) -> str:
    raw = raw_stdout.strip()
    obj = _loads_loose(raw)
    if isinstance(obj, dict) and "response" in obj:
        return str(obj["response"]).strip()
    return raw


class GeminiCliDriver(AgentDriver):
    provider = "gemini"

    def __init__(self, model: str | None = DEFAULT_MODEL, timeout: float = 120.0):
        self.model = model
        self.timeout = timeout

    async def run(self, prompt: str) -> str:
        argv = build_argv(prompt, self.model)
        argv[0] = resolve_gemini_exe()  # full path (Windows .CMD shim won't launch by bare name)
        from agent_dashboard.profiles import STORE  # lazy: avoid import cycle at module load
        env = {**os.environ, "GEMINI_CLI_TRUST_WORKSPACE": "true", **STORE.active_env_for("gemini")}
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.DEVNULL,  # -p also reads stdin; give it EOF or it hangs
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), self.timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()  # reap the killed child so no zombie/ResourceWarning lingers
            raise RuntimeError(f"gemini timeout sau {self.timeout}s")
        if proc.returncode != 0:
            raise RuntimeError(f"gemini lỗi: {clean_err(err.decode(errors='replace'))}")
        return extract_text(out.decode(errors="replace"))
