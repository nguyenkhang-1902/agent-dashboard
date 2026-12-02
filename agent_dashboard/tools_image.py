"""SDK MCP tool: sinh ảnh bằng Gemini (`gemini-api image`), hiện inline trong chat."""
import asyncio
import shutil
import uuid
from pathlib import Path

from claude_agent_sdk import create_sdk_mcp_server, tool

GENERATED_DIR = Path("generated")
IMAGE_TOOL_NAME = "mcp__image__generate_image"
_RATIOS = {"1:1", "16:9", "9:16", "3:2", "2:3", "4:3", "3:4"}


def resolve_exe() -> str:
    exe = shutil.which("gemini-api")
    if not exe:
        raise RuntimeError("chưa cài gemini-api CLI")
    return exe  # full path: npm/exe shim won't launch by bare name on Windows (WinError 2)


def build_argv(prompt: str, out: str, aspect_ratio: str | None) -> list[str]:
    argv = ["gemini-api", "image", prompt, "--out", out]
    if aspect_ratio:
        argv += ["--aspect-ratio", aspect_ratio]
    return argv


async def _run(argv: list[str], timeout: int = 180) -> None:
    argv = [resolve_exe()] + argv[1:]
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,  # otherwise inherited stdin can hang the call
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError("Gemini tạo ảnh quá lâu (timeout)")
    if proc.returncode != 0:
        msg = (err or b"").decode(errors="replace").strip()[-200:]
        raise RuntimeError(f"Gemini lỗi tạo ảnh: {msg or 'exit ' + str(proc.returncode)}")


async def _generate(args: dict, run=_run) -> dict:
    prompt = (args.get("prompt") or "").strip()
    if not prompt:
        return {"content": [{"type": "text", "text": "Thiếu prompt mô tả ảnh."}], "isError": True}
    ratio = args.get("aspect_ratio") or None
    note = ""
    if ratio and ratio not in _RATIOS:
        note = f"\n(Tỉ lệ '{ratio}' không hợp lệ — đã dùng mặc định 1:1.)"
        ratio = None
    GENERATED_DIR.mkdir(exist_ok=True)
    name = f"{uuid.uuid4().hex[:12]}.png"
    out = str(GENERATED_DIR / name)
    try:
        await run(build_argv(prompt, out, ratio))
    except Exception as e:
        return {"content": [{"type": "text", "text": str(e)}], "isError": True}
    web = f"/generated/{name}"
    return {"content": [{"type": "text",
                         "text": f"Đã tạo ảnh: {web}{note}\nẢnh đã hiển thị cho người dùng; chỉ cần xác nhận ngắn gọn."}]}


@tool(
    "generate_image",
    "Sinh ảnh từ mô tả văn bản bằng Gemini (nano-banana). Dùng khi người dùng muốn tạo "
    "ảnh minh hoạ, icon, mockup giao diện. Trả về đường dẫn ảnh — hãy nhắc lại đúng đường dẫn đó.",
    {
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Mô tả ảnh cần tạo (càng rõ càng tốt)."},
            "aspect_ratio": {"type": "string",
                             "description": "Tỉ lệ: 1:1, 16:9, 9:16, 3:2, 2:3, 4:3, 3:4 (mặc định 1:1)."},
        },
        "required": ["prompt"],
    },
)
async def generate_image(args: dict) -> dict:
    return await _generate(args)


image_server = create_sdk_mcp_server("image", tools=[generate_image])
