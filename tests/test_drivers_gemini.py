import pytest

from agent_dashboard import drivers_gemini
from agent_dashboard.drivers_gemini import build_argv, clean_err, extract_text, resolve_gemini_exe


def test_clean_err_drops_warnings_and_flags_quota():
    stderr = ("Warning: True color not detected\nRipgrep is not available\n"
              "TerminalQuotaError: You have exhausted your daily quota on this model.")
    out = clean_err(stderr)
    assert "Warning" not in out and "Ripgrep" not in out
    assert "quota" in out.lower()


def test_clean_err_keeps_real_error():
    assert "boom" in clean_err("Warning: x\nsomething boom happened")


def test_resolve_uses_full_path_from_which(monkeypatch):
    monkeypatch.setattr(drivers_gemini.shutil, "which", lambda _: r"C:\x\gemini.CMD")
    assert resolve_gemini_exe() == r"C:\x\gemini.CMD"


def test_resolve_raises_when_missing(monkeypatch):
    monkeypatch.setattr(drivers_gemini.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError):
        resolve_gemini_exe()


def test_build_argv_uses_arg_mode_default_json():
    argv = build_argv("hãy review")
    assert argv[0] == "gemini"
    assert "-p" in argv and "hãy review" in argv  # prompt is its own argv item (injection-safe)
    assert "--approval-mode" in argv and "default" in argv  # answers normally, never auto-approves
    assert "-o" in argv and "json" in argv


def test_build_argv_adds_model_only_when_given():
    assert "-m" not in build_argv("x")
    assert build_argv("x", "gemini-3-flash")[-2:] == ["-m", "gemini-3-flash"]


def test_driver_defaults_to_stable_model():
    from agent_dashboard.drivers_gemini import GeminiCliDriver
    assert GeminiCliDriver().model == "gemini-2.5-flash"  # GA model avoids preview 503s


def test_extract_text_unwraps_envelope():
    raw = '{"session_id":"s","response":"{\\"action\\":\\"finalize\\",\\"final_response\\":\\"ok\\"}","stats":{}}'
    assert extract_text(raw) == '{"action":"finalize","final_response":"ok"}'


def test_extract_text_tolerates_warning_lines_before_json():
    raw = 'Warning: True color not detected\nRipgrep not available\n{"session_id":"s","response":"hi","stats":{}}'
    assert extract_text(raw) == "hi"


def test_extract_text_passthrough_when_not_enveloped():
    raw = '{"action":"message","to_role":"worker","message":"hi"}'
    assert extract_text(raw) == raw
