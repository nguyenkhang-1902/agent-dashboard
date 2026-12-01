"use strict";
// Agent Dashboard — VSCode extension.
// Spawns the Python server (python -m agent_dashboard) and embeds the existing
// web dashboard in a webview iframe. The dashboard itself handles creating and
// driving agents, so running agents/sub-sessions works inside VSCode unchanged.

const vscode = require("vscode");
const cp = require("child_process");
const http = require("http");

let server = null; // spawned child process (null if reusing an already-running one or not started)
let panel = null;  // the webview panel

function cfg() {
  const c = vscode.workspace.getConfiguration("agentDashboard");
  const ws = vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders[0];
  return {
    python: c.get("python") || "python",
    cwd: c.get("cwd") || (ws && ws.uri.fsPath) || process.env.HOME || process.env.USERPROFILE || ".",
    port: c.get("port") || 8787,
  };
}

function ping(port) {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port, path: "/agents", timeout: 800 }, (res) => {
      res.resume();
      resolve(true);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => { req.destroy(); resolve(false); });
  });
}

async function waitForServer(port, tries = 40) {
  for (let i = 0; i < tries; i++) {
    if (await ping(port)) return true;
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}

async function ensureServer(out) {
  const { python, cwd, port } = cfg();
  if (await ping(port)) {           // already up (ours from a previous open, or user-started) -> reuse
    out.appendLine(`Dùng lại server đang chạy ở cổng ${port}.`);
    return port;
  }
  out.appendLine(`Khởi động: ${python} -m agent_dashboard  (cwd=${cwd}, port=${port})`);
  const env = Object.assign({}, process.env, { PORT: String(port) });
  // No ANTHROPIC_API_KEY in env -> the bundled claude binary uses the subscription login.
  server = cp.spawn(python, ["-m", "agent_dashboard"], { cwd, env });
  server.stdout.on("data", (d) => out.append(d.toString()));
  server.stderr.on("data", (d) => out.append(d.toString()));
  server.on("exit", (code) => { out.appendLine(`Server thoát (code ${code}).`); server = null; });
  if (!(await waitForServer(port))) {
    out.show();
    throw new Error(`Server không phản hồi trên cổng ${port}. Kiểm tra Python & "pip install -e ." trong repo agent-dashboard.`);
  }
  return port;
}

async function openDashboard(out) {
  const port = await ensureServer(out);
  if (panel) { panel.reveal(); return; }

  const ext = await vscode.env.asExternalUri(vscode.Uri.parse(`http://127.0.0.1:${port}`));
  const src = ext.toString();
  const origin = `${ext.scheme}://${ext.authority}`;

  panel = vscode.window.createWebviewPanel(
    "agentDashboard", "Agent Dashboard", vscode.ViewColumn.Active,
    { enableScripts: true, retainContextWhenHidden: true }
  );
  panel.webview.html = `<!DOCTYPE html><html><head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; frame-src ${origin}; style-src 'unsafe-inline';">
<style>html,body{margin:0;padding:0;height:100%;background:#0f1420}iframe{border:0;width:100%;height:100vh;display:block}</style>
</head><body><iframe src="${src}"></iframe></body></html>`;

  // Closing the panel does NOT kill the server: agents keep running server-side
  // (the backend is the source of truth). Reopen reattaches. Use the Stop command to kill it.
  panel.onDidDispose(() => { panel = null; });
}

function activate(context) {
  const out = vscode.window.createOutputChannel("Agent Dashboard");
  context.subscriptions.push(out);

  context.subscriptions.push(
    vscode.commands.registerCommand("agentDashboard.open", async () => {
      try {
        await openDashboard(out);
      } catch (e) {
        vscode.window.showErrorMessage("Agent Dashboard: " + (e && e.message ? e.message : e));
        out.show();
      }
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("agentDashboard.stop", () => {
      if (server) { server.kill(); server = null; }
      if (panel) { panel.dispose(); panel = null; }
      vscode.window.showInformationMessage("Đã dừng server Agent Dashboard.");
    })
  );
}

function deactivate() {
  if (server) server.kill(); // avoid leaving an orphan server when VSCode closes
}

module.exports = { activate, deactivate };
