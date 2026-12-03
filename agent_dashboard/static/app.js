"use strict";

const NAMES = [
  "Margot", "Leo", "Mai", "Hùng", "Lan", "Minh", "Sophie", "Khoa",
  "Trang", "Nam", "Elena", "Dũng", "Linh", "Bảo", "Chi", "Phúc",
  "Anna", "Tuấn", "Hà", "Quân", "Yến", "Long", "Thảo", "Kiên",
];
const ANIMALS = [
  "🦊","🐼","🐶","🐱","🦁","🐯","🐨","🐵","🐷","🐸","🐰","🐹",
  "🦝","🐺","🦄","🐮","🐔","🦉","🐧","🦓","🦒","🐘","🐬","🦩",
];
const COLORS = [
  "#f87171","#fb923c","#fbbf24","#a3e635","#34d399","#22d3ee",
  "#60a5fa","#a78bfa","#f472b6","#e879f9","#2dd4bf","#fca5a5",
];
const STATUS_LABEL = {
  starting: "đang vào việc", working: "đang làm", waiting_input: "tới lượt bạn",
  waiting_permission: "xin phép", paused: "tạm dừng", error: "lỗi",
};
// card frame color follows STATUS, not the random persona color, so sections read consistently
const STATUS_COLOR = {
  starting: "var(--working)", working: "var(--working)",
  waiting_input: "var(--waiting)", waiting_permission: "var(--perm)",
  error: "var(--err)", paused: "var(--idle)",
};
const statusColor = (st) => STATUS_COLOR[st] || "var(--idle)";
const PROVIDER_COLORS = { claude: "#a78bfa", gemini: "#4285f4", codex: "#10a37f" };
const PROVIDER_LABEL = { claude: "Claude", gemini: "Gemini", codex: "Codex" };
const PROVIDERS = ["claude", "gemini", "codex"];
// each provider fills a distinct default role (role is the members-dict key; two
// providers sharing a role would overwrite each other in members[role]=provider)
const ROLE_FOR = { claude: "worker", gemini: "reviewer", codex: "coder" };
const SECTIONS = [
  { key: "needs", label: "Cần bạn", color: "var(--waiting)", states: ["waiting_input", "waiting_permission"] },
  { key: "work", label: "Đang làm", color: "var(--working)", states: ["working", "starting"] },
  { key: "err", label: "Lỗi", color: "var(--err)", states: ["error"] },
  { key: "idle", label: "Nghỉ", color: "var(--idle)", states: ["paused"] },
];
const STATE_SECTION = {};
SECTIONS.forEach((s) => s.states.forEach((st) => (STATE_SECTION[st] = s.key)));
const LS_LAYOUT = "agentDashboard.layout";
const LS_SETTINGS = "agentDashboard.settings";

const agents = new Map();
const transcripts = new Map();
const pending = new Map();
const openPanels = [];
const panelEls = new Map();
const workStart = new Map(); // id -> ms when the agent entered WORKING (for the live clock)
const takenOver = new Set(); // real session_ids resumed via takeover: chat in the Session tab, hidden from the roster
let userOrder = [];
let sortables = [];
let sessSortables = [];
let sessOrder = [];  // session_id order so the 5s poll doesn't undo a drag
let layoutRestored = false;

const $ = (id) => document.getElementById(id);

function hashId(id) { let h = 0; for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0; return h; }
function personaFor(id) {
  const h = hashId(id);
  return { name: NAMES[h % NAMES.length], animal: ANIMALS[h % ANIMALS.length], color: COLORS[h % COLORS.length] };
}
function avatarEl(id, cls) {
  const p = personaFor(id);
  const wrap = document.createElement("div");
  wrap.className = "ava" + (cls ? " " + cls : "");
  wrap.style.setProperty("--emp-bg", p.color + "33");
  const em = document.createElement("span");
  em.className = "emoji";
  em.textContent = p.animal;
  wrap.appendChild(em);
  return wrap;
}
function fmtTok(n) { n = n || 0; if (n >= 1e6) return (n / 1e6).toFixed(2) + "M"; if (n >= 1e3) return (n / 1e3).toFixed(1) + "k"; return String(n); }
function fmtTime(s) { s = Math.round(s || 0); if (s < 60) return s + "s"; const m = Math.floor(s / 60), h = Math.floor(m / 60); return h > 0 ? h + "h " + (m % 60) + "m" : m + "m"; }
function orderRank(id) { const i = userOrder.indexOf(id); return i === -1 ? 1e9 : i; }
function liveWork(a, id) { return (a.work_seconds || 0) + (workStart.has(id) ? (Date.now() - workStart.get(id)) / 1000 : 0); }
function cardTok(a, id) { return fmtTok(a.tokens) + " tok · " + (a.turns || 0) + " task · " + fmtTime(liveWork(a, id)); }
function btn(label, onclick, cls) { const b = document.createElement("button"); b.textContent = label; if (cls) b.className = cls; b.onclick = (e) => { e.stopPropagation(); onclick(); }; return b; }

async function post(url, body, quietStatuses = []) {
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    if (!r.ok && !quietStatuses.includes(r.status)) alert("Lỗi: " + r.status + " " + (await r.text()));
    return r;
  } catch (e) { alert("Lỗi mạng: " + e); }
}

const GEN_IMG_RE = /\/generated\/[A-Za-z0-9_.-]+\.(?:png|jpe?g|webp)/g;
function extractImages(box, text) {
  // render each generated image once per box — dedup across lines so the tool-result
  // line and the model's own echo of the same path don't yield two copies
  const shown = new Set([...box.querySelectorAll("img.gen-img")].map((i) => i.getAttribute("src")));
  for (const m of text.matchAll(GEN_IMG_RE)) {
    if (shown.has(m[0])) continue;
    shown.add(m[0]);
    const img = document.createElement("img");
    img.src = m[0]; img.className = "gen-img"; img.loading = "lazy";
    img.onload = () => { box.scrollTop = box.scrollHeight; };  // scroll once the image has height
    box.appendChild(img);
  }
}

// --- minimal, XSS-safe markdown (escape first, then a small subset) ---
// ponytail: not full CommonMark — headings/bold/italic/code/lists/links only; good enough for chat
function escapeHtml(s) { return s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c])); }
function renderMarkdown(src) {
  let s = escapeHtml(src);
  const code = [];
  s = s.replace(/```[a-zA-Z0-9]*\n?([\s\S]*?)```/g, (m, c) => { code.push(c.replace(/\n$/, "")); return `\u0000CB${code.length - 1}\u0000`; });
  s = s.replace(/`([^`\n]+)`/g, "<code>$1</code>");
  s = s.replace(/^#{1,6}\s+(.+)$/gm, '<strong class="mdh">$1</strong>');
  s = s.replace(/^(?:[-•]\s+.+(?:\n|$))+/gm, (block) =>
    "<ul>" + block.replace(/\n$/, "").split("\n").map((l) => `<li>${l.replace(/^[-•]\s+/, "")}</li>`).join("") + "</ul>");
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  s = s.replace(/\n{2,}/g, "<br><br>").replace(/\n/g, "<br>");
  return s.replace(/\u0000CB(\d+)\u0000/g, (m, i) => `<pre><code>${code[+i]}</code></pre>`);
}
function appendMd(box, text) {
  const d = document.createElement("div"); d.className = "md";
  d.innerHTML = renderMarkdown(text); extractImages(d, text);
  box.appendChild(d); box.scrollTop = box.scrollHeight; return d;
}
function appendLine(box, line) {
  if (!box) return;
  if (line.cls === "md") { appendMd(box, line.text); return; }  // assistant reply -> rendered markdown
  const span = document.createElement("span");
  if (line.cls) span.className = line.cls;
  span.textContent = line.text;  // textContent: XSS-safe
  box.appendChild(span);
  extractImages(box, line.text);
  box.scrollTop = box.scrollHeight;
}

// streaming assistant reply: deltas accumulate into ONE growing markdown block, re-rendered live
const liveMd = new Map(); // id -> { el } currently-open block in the panel
function streamAssistant(id, text) {
  if (!transcripts.has(id)) transcripts.set(id, []);
  const arr = transcripts.get(id); const last = arr[arr.length - 1];
  if (last && last.cls === "md" && last.open) last.text += text;
  else arr.push({ cls: "md", text, open: true });
  const full = arr[arr.length - 1].text;
  const panel = panelEls.get(id);
  if (panel && panel.transcript) {
    let cur = liveMd.get(id);
    if (!cur || cur.el.parentNode !== panel.transcript) cur = { el: appendMd(panel.transcript, "") }, liveMd.set(id, cur);
    cur.el.innerHTML = renderMarkdown(full); extractImages(cur.el, full);  // re-render whole block (O(n²) but messages are short)
    panel.transcript.scrollTop = panel.transcript.scrollHeight;
  }
}
function closeAssistant(id) {  // a non-assistant line (tool/user/result) ends the open reply block
  const arr = transcripts.get(id);
  if (arr) { const last = arr[arr.length - 1]; if (last && last.cls === "md") last.open = false; }
  liveMd.delete(id);
}
function logLine(id, text, cls) {
  if (cls && cls !== "md") closeAssistant(id);  // tagged line (tool/user) closes the assistant block
  if (!transcripts.has(id)) transcripts.set(id, []);
  transcripts.get(id).push({ cls: cls || "", text });
  const panel = panelEls.get(id);
  if (panel) appendLine(panel.transcript, { cls: cls || "", text });
}

function upsert(a) {
  const prev = agents.get(a.agent_id) || { status: "starting", cost_usd: 0, tokens: 0, turns: 0, work_seconds: 0, progress: 0 };
  const merged = Object.assign(prev, a);
  agents.set(a.agent_id, merged);
  if (merged.status === "working") { if (!workStart.has(a.agent_id)) workStart.set(a.agent_id, Date.now()); }
  else workStart.delete(a.agent_id);
}
function forget(id) { agents.delete(id); transcripts.delete(id); pending.delete(id); workStart.delete(id); autoAgents.delete(id); liveMd.delete(id); }

function renderTotal() {
  let tok = 0, turns = 0, work = 0, psum = 0;
  agents.forEach((a, id) => { tok += a.tokens || 0; turns += a.turns || 0; work += liveWork(a, id); psum += a.progress || 0; });
  const avg = agents.size ? Math.round(psum / agents.size) : 0;
  $("tokens").innerHTML = "Tổng: <b>" + fmtTok(tok) + "</b> tokens";
  $("stats").innerHTML = `✅ <b>${turns}</b> task · ⏱ <b>${fmtTime(work)}</b> làm việc · 📦 <b>${avg}%</b> hoàn thiện`;
}

function rowButtons(specs) {
  const wrap = document.createElement("div"); wrap.className = "row";
  for (const [label, onclick, cls] of specs) wrap.appendChild(btn(label, onclick, cls));
  return wrap;
}

function card(id, a) {
  const p = personaFor(id);
  const el = document.createElement("div");
  el.className = "emp" + (openPanels.includes(id) ? " open" : "");
  el.dataset.st = a.status; el.dataset.id = id;
  el.style.setProperty("--emp", statusColor(a.status));
  el.appendChild(avatarEl(id));
  const name = document.createElement("div"); name.className = "name"; name.textContent = p.name;
  const pill = document.createElement("span"); pill.className = "pill p-" + a.status; pill.textContent = STATUS_LABEL[a.status] || a.status;
  const task = document.createElement("div"); task.className = "task"; task.textContent = a.task || "";
  const tok = document.createElement("div"); tok.className = "tok"; tok.textContent = cardTok(a, id);
  el.append(name, pill, task, tok);
  const ring = document.createElement("div"); ring.className = "ring";
  ring.style.setProperty("--p", a.progress || 0);
  ring.innerHTML = `<span>${a.progress || 0}%</span>`;
  el.appendChild(ring);
  if (a.status === "paused") el.appendChild(rowButtons([["Tiếp tục", () => post(`/agents/${id}/resume`), "primary"]]));
  if (a.status === "waiting_permission") el.appendChild(rowButtons([
    ["Cho phép", () => answerPermission(id, true), "primary"],
    ["Từ chối", () => answerPermission(id, false), "danger"],
  ]));
  // fork once the agent has a session to branch from (not while just starting / paused)
  if (["waiting_input", "working", "error"].includes(a.status))
    el.appendChild(rowButtons([["⑂ Fork", () => forkAgent(id)]]));
  el.onclick = () => openPanel(id);
  return el;
}

// group visible agents into fork families (root + its forked descendants, >=2 members).
// A card whose parent isn't visible roots its own family; singletons fall through to status sections.
function buildFamilies(ids) {
  const vset = new Set(ids);
  const childrenOf = new Map();
  const roots = [];
  for (const id of ids) {
    const pid = (agents.get(id) || {}).parent_id;
    if (pid && vset.has(pid)) { if (!childrenOf.has(pid)) childrenOf.set(pid, []); childrenOf.get(pid).push(id); }
    else roots.push(id);
  }
  const families = [], inFamily = new Set();
  for (const root of roots) {
    const levels = [[root]], members = [root];
    let frontier = [root];
    while (frontier.length) {
      const next = [];
      for (const n of frontier) for (const c of childrenOf.get(n) || []) { next.push(c); members.push(c); }
      if (!next.length) break;
      levels.push(next); frontier = next;
    }
    if (members.length > 1) { families.push({ root, levels, childrenOf }); members.forEach((m) => inFamily.add(m)); }
  }
  return { families, singletons: ids.filter((id) => !inFamily.has(id)) };
}

const svgns = "http://www.w3.org/2000/svg";
let familyBoxes = [];

function familyBox(fam) {
  const famColor = COLORS[hashId(fam.root) % COLORS.length];
  const box = document.createElement("div"); box.className = "family"; box.style.setProperty("--fam", famColor);
  const count = fam.levels.reduce((n, l) => n + l.length, 0);
  const head = document.createElement("div"); head.className = "family-head";
  head.innerHTML = `👪 Gia đình <span style="opacity:.7">· ${count} thành viên (fork)</span>`;
  const tree = document.createElement("div"); tree.className = "family-tree";
  const svg = document.createElementNS(svgns, "svg"); svg.setAttribute("class", "family-threads");
  tree.appendChild(svg);
  const cardMap = new Map();
  for (const level of fam.levels) {
    const row = document.createElement("div"); row.className = "family-level";
    for (const id of level) { const c = card(id, agents.get(id)); cardMap.set(id, c); row.appendChild(c); }
    tree.appendChild(row);
  }
  box.append(head, tree);
  familyBoxes.push({ tree, svg, childrenOf: fam.childrenOf, cardMap });
  return box;
}

function drawThreads({ tree, svg, childrenOf, cardMap }) {
  const box = tree.getBoundingClientRect();
  if (!box.width) return;  // hidden tab: rects are 0, redraw when it shows
  svg.setAttribute("width", box.width); svg.setAttribute("height", box.height);
  while (svg.firstChild) svg.removeChild(svg.firstChild);
  for (const [pid, kids] of childrenOf) {
    const pEl = cardMap.get(pid); if (!pEl) continue;
    const pr = pEl.getBoundingClientRect();
    const px = pr.left + pr.width / 2 - box.left, py = pr.bottom - box.top;
    for (const kid of kids) {
      const kEl = cardMap.get(kid); if (!kEl) continue;
      const kr = kEl.getBoundingClientRect();
      const kx = kr.left + kr.width / 2 - box.left, ky = kr.top - box.top;
      const mid = (py + ky) / 2;
      const path = document.createElementNS(svgns, "path"); path.setAttribute("class", "thread");
      path.setAttribute("d", `M${px},${py} C${px},${mid} ${kx},${mid} ${kx},${ky}`);
      svg.appendChild(path);
    }
  }
}
function redrawThreads() { familyBoxes.forEach(drawThreads); }
window.addEventListener("resize", () => requestAnimationFrame(redrawThreads));

function renderRoster() {
  const root = $("roster");
  sortables.forEach((s) => s.destroy()); sortables = [];
  familyBoxes = [];
  root.textContent = "";
  const rosterIds = [...agents.keys()].filter((id) => !takenOver.has(id));  // taken-over sessions chat in the Session tab
  if (rosterIds.length === 0) {
    const empty = document.createElement("div"); empty.className = "sec-empty";
    empty.textContent = "Chưa có nhân viên nào. Bấm “+ Nhân viên mới” để giao việc.";
    root.appendChild(empty); renderTotal(); return;
  }
  const { families, singletons } = buildFamilies(rosterIds);
  families.forEach((fam) => root.appendChild(familyBox(fam)));  // fork families on top, as grouped boxes
  for (const sec of SECTIONS) {
    const ids = singletons.filter((id) => STATE_SECTION[agents.get(id).status] === sec.key).sort((a, b) => orderRank(a) - orderRank(b));
    if (ids.length === 0) continue;
    const section = document.createElement("div"); section.className = "section";
    const head = document.createElement("div"); head.className = "sec-head";
    head.innerHTML = `<span class="dot" style="background:${sec.color};box-shadow:0 0 9px ${sec.color}"></span>${sec.label}<span class="count">${ids.length}</span>`;
    const cards = document.createElement("div"); cards.className = "sec-cards";
    ids.forEach((id) => cards.appendChild(card(id, agents.get(id))));
    section.append(head, cards); root.appendChild(section);
    if (window.Sortable) sortables.push(new Sortable(cards, { animation: 200, easing: "cubic-bezier(.22,1,.36,1)", draggable: ".emp", ghostClass: "dragging", chosenClass: "chosen", group: "sec-" + sec.key, onEnd: saveOrder }));
  }
  renderTotal();
  requestAnimationFrame(redrawThreads);
}
function saveOrder() { userOrder = [...document.querySelectorAll(".emp")].map((el) => el.dataset.id); }

async function answerPermission(id, allow) {
  const r = await post(`/agents/${id}/permission`, { allow });
  if (r && r.ok) { pending.delete(id); updatePanel(id); renderRoster(); }
}

const autoAgents = new Set();  // agents in "Tự chạy" (auto-approve) mode
async function toggleAuto(id, b) {
  const on = !autoAgents.has(id);
  const r = await post(`/agents/${id}/auto`, { on }, [404]);
  if (!r || !r.ok) return;
  on ? autoAgents.add(id) : autoAgents.delete(id);
  b.classList.toggle("on", on);
  b.textContent = on ? "🤖 Tự chạy: Bật" : "🤖 Tự chạy: Tắt";
}

async function forkAgent(id) {
  const text = prompt("Hướng đi mới cho bản fork (gửi làm tin nhắn đầu cho con):");
  if (!text || !text.trim()) return;
  const r = await post(`/agents/${id}/fork`, { text: text.trim() }, [409]);
  if (r && r.status === 409) alert("Không fork được: " + (await r.text()));
}

// ---------- multiple chat panels ----------
function resizeGrips(root, onDone = saveLayout) {
  const grip = document.createElement("div"); grip.className = "cp-grip"; grip.title = "Kéo sang trái để nới rộng";
  grip.onmousedown = (e) => {
    e.preventDefault(); grip.classList.add("drag");
    const sx = e.clientX, sw = root.offsetWidth;
    const move = (ev) => { root.style.width = Math.max(300, Math.min(window.innerWidth * 0.95, sw + (sx - ev.clientX))) + "px"; };
    const up = () => { grip.classList.remove("drag"); document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up); onDone(); };
    document.addEventListener("mousemove", move); document.addEventListener("mouseup", up);
  };
  const corner = document.createElement("div"); corner.className = "cp-corner"; corner.title = "Kéo chỉnh cả rộng & cao cùng lúc";
  corner.onmousedown = (e) => {
    e.preventDefault(); corner.classList.add("drag");
    const sx = e.clientX, sy = e.clientY, sw = root.offsetWidth, sh = root.offsetHeight;
    const move = (ev) => {
      root.style.width = Math.max(300, Math.min(window.innerWidth * 0.95, sw + (sx - ev.clientX))) + "px";
      root.style.height = Math.max(300, Math.min(window.innerHeight * 0.92, sh + (ev.clientY - sy))) + "px";
    };
    const up = () => { corner.classList.remove("drag"); document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up); onDone(); };
    document.addEventListener("mousemove", move); document.addEventListener("mouseup", up);
  };
  return [grip, corner];
}

function buildPanel(id) {
  const p = personaFor(id);
  const root = document.createElement("div"); root.className = "chat-panel"; root.dataset.id = id;

  const head = document.createElement("div"); head.className = "cp-head";
  const who = document.createElement("div"); who.className = "who"; who.textContent = p.name;
  const sub = document.createElement("div"); sub.className = "sub";
  const nameWrap = document.createElement("div"); nameWrap.append(who, sub);
  const tools = document.createElement("div"); tools.className = "cp-tools";
  tools.append(btn("–", () => toggleMin(id)), btn("⤢", () => toggleMax(id)), btn("✕", () => closePanel(id)));
  head.append(avatarEl(id), nameWrap, tools);

  const transcript = document.createElement("div"); transcript.className = "transcript";
  const tlines = transcripts.get(id) || [];
  tlines.forEach((l) => appendLine(transcript, l));
  const lastLine = tlines[tlines.length - 1];
  if (lastLine && lastLine.cls === "md" && lastLine.open) {  // reopening mid-stream: keep writing into the last block
    const mds = transcript.querySelectorAll(".md");
    if (mds.length) liveMd.set(id, { el: mds[mds.length - 1] });
  }

  const perm = document.createElement("div"); perm.className = "perm";
  const permText = document.createElement("span");
  perm.append(permText, btn("Cho phép", () => answerPermission(id, true), "primary"), btn("Từ chối", () => answerPermission(id, false), "danger"));

  const chat = document.createElement("form"); chat.className = "chat";
  const input = document.createElement("input"); input.placeholder = "Nhắn cho nhân viên..."; input.autocomplete = "off";
  const send = document.createElement("button"); send.className = "primary"; send.textContent = "Gửi";
  const attach = document.createElement("button"); attach.type = "button"; attach.className = "attach"; attach.textContent = "📎"; attach.title = "Đính kèm file cho agent đọc";
  const fileInput = document.createElement("input"); fileInput.type = "file"; fileInput.hidden = true;
  attach.onclick = () => fileInput.click();
  fileInput.onchange = async () => {
    const f = fileInput.files[0]; if (!f) return;
    logLine(id, `\n📎 Đang tải lên ${f.name}…\n`, "tool");
    const fd = new FormData(); fd.append("file", f);
    try {
      const res = await fetch(`/agents/${id}/upload`, { method: "POST", body: fd });
      if (!res.ok) throw new Error(res.status);
      const j = await res.json();
      logLine(id, `📎 Đã đính kèm: ${j.path}\n`, "tool");
      await post(`/agents/${id}/message`, { text: `Tôi vừa đính kèm một file tại: ${j.path}\nHãy đọc nó nếu cần cho việc tiếp theo.` }, [409]);
    } catch (e) { logLine(id, `📎 Lỗi tải file: ${e}\n`, "tool"); }
    fileInput.value = "";
  };
  chat.append(input, attach, send, fileInput);
  chat.onsubmit = async (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    logLine(id, `\n> ${text}\n`, "tool");
    await post(`/agents/${id}/message`, { text }, [409]);
  };

  const prog = document.createElement("div"); prog.className = "cp-prog";
  const plabel = document.createElement("span"); plabel.textContent = "% hoàn thiện";
  const range = document.createElement("input"); range.type = "range"; range.min = 0; range.max = 100; range.step = 5; range.value = 0;
  const progVal = document.createElement("b"); progVal.textContent = "0%";
  prog.append(plabel, range, progVal);
  range.oninput = () => { progVal.textContent = range.value + "%"; };
  range.onchange = async () => {
    const pct = parseInt(range.value, 10);
    const a = agents.get(id); if (a) a.progress = pct;
    renderRoster();
    await post(`/agents/${id}/progress`, { progress: pct }, [404]);
  };

  const actions = document.createElement("div"); actions.className = "cp-actions";
  const resume = btn("Tiếp tục", () => post(`/agents/${id}/resume`)); resume.style.display = "none";
  const on0 = autoAgents.has(id);
  const autoBtn = btn(on0 ? "🤖 Tự chạy: Bật" : "🤖 Tự chạy: Tắt", () => toggleAuto(id, autoBtn), "autobtn");
  autoBtn.classList.toggle("on", on0); autoBtn.title = "Tự cho phép mọi thao tác — không hỏi nữa (dùng cho dự án không nhạy cảm)";
  actions.append(btn("Dừng", async () => { const r = await post(`/agents/${id}/stop`); if (r && r.ok) { forget(id); closePanel(id); renderRoster(); } }, "danger"), autoBtn, resume);

  const [grip, corner] = resizeGrips(root);
  root.append(head, transcript, perm, chat, prog, actions, grip, corner);
  $("panels").appendChild(root);
  panelEls.set(id, { root, transcript, sub, perm, permText, input, range, progVal, resume });
  updatePanel(id);
}

function openPanel(id) {
  if (panelEls.has(id)) { panelEls.get(id).root.scrollIntoView({ behavior: "smooth", block: "nearest" }); return; }
  openPanels.push(id);
  buildPanel(id);
  renderRoster(); updateChrome(); saveLayout();
}
function closePanel(id) {
  const panel = panelEls.get(id);
  if (panel) panel.root.remove();
  panelEls.delete(id);
  const i = openPanels.indexOf(id); if (i !== -1) openPanels.splice(i, 1);
  renderRoster(); updateChrome(); saveLayout();
}
function closeAll() { [...openPanels].forEach(closePanel); }
function toggleMin(id) { const p = panelEls.get(id); if (p) { p.root.classList.toggle("min"); saveLayout(); } }
function toggleMax(id) {
  const p = panelEls.get(id); if (!p) return;
  p.root.classList.remove("min");
  const wide = Math.min(900, Math.round(window.innerWidth * 0.6));
  p.root.style.width = (p.root.offsetWidth < wide - 20 ? wide : 420) + "px";
  saveLayout();
}
function updateChrome() { $("close-all").style.display = (mode === "agents" && openPanels.length) ? "" : "none"; }

function updatePanel(id) {
  const panel = panelEls.get(id); if (!panel) return;
  const a = agents.get(id);
  if (!a) { if (!panel.session) closePanel(id); return; }  // session panels aren't roster agents; don't auto-close
  if (panel.sub) panel.sub.textContent = a.task || "";
  if (panel.resume) panel.resume.style.display = a.status === "paused" ? "" : "none";
  const pd = pending.get(id);
  if (panel.perm) panel.perm.classList.toggle("show", !!pd && a.status === "waiting_permission");
  if (panel.permText) panel.permText.textContent = pd ? `Nhân viên xin chạy ${pd.tool}: ${JSON.stringify(pd.input)}` : "";
  if (panel.range && document.activeElement !== panel.range) { panel.range.value = a.progress || 0; panel.progVal.textContent = (a.progress || 0) + "%"; }
}

function pruneGone() {
  for (const pid of [...openPanels]) if (!agents.has(pid)) closePanel(pid); else updatePanel(pid);
  for (const id of [...transcripts.keys()]) if (!agents.has(id)) transcripts.delete(id);
  for (const id of [...pending.keys()]) if (!agents.has(id)) pending.delete(id);
}

function handle(ev) {
  const id = ev.agent_id;
  switch (ev.type) {
    case "snapshot":
      agents.clear();
      (ev.agents || []).forEach(upsert);
      pruneGone(); renderRoster();
      if (!layoutRestored) { layoutRestored = true; restoreLayout(); }
      break;
    case "agent_created":
      upsert({ agent_id: id, task: ev.task, status: "starting", cost_usd: 0, tokens: 0, turns: 0, work_seconds: 0, progress: 0, parent_id: ev.parent_id || null });
      renderRoster();
      break;
    case "status_change":
      upsert(ev.progress != null ? { agent_id: id, status: ev.status, progress: ev.progress } : { agent_id: id, status: ev.status });
      updatePanel(id); renderRoster();
      break;
    case "text_delta": streamAssistant(id, ev.text); break;
    case "tool_use":
      logLine(id, ev.name === "mcp__image__generate_image" ? "\n🖼 đang vẽ ảnh…\n" : `\n▶ chạy ${ev.name}\n`, "tool");
      break;
    case "error": logLine(id, `\n⚠️ Lỗi: ${ev.message}\n`, "tool"); updatePanel(id); renderRoster(); break;
    case "result":
      closeAssistant(id);
      upsert({ agent_id: id, status: "waiting_input" });
      updatePanel(id); renderRoster(); refresh();
      break;
    case "permission_request":
      closeAssistant(id);
      pending.set(id, { tool: ev.tool, input: ev.input });
      upsert({ agent_id: id, status: "waiting_permission" });
      updatePanel(id); renderRoster();
      break;
    case "team_step": addTeamBubble(ev); break;
    case "team_done":
      $("team-status").textContent =
        ev.reason === "finalized" ? `✓ Nhóm xong sau ${ev.turns} lượt.`
        : ev.reason === "error" ? `Lỗi nhóm: ${ev.error || "không rõ"}`
        : `Dừng: hết ${ev.turns} lượt (chưa chốt).`;
      teamBusy(false);
      break;
  }
}

// ---------- team mode ----------
function addTeamBubble(ev) {
  const convo = $("team-convo");
  const b = document.createElement("div");
  b.className = "tbubble" + (ev.action === "finalize" ? " final" : "");
  b.style.setProperty("--prov", PROVIDER_COLORS[ev.provider] || "#888");
  const head = document.createElement("div"); head.className = "thead";
  const who = `${ev.from_role} (${PROVIDER_LABEL[ev.provider] || ev.provider})`;
  head.textContent = ev.action === "finalize" ? `${who} · kết quả cuối` : who;
  if (ev.action !== "finalize" && ev.to_role) {
    const arr = document.createElement("span"); arr.className = "arrow";
    arr.textContent = `  → ${ev.to_role}`; head.appendChild(arr);
  }
  const msg = document.createElement("div"); msg.className = "tmsg";
  msg.textContent = ev.final_response || ev.message || "";
  b.appendChild(head); b.appendChild(msg);
  convo.appendChild(b);
  b.scrollIntoView({ behavior: "smooth", block: "end" });
  // show who is working next so the gap between slow lead turns doesn't look frozen
  if (ev.action !== "finalize" && ev.to_role) $("team-status").textContent = `⏳ ${ev.to_role} đang xử lý…`;
}

let teamBuilt = false;
async function buildTeamSetup() {
  if (teamBuilt) return;
  teamBuilt = true;
  let avail = { claude: true, gemini: true, codex: true };
  try { avail = await (await fetch("/providers")).json(); } catch (e) { /* offline */ }
  const mem = $("team-members"); mem.textContent = "";
  const lead = $("team-lead"); lead.textContent = "";
  for (const prov of PROVIDERS) {
    const lab = document.createElement("label");
    if (!avail[prov]) lab.className = "off";
    const cb = document.createElement("input");
    cb.type = "checkbox"; cb.value = prov; cb.checked = !!avail[prov]; cb.disabled = !avail[prov];
    cb.dataset.role = ROLE_FOR[prov] || prov;
    cb.onchange = syncLeadOptions;
    const sw = document.createElement("span"); sw.className = "swatch"; sw.style.background = PROVIDER_COLORS[prov];
    lab.appendChild(cb); lab.appendChild(sw);
    lab.appendChild(document.createTextNode(` ${PROVIDER_LABEL[prov]}${avail[prov] ? "" : " (chưa cài CLI)"}`));
    mem.appendChild(lab);
  }
  const notReady = { ok: false, label: "chưa cài CLI" };
  const ready = { ok: true, label: "đã cài — bấm kiểm tra" };
  renderProvStatus({
    claude: { ok: true, label: "đã cài" },
    gemini: avail.gemini ? ready : notReady,
    codex: avail.codex ? ready : notReady,
  });
  syncLeadOptions();
}
function renderProvStatus(status) {
  const box = $("team-provstatus"); box.textContent = "";
  for (const prov of PROVIDERS) {
    const s = status[prov]; if (!s) continue;
    const chip = document.createElement("span"); chip.className = "chip " + (s.ok ? "ok" : "bad");
    const sw = document.createElement("span"); sw.className = "swatch"; sw.style.background = PROVIDER_COLORS[prov];
    chip.appendChild(sw);
    chip.appendChild(document.createTextNode(`${PROVIDER_LABEL[prov]}: ${s.label}`));
    box.appendChild(chip);
  }
}
async function checkProviders() {
  const btn = $("team-check"); btn.disabled = true; const old = btn.textContent; btn.textContent = "⏳ Đang kiểm tra…";
  try {
    const r = await fetch("/providers/check");
    if (r.ok) renderProvStatus(await r.json());
  } catch (e) { /* offline */ }
  btn.disabled = false; btn.textContent = old;
}
function syncLeadOptions() {
  const lead = $("team-lead"); const prev = lead.value; lead.textContent = "";
  checkedMembers().forEach(({ role }) => {
    const o = document.createElement("option"); o.value = role; o.textContent = role; lead.appendChild(o);
  });
  if ([...lead.options].some((o) => o.value === prev)) lead.value = prev;
}
function checkedMembers() {
  return [...document.querySelectorAll("#team-members input:checked")]
    .map((cb) => ({ role: cb.dataset.role, provider: cb.value }));
}
function teamBusy(on) { $("team-go").disabled = on; $("team-auto").disabled = on; }
function teamMaxTurns() { return Math.max(1, Math.min(12, parseInt($("team-maxturns").value, 10) || 5)); }
async function runTeam(url, body, startMsg) {
  $("team-convo").textContent = ""; teamBusy(true);
  $("team-status").textContent = startMsg;
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!r.ok) { $("team-status").textContent = "Lỗi: " + (await r.text()); teamBusy(false); }
  } catch (e) { $("team-status").textContent = "Không gọi được server."; teamBusy(false); }
}
async function submitTeam() {
  const chosen = checkedMembers();
  const task = $("team-task").value.trim();
  if (!task) { $("team-status").textContent = "Nhập việc trước đã."; return; }
  if (chosen.length < 1) { $("team-status").textContent = "Chọn ít nhất 1 thành viên."; return; }
  const members = {}; chosen.forEach((m) => (members[m.role] = m.provider));
  const lead = $("team-lead").value || chosen[0].role;
  await runTeam("/team", { task, members, lead, max_turns: teamMaxTurns() }, "Nhóm đang trao đổi…");
}
async function submitTeamAuto() {
  const task = $("team-task").value.trim();
  if (!task) { $("team-status").textContent = "Nhập việc trước đã."; return; }
  await runTeam("/team/auto", { task, max_turns: teamMaxTurns() }, "Đang tự chọn đội & giao việc…");
}

async function refresh() {
  try {
    const res = await fetch("/agents");
    if (!res.ok) return;
    const list = await res.json();
    const ids = new Set(list.map((a) => a.agent_id));
    // taken-over sessions are intentionally absent from /agents — don't forget them
    for (const id of [...agents.keys()]) if (!ids.has(id) && !takenOver.has(id)) forget(id);
    list.forEach(upsert);
    pruneGone(); renderRoster();
    if (!layoutRestored) { layoutRestored = true; restoreLayout(); }
  } catch (e) { /* server unreachable; WS reconnect will resync */ }
}

function connect() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws`);
  ws.onmessage = (m) => { try { handle(JSON.parse(m.data)); } catch (e) { console.error(e); } };
  ws.onclose = () => setTimeout(connect, 2000);
}

// ---------- layout persistence ----------
function saveLayout() {
  try {
    const panels = openPanels.map((id) => { const p = panelEls.get(id); return { id, width: p ? p.root.style.width : "", height: p ? p.root.style.height : "", min: p ? p.root.classList.contains("min") : false }; });
    localStorage.setItem(LS_LAYOUT, JSON.stringify({ panels }));
  } catch (e) { /* storage blocked */ }
}
function restoreLayout() {
  let saved;
  try { saved = JSON.parse(localStorage.getItem(LS_LAYOUT) || "{}"); } catch (e) { return; }
  for (const it of (saved && saved.panels) || []) {
    if (!agents.has(it.id) || panelEls.has(it.id)) continue;
    openPanel(it.id);
    const p = panelEls.get(it.id);
    if (p) { if (it.width) p.root.style.width = it.width; if (it.height) p.root.style.height = it.height; if (it.min) p.root.classList.add("min"); }
  }
}

// ---------- animated ASCII background (self-pacing, pauses when off/hidden) ----------
const BG_GLYPHS = "01·+*/\\=~^v<>".split("");
let asciiBg = null;
function startAsciiBg() {
  const cv = $("bg-ascii"); if (!cv || !cv.getContext) return null;
  const ctx = cv.getContext("2d");
  let W = 0, H = 0, parts = [], raf = null, colors = ["#3e7d52", "#2a8ca0", "#c2742a"];
  function readColors() {
    const cs = getComputedStyle(document.documentElement);
    const pick = (n, d) => cs.getPropertyValue(n).trim() || d;
    colors = [pick("--accent", "#3e7d52"), pick("--accent2", "#2a8ca0"), pick("--working", "#c2742a")];
  }
  function spawn(atBottom) {
    return { x: Math.random() * W, y: atBottom ? H + 14 : Math.random() * H,
      vx: (Math.random() - 0.5) * 0.12, vy: -(0.08 + Math.random() * 0.22),
      ch: BG_GLYPHS[(Math.random() * BG_GLYPHS.length) | 0], size: 11 + Math.random() * 9,
      c: colors[(Math.random() * colors.length) | 0], amax: 0.06 + Math.random() * 0.14, tw: Math.random() * 6.28 };
  }
  function resize() {
    W = cv.width = window.innerWidth; H = cv.height = window.innerHeight;
    const n = Math.min(220, Math.round(W * H * 7e-5));  // ponytail: cap 220 glyphs, plenty sparse
    parts = Array.from({ length: n }, () => spawn(false));
  }
  function frame() {
    ctx.clearRect(0, 0, W, H);
    for (const p of parts) {
      p.x += p.vx; p.y += p.vy; p.tw += 0.02;
      if (p.y < -14) Object.assign(p, spawn(true));
      ctx.globalAlpha = p.amax * (0.55 + 0.45 * Math.sin(p.tw));
      ctx.fillStyle = p.c; ctx.font = p.size + "px ui-monospace, monospace";
      ctx.fillText(p.ch, p.x, p.y);
    }
    ctx.globalAlpha = 1; raf = requestAnimationFrame(frame);
  }
  const running = () => document.body.dataset.bg === "on" && document.body.dataset.anim !== "off" && !document.hidden;
  function refresh() {
    const prev = colors.join();
    readColors();  // only reshuffle glyph colors when the theme palette actually changed
    if (colors.join() !== prev) for (const p of parts) p.c = colors[(Math.random() * colors.length) | 0];
    if (running()) { if (!raf) raf = requestAnimationFrame(frame); }
    else if (raf) { cancelAnimationFrame(raf); raf = null; ctx.clearRect(0, 0, W, H); }
  }
  window.addEventListener("resize", () => { resize(); refresh(); });
  document.addEventListener("visibilitychange", refresh);
  resize();
  return { refresh };
}

// ---------- display settings ----------
function applySettings(s) {
  document.body.dataset.size = s.size || "md";
  document.body.dataset.anim = s.anim || "on";
  document.documentElement.dataset.theme = s.theme || "dark";  // :root[data-theme] drives the light palette
  document.body.dataset.bg = s.bg || "off";
  if (asciiBg) asciiBg.refresh();
  const tb = $("theme-btn"); if (tb) tb.textContent = (s.theme === "light") ? "☀" : "🌙";
  document.querySelectorAll("#settings .seg").forEach((seg) => {
    const key = seg.dataset.key;
    seg.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.val === s[key]));
  });
}
function loadSettings() {
  let s = { size: "md", anim: "on", theme: "dark", bg: "off" };
  try { Object.assign(s, JSON.parse(localStorage.getItem(LS_SETTINGS) || "{}")); } catch (e) { }
  return s;
}
function saveSettings(s) { try { localStorage.setItem(LS_SETTINGS, JSON.stringify(s)); } catch (e) { } }
function wireSettings() {
  asciiBg = startAsciiBg();
  const s = loadSettings(); applySettings(s);
  $("theme-btn").onclick = () => { s.theme = s.theme === "light" ? "dark" : "light"; saveSettings(s); applySettings(s); };
  $("settings-btn").onclick = (e) => { e.stopPropagation(); const opening = $("settings").hidden; $("settings").hidden = !opening; if (opening) loadProfiles(); };
  document.addEventListener("click", (e) => { if (!$("settings").hidden && !$("settings").contains(e.target) && e.target !== $("settings-btn")) $("settings").hidden = true; });
  $("settings").querySelectorAll(".seg button").forEach((b) => {
    b.onclick = () => { const key = b.parentElement.dataset.key; s[key] = b.dataset.val; try { localStorage.setItem(LS_SETTINGS, JSON.stringify(s)); } catch (e) { } applySettings(s); };
  });
  $("prof-add-btn").onclick = addProfile;
  $("prof-name").onkeydown = (e) => { if (e.key === "Enter") addProfile(); };
}

// ---------- multi-account profiles ----------
const PROF_PROVIDERS = ["claude", "codex", "gemini"];
async function loadProfiles() {
  try { renderProfiles(await (await fetch("/profiles")).json()); } catch (e) { /* offline */ }
}
function renderProfiles(data) {
  const list = $("prof-list"); if (!list) return;
  list.textContent = "";
  const names = ["default", ...Object.keys(data.profiles || {}).sort()];
  for (const name of names) {
    const active = data.active === name;
    const st = (data.status && data.status[name]) || {};
    const row = document.createElement("div");
    row.className = "prof-row" + (active ? " on" : "");
    const nm = document.createElement("span"); nm.className = "pname";
    nm.textContent = name + (active ? " ✓" : "");
    row.appendChild(nm);
    const dots = document.createElement("span"); dots.className = "prof-dots";
    for (const p of PROF_PROVIDERS) {
      const d = document.createElement("span");
      d.className = "prof-dot" + (st[p] ? " ok" : "");
      d.title = `${p}: ${st[p] ? "đã đăng nhập" : "chưa đăng nhập"}`;
      dots.appendChild(d);
    }
    row.appendChild(dots);
    const hintBtn = document.createElement("button"); hintBtn.className = "pbtn"; hintBtn.textContent = "Cách đăng nhập";
    hintBtn.onclick = (e) => { e.stopPropagation(); showLoginHint(name); };
    row.appendChild(hintBtn);
    if (name !== "default" && !active) {
      const del = document.createElement("button"); del.className = "pbtn"; del.textContent = "Xóa";
      del.onclick = async (e) => {
        e.stopPropagation();
        if (!confirm(`Xóa profile "${name}"? (thư mục đăng nhập vẫn giữ lại)`)) return;
        const r = await fetch(`/profiles/${name}`, { method: "DELETE" });
        if (r.ok) renderProfiles(await r.json()); else alert("Lỗi: " + (await r.text()));
      };
      row.appendChild(del);
    }
    if (!active) row.onclick = async () => { const r = await post(`/profiles/${name}/activate`); if (r && r.ok) renderProfiles(await r.json()); };
    list.appendChild(row);
  }
}
async function showLoginHint(name) {
  const box = $("prof-hint"); if (!box) return;
  try {
    const h = await (await fetch(`/profiles/${name}/login-hint`)).json();
    box.textContent = `Anh tự chạy trong PowerShell để đăng nhập "${name}" (em không nhập hộ):\n`
      + PROF_PROVIDERS.map((p) => `# ${p}\n${h[p]}`).join("\n");
    box.hidden = false;
  } catch (e) { box.textContent = "Không lấy được hướng dẫn."; box.hidden = false; }
}
async function addProfile() {
  const name = $("prof-name").value.trim();
  if (!name) return;
  const r = await post("/profiles", { name }, [400]);
  if (!r) return;
  if (r.status === 400) { alert("Tên không hợp lệ (chỉ a-z 0-9 - _) hoặc đã tồn tại."); return; }
  $("prof-name").value = "";
  renderProfiles(await r.json());
}

// ---------- new-agent modal ----------
function openModal() { $("modal-task").value = ""; $("modal-cwd").value = ""; $("modal-model").value = ""; $("modal").classList.add("show"); $("modal-task").focus(); }
function closeModal() { $("modal").classList.remove("show"); }
async function submitModal() {
  const task = $("modal-task").value.trim();
  if (!task) { $("modal-task").focus(); return; }
  const model = $("modal-model").value || null;  // "" -> default model
  const cwd = $("modal-cwd").value.trim() || null;  // "" -> server cwd
  const res = await post("/agents", { task, model, cwd }, [409, 400]);
  if (!res) return;
  if (res.status === 409) { alert("Đã đủ số nhân viên tối đa (3). Hãy dừng bớt một người."); return; }
  if (res.status === 400) { alert("Thư mục không tồn tại: " + cwd); return; }
  closeModal();
}
$("new-agent").onclick = openModal;
$("modal-cancel").onclick = closeModal;
$("modal-ok").onclick = submitModal;
$("modal").onclick = (e) => { if (e.target === $("modal")) closeModal(); };
$("modal-task").onkeydown = (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submitModal(); };
$("close-all").onclick = closeAll;

// reorder panels by dragging their header
if (window.Sortable) {
  new Sortable($("panels"), {
    animation: 150, draggable: ".chat-panel", handle: ".cp-head", filter: ".cp-tools button",
    onEnd: () => { openPanels.length = 0; document.querySelectorAll("#panels .chat-panel").forEach((p) => openPanels.push(p.dataset.id)); saveLayout(); },
  });
}

setInterval(() => {
  let any = false; agents.forEach((a, id) => { if (workStart.has(id)) any = true; });
  if (!any) return;
  renderTotal();
  document.querySelectorAll("#roster .emp").forEach((el) => { const a = agents.get(el.dataset.id); const tk = el.querySelector(".tok"); if (a && tk) tk.textContent = cardTok(a, el.dataset.id); });
}, 1000);

// ---------- real-session monitor (read-only) ----------
let mode = "agents";
let sessions = [];
let sessPollTimer = null;
const SESS_STATUS = { working: "working", waiting: "waiting_input", idle: "paused" };
const SESS_LABEL = { working: "đang làm", waiting: "tới lượt bạn", idle: "nghỉ" };

function agoText(sec) {
  const m = Math.round(Date.now() / 1000 / 60 - sec / 60);
  if (m < 1) return "vừa xong";
  if (m < 60) return m + " phút trước";
  const h = Math.floor(m / 60);
  return h < 24 ? h + " giờ trước" : Math.floor(h / 24) + " ngày trước";
}

function sessRank(id) { const i = sessOrder.indexOf(id); return i === -1 ? 1e9 : i; }
function saveSessOrder() { sessOrder = [...$("sessions").querySelectorAll(".emp")].map((el) => el.dataset.id); }

function renderSessions() {
  const root = $("sessions");
  sessSortables.forEach((s) => s.destroy()); sessSortables = [];
  root.textContent = "";
  if (!sessions.length) {
    const e = document.createElement("div"); e.className = "sec-empty";
    e.textContent = "Không có session Claude Code hoạt động trong 48h.";
    root.appendChild(e); return;
  }
  for (const sec of SECTIONS) {
    const list = sessions.filter((s) => STATE_SECTION[SESS_STATUS[s.status]] === sec.key)
      .sort((a, b) => sessRank(a.session_id) - sessRank(b.session_id));
    if (!list.length) continue;
    const section = document.createElement("div"); section.className = "section";
    const head = document.createElement("div"); head.className = "sec-head";
    head.innerHTML = `<span class="dot" style="background:${sec.color};box-shadow:0 0 9px ${sec.color}"></span>${sec.label}<span class="count">${list.length}</span>`;
    const cards = document.createElement("div"); cards.className = "sec-cards";
    for (const s of list) {
      const agst = SESS_STATUS[s.status];
      const el = document.createElement("div"); el.className = "emp"; el.dataset.st = agst; el.dataset.id = s.session_id;
      el.style.setProperty("--emp", statusColor(agst));
      el.appendChild(avatarEl(s.session_id));
      const name = document.createElement("div"); name.className = "name"; name.textContent = s.title;
      const pill = document.createElement("span"); pill.className = "pill p-" + agst; pill.textContent = SESS_LABEL[s.status];
      const sub2 = document.createElement("div"); sub2.className = "sub2"; sub2.textContent = s.project;
      const tk = document.createElement("div"); tk.className = "tok"; tk.textContent = agoText(s.last_activity);
      el.append(name, pill, sub2, tk);
      el.onclick = () => openSessionPanel(s);
      cards.appendChild(el);
    }
    section.append(head, cards); root.appendChild(section);
    if (window.Sortable) sessSortables.push(new Sortable(cards, { animation: 200, easing: "cubic-bezier(.22,1,.36,1)", draggable: ".emp", ghostClass: "dragging", chosenClass: "chosen", group: "sess-" + sec.key, onEnd: saveSessOrder }));
  }
}

async function pollSessions() {
  try {
    const res = await fetch("/sessions");
    if (res.ok) { sessions = await res.json(); if (mode === "sessions") renderSessions(); }
  } catch (e) { /* ignore */ }
}

async function openSessionPanel(s) {
  const sid = s.session_id;
  const existing = document.querySelector(`.session-panel[data-id="${sid}"]`);
  if (existing) { existing.scrollIntoView({ behavior: "smooth", block: "nearest" }); return; }
  const working = s.status === "working";  // can't take over a live session: two writers would corrupt the .jsonl
  const root = document.createElement("div"); root.className = "chat-panel session-panel"; root.dataset.id = sid;
  root.style.setProperty("--emp", statusColor(SESS_STATUS[s.status] || "paused"));
  const head = document.createElement("div"); head.className = "cp-head";
  const who = document.createElement("div"); who.className = "who"; who.textContent = s.title;
  const sub = document.createElement("div"); sub.className = "sub"; sub.textContent = s.project;
  const nameWrap = document.createElement("div"); nameWrap.append(who, sub);
  const tools = document.createElement("div"); tools.className = "cp-tools";
  const closeSession = async () => {
    if (takenOver.has(sid)) { await post(`/agents/${sid}/stop`); takenOver.delete(sid); forget(sid); renderRoster(); }
    panelEls.delete(sid); root.remove();
  };
  tools.append(btn("–", () => root.classList.toggle("min")), btn("✕", closeSession));
  head.append(avatarEl(sid), nameWrap, tools);

  const note = document.createElement("div"); note.className = "readonly-note";
  note.textContent = working
    ? "📖 Phiên đang chạy — chờ nó dừng rồi mới nhắn tiếp được."
    : "⚠️ Nhắn vào đây = tiếp quản phiên thật (nối tiếp lịch sử). Đừng gõ ở cửa sổ gốc nữa để khỏi phân nhánh.";

  const transcript = document.createElement("div"); transcript.className = "transcript"; transcript.textContent = "Đang tải…";
  const perm = document.createElement("div"); perm.className = "perm";
  const permText = document.createElement("span");
  perm.append(permText, btn("Cho phép", () => answerPermission(sid, true), "primary"), btn("Từ chối", () => answerPermission(sid, false), "danger"));

  // register so live events (reply, permission) for this session_id route into this panel.
  // session:true + no `sub` -> updatePanel won't overwrite the project subtitle or auto-close this panel
  panelEls.set(sid, { root, transcript, perm, permText, session: true });

  const parts = [head, note, transcript, perm];
  if (!working) {
    const chat = document.createElement("form"); chat.className = "chat";
    const input = document.createElement("input"); input.placeholder = "Tiếp quản & nhắn…"; input.autocomplete = "off";
    const send = document.createElement("button"); send.className = "primary"; send.textContent = "Gửi";
    chat.append(input, send);
    chat.onsubmit = async (e) => {
      e.preventDefault();
      const text = input.value.trim(); if (!text) return;
      input.value = "";
      logLine(sid, `\n> ${text}\n`, "tool");
      if (!takenOver.has(sid)) {  // first message resumes the real session
        takenOver.add(sid);
        const r = await post(`/sessions/${sid}/takeover`, { text }, [409, 404]);
        if (!r || !r.ok) { takenOver.delete(sid); logLine(sid, `\n⚠️ Chưa tiếp quản được (phiên có thể đang chạy).\n`, "tool"); }
      } else {
        await post(`/agents/${sid}/message`, { text }, [409]);
      }
    };
    panelEls.get(sid).input = input;
    parts.push(chat);
  }

  const [grip, corner] = resizeGrips(root, () => {});
  parts.push(grip, corner);
  root.append(...parts);
  $("panels").appendChild(root);

  try {
    const j = await (await fetch(`/sessions/${sid}/transcript`)).json();
    transcript.textContent = "";
    if (!j.events.length) appendLine(transcript, { cls: "", text: "(trống)" });
    else for (const e of j.events) {
      if (e.role === "user") appendLine(transcript, { cls: "u", text: "\n🧑 " + e.text + "\n" });
      else if (e.role === "tool") appendLine(transcript, { cls: "tool", text: e.text + "\n" });
      else { appendLine(transcript, { cls: "", text: "\n🤖 " }); appendMd(transcript, e.text); }  // assistant -> markdown
    }
    (transcripts.get(sid) || []).forEach((l) => appendLine(transcript, l));  // re-show any live lines that arrived during load
  } catch (e) { transcript.textContent = "Lỗi tải transcript."; }
}

function switchTab(m) {
  mode = m;
  $("tab-agents").classList.toggle("on", m === "agents");
  $("tab-sessions").classList.toggle("on", m === "sessions");
  $("tab-team").classList.toggle("on", m === "team");
  $("roster").style.display = m === "agents" ? "flex" : "none";
  $("sessions").style.display = m === "sessions" ? "flex" : "none";
  $("team").style.display = m === "team" ? "flex" : "none";
  $("new-agent").style.display = m === "agents" ? "" : "none";
  document.querySelectorAll("#panels .chat-panel").forEach((p) => {
    const isSess = p.classList.contains("session-panel");
    p.style.display = (m !== "team" && isSess === (m === "sessions")) ? "" : "none";
  });
  if (m === "sessions") { pollSessions(); if (!sessPollTimer) sessPollTimer = setInterval(pollSessions, 5000); }
  else if (sessPollTimer) { clearInterval(sessPollTimer); sessPollTimer = null; }
  if (m === "team") buildTeamSetup();
  if (m === "agents") requestAnimationFrame(redrawThreads);  // rects are valid only once the roster is visible
  updateChrome();
}
$("tab-agents").onclick = () => switchTab("agents");
$("tab-sessions").onclick = () => switchTab("sessions");
$("tab-team").onclick = () => switchTab("team");
$("team-go").onclick = submitTeam;
$("team-auto").onclick = submitTeamAuto;
$("team-check").onclick = checkProviders;

wireSettings();
switchTab("agents");
refresh();
connect();
