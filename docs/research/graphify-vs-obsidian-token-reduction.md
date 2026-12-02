# Giảm token khi start/đọc lại dự án — graphify vs Obsidian

> **Vấn đề:** mỗi session Claude phải đọc lại codebase → tốn token.
> **Track C** — đánh giá 2 hướng, có **chạy thử thật** trên `D:\agent-dashboard` (FastAPI+WS, Python, 64 file `.py` / ~4.6k LoC).
> Ngày: 2026-12-02. Máy laptop 16 GB RAM.

---

## TL;DR (khuyến nghị)

| Hướng | Tiết kiệm token ở đâu | Công sức setup | Verdict |
|---|---|---|---|
| **graphify** | Đọc lại **cấu trúc code** (ai gọi ai, file liên quan). Thay vì đọc 31 file → 1 query trả về đúng `file:line` cần đọc, budget ~2000 token | **Gần như 0** — CLI đã cài sẵn, build code = 0 token Claude | ✅ **DÙNG NGAY** cho agent-dashboard |
| **Obsidian memory servers** | Re-giải thích **quyết định/ngữ cảnh/"tại sao"** mỗi session | Cao — cài MCP server + hooks (node/.NET), RAM, repo cộng đồng non | ❌ **BỎ QUA** — bạn đã có `MEMORY.md` + auto-memory native làm đúng việc này |

**Chốt:** 2 cái **bổ sung** nhau chứ không thay thế. graphify lo *"code LÀ gì"* (cấu trúc, tự sinh, rebuild được, 0 token). Lớp memory lo *"đã quyết gì & tại sao"* (narrative) — nhưng **bạn đã có sẵn** auto-memory native của Claude Code, nên **không cần** thêm stack Obsidian.

→ **Cấu hình đề xuất:** `graphify` cho code + `MEMORY.md` native cho quyết định. **Không** cài thêm gì.

---

## 1) graphify — đã chạy thử thật

### Làm gì
Biến 1 thư mục file thành **knowledge graph bền** (`graphify-out/graph.json`) + report + HTML. Query/explain/path **chạy offline, không LLM**.

### Cách cài/dùng
- CLI đã cài sẵn (`graphify.exe`, uv tool `graphifyy` v0.9.91) — **không cần cài thêm**.
- Build: `/graphify .` (skill) hoặc pipeline. Update tăng dần: `graphify update <path>` (không cần LLM).
- Query: `graphify query "<câu hỏi>" --budget 2000`.

### Trade-off token — **điểm mấu chốt** (có số thật)

**Build code = 0 token Claude.** Code được trích xuất bằng **AST deterministic**, không LLM, không API key. Chỉ docs/ảnh mới tốn token semantic — và máy bạn **đã có `GEMINI_API_KEY`** nên phần đó chạy Gemini flash (rẻ, ngoài quota Claude). ⇒ cả build gần như **0 token Claude**.

Kết quả chạy thật trên `D:\agent-dashboard` (code-only AST, ghi ra scratchpad, **không đụng repo**):

```
Code files: 31
AST build: 349 nodes, 1087 edges in 1.3s
Tokens: input=0 output=0
graph.json: 366 KB
```

Query thật (BFS, offline, ~1s):
```
query "how are agent sessions monitored and cost tracked"
→ Start: [cost.py, CostAggregator, AgentManager, list_sessions()] | 206 nodes found
→ trả về đúng: cost.py:L4 CostAggregator, manager.py:L12 AgentManager,
  session_monitor.py:L110 list_sessions()  (cap ~2000 token)
```

**Cân đối:** tốn ~1s + 0 token lúc build → mỗi session sau tiết kiệm bằng cách đọc **2–3 file đúng** thay vì grep/đọc cả 31 file. Build 1 lần, dùng nhiều lần ⇒ lời ngay từ session thứ 2.

### Giới hạn (để không kỳ vọng sai)
- Bắt **cấu trúc code**, KHÔNG bắt "tại sao", quyết định, convention, mục tiêu dự án.
- **Stale khi code đổi** → chạy `graphify update` (rẻ, no-LLM) sau refactor.
- Rủi ro: thấp. Chỉ ghi `graphify-out/` (xóa được). **Đã verify** build không cần network, không đụng file nguồn.

---

## 2) Obsidian — lớp "memory", không phải lớp "đọc code"

Search GitHub "obsidian claude memory/context/vault" ra ~10 repo cộng đồng, chia 3 nhóm:

| Pattern | Repo tiêu biểu | Làm gì |
|---|---|---|
| MCP search server trên vault | `tardigraderesearch/obsidian-agent-runtime` (FTS5/BM25), `Krill113/symbiosis-brain` | Tìm note theo BM25/semantic, trả qua MCP; đọc/ghi trong subagent để output không vào context chính |
| Auto-capture session | `Capslockiller/origin-of-memory` | Hook tóm tắt mỗi session → daily log → concept note → inject lúc start session sau |
| Vault-first / redirect native | `breferrari/obsidian-mind`, `see-stack/claude-obsidian-memory` | `MEMORY.md` làm index trỏ vào `brain/` note; hoặc đổi auto-memory native ghi vào vault |

### Có hợp workflow này không?
**Giúp:** tránh re-giải thích mục tiêu/quyết định/người liên quan mỗi session — đúng nỗi đau "start lại tốn token".

**Nhưng không nên cài, vì:**
1. **Bạn đã có đúng cơ chế này rồi:** auto-memory native của Claude Code = `MEMORY.md` (index, nạp mỗi session) + `memory/*.md` (1 fact/file, có `description` để recall). Đây y hệt pattern `breferrari/obsidian-mind`. Thêm Obsidian MCP = **làm lại cái đã có**.
2. **Công sức + rủi ro:** phải cài MCP server + hooks (node/.NET), tốn RAM (laptop 16 GB là nút thắt), repo cộng đồng **non/ít sao** — vài cái (vd `origin-of-memory`) **gửi tóm tắt session qua claude CLI/provider**.
3. Obsidian thực chất chỉ là **GUI xem + graph view** cho đống markdown bạn đã có.

**Nếu vẫn muốn GUI Obsidian:** rẻ nhất là **trỏ Obsidian vault vào thư mục `memory/` native** (mở folder đó như 1 vault) — 0 code, 0 MCP, 0 RAM thêm. Hoặc `graphify export obsidian` để xem graph code trong Obsidian. Đây là tùy chọn "đẹp", **không cần** để giảm token.

---

## 3) So sánh & cấu hình chốt

| | graphify | Obsidian memory server | Auto-memory native (đang có) |
|---|---|---|---|
| Bắt cái gì | Cấu trúc code (what) | Quyết định/ngữ cảnh (why) | Quyết định/ngữ cảnh (why) |
| Token build | ~0 Claude (AST) | — | ~0 (ghi lúc chạy) |
| Token mỗi session | Query ~2000 thay vì đọc N file | Inject note liên quan | Inject `MEMORY.md` + note |
| Setup | Đã cài | Cài MCP+hooks (nặng) | Đã có |
| Hợp máy 16 GB | ✅ | ⚠️ thêm process/RAM | ✅ |
| Verdict | **Dùng** | **Bỏ** | **Giữ** |

**Cấu hình đề xuất:** `graphify` (code) **+** auto-memory native (`MEMORY.md`, quyết định). Hai lớp đủ, nhẹ, không cài gì mới.

---

## 4) Các bước tiếp theo (cụ thể)

1. **Build graph cho agent-dashboard** (1 lần, ~0 token):
   - `cd D:\agent-dashboard` → chạy `/graphify .` (có docs/ nên sẽ dùng Gemini cho phần doc — rẻ, ngoài quota Claude).
   - Hoặc chỉ code: build AST như script đã test (`graphify-out/graph.json`).
2. **Đừng commit rác vào agent-dashboard:** thêm `graphify-out/` vào `.gitignore` của repo đó (repo đang ở nhánh `main`, chưa ignore).
3. **Dùng khi start session:** hỏi `graphify query "..."` trước, chỉ đọc file mà query trả về — thay vì đọc cả repo.
4. **Giữ graph tươi:** sau refactor lớn chạy `graphify update D:\agent-dashboard` (no-LLM). Có thể gắn `graphify watch` nếu muốn tự rebuild.
5. **Memory quyết định:** tiếp tục dùng auto-memory native. (Tùy chọn: mở `~/.claude/.../memory/` như vault Obsidian nếu thích GUI — không bắt buộc.)
6. **Không cài** MCP Obsidian server nào lúc này (RAM + repo non + trùng việc).

---

### Phụ lục — đã verify (Definition of Done)
- Build thật: 349 nodes / 1087 edges / 1.3s / 0 token / 366 KB — chạy trên graphify python (uv tool), ghi scratchpad, **không đụng** `D:\agent-dashboard`.
- Query thật: offline BFS ~1s, trả đúng symbol + `file:line` với budget token.
- Rủi ro graphify: thấp — chỉ sinh `graphify-out/`, xóa được, không cần network cho code.

**Nguồn Obsidian repos:**
[obsidian-agent-runtime](https://github.com/tardigraderesearch/obsidian-agent-runtime) ·
[obsidian-mind](https://github.com/breferrari/obsidian-mind) ·
[origin-of-memory](https://github.com/Capslockiller/origin-of-memory) ·
[claude-obsidian-memory](https://github.com/see-stack/claude-obsidian-memory) ·
[symbiosis-brain](https://github.com/Krill113/symbiosis-brain) ·
[obsidian-second-brain](https://github.com/Ramnath0521/obsidian-second-brain)
