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
const SECTIONS = [
  { key: "needs", label: "Cần bạn", color: "var(--waiting)", states: ["waiting_input", "waiting_permission"] },
  { key: "work", label: "Đang làm", color: "var(--working)", states: ["working", "starting"] },
  { key: "err", label: "Lỗi", color: "var(--err)", states: ["error"] },
  { key: "idle", label: "Nghỉ", color: "var(--idle)", states: ["paused"] },
];
const STATE_SECTION = {};
SECTIONS.forEach((s) => s.states.forEach((st) => (STATE_SECTION[st] = s.key)));

const agents = new Map();      // id -> {agent_id, task, status, cost_usd, tokens, turns, work_seconds, progress}
const transcripts = new Map(); // id -> [{cls, text}]
const pending = new Map();     // id -> {tool, input} awaiting permission
const openPanels = [];         // ids with an open chat panel (display order)
const panelEls = new Map();    // id -> {root, transcript, sub, perm, permText, input, range, progVal, resume}
let userOrder = [];
let sortables = [];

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

async function post(url, body, quietStatuses = []) {
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    if (!r.ok && !quietStatuses.includes(r.status)) alert("Lỗi: " + r.status + " " + (await r.text()));
    return r;
  } catch (e) { alert("Lỗi mạng: " + e); }
}

function appendLine(box, line) {
  if (!box) return;
  const span = document.createElement("span");
  if (line.cls) span.className = line.cls;
  span.textContent = line.text;
  box.appendChild(span);
  box.scrollTop = box.scrollHeight;
}
function logLine(id, text, cls) {
  if (!transcripts.has(id)) transcripts.set(id, []);
  transcripts.get(id).push({ cls: cls || "", text });
  const panel = panelEls.get(id);
  if (panel) appendLine(panel.transcript, { cls: cls || "", text });
}

function upsert(a) {
  const prev = agents.get(a.agent_id) || { status: "starting", cost_usd: 0, tokens: 0, turns: 0, work_seconds: 0, progress: 0 };
  agents.set(a.agent_id, Object.assign(prev, a));
}

function renderTotal() {
  let tok = 0, turns = 0, work = 0, psum = 0;
  agents.forEach((a) => { tok += a.tokens || 0; turns += a.turns || 0; work += a.work_seconds || 0; psum += a.progress || 0; });
  const avg = agents.size ? Math.round(psum / agents.size) : 0;
  $("tokens").innerHTML = "Tổng: <b>" + fmtTok(tok) + "</b> tokens";
  $("stats").innerHTML = `✅ <b>${turns}</b> task · ⏱ <b>${fmtTime(work)}</b> làm việc · 📦 <b>${avg}%</b> hoàn thiện`;
}

function rowButtons(specs) {
  const wrap = document.createElement("div");
  wrap.className = "row";
  for (const [label, onclick, cls] of specs) {
    const b = document.createElement("button");
    b.textContent = label;
    if (cls) b.className = cls;
    b.onclick = (e) => { e.stopPropagation(); onclick(); };
    wrap.appendChild(b);
  }
  return wrap;
}

function card(id, a) {
  const p = personaFor(id);
  const el = document.createElement("div");
  el.className = "emp" + (openPanels.includes(id) ? " open" : "");
  el.dataset.st = a.status;
  el.dataset.id = id;
  el.style.setProperty("--emp", p.color);
  el.appendChild(avatarEl(id));

  const name = document.createElement("div"); name.className = "name"; name.textContent = p.name;
  const pill = document.createElement("span"); pill.className = "pill p-" + a.status; pill.textContent = STATUS_LABEL[a.status] || a.status;
  const task = document.createElement("div"); task.className = "task"; task.textContent = a.task || "";
  const tok = document.createElement("div"); tok.className = "tok";
  tok.textContent = fmtTok(a.tokens) + " tok · " + (a.turns || 0) + " task · " + fmtTime(a.work_seconds);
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
  el.onclick = () => openPanel(id);
  return el;
}

function renderRoster() {
  const root = $("roster");
  sortables.forEach((s) => s.destroy());
  sortables = [];
  root.textContent = "";
  if (agents.size === 0) {
    const empty = document.createElement("div"); empty.className = "sec-empty";
    empty.textContent = "Chưa có nhân viên nào. Bấm “+ Nhân viên mới” để giao việc.";
    root.appendChild(empty);
    renderTotal();
    return;
  }
  for (const sec of SECTIONS) {
    const ids = [...agents.keys()]
      .filter((id) => STATE_SECTION[agents.get(id).status] === sec.key)
      .sort((a, b) => orderRank(a) - orderRank(b));
    if (ids.length === 0) continue;
    const section = document.createElement("div"); section.className = "section";
    const head = document.createElement("div"); head.className = "sec-head";
    head.innerHTML = `<span class="dot" style="background:${sec.color};box-shadow:0 0 9px ${sec.color}"></span>${sec.label}<span class="count">${ids.length}</span>`;
    const cards = document.createElement("div"); cards.className = "sec-cards";
    ids.forEach((id) => cards.appendChild(card(id, agents.get(id))));
    section.append(head, cards);
    root.appendChild(section);
    if (window.Sortable) {
      sortables.push(new Sortable(cards, { animation: 150, draggable: ".emp", ghostClass: "dragging", group: "sec-" + sec.key, onEnd: saveOrder }));
    }
  }
  renderTotal();
}
function saveOrder() { userOrder = [...document.querySelectorAll(".emp")].map((el) => el.dataset.id); }

async function answerPermission(id, allow) {
  const r = await post(`/agents/${id}/permission`, { allow });
  if (r && r.ok) { pending.delete(id); updatePanel(id); renderRoster(); }
}

// ---- multiple chat panels ----
function buildPanel(id) {
  const p = personaFor(id);
  const root = document.createElement("div"); root.className = "chat-panel"; root.dataset.id = id;

  const head = document.createElement("div"); head.className = "cp-head";
  const who = document.createElement("div"); who.className = "who"; who.textContent = p.name;
  const sub = document.createElement("div"); sub.className = "sub";
  const nameWrap = document.createElement("div"); nameWrap.append(who, sub);
  const close = document.createElement("button"); close.className = "cp-close"; close.textContent = "✕";
  close.onclick = () => closePanel(id);
  head.append(avatarEl(id), nameWrap, close);

  const transcript = document.createElement("div"); transcript.className = "transcript";
  (transcripts.get(id) || []).forEach((l) => appendLine(transcript, l));

  const perm = document.createElement("div"); perm.className = "perm";
  const permText = document.createElement("span");
  const allow = document.createElement("button"); allow.className = "primary"; allow.textContent = "Cho phép"; allow.onclick = () => answerPermission(id, true);
  const deny = document.createElement("button"); deny.className = "danger"; deny.textContent = "Từ chối"; deny.onclick = () => answerPermission(id, false);
  perm.append(permText, allow, deny);

  const chat = document.createElement("form"); chat.className = "chat";
  const input = document.createElement("input"); input.placeholder = "Nhắn cho nhân viên..."; input.autocomplete = "off";
  const send = document.createElement("button"); send.className = "primary"; send.textContent = "Gửi";
  chat.append(input, send);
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
    const a = agents.get(id);
    if (a) a.progress = pct;
    renderRoster();
    await post(`/agents/${id}/progress`, { progress: pct }, [404]);
  };

  const actions = document.createElement("div"); actions.className = "cp-actions";
  const stop = document.createElement("button"); stop.className = "danger"; stop.textContent = "Dừng";
  stop.onclick = async () => { const r = await post(`/agents/${id}/stop`); if (r && r.ok) { agents.delete(id); pending.delete(id); closePanel(id); renderRoster(); } };
  const resume = document.createElement("button"); resume.textContent = "Tiếp tục"; resume.style.display = "none";
  resume.onclick = () => post(`/agents/${id}/resume`);
  actions.append(stop, resume);

  const grip = document.createElement("div"); grip.className = "cp-grip"; grip.title = "Kéo sang trái để nới rộng";
  grip.onmousedown = (e) => {
    e.preventDefault();
    grip.classList.add("drag");
    const startX = e.clientX, startW = root.offsetWidth;
    const move = (ev) => { root.style.width = Math.max(300, Math.min(window.innerWidth * 0.95, startW + (startX - ev.clientX))) + "px"; };
    const up = () => { grip.classList.remove("drag"); document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up); };
    document.addEventListener("mousemove", move);
    document.addEventListener("mouseup", up);
  };

  root.append(head, transcript, perm, chat, prog, actions, grip);
  $("panels").appendChild(root);
  panelEls.set(id, { root, transcript, sub, perm, permText, input, range, progVal, resume });
  updatePanel(id);
}

function openPanel(id) {
  if (panelEls.has(id)) { panelEls.get(id).root.scrollIntoView({ behavior: "smooth", block: "nearest" }); return; }
  openPanels.push(id);
  buildPanel(id);
  renderRoster();
}

function closePanel(id) {
  const panel = panelEls.get(id);
  if (panel) panel.root.remove();
  panelEls.delete(id);
  const i = openPanels.indexOf(id);
  if (i !== -1) openPanels.splice(i, 1);
  renderRoster();
}

function updatePanel(id) {
  const panel = panelEls.get(id);
  if (!panel) return;
  const a = agents.get(id);
  if (!a) { closePanel(id); return; }
  panel.sub.textContent = a.task || "";
  panel.resume.style.display = a.status === "paused" ? "" : "none";
  const pd = pending.get(id);
  panel.perm.classList.toggle("show", !!pd && a.status === "waiting_permission");
  panel.permText.textContent = pd ? `Nhân viên xin chạy ${pd.tool}: ${JSON.stringify(pd.input)}` : "";
  if (document.activeElement !== panel.range) { panel.range.value = a.progress || 0; panel.progVal.textContent = (a.progress || 0) + "%"; }
}

function handle(ev) {
  const id = ev.agent_id;
  switch (ev.type) {
    case "snapshot":
      agents.clear();
      (ev.agents || []).forEach(upsert);
      for (const pid of [...openPanels]) { if (!agents.has(pid)) closePanel(pid); else updatePanel(pid); }
      renderRoster();
      break;
    case "agent_created":
      upsert({ agent_id: id, task: ev.task, status: "starting", cost_usd: 0, tokens: 0, turns: 0, work_seconds: 0, progress: 0 });
      renderRoster();
      break;
    case "status_change":
      upsert({ agent_id: id, status: ev.status });
      updatePanel(id);
      renderRoster();
      break;
    case "text_delta":
      logLine(id, ev.text);
      break;
    case "tool_use":
      logLine(id, `\n▶ chạy ${ev.name}\n`, "tool");
      break;
    case "result":
      upsert({ agent_id: id, status: "waiting_input" });
      updatePanel(id);
      renderRoster();
      refresh();
      break;
    case "permission_request":
      pending.set(id, { tool: ev.tool, input: ev.input });
      upsert({ agent_id: id, status: "waiting_permission" });
      updatePanel(id);
      renderRoster();
      break;
  }
}

async function refresh() {
  try {
    const res = await fetch("/agents");
    if (!res.ok) return;
    const list = await res.json();
    const ids = new Set(list.map((a) => a.agent_id));
    for (const id of [...agents.keys()]) if (!ids.has(id)) agents.delete(id);
    list.forEach(upsert);
    for (const pid of [...openPanels]) { if (!agents.has(pid)) closePanel(pid); else updatePanel(pid); }
    renderRoster();
  } catch (e) { /* server unreachable; WS reconnect will resync */ }
}

function connect() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws`);
  ws.onmessage = (m) => { try { handle(JSON.parse(m.data)); } catch (e) { console.error(e); } };
  ws.onclose = () => setTimeout(connect, 2000);
}

// --- new-agent modal ---
function openModal() { $("modal-task").value = ""; $("modal").classList.add("show"); $("modal-task").focus(); }
function closeModal() { $("modal").classList.remove("show"); }
async function submitModal() {
  const task = $("modal-task").value.trim();
  if (!task) { $("modal-task").focus(); return; }
  const res = await post("/agents", { task }, [409]);
  if (!res) return;
  if (res.status === 409) { alert("Đã đủ số nhân viên tối đa (3). Hãy dừng bớt một người."); return; }
  closeModal();
}
$("new-agent").onclick = openModal;
$("modal-cancel").onclick = closeModal;
$("modal-ok").onclick = submitModal;
$("modal").onclick = (e) => { if (e.target === $("modal")) closeModal(); };
$("modal-task").onkeydown = (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submitModal(); };

refresh();
connect();
