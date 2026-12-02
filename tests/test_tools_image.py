import asyncio
from pathlib import Path

from agent_dashboard import tools_image as ti


def test_build_argv_with_and_without_ratio():
    assert ti.build_argv("a cat", "generated/x.png", None) == [
        "gemini-api", "image", "a cat", "--out", "generated/x.png"]
    assert ti.build_argv("a cat", "generated/x.png", "16:9")[-2:] == ["--aspect-ratio", "16:9"]


def test_generate_missing_prompt_is_error():
    out = asyncio.run(ti._generate({"prompt": "  "}, run=None))
    assert out["isError"] is True


def test_generate_returns_web_path(tmp_path, monkeypatch):
    monkeypatch.setattr(ti, "GENERATED_DIR", tmp_path)
    captured = {}

    async def fake_run(argv):
        captured["argv"] = argv
        Path(argv[-1]).write_bytes(b"PNG")  # pretend the CLI wrote the file

    out = asyncio.run(ti._generate({"prompt": "a lighthouse"}, run=fake_run))
    assert out.get("isError") is not True
    web = out["content"][0]["text"]
    assert "/generated/" in web and web.rstrip().endswith(".png") is False  # path is mid-text
    name = captured["argv"][captured["argv"].index("--out") + 1]
    assert Path(name).name in web


def test_generate_bad_ratio_dropped(tmp_path, monkeypatch):
    monkeypatch.setattr(ti, "GENERATED_DIR", tmp_path)

    async def fake_run(argv):
        Path(argv[-1]).write_bytes(b"PNG")
        assert "--aspect-ratio" not in argv  # junk ratio must be stripped

    asyncio.run(ti._generate({"prompt": "x", "aspect_ratio": "banana"}, run=fake_run))


def test_generate_run_failure_is_error(tmp_path, monkeypatch):
    monkeypatch.setattr(ti, "GENERATED_DIR", tmp_path)

    async def boom(argv):
        raise RuntimeError("Gemini lỗi tạo ảnh: nope")

    out = asyncio.run(ti._generate({"prompt": "x"}, run=boom))
    assert out["isError"] is True and "nope" in out["content"][0]["text"]
