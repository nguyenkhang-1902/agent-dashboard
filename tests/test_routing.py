from agent_dashboard.routing import route

ALL = {"claude": True, "gemini": True, "codex": True}


def test_lead_role_runs_on_claude():
    r = route("bất kỳ việc gì", ALL)
    assert r["lead"] == "lead"  # lead = tên role trong members
    assert r["members"]["lead"] == "claude"  # provider của role lead luôn claude


def test_bulk_routes_researcher_to_gemini():
    r = route("tìm và tổng hợp dữ liệu từ nhiều nguồn", ALL)
    assert r["members"]["researcher"] == "gemini"


def test_matches_without_diacritics():
    # gõ telex không dấu vẫn trúng keyword có dấu
    assert route("tim va tong hop du lieu", ALL)["members"].get("researcher") == "gemini"
    assert route("TÌM DỮ LIỆU", ALL)["members"].get("researcher") == "gemini"


def test_code_routes_coder_to_codex():
    r = route("viết code và refactor module này", ALL)
    assert r["members"]["coder"] == "codex"


def test_unavailable_provider_falls_back_to_claude():
    r = route("viết code refactor", {"claude": True, "codex": False})
    assert r["members"]["coder"] == "claude"


def test_designer_without_driver_falls_back_to_claude():
    # chatgpt driver không tồn tại -> available thiếu key -> fallback claude
    r = route("nghĩ ý tưởng sáng tạo cho thiết kế landing page", ALL)
    assert r["members"]["designer"] == "claude"


def test_capped_at_lead_plus_two_specialists():
    # task chạm cả 3 specialist -> chỉ lấy lead + 2 (max_agents=3)
    r = route("tìm dữ liệu rồi viết code và nghĩ ý tưởng sáng tạo thiết kế", ALL)
    assert len(r["members"]) == 3
    assert r["members"]["lead"] == "claude"


def test_no_keyword_match_is_lead_only():
    r = route("xin chào", ALL)
    assert r["members"] == {"lead": "claude"}


def test_fallback_specialist_still_consumes_a_cap_slot():
    # cả 3 khớp, gemini down: researcher fallback claude nhưng vẫn chiếm 1/2 slot -> designer bị bỏ
    r = route("tìm dữ liệu rồi viết code và nghĩ ý tưởng sáng tạo thiết kế",
              {"claude": True, "gemini": False, "codex": True})
    assert len(r["members"]) == 3
    assert r["members"]["researcher"] == "claude"  # gemini down -> fallback
    assert r["members"]["coder"] == "codex"
    assert "designer" not in r["members"]  # slot thứ 2 đã bị coder lấy
