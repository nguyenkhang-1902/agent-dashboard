"use strict";

const COST_WARN = 1.0; // mirrors the server's COST_WARN default; visual only

const AVATAR_STYLE = "adventurer"; // DiceBear style; swap freely (bottts, personas, fun-emoji...)
const NAMES = [
  "Margot", "Leo", "Mai", "Hùng", "Lan", "Minh", "Sophie", "Khoa",
  "Trang", "Nam", "Elena", "Dũng", "Linh", "Bảo", "Chi", "Phúc",
  "Anna", "Tuấn", "Hà", "Quân", "Yến", "Long", "Thảo", "Kiên",
];
const STATUS_LABEL = {
  starting: "đang vào việc", working: "đang làm", waiting_input: "tới lượt bạn",
  waiting_permission: "xin phép", paused: "tạm dừng", error: "lỗi",
};

const agents = new Map(); // id -> {agent_id, task, status, cost_usd}
const transcripts = new Map(); // id -> [{cls, text}]
const pending = new Map(); // id -> {tool, input} awaiting permission
let selected = null;

const $ = (id) => document.getElementById(id);

function hashId(id) {
  let h = 0;
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
  return h;
}
function personaFor(id) {
  return {
    name: NAMES[hashId(id) % NAMES.length],
    avatar: `https://api.dicebear.com/9.x/${AVATAR_STYLE}/svg?seed=${encodeURIComponent(id)}`,
  };
}
// returns a filled .ava element; img with an initials fallback if offline
function avatarEl(id, cls) {
  const p = personaFor(id);
  const wrap = document.createElement("div");
  wrap.className = "ava" + (cls ? " " + cls : "");
  wrap.textContent = p.name[0]; // fallback glyph behind the image
  const img = document.createElement("img");
  img.alt = p.name;
  img.src = p.avatar;
  img.onerror = () => img.remove(); // keep the initial if the CDN is unreachable
  wrap.appendChild(img);
  return wrap;
}

async function post(url, body, quietStatuses = []) {
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    if (!r.ok && !quietStatuses.includes(r.status)) alert("Lỗi: " + r.status + " " + (await r.text()));
    return r;
  } catch (e) {
    alert("Lỗi mạng: " + e);
  }
}

function logLine(id, text, cls) {
  if (!transcripts.has(id)) transcripts.set(id, []);
  transcripts.get(id).push({ cls: cls || "", text });
  if (id === selected) appendLine({ cls: cls || "", text });
}

function appendLine(line) {
  const box = $("transcript");
  if (!box) return;
  const span = document.createElement("span");
  if (line.cls) span.className = line.cls;
  span.textContent = line.text;
  box.appendChild(span);
  box.scrollTop = box.scrollHeight;
}

function upsert(a) {
  const prev = agents.get(a.agent_id) || { status: "starting", cost_usd: 0 };
  agents.set(a.agent_id, Object.assign(prev, a));
}

function renderTotal() {
  let total = 0;
  agents.forEach((a) => (total += a.cost_usd || 0));
  const el = $("cost");
  const over = total > COST_WARN;
  el.textContent = "Tổng: $" + total.toFixed(4) + (over ? " ⚠ vượt ngưỡng" : "");
  el.classList.toggle("warn", over);
}

function renderRoster() {
  const board = $("roster");
  board.textContent = "";
  if (agents.size === 0) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent = "Chưa có nhân viên nào. Bấm “+ Nhân viên mới” để giao việc.";
    board.appendChild(empty);
  }
  agents.forEach((a, id) => {
    const p = personaFor(id);
    const card = document.createElement("div");
    card.className = "emp" + (id === selected ? " selected" : "");
    card.dataset.st = a.status;

    card.appendChild(avatarEl(id));

    const name = document.createElement("div");
    name.className = "name";
    name.textContent = p.name;

    const pill = document.createElement("span");
    pill.className = "pill p-" + a.status;
    pill.textContent = STATUS_LABEL[a.status] || a.status;

    const task = document.createElement("div");
    task.className = "task";
    task.textContent = a.task || "";

    const cost = document.createElement("div");
    cost.className = "cost";
    cost.textContent = "$" + (a.cost_usd || 0).toFixed(4);

    card.append(name, pill, task, cost);

    if (a.status === "paused") card.appendChild(rowButtons([["Tiếp tục", () => post(`/agents/${id}/resume`), "primary"]]));
    if (a.status === "waiting_permission") card.appendChild(rowButtons([
      ["Cho phép", () => answerPermission(id, true), "primary"],
      ["Từ chối", () => answerPermission(id, false), "danger"],
    ]));

    card.onclick = () => openDetail(id);
    board.appendChild(card);
  });
  renderTotal();
  renderPanelControls();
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

async function answerPermission(id, allow) {
  const r = await post(`/agents/${id}/permission`, { allow });
  if (r && r.ok) {
    pending.delete(id);
    renderPanelControls();
  }
}

function openDetail(id) {
  selected = id;
  const a = agents.get(id);
  const p = personaFor(id);
  $("chat-ph").style.display = "none";
  const head = $("cp-head");
  head.style.display = "flex";
  head.firstElementChild.replaceWith(avatarEl(id)); // refresh avatar slot
  $("cp-who").textContent = p.name;
  $("cp-sub").textContent = a ? (a.task || "") : "";
  const t = $("transcript");
  t.style.display = "block";
  t.textContent = "";
  (transcripts.get(id) || []).forEach(appendLine);
  $("chat").style.display = "flex";
  $("cp-actions").style.display = "flex";
  renderRoster();
}

function closePanel() {
  selected = null;
  $("chat-ph").style.display = "";
  for (const el of ["cp-head", "transcript", "chat", "cp-actions", "perm"]) $(el).style.display = "none";
  $("perm").classList.remove("show");
}

function renderPanelControls() {
  const a = agents.get(selected);
  if (!a) { if (selected !== null) closePanel(); return; }
  $("resume").style.display = a.status === "paused" ? "" : "none";
  const p = pending.get(selected);
  $("perm").classList.toggle("show", !!p && a.status === "waiting_permission");
  $("perm-text").textContent = p ? `Nhân viên xin chạy ${p.tool}: ${JSON.stringify(p.input)}` : "";
}

function handle(ev) {
  const id = ev.agent_id;
  switch (ev.type) {
    case "snapshot":
      agents.clear();
      (ev.agents || []).forEach(upsert);
      if (selected && !agents.has(selected)) closePanel();
      renderRoster();
      break;
    case "agent_created":
      upsert({ agent_id: id, task: ev.task, status: "starting", cost_usd: 0 });
      renderRoster();
      break;
    case "status_change":
      upsert({ agent_id: id, status: ev.status });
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
      renderRoster();
      refresh();
      break;
    case "permission_request":
      pending.set(id, { tool: ev.tool, input: ev.input });
      upsert({ agent_id: id, status: "waiting_permission" });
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
    for (const id of [...agents.keys()]) if (!ids.has(id)) agents.delete(id); // prune vanished/stopped
    list.forEach(upsert);
    if (selected && !agents.has(selected)) closePanel();
    renderRoster();
  } catch (e) { /* server unreachable; WS reconnect will resync */ }
}

function connect() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws`);
  ws.onmessage = (m) => { try { handle(JSON.parse(m.data)); } catch (e) { console.error(e); } };
  ws.onclose = () => setTimeout(connect, 2000);
}

// --- new-agent modal (replaces prompt(), which breaks in embedded browsers) ---
function openModal() {
  $("modal-task").value = "";
  $("modal-ava").textContent = "?";
  $("modal-name").textContent = "Tên & ảnh sẽ gán tự động khi tạo";
  $("modal").classList.add("show");
  $("modal-task").focus();
}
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

$("chat").onsubmit = async (e) => {
  e.preventDefault();
  const input = $("chat-input");
  const text = input.value.trim();
  if (!text || !selected) return;
  input.value = "";
  logLine(selected, `\n> ${text}\n`, "tool");
  await post(`/agents/${selected}/message`, { text }, [409]);
};
$("stop").onclick = async () => {
  if (!selected) return;
  const id = selected;
  const r = await post(`/agents/${id}/stop`);
  if (r && r.ok) { agents.delete(id); pending.delete(id); closePanel(); renderRoster(); }
};
$("resume").onclick = () => selected && post(`/agents/${selected}/resume`);
$("allow").onclick = () => selected && answerPermission(selected, true);
$("deny").onclick = () => selected && answerPermission(selected, false);
$("close").onclick = closePanel;

refresh();
connect();
