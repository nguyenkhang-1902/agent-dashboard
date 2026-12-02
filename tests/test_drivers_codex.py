import pytest

from agent_dashboard import drivers_codex
from agent_dashboard.drivers_codex import build_argv, clean_err, extract_text, resolve_codex_exe


def test_clean_err_maps_auth():
    out = clean_err("stream error: 401 Unauthorized, not logged in")
    assert "đăng nhập" in out.lower()


def test_clean_err_maps_quota():
    out = clean_err("Error: usage limit reached (429)")
    assert "quota" in out.lower() or "limit" in out.lower()


def test_clean_err_keeps_real_error():
    assert "boom" in clean_err("something boom happened")


def test_resolve_uses_full_path_from_which(monkeypatch):
    monkeypatch.setattr(drivers_codex.shutil, "which", lambda _: r"C:\x\codex.cmd")
    assert resolve_codex_exe() == r"C:\x\codex.cmd"


def test_resolve_raises_when_missing(monkeypatch):
    monkeypatch.setattr(drivers_codex.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError):
        resolve_codex_exe()


def test_build_argv_is_read_only_and_skips_git_check():
    argv = build_argv("hãy review")
    assert argv[:2] == ["codex", "exec"]
    assert "--sandbox" in argv and "read-only" in argv  # reader never writes/executes
    assert "--skip-git-repo-check" in argv  # headless turn works outside a git repo
    assert argv[-1] == "hãy review"  # prompt is the last, own argv item (injection-safe)


def test_build_argv_adds_model_only_when_given():
    assert "-m" not in build_argv("x")
    argv = build_argv("x", "gpt-5-codex")
    assert "-m" in argv and "gpt-5-codex" in argv
    assert argv[-1] == "x"  # model flag sits before the positional prompt


def test_driver_defaults_to_configured_model():
    from agent_dashboard.drivers_codex import CodexCliDriver
    assert CodexCliDriver().model is None  # let Codex use its configured default


def test_extract_text_passes_through_final_message():
    # Codex stdout is already the final message (no envelope); extract just strips.
    raw = '  {"action":"message","to_role":"worker","message":"hi"}\n'
    assert extract_text(raw) == '{"action":"message","to_role":"worker","message":"hi"}'


def test_build_driver_returns_codex():
    from agent_dashboard.drivers import build_driver
    d = build_driver("codex")
    assert d.provider == "codex"
