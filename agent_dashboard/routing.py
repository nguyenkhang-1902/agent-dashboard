"""Rule-based router: task text -> {members: role->provider, lead}.

Lớp phụ sinh TeamBody cho Team mode (spec docs/specs/2026-12-02-orchestration-design.md
§3.1/§3.3). Hàm thuần, 0 token, deterministic. Lead luôn claude; provider chưa sẵn ->
fallback claude; cap lead + MAX_SPECIALISTS (config max_agents=3).

Khớp keyword SAU KHI bỏ dấu cả 2 phía, nên gõ "tim du lieu" (telex không dấu) cũng
trúng như "tìm dữ liệu".

ponytail: keyword match thô, miss intent lắt léo — spec §3.2 chấp nhận, nâng lên
LLM-classifier chỉ khi đo được là thiếu.
"""
import unicodedata

MAX_SPECIALISTS = 2  # lead + 2 = max_agents (config)


def _strip(s: str) -> str:
    """lowercase + bỏ dấu tiếng Việt (đ->d, tổ hợp dấu NFD bị loại)."""
    s = s.lower().replace("đ", "d")
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))


# (role, provider, keywords) theo thứ tự ưu tiên §3.1. Keyword viết có dấu cho dễ đọc;
# _STRIPPED lưu bản bỏ dấu để match.
_SPECIALISTS: list[tuple[str, str, list[str]]] = [
    ("researcher", "gemini", [
        "tìm", "tra cứu", "quét", "search", "tổng hợp", "dữ liệu", "lặp lại",
        "liệt kê", "thu thập", "nhiều mục", "rà soát", "thống kê",
    ]),
    ("coder", "codex", [
        "code", "lập trình", "refactor", "script", "sửa bug", "sửa lỗi",
        "viết hàm", "function", "implement", "debug",
    ]),
    ("designer", "chatgpt", [
        "sáng tạo", "thiết kế", "design", "ý tưởng", "slogan", "copywriting",
        "nội dung quảng cáo", "creative",
    ]),
]
_STRIPPED = [(role, prov, [_strip(k) for k in kws]) for role, prov, kws in _SPECIALISTS]


def route(task: str, available: dict[str, bool]) -> dict:
    low = _strip(task)
    members = {"lead": "claude"}
    for role, provider, kws in _STRIPPED:
        if len(members) - 1 >= MAX_SPECIALISTS:  # lead đã chiếm 1 slot
            break
        if any(k in low for k in kws):
            members[role] = provider if available.get(provider) else "claude"
    return {"members": members, "lead": "lead"}  # lead = tên role; provider của nó là claude
