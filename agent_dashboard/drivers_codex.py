import asyncio
import shutil

from agent_dashboard.drivers import AgentDriver

# `codex exec "<prompt>"` runs OpenAI Codex headless. Unlike Gemini's `-o json`
# envelope, Codex prints ONLY the final agent message to stdout and streams
# progress to stderr, so stdout IS the clean reply — no unwrapping needed.
# team.py._parse pulls the decision JSON out of that text.
# Docs: https://developers.openai.com/codex/noninteractive
#
# Flags chosen for a conversational, effectively read-only reviewer:
#   --sandbox read-only    Codex may read the repo but never writes/executes. The
#       non-interactive docs are ambiguous on the default sandbox (config vs
#       read-only), so we pin it explicitly — mirrors Gemini's "default never
#       auto-approves" read-only posture.
#   --skip-git-repo-check  a headless turn shouldn't fail just because the cwd
#       isn't a Git repo.
# (No --color flag: stdout under a subprocess PIPE isn't a TTY, so Codex emits no
#  ANSI anyway — adding the flag only risks breaking if the exec name differs.)
# Model: left to Codex's configured default (DEFAULT_MODEL=None) — we can't verify
#   a model id from here; pass -m to override once one is known good.
# Auth: `codex login` (Sign in with ChatGPT) or an API key; `codex exec` reuses the
#   saved login at ~/.codex/auth.json, so no per-run env is needed by default.

DEFAULT_MODEL: str | None = None


def build_argv(prompt: str, model: str | None = None) -> list[str]:
    argv = ["codex", "exec", "--sandbox", "read-only", "--skip-git-repo-check"]
    if model:
        argv += ["-m", model]
    argv.append(prompt)  # prompt stays its own argv item (no shell) -> injection-safe
    return argv


def resolve_codex_exe() -> str:
    # Must use the FULL path: on Windows `codex` is an npm shim (codex.cmd) and
    # CreateProcess (create_subprocess_exec) won't resolve PATHEXT for a bare name
    # -> WinError 2. The full .cmd path launches fine with no shell/cmd wrapper.
    exe = shutil.which("codex")
    if exe is None:
        raise RuntimeError("codex CLI chưa cài / chưa trên PATH")
    return exe


def clean_err(stderr: str) -> str:
    # Codex doesn't document its error text, so map on keywords (best-effort) and
    # otherwise surface the real message truncated.
    msg = " ".join(ln for ln in stderr.splitlines() if ln.strip()).strip() or stderr.strip()
    low = msg.lower()
    if "not logged in" in low or "please log in" in low or "unauthor" in low or "401" in low:
        return "Codex chưa đăng nhập — chạy `codex login` (Sign in with ChatGPT hoặc API key)."
    if "quota" in low or "rate limit" in low or "usage limit" in low or "429" in low:
        return "Codex hết quota / usage limit — thử lại sau khi hạn mức reset."
    return msg[:300]


def extract_text(raw_stdout: str) -> str:
    # Codex prints the final agent message to stdout (progress goes to stderr), so
    # stdout is already the reply. team.py._parse handles any stray lines / fences.
    return raw_stdout.strip()


class CodexCliDriver(AgentDriver):
    provider = "codex"

    def __init__(self, model: str | None = DEFAULT_MODEL, timeout: float = 120.0):
        self.model = model
        self.timeout = timeout

    async def run(self, prompt: str) -> str:
        import os

        from agent_dashboard.profiles import STORE  # lazy: avoid import cycle at module load
        argv = build_argv(prompt, self.model)
        argv[0] = resolve_codex_exe()  # full path (Windows .cmd shim won't launch by bare name)
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.DEVNULL,  # codex reads stdin when no prompt; give it EOF
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, **STORE.active_env_for("codex")},  # {} on default -> current ~/.codex
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), self.timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()  # reap the killed child so no zombie/ResourceWarning lingers
            raise RuntimeError(f"codex timeout sau {self.timeout}s")
        if proc.returncode != 0:
            raise RuntimeError(f"codex lỗi: {clean_err(err.decode(errors='replace'))}")
        return extract_text(out.decode(errors="replace"))
