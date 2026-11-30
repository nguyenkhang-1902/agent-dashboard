"use strict";

const COST_WARN = 1.0; // mirrors the server's COST_WARN default; visual only

const agents = new Map(); // id -> {agent_id, task, status, cost_usd}
const transcripts = new Map(); // id -> [{cls, text}]
const pending = new Map(); // id -> {tool, input} awaiting permission
let selected = null;

const $ = (id) => document.getElementById(id);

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

function renderBoard() {
  const board = $("board");
  board.textContent = "";
  agents.forEach((a, id) => {
    const card = document.createElement("div");
    card.className = "card" + (id === selected ? " selected" : "");
    const task = document.createElement("div");
    task.className = "task";
    task.textContent = a.task || id;
    const meta = document.createElement("div");
    meta.className = "meta";
    const badge = document.createElement("span");
    badge.className = "badge st-" + a.status;
    badge.textContent = a.status;
    const cost = document.createElement("span");
    cost.textContent = "$" + (a.cost_usd || 0).toFixed(4);
    meta.append(badge, cost);
    card.append(task, meta);
    if (a.status === "paused") card.append(button("Resume", () => post(`/agents/${id}/resume`)));
    if (a.status === "waiting_permission") card.append(permButtons(id));
    card.onclick = () => openDetail(id);
    board.appendChild(card);
  });
  renderTotal();
  renderDetailControls();
}

function button(label, onclick, cls) {
  const wrap = document.createElement("div");
  wrap.className = "actions";
  const b = document.createElement("button");
  b.textContent = label;
  if (cls) b.className = cls;
  b.onclick = (e) => { e.stopPropagation(); onclick(); };
  wrap.appendChild(b);
  return wrap;
}

function permButtons(id) {
  const wrap = document.createElement("div");
  wrap.className = "actions";
  for (const [label, allow, cls] of [["Allow", true, "primary"], ["Deny", false, "danger"]]) {
    const b = document.createElement("button");
    b.textContent = label;
    b.className = cls;
    b.onclick = (e) => { e.stopPropagation(); answerPermission(id, allow); };
    wrap.appendChild(b);
  }
  return wrap;
}

async function answerPermission(id, allow) {
  const r = await post(`/agents/${id}/permission`, { allow });
  if (r && r.ok) {
    pending.delete(id);
    renderDetailControls();
  }
}

function openDetail(id) {
  selected = id;
  const a = agents.get(id);
  $("detail").classList.add("open");
  $("detail-title").textContent = a ? a.task : id;
  $("transcript").textContent = "";
  (transcripts.get(id) || []).forEach(appendLine);
  renderBoard();
}

function renderDetailControls() {
  const a = agents.get(selected);
  if (!a) { $("detail").classList.remove("open"); return; }
  $("resume").style.display = a.status === "paused" ? "" : "none";
  const p = pending.get(selected);
  $("perm").classList.toggle("show", !!p && a.status === "waiting_permission");
  $("perm-text").textContent = p ? `Cho phép ${p.tool}? ${JSON.stringify(p.input)}` : "";
}

function handle(ev) {
  const id = ev.agent_id;
  switch (ev.type) {
    case "snapshot":
      agents.clear();
      (ev.agents || []).forEach(upsert);
      if (selected && !agents.has(selected)) {
        selected = null;
        $("detail").classList.remove("open");
      }
      renderBoard();
      break;
    case "agent_created":
      upsert({ agent_id: id, task: ev.task, status: "starting", cost_usd: 0 });
      renderBoard();
      break;
    case "status_change":
      upsert({ agent_id: id, status: ev.status });
      renderBoard();
      break;
    case "text_delta":
      logLine(id, ev.text);
      break;
    case "tool_use":
      logLine(id, `\n▶ running ${ev.name}\n`, "tool");
      break;
    case "result":
      upsert({ agent_id: id, status: "waiting_input" });
      renderBoard();
      refresh();
      break;
    case "permission_request":
      pending.set(id, { tool: ev.tool, input: ev.input });
      upsert({ agent_id: id, status: "waiting_permission" });
      renderBoard();
      break;
  }
}

async function refresh() {
  try {
    const res = await fetch("/agents");
    if (!res.ok) return;
    (await res.json()).forEach(upsert);
    renderBoard();
  } catch (e) { /* server unreachable; WS reconnect will resync */ }
}

function connect() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws`);
  ws.onmessage = (m) => { try { handle(JSON.parse(m.data)); } catch (e) { console.error(e); } };
  ws.onclose = () => setTimeout(connect, 2000);
}

$("new-agent").onclick = async () => {
  const task = prompt("Giao việc gì cho nhân viên mới?");
  if (!task) return;
  const res = await post("/agents", { task }, [409]);
  if (!res) return;
  if (res.status === 409) alert("Đã đủ số agent tối đa (đủ 3 agent). Hãy dừng bớt một agent.");
};

$("chat").onsubmit = async (e) => {
  e.preventDefault();
  const input = $("chat-input");
  const text = input.value.trim();
  if (!text || !selected) return;
  input.value = "";
  logLine(selected, `\n> ${text}\n`, "tool");
  await post(`/agents/${selected}/message`, { text });
};
$("stop").onclick = () => selected && post(`/agents/${selected}/stop`);
$("resume").onclick = () => selected && post(`/agents/${selected}/resume`);
$("allow").onclick = () => selected && answerPermission(selected, true);
$("deny").onclick = () => selected && answerPermission(selected, false);
$("close").onclick = () => { selected = null; $("detail").classList.remove("open"); renderBoard(); };

refresh();
connect();
