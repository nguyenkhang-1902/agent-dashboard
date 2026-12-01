from agent_dashboard.drivers_gemini import build_argv, extract_text


def test_build_argv_uses_arg_mode_plan_json():
    argv = build_argv("hãy review")
    assert argv[0] == "gemini"
    assert "-p" in argv and "hãy review" in argv  # prompt is its own argv item (injection-safe)
    assert "--approval-mode" in argv and "plan" in argv  # read-only
    assert "-o" in argv and "json" in argv


def test_build_argv_adds_model_only_when_given():
    assert "-m" not in build_argv("x")
    assert build_argv("x", "gemini-3-flash")[-2:] == ["-m", "gemini-3-flash"]


def test_extract_text_unwraps_envelope():
    raw = '{"session_id":"s","response":"{\\"action\\":\\"finalize\\",\\"final_response\\":\\"ok\\"}","stats":{}}'
    assert extract_text(raw) == '{"action":"finalize","final_response":"ok"}'


def test_extract_text_tolerates_warning_lines_before_json():
    raw = 'Warning: True color not detected\nRipgrep not available\n{"session_id":"s","response":"hi","stats":{}}'
    assert extract_text(raw) == "hi"


def test_extract_text_passthrough_when_not_enveloped():
    raw = '{"action":"message","to_role":"worker","message":"hi"}'
    assert extract_text(raw) == raw
