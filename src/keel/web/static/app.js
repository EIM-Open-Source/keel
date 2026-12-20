// Keel UI — no framework, no build step.
"use strict";

const state = { skills: [], info: {}, dirty: false, setup: null };
// Inside the Mac app's window (WKWebView) downloads and new tabs don't work, so we route around them.
const inAppWindow = new URLSearchParams(location.search).get("shell") === "app";
const $ = (sel, el = document) => el.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ---------------------------------------------------------------- API
async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: opts.body ? { "Content-Type": "application/json" } : {},
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((data.error || `Request failed (${res.status})`) + (data.log_id ? ` — details in Logs (#${data.log_id})` : ""));
  return data;
}

function toast(msg, isError = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = isError ? "error" : "";
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), isError ? 6000 : 2500);
}

// ---------------------------------------------------------------- markdown (small, safe subset)
function inline(s) {
  return esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
}

function markdown(src) {
  const lines = src.replace(/\r/g, "").split("\n");
  let html = "", i = 0;
  const isTableSep = (l) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l);
  const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
  while (i < lines.length) {
    const line = lines[i];
    if (/^```/.test(line)) {
      const buf = [];
      i++;
      while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      html += `<pre><code>${esc(buf.join("\n"))}</code></pre>`;
    } else if (/^#{1,6}\s/.test(line)) {
      const level = line.match(/^#+/)[0].length;
      html += `<h${level}>${inline(line.slice(level).trim())}</h${level}>`;
      i++;
    } else if (line.includes("|") && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const head = cells(line);
      i += 2;
      let rows = "";
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        rows += "<tr>" + cells(lines[i++]).map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>";
      }
      html += `<table><thead><tr>${head.map((h) => `<th>${inline(h)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>`;
    } else if (/^\s*([-*]|\d+\.)\s/.test(line)) {
      const ordered = /^\s*\d+\./.test(line);
      let items = "";
      while (i < lines.length && /^\s*([-*]|\d+\.)\s/.test(lines[i])) {
        let item = lines[i++].replace(/^\s*([-*]|\d+\.)\s/, "");
        while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*]|\d+\.)\s/.test(lines[i])) item += " " + lines[i++].trim();
        items += `<li>${inline(item)}</li>`;
      }
      html += ordered ? `<ol>${items}</ol>` : `<ul>${items}</ul>`;
    } else if (/^>\s?/.test(line)) {
      const buf = [];
      while (i < lines.length && /^>\s?/.test(lines[i])) buf.push(lines[i++].replace(/^>\s?/, ""));
      html += `<blockquote>${inline(buf.join(" "))}</blockquote>`;
    } else if (!line.trim()) {
      i++;
    } else {
      const buf = [];
      while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|```|>|\s*([-*]|\d+\.)\s)/.test(lines[i])) buf.push(lines[i++]);
      html += `<p>${inline(buf.join(" "))}</p>`;
    }
  }
  return html;
}

function splitFrontmatter(text) {
  const m = text.match(/^---\n([\s\S]*?)\n---\n?([\s\S]*)$/);
  return m ? { front: m[1], body: m[2] } : { front: "", body: text };
}

function renderFrontmatter(front) {
  if (!front) return "";
  // Show top-level keys; nested blocks (like agent:) shown as their raw text.
  const rows = [];
  let key = null, val = [];
  for (const line of front.split("\n")) {
    const m = line.match(/^([A-Za-z_][\w-]*):\s?(.*)$/);
    if (m) {
      if (key) rows.push([key, val.join("\n")]);
      key = m[1]; val = m[2] ? [m[2]] : [];
    } else if (key) val.push(line.trim());
  }
  if (key) rows.push([key, val.join("\n")]);
  return `<dl class="frontmatter">${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v.replace(/^- /gm, "• "))}</dd>`).join("")}</dl>`;
}

// ---------------------------------------------------------------- data
async function loadSkills() {
  const data = await api("/api/skills");
  state.skills = data.skills;
  state.info = data;
  renderSidebar();
}

const orchestrator = () => state.skills.find((s) => s.name === "business-orchestrator");
const agents = () => state.skills.filter((s) => s.is_agent);
const others = () => state.skills.filter((s) => !s.is_agent && s.name !== "business-orchestrator");

function renderSidebar() {
  const link = (s) => `<li><a href="#/skill/${s.name}" data-skill="${s.name}">${esc(s.title)}<small>${s.is_agent ? `${s.stages.length} stages` : "skill"}${s.error ? " · ⚠ error" : ""}</small></a></li>`;
  const o = orchestrator();
  $("#side-top").innerHTML = o ? link(o) : "";
  const local = agents().filter((a) => a.source === "local");
  const fromPacks = agents().filter((a) => a.source !== "local");
  $("#side-agents").innerHTML = local.map(link).join("");
  const bySource = {};
  for (const a of fromPacks) (bySource[a.source] ??= []).push(a);
  $("#side-packs").innerHTML = Object.entries(bySource).map(([src, list]) =>
    `<div class="side-label">${(state.ext?.extensions || []).some((e) => e.name === src) ? "" : "Pack: "}${esc(src)}</div><ul>${list.map(link).join("")}</ul>`).join("")
    + `<ul><li><a href="#/packs" data-nav="packs" class="side-packs-link">⊕ Packs<small>agents and tools from other repos</small></a></li></ul>`;
  $("#side-other").innerHTML = others().map(link).join("");
  $("#side-other-label").hidden = others().length === 0;
}

function highlightNav(route, skill) {
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === route));
  document.querySelectorAll("[data-skill]").forEach((a) => a.classList.toggle("active", a.dataset.skill === skill));
}

// ---------------------------------------------------------------- views
function viewOverview() {
  highlightNav("overview");
  const o = orchestrator();
  const agentCard = (a) => `
    <div><div class="stem"></div>
      <div class="card agent" onclick="location.hash='#/skill/${a.name}'">
        <h3>${esc(a.title)} ${a.error ? '<span class="badge err">error</span>' : ""}</h3>
        <p>${esc(a.description)}</p>
        <div class="chips">${a.stages.map((s, i) => `<span class="chip">${i + 1}. ${esc(s.name)}</span>`).join("")}</div>
      </div></div>`;
  $("#main").innerHTML = `
    <h1>Your agents</h1>
    <p class="muted">Each agent is a Claude skill: a <code>SKILL.md</code> plus one markdown file per stage. The top-level orchestrator picks the right specialist for a request.</p>
    <div class="org">
      ${o ? `<div class="card top" onclick="location.hash='#/skill/${o.name}'"><span class="badge">top level</span><h3 style="margin-top:6px">${esc(o.title)}</h3><p>${esc(o.description)}</p></div><div class="stem"></div><div class="rail"></div>` : ""}
      <div class="agents">
        ${agents().map(agentCard).join("")}
        <div><div class="stem"></div><div class="card new" onclick="openNewAgent()">+ New agent</div></div>
      </div>
    </div>
    ${others().length ? `<h2>Other skills</h2><div class="agents org" style="display:grid">${others().map((s) => `<div class="card" onclick="location.hash='#/skill/${s.name}'"><h3>${esc(s.name)}</h3><p>${esc(s.description)}</p></div>`).join("")}</div>` : ""}`;
}

async function viewSkill(name, file) {
  const skill = state.skills.find((s) => s.name === name);
  if (!skill) return ($("#main").innerHTML = `<div class="empty">No skill named ${esc(name)}.</div>`);
  highlightNav("overview", name);
  const current = file || skill.file;
  const stageCards = skill.stages.map((s, i) => `
      <div class="arrow">→</div>
      <div class="stage ${s.file === current ? "active" : ""}" onclick="location.hash='#/skill/${name}/${encodeURIComponent(s.file)}'">
        <div class="num">${i + 1}</div><div class="name">${esc(s.name)}</div><div class="t">${esc(s.title.split("—").pop().trim())}</div>
      </div>`).join("");
  $("#main").innerHTML = `
    <div style="display:flex;align-items:center;gap:10px"><h1>${esc(skill.title)}</h1>
      <span class="badge">${skill.is_agent ? "agent" : name === "business-orchestrator" ? "top level" : "skill"}</span></div>
    <p class="muted" style="max-width:820px">${esc(skill.description)}</p>
    ${skill.error ? `<p class="badge err" style="display:inline-block;padding:6px 10px">⚠ ${esc(skill.error)}</p>` : ""}
    ${skill.is_agent || name === "business-orchestrator" ? guideCard(skill) : ""}
    <div class="toolbar">
      ${skill.is_agent ? `<button class="btn" onclick="openNewStage('${name}')">+ Add stage</button>` : ""}
      ${dlLink(name, "⬇ Download skill (.zip)", "btn")}
      <a class="btn" href="#/desktop">How to use in Claude Desktop</a>
    </div>
    ${skill.is_agent ? `<h2>Workflow</h2><div class="pipeline">
      <div class="stage skillmd ${skill.file === current ? "active" : ""}" onclick="location.hash='#/skill/${name}'">
        <div class="num">★</div><div class="name">SKILL.md</div><div class="t">Role, principles, workflow</div></div>
      ${stageCards}</div>` : ""}
    <div id="doc"></div>`;
  await openDoc(current);
}

async function openDoc(path, mode = "preview") {
  const { content } = await api(`/api/skill-file?path=${encodeURIComponent(path)}`);
  state.doc = { path, original: content, content };
  state.dirty = false;
  renderDoc(mode);
}

function renderDoc(mode) {
  const d = state.doc;
  state.mode = mode;
  const { front, body } = splitFrontmatter(d.content);
  $("#doc").innerHTML = `
    <div class="doc">
      <div class="doc-head">
        <span class="path">${d.path.startsWith("@") ? `packs/${esc(d.path.slice(1).replace("/", "/skills/"))}` : `skills/${esc(d.path)}`}</span>
        ${state.dirty ? '<span class="dirty-dot" title="Unsaved changes"></span>' : ""}
        <div class="seg"><button class="${mode === "preview" ? "on" : ""}" data-mode="preview">Preview</button><button class="${mode === "edit" ? "on" : ""}" data-mode="edit">Edit</button></div>
        <button class="btn small" id="revert-btn" ${state.dirty ? "" : "disabled"}>Revert</button>
        <button class="btn small primary" id="save-btn" ${state.dirty ? "" : "disabled"}>Save</button>
      </div>
      ${mode === "edit"
        ? `<textarea class="editor" spellcheck="false">${esc(d.content)}</textarea>`
        : `<div class="doc-body">${renderFrontmatter(front)}<div class="md">${markdown(body)}</div></div>`}
    </div>`;
  $("#doc").querySelectorAll("[data-mode]").forEach((b) => (b.onclick = () => renderDoc(b.dataset.mode)));
  $("#save-btn").onclick = saveDoc;
  $("#revert-btn").onclick = () => { d.content = d.original; state.dirty = false; renderDoc(mode); };
  const ta = $("textarea.editor");
  if (ta) {
    ta.oninput = () => {
      d.content = ta.value;
      const was = state.dirty;
      state.dirty = d.content !== d.original;
      if (was !== state.dirty) { $("#save-btn").disabled = !state.dirty; $("#revert-btn").disabled = !state.dirty; }
    };
    ta.onkeydown = (e) => {
      if (e.key === "Tab") { e.preventDefault(); ta.setRangeText("  ", ta.selectionStart, ta.selectionEnd, "end"); ta.oninput(); }
    };
    ta.focus();
  }
}

async function saveDoc() {
  const d = state.doc;
  try {
    await api("/api/skill-file", { method: "PUT", body: { path: d.path, content: d.content } });
    d.original = d.content;
    state.dirty = false;
    toast("Saved ✓");
    await loadSkills();
    const name = d.path.split("/")[0];
    const mode = state.mode;
    await viewSkill(name, d.path);
    renderDoc(mode);
  } catch (e) {
    toast(e.message, true);
  }
}

const STATUS_LABEL = { approved: "approved", draft: "waiting for review", revising: "being revised", pending: "not started" };

async function viewRuns(runId) {
  highlightNav("runs");
  const { runs, backend } = await api("/api/runs");
  if (!runs.length) {
    $("#main").innerHTML = `<h1>Runs</h1><div class="empty" style="margin-top:16px">No runs yet.<br><br>
      In Claude Desktop, pick an agent from the <strong>+</strong> menu under <em>keel</em> (see <a href="#/desktop">setup</a>),
      or in a terminal run <code>make blog BRIEF="..."</code>.<br>Runs appear here as soon as the first stage is saved.</div>`;
    return;
  }
  runId = Number(runId) || runs[0].run_id;
  $("#main").innerHTML = `<div style="display:flex;align-items:baseline;gap:12px"><h1>Runs</h1><span class="badge">${esc(backend)}</span>
    <button class="btn small" style="margin-left:auto" onclick="route()">↻ Refresh</button></div>
    <div class="runs"><div>${runs.map((r) => {
      const skill = state.skills.find((s) => s.name === r.agent);
      return `<a class="run run-link ${r.run_id === runId ? "active" : ""}" href="#/runs/${r.run_id}">
        <h4>${esc(r.title)}</h4>
        <div class="muted" style="font-size:12.5px">#${r.run_id} · ${esc(r.agent)} · via ${esc(r.source)}</div>
        <div class="progress"><span style="width:${Math.round((100 * r.approved_stages.length) / (skill?.stages.length || 1))}%"></span></div>
        <div class="muted" style="font-size:12px">${r.status === "completed" ? "✓ completed" : `${r.approved_stages.length}/${skill?.stages.length ?? "?"} stages approved`} · ${esc(r.updated_at.slice(0, 16).replace("T", " "))}</div>
      </a>`;
    }).join("")}</div><div id="run-detail"></div></div>`;
  await showRun(runId);
}

async function showRun(runId, openName) {
  const run = await api(`/api/runs/${runId}`);
  const docs = Object.fromEntries(run.documents.map((d) => [d.name, d]));
  const stageRows = run.stages.map((s, i) => {
    const doc = docs[s.output];
    return `<div class="stage-row ${s.status}">
      <span class="num">${s.status === "approved" ? "✓" : i + 1}</span>
      <span class="name">${esc(s.name)}</span>
      <span class="st">${STATUS_LABEL[s.status] || esc(s.status)}</span>
      ${doc ? `<a data-doc="${esc(s.output)}">open${doc.versions > 1 ? ` · ${doc.versions} versions` : ""}</a>` : ""}
    </div>`;
  }).join("");
  const stageOutputs = new Set(run.stages.map((s) => s.output));
  const extra = run.documents.filter((d) => !stageOutputs.has(d.name));
  $("#run-detail").innerHTML = `
    <div class="doc"><div class="doc-body">
      <h2 style="margin-top:0">${esc(run.title)}</h2>
      <p class="muted" style="margin-top:-6px">Run #${run.run_id} · ${esc(run.agent)} · ${esc(run.status)}${run.next_stage ? ` · next: <strong>${esc(run.next_stage.stage)}</strong>` : ""}</p>
      <div class="stage-list">${stageRows}</div>
      ${extra.length ? `<div class="muted" style="margin-top:10px;font-size:13px">Other documents: ${extra.map((d) => `<a data-doc="${esc(d.name)}">${esc(d.name)}</a>`).join(" · ")}</div>` : ""}
      <p class="small" style="margin:10px 0 0"><a href="#/logs?run_id=${run.run_id}&level=debug">Everything logged for this run →</a></p>
      <details style="margin-top:12px"><summary class="muted">Activity (${run.events.length})</summary>
        <ul class="activity">${run.events.map((e) => `<li><span class="muted">${esc(e.created_at.slice(0, 16).replace("T", " "))}</span> ${esc(e.kind.replace("_", " "))} ${esc(e.detail)}</li>`).join("")}</ul></details>
    </div></div>
    <div id="run-doc" style="margin-top:14px"></div>`;
  $("#run-detail").querySelectorAll("[data-doc]").forEach((a) => (a.onclick = () => openRunDoc(run, a.dataset.doc)));
  const first = openName || run.next_stage?.stage && run.stages.find((s) => s.name === run.next_stage.stage)?.output;
  const pick = first && docs[first] ? first : [...run.stages].reverse().find((s) => docs[s.output])?.output || "00-brief.md";
  if (docs[pick]) await openRunDoc(run, pick);
}

async function openRunDoc(run, name, version, mode = "preview") {
  const meta = run.documents.find((d) => d.name === name);
  const doc = await api(`/api/runs/${run.run_id}/document?name=${encodeURIComponent(name)}${version ? `&version=${version}` : ""}`);
  const isJson = name.endsWith(".json");
  const versions = meta ? Array.from({ length: meta.versions }, (_, i) => meta.versions - i) : [];
  $("#run-doc").innerHTML = `<div class="doc">
    <div class="doc-head"><span class="path">#${run.run_id} · ${esc(name)}</span>
      ${versions.length > 1 ? `<select id="ver">${versions.map((v) => `<option value="${v}" ${String(v) === String(doc.version) || (doc.version === "latest" && v === meta.versions) ? "selected" : ""}>v${v}${v === meta.versions ? " (latest)" : ""}</option>`).join("")}</select>` : ""}
      <div class="seg"><button class="${mode === "preview" ? "on" : ""}" data-m="preview">Preview</button><button class="${mode === "edit" ? "on" : ""}" data-m="edit">Edit</button></div>
      ${mode === "edit" ? '<button class="btn small primary" id="save-run-doc">Save as new version</button>' : ""}
    </div>
    ${mode === "edit" ? `<textarea class="editor" spellcheck="false">${esc(doc.content)}</textarea>`
      : `<div class="doc-body md">${isJson ? `<pre><code>${esc(doc.content)}</code></pre>` : markdown(doc.content)}</div>`}
  </div>`;
  document.querySelectorAll(".stage-row a, .run-detail a").forEach((a) => a.classList.toggle("active", a.dataset.doc === name));
  $("#run-doc").querySelectorAll("[data-m]").forEach((b) => (b.onclick = () => openRunDoc(run, name, version, b.dataset.m)));
  const sel = $("#ver");
  if (sel) sel.onchange = () => openRunDoc(run, name, sel.value === String(meta.versions) ? undefined : sel.value, mode);
  const save = $("#save-run-doc");
  if (save) save.onclick = async () => {
    try {
      await api(`/api/runs/${run.run_id}/document`, { method: "PUT", body: { name, content: $("#run-doc textarea").value } });
      toast("Saved as a new version ✓ — Claude will see it next time it reads the run");
      await showRun(run.run_id, name);
    } catch (e) { toast(e.message, true); }
  };
}

// ---------------------------------------------------------------- remote connector (OAuth sign-ins)
async function renderConnector() {
  const el = $("#connector-panel");
  if (!el) { clearInterval(state.connTimer); state.connTimer = null; return; }
  let c;
  try { c = await api("/api/connector"); } catch { return; }
  const pending = c.pending.map((p) => `
    <div class="conn-request">
      <div><span class="conn-code">${esc(p.code)}</span> <strong>${esc(p.client)}</strong> wants to connect
        <div class="muted small">It will return to ${esc(p.redirect_host)}. Only approve if this code matches the one on the sign-in page you just opened.</div></div>
      <div><button class="btn primary small" onclick="connectorDecide('${esc(p.code)}', true)">Approve</button>
        <button class="btn small" onclick="connectorDecide('${esc(p.code)}', false)">Deny</button></div>
    </div>`).join("");
  const rows = c.connected.map((a) => `<tr><td><strong>${esc(a.name)}</strong><div class="muted small">${esc(a.redirect_hosts.join(", "))}</div></td>
      <td class="small">${esc((a.approved_at || "").slice(0, 16).replace("T", " "))}</td>
      <td class="small">${esc((a.last_used_at || "—").slice(0, 16).replace("T", " "))}</td>
      <td><button class="btn small" onclick="connectorRevoke('${esc(a.client_id)}', '${esc(a.name)}')">Disconnect</button></td></tr>`).join("");
  el.innerHTML = `
    <h3>Remote connector — apps that connect over the internet</h3>
    ${c.public_url
      ? `<p>Connector URL: <code>${esc(c.mcp_url)}</code> <button class="btn small" onclick="copyText(this, '${esc(c.mcp_url)}')">Copy</button></p>
         <p class="muted small">Add it as a custom connector in Claude (Settings → Connectors), ChatGPT or another assistant. The app opens a sign-in page with a code; approve that code here.</p>`
      : `<p class="muted small">Not on the internet right now. On a cloud server it is always on; on this computer run <code>keel share</code> (see docs/remote-connector.md).</p>`}
    ${pending ? `<h4>Waiting for you</h4>${pending}` : ""}
    ${rows ? `<h4>Connected apps</h4><table class="runs-table"><thead><tr><th>App</th><th>Approved</th><th>Last used</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
      : (c.public_url ? `<p class="muted small">No apps connected yet.</p>` : "")}`;
}

function startConnectorPanel() {
  clearInterval(state.connTimer);
  renderConnector();
  state.connTimer = setInterval(renderConnector, 4000);
}

window.connectorDecide = async (code, approve) => {
  try {
    const r = await api("/api/connector/decide", { method: "POST", body: { code, approve } });
    toast(approve ? `Approved ${r.client} — it is connecting now` : `Denied ${r.client}`);
  } catch (e) { toast(e.message, true); }
  renderConnector();
};

window.connectorRevoke = async (clientId, name) => {
  if (!confirm(`Disconnect ${name}? It will need your approval to connect again.`)) return;
  try { await api("/api/connector/revoke", { method: "POST", body: { client_id: clientId } }); toast(`${name} disconnected`); }
  catch (e) { toast(e.message, true); }
  renderConnector();
};

function viewServerConnect(info) {
  const secret = (v) => `<span class="secret" data-v="${esc(v)}">••••••••••••</span> <button class="btn small" onclick="revealSecret(this)">Show</button>`;
  const codex = `[mcp_servers.keel]\nurl = "${info.mcp_url}"\nbearer_token_env_var = "KEEL_TOKEN"`;
  const json = JSON.stringify({ mcpServers: { "keel": { url: info.mcp_url, headers: { Authorization: "Bearer <token>" } } } }, null, 2);
  const dl = state.skills.map((s) => dlLink(s.name, `⬇ ${esc(s.name)}.zip`, "btn small")).join(" ");
  $("#main").innerHTML = `
    <h1>Connect AI apps to this server</h1>
    <p class="muted" style="max-width:840px">This Keel server runs at <code>${esc(info.public_url)}</code>. Every app you connect shares the same agents, tools, runs, board and memory.</p>
    <div class="option" id="connector-panel"></div>
    <div class="option"><h3>Claude Desktop / claude.ai / Claude mobile <span class="tag">easiest</span></h3>
      <ol><li>Open <strong>Settings → Connectors → Add custom connector</strong>.</li>
        <li>Name it <em>Keel</em> and paste <code>${esc(info.mcp_url)}</code>.</li>
        <li>Claude opens a sign-in page with a code. Approve the same code above (this page), and Claude is connected.</li>
        <li>Start a new chat and say <em>“What's on my Keel board?”</em> — see <a href="#/talk">Talk to agents</a>.</li></ol>
      <p class="muted small">The connector is used from Anthropic's servers, so this works anywhere you use Claude, including the web and mobile apps.
        Each app you approve is listed above and can be disconnected on its own.</p></div>
    <div class="option"><h3>Private token (apps without sign-in)</h3>
      <p>For tools that only take a URL or a fixed token. The token is like a password: anyone with it can use and change your agents. To change it, run <code>sudo keel-rotate-token</code> on the server.</p>
      <p>Token: ${secret(info.mcp_token)}</p><p>Connector URL with the token in it: ${secret(info.connector_url)}</p></div>
    <div class="option"><h3>Claude Code</h3>
      <pre class="cmd">claude mcp add --transport http keel ${esc(info.mcp_url)} --header "Authorization: Bearer $KEEL_TOKEN"</pre></div>
    <div class="option"><h3>OpenAI Codex</h3><p>Add to <code>~/.codex/config.toml</code> and set <code>KEEL_TOKEN</code> in your shell:</p><pre class="cmd">${esc(codex)}</pre></div>
    <div class="option"><h3>Cursor, VS Code and other MCP clients</h3><pre class="cmd">${esc(json)}</pre>
      <p class="muted small">Tools that only accept a URL can use the private connector URL above instead.</p></div>
    <div class="option"><h3>ChatGPT and other assistants</h3><p>Where the app lets you add a custom MCP connector, add <code>${esc(info.mcp_url)}</code> and approve its sign-in code above. Support changes often; check the app's current settings.</p></div>
    <div class="option"><h3>Skills only (no server)</h3><p>${dl}</p></div>`;
  startConnectorPanel();
}

window.revealSecret = (btn) => {
  const span = btn.previousElementSibling;
  const shown = btn.textContent === "Hide";
  span.textContent = shown ? "••••••••••••" : span.dataset.v;
  btn.textContent = shown ? "Show" : "Hide";
};

async function viewDesktop() {
  highlightNav("desktop");
  const info = await api("/api/desktop");
  if (info.server_mode) return viewServerConnect(info);
  const dl = state.skills.map((s) => dlLink(s.name, `⬇ ${esc(s.name)}.zip`, "btn small")).join(" ");
  $("#main").innerHTML = `
    <h1>Connect Claude (and other AI tools)</h1>
    <p class="muted" style="max-width:820px">The agents are Claude skills plus a local <strong>MCP server</strong>. Connected to Claude Desktop, Claude runs the agents on your computer:
      it loads each stage's instructions, saves every draft and approval in your database (${esc(info.backend)}), and you can follow along on the <a href="#/runs">Runs</a> page. No API key needed — Claude Desktop does the writing.</p>

    <div class="option"><h3>Option 1 — Connect the MCP server <span class="tag">recommended</span>
      ${info.installed || info.extension_installed ? `<span class="tag" style="background:var(--blue-soft);color:var(--blue)">✓ ${info.extension_installed ? "extension installed" : "connected in config"}</span>` : ""}</h3>
      <ol>
        ${info.app_mode
          ? `<li>${connectButton(info)} It adds <code>keel</code> to <code>${esc(info.config_path)}</code> (your other servers are kept and the old file is backed up).</li>
             <li><strong>Quit and reopen Claude Desktop.</strong> ${info.can_restart_claude ? `<button class="btn small" onclick="restartClaude()">Restart Claude Desktop for me</button>` : ""}</li>`
          : `<li>In a terminal, in this folder, run:<pre class="cmd">make install-desktop</pre>
          It adds <code>keel</code> to <code>${esc(info.config_path)}</code> (your other servers are kept and the old file is backed up).
          Or install the one-click extension: <code>make mcpb</code> and double-click <code>dist/keel.mcpb</code>.</li>
        <li><strong>Quit and reopen Claude Desktop.</strong></li>`}
        <li>Start a chat, click <strong>+</strong> and pick <em>keel → Blogging Agent / Event Agent / Business Orchestrator</em>, or just ask:
          <em>“Use Keel to plan a virtual workshop for accountants in March.”</em></li>
        <li>Claude works one stage at a time and asks for your approval. Keep this page open on <a href="#/runs">Runs</a> to watch it fill in; edit any draft here and Claude will see the new version.</li>
      </ol>
      <details><summary class="muted">Prefer to edit the config yourself? Add this under <code>mcpServers</code></summary><pre class="cmd">${esc(info.snippet)}</pre></details>
    </div>

    ${info.app_mode ? "" : `<div class="option"><h3>Option 2 — Claude Code (in Claude Desktop or the terminal)</h3>
      <p>Open this folder in Claude Code. The skills load from <code>.claude/skills</code> and the same MCP server is configured in <code>.mcp.json</code>, so runs land in the same database.</p>
      <pre class="cmd">${esc(info.repo_dir)}</pre></div>`}

    <div class="option"><h3>Option ${info.app_mode ? 2 : 3} — Upload the skills to Claude.ai / Claude Desktop chat (no MCP)</h3>
      <p>For people who only want the instructions: download a skill and add it under Settings → Capabilities → Skills. Work stays in the chat (not in your database).</p>
      <p>${dl}</p></div>

    <div class="option" id="connector-panel"></div>

    <div class="option"><h3>Other AI tools (MCP)</h3>
      <p>The agents are an <strong>MCP server</strong>, the open standard many AI tools use to connect to tools and data, so Claude Desktop isn't the only option.
        Every app shares the same agents, tools, runs, board and memory on this computer.</p>
      <ul>
        <li><strong>Claude Code</strong> — ${info.app_mode ? "add the server with the JSON below" : "already configured in this folder's <code>.mcp.json</code>"}.</li>
        <li><strong>OpenAI Codex</strong> (CLI / IDE extension) — add this to <code>~/.codex/config.toml</code>:<pre class="cmd">${esc(info.codex_snippet)}</pre></li>
        <li><strong>Cursor, VS Code, Windsurf and other MCP clients</strong> — add the same entry as Claude Desktop (JSON below) to that tool's MCP settings.
          <details><summary class="muted">Show JSON</summary><pre class="cmd">${esc(info.snippet)}</pre></details></li>
        <li><strong>Tools that connect to a URL</strong> — ${info.app_mode ? "from a developer checkout, run" : "run"} <code>keel mcp --http</code> and point them at <code>http://127.0.0.1:8766/mcp</code> (this computer only).</li>
        <li><strong>ChatGPT, the Claude mobile app and always-on assistants</strong> — these connect from the internet, not from your computer. Use the remote connector above: <code>keel share</code> on this computer, or your own cloud server.</li>
      </ul>
      <p class="muted small">Other tools don't load the Claude skills on their own, but the server gives them each agent's instructions and stages, so they follow the same steps. How well they do depends on the model.</p>
    </div>

    <div class="option"><h3>Then: connect your tools</h3>
      <p>Add Claude Desktop connectors for the tools you publish to (calendar, drive, design tools…). The agents ask before publishing anything.</p></div>`;
  startConnectorPanel();
}

// ---------------------------------------------------------------- talking to agents (the Claude guide)
const tryLine = (t) => `<div class="try"><q>${esc(t)}</q><button class="btn small" onclick="copyText(this)">Copy</button></div>`;

// The words to paste into Claude so the orchestrator interviews the owner and writes the profile.
const PROFILE_PROMPT = "Use Keel to fill in my business profile. Interview me.";

function profileInterviewCard({ filled = false, connected = true } = {}) {
  return `
    <div class="choice recommended">
      <h4>Let Claude interview you <span class="tag">recommended</span></h4>
      <p class="muted small">About 10 minutes. Paste this into a new Claude chat: the Business Orchestrator asks you about eight short questions
        (what you do, customers, offers, tone, tools), reads your website if you give it, shows you the full draft and
        saves it only when you say it's right. ${filled ? "It fills in the gaps in what you already have." : ""}</p>
      ${tryLine(filled ? "Use Keel to update my business profile. Ask me only about what's missing." : PROFILE_PROMPT)}
      <p class="muted small">Or in Claude Desktop: <strong>+</strong> → <strong>keel</strong> → <strong>Set up my business profile</strong>.
        ${connected ? "" : `Claude needs to be connected first — <a href="#/desktop">connect it</a>.`}</p>
    </div>`;
}

// Two clear ways in: the orchestrator when you have a goal, or one agent when you know which.
function howToStart() {
  // Business agents first, the builders last; prefer a starter that names the agent ("Use my …").
  const builder = (a) => /builder$/.test(a.name);
  const list = agents().filter((a) => (a.guide?.prompts || []).length)
    .sort((x, y) => builder(x) - builder(y))
    .map((a) => ({ ...a, starter: a.guide.prompts.find((t) => /^use /i.test(t)) || a.guide.prompts[0] }));
  return `
    <div class="start-grid">
      <div class="choice recommended">
        <h4>1 · Not sure where to start? Talk to the Business Orchestrator</h4>
        <p class="muted small">Your chief of staff. Describe a goal in your own words — it checks the board, asks up to three questions,
          picks the right agent(s) and tells you the plan before anything starts.</p>
        ${tryLine("Use Keel: what should I work on today?")}
        ${tryLine("Use Keel: I want more customers this quarter. What should we do?")}
        ${tryLine("What's on my Keel board?")}
        <p class="muted small">Or: <strong>+</strong> → <strong>keel</strong> → <strong>Business Orchestrator</strong>, then type your goal.</p>
      </div>
      <div class="choice">
        <h4>2 · Know what you want? Talk to one agent</h4>
        <p class="muted small">Name the agent and say what you want: <q>Use my &lt;agent&gt; to …</q>, or pick it from
          <strong>+</strong> → <strong>keel</strong>. It works one step at a time and waits for your OK after each.</p>
        <table class="phrases starters">${list.map((a) => `<tr><th><a href="#/skill/${esc(a.name)}">${esc(a.title)}</a></th>
          <td><q>${esc(a.starter)}</q></td><td><button class="btn small" onclick="copyText(this, ${esc(JSON.stringify(a.starter))})">Copy</button></td></tr>`).join("")}</table>
      </div>
    </div>
    <p class="muted small">Where to type: a <strong>new chat</strong> in Claude Desktop (or Claude on the web or phone, if you connected this server).
      Starting with <q>Use Keel</q> tells Claude to use your agents. One chat per piece of work keeps it focused.</p>`;
}

function guideCard(skill, { compact = false } = {}) {
  const g = skill.guide || {};
  const remembers = (skill.memory || []).filter((m) => m.collection !== "lessons");
  return `
    <div class="guide ${compact ? "compact" : ""}">
      ${compact ? `<h3><a href="#/skill/${esc(skill.name)}">${esc(skill.title)}</a>${skill.source && skill.source !== "local" ? ` <span class="badge">pack: ${esc(skill.source)}</span>` : ""}</h3>` : `<h2 style="margin-top:0">Talk to it in Claude</h2>`}
      <p class="lead">${esc(g.summary || skill.description)}</p>
      ${g.when || g.time ? `<p class="muted small">${g.when ? `<strong>When:</strong> ${esc(g.when)} ` : ""}${g.time ? `<strong>Time:</strong> ${esc(g.time)}` : ""}</p>` : ""}
      <div class="guide-cols">
        <div><h4>Say this in Claude Desktop</h4>${(g.prompts || []).map(tryLine).join("")}</div>
        <div>
          ${g.bring?.length ? `<h4>Have this ready</h4><ul class="small">${g.bring.map((b) => `<li>${esc(b)}</li>`).join("")}</ul>` : ""}
          ${!compact && skill.stages?.length ? `<h4>What happens</h4><ol class="small">${skill.stages.map((st) => `<li>${esc(st.title)}</li>`).join("")}</ol>
            <p class="muted small">After each step Claude shows you the result and waits: say <em>“approve”</em> or tell it what to change.</p>` : ""}
          ${skill.tools?.length ? `<h4>Tools it uses</h4><p class="small">${skill.tools.map((t) => `<a class="chip tool-chip" href="#/tools/${esc(t)}">⚙ ${esc(t)}</a>`).join(" ")}</p>` : ""}
          ${remembers.length ? `<h4>It remembers</h4><p class="small">${remembers.map((m) => `<span class="chip" title="${esc(m.description)}">${esc(m.collection)}${m.shared ? " · shared" : ""}</span>`).join(" ")} <span class="muted">+ your feedback (lessons)</span></p>` : ""}
        </div>
      </div>
    </div>`;
}

async function viewTalk() {
  highlightNav("talk");
  const o = orchestrator();
  const phrases = [
    ["Start", "Use my <agent> to …  ·  or pick it from the + menu → keel"],
    ["Approve a step", "Looks good, approve it."],
    ["Change something", "Make the tone warmer and cut the second section."],
    ["Pause and resume", "Let's stop here.  →  later: Continue my blog post about VAT."],
    ["See everything", "What's on my Keel board?"],
    ["Teach it", "Remember that we never use the word 'leverage'."],
    ["Forget", "Forget what you know about Sam Lee."],
    ["Watch along", "Open the Keel dashboard."],
  ];
  $("#main").innerHTML = `
    <h1>Talk to your agents</h1>
    <p class="muted" style="max-width:840px">You work with the agents in <strong>Claude Desktop</strong> (or another connected AI tool — see <a href="#/desktop">Connect</a>).
      Start a new chat for each piece of work and say what you want in plain words; the examples below are a good start. This dashboard is where you watch progress, read and edit drafts, and tune the agents.</p>
    <div class="option"><h3>How to start</h3>${howToStart()}</div>
    <div class="option"><h3>Works with every agent</h3>
      <table class="phrases">${phrases.map(([k, v]) => `<tr><th>${esc(k)}</th><td><q>${esc(v)}</q></td></tr>`).join("")}</table>
      <p class="muted small">Tip: one chat per run keeps Claude focused. Several runs can be going at once — the <a href="#/board">Board</a> shows them all.</p>
    </div>
    ${o ? guideCard(o, { compact: true }) : ""}
    ${agents().map((a) => guideCard(a, { compact: true })).join("")}`;
}

// ---------------------------------------------------------------- agent packs
async function viewPacks() {
  highlightNav("packs");
  const p = await api("/api/packs");
  const card = (k) => `
    <div class="option">
      <h3>${esc(k.title)} <span class="badge">${esc(k.name)}</span> ${k.version ? `<span class="badge">v${esc(k.version)}</span>` : ""}
        ${k.license ? `<span class="badge">${esc(k.license)}</span>` : ""} ${k.linked ? `<span class="badge">linked folder</span>` : ""}</h3>
      ${k.description ? `<p class="muted">${esc(k.description)}</p>` : ""}
      <p class="small"><code>${esc(k.path)}</code>${k.git ? ` · ${k.git.remote ? `<code>${esc(k.git.remote)}</code>` : "no remote"} · branch ${esc(k.git.branch || "?")}${k.git.changed_files ? ` · <strong>${k.git.changed_files} unsynced change(s)</strong>` : " · in sync locally"}` : " · not a git repo"}</p>
      <p>${k.agents.length ? k.agents.map((a) => `<a class="chip" href="#/skill/${esc(a)}">${esc(a)}</a>`).join(" ") : `<span class="muted">No agents yet — ask Claude to “build a new agent” and pick this pack.</span>`}</p>
      ${(k.tools || []).length ? `<p>${k.tools.map((x) => `<a class="chip tool-chip" href="#/tools/${esc(x)}">⚙ ${esc(x)}</a>`).join(" ")}</p>` : ""}
      <div class="toolbar">
        ${k.git?.remote ? `<button class="btn small" onclick="packAction('update','${k.name}')">⟳ Pull updates</button>` : ""}
        ${k.git ? `<button class="btn small" onclick="syncPack('${k.name}')">⇪ Commit & push</button>` : ""}
        <button class="btn small" onclick="removePack('${k.name}', ${k.linked})">Remove</button>
      </div>
    </div>`;
  $("#main").innerHTML = `
    <h1>Packs</h1>
    <p class="muted" style="max-width:820px">A pack is a separate git repository of agents and tools — yours, an agency's, or a community one — with an
      <code>agent-pack.yaml</code>, a <code>skills/</code> folder for agents and a <code>tools/</code> folder for tools. Installed packs live in <code>${esc(p.packs_dir)}</code> (kept out of this repository),
      and their agents and tools appear alongside the built-in ones. Private repositories work: cloning uses this computer's git login.</p>
    ${p.problems.length ? `<div class="warn">${p.problems.map((x) => `<div>⚠ ${esc(x)}</div>`).join("")}</div>` : ""}
    ${p.packs.length ? p.packs.map(card).join("") : `<div class="empty" style="margin:16px 0">No packs installed yet.</div>`}
    <div class="option"><h3>Add a pack</h3>
      <p class="muted small">A git URL (e.g. <code>git@github.com:acme/acme-agents.git</code>) or a folder on this computer (linked, so edits go straight to that working copy).</p>
      <form id="add-pack" class="row-form"><input name="source" placeholder="git@github.com:your-org/your-agents.git" required><button class="btn primary">Add pack</button></form>
    </div>
    <div class="option"><h3>Create a new pack</h3>
      <p class="muted small">Makes an empty pack repository you can push to your own GitHub (private is fine), then installs it. Or ask Claude: <em>“Build me a new agent for my agency's pack.”</em></p>
      <form id="new-pack" class="grid-form">
        <label>Folder<input name="path" placeholder="~/Code/acme-agents" required></label>
        <label>Pack name<input name="name" placeholder="acme-agents" required pattern="[a-z0-9]+(-[a-z0-9]+)*"></label>
        <label>Title<input name="title" placeholder="Acme Agency Agents"></label>
        <label>License<input name="license" placeholder="Proprietary"></label>
        <button class="btn primary">Create pack</button>
      </form>
    </div>`;
  const submit = (id, action) => $(id).onsubmit = async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target));
    try { const r = await api(`/api/packs/${action}`, { method: "POST", body }); toast(`Added ${r.added.title}`); await loadSkills(); route(); }
    catch (ex) { toast(ex.message, true); }
  };
  submit("#add-pack", "add");
  submit("#new-pack", "new");
}

window.packAction = async (action, name, extra = {}) => {
  try {
    const r = await api(`/api/packs/${action}`, { method: "POST", body: { name, ...extra } });
    toast(r.git || r.detail || "Done"); await loadSkills(); route();
  } catch (e) { toast(e.message, true); }
};
window.syncPack = (name) => {
  const message = prompt("Commit message for the changes in this pack:", "Update agents");
  if (message !== null) packAction("sync", name, { message });
};
window.removePack = (name, linked) => {
  if (confirm(linked ? `Unlink ${name}? Its folder is left untouched.` : `Remove ${name}? The local clone is deleted (your git remote is not touched).`))
    packAction("remove", name);
};

// ---------------------------------------------------------------- tools
const EFFECT_LABEL = { read: "reads only", write: "changes Keel data", external: "sends outside — asks first" };
const effectBadge = (e) => `<span class="badge effect-${esc(e)}" title="${esc(EFFECT_LABEL[e] || e)}">${esc(e)}</span>`;

async function viewTools() {
  highlightNav("tools");
  const t = await api("/api/tools");
  const card = (x) => {
    const missing = Object.entries(x.secrets_set).filter(([, ok]) => !ok).map(([n]) => n);
    return `<div class="card tool" onclick="location.hash='#/tools/${x.name}'">
      <h3>${esc(x.title)}</h3>
      <p>${esc(x.description)}</p>
      <div class="tool-meta">${effectBadge(x.effects)} <span class="badge">${esc(x.kind)}</span>
        ${x.source !== "local" ? `<span class="badge">pack: ${esc(x.source)}</span>` : ""}
        ${missing.length ? `<span class="badge err">needs ${esc(missing.join(", "))}</span>` : ""}</div>
      ${x.used_by.length ? `<div class="small muted" style="margin-top:8px">Used by ${x.used_by.map((a) => esc(state.skills.find((s) => s.name === a)?.title || a)).join(", ")}</div>` : ""}
    </div>`;
  };
  const local = t.tools.filter((x) => x.source === "local");
  const bySource = {};
  for (const x of t.tools.filter((x) => x.source !== "local")) (bySource[x.source] ??= []).push(x);
  $("#main").innerHTML = `
    <h1>Tools</h1>
    <p class="muted" style="max-width:860px">Tools are what agents can <em>do</em>: read a web page, search what Keel already knows, look things up in
      your spreadsheets, post to Slack, or anything you add, like a CRM lookup or your own database. Each tool is a folder with a
      <code>TOOL.md</code> (what it does, its inputs, what it may change) and, if needed, a little code. Agents list the tools they use in their
      <code>SKILL.md</code>; Claude and other AI tools call them through Keel.</p>
    <div class="legend small">${Object.entries(EFFECT_LABEL).map(([k, v]) => `${effectBadge(k)} ${esc(v)}`).join(" &nbsp; ")}</div>
    ${t.problems.length ? `<div class="warn">${t.problems.map((x) => `<div>⚠ ${esc(x)}</div>`).join("")}</div>` : ""}
    <h2>Built-in and your own</h2>
    <div class="tool-grid">${local.map(card).join("") || `<div class="empty">No tools yet.</div>`}</div>
    ${Object.entries(bySource).map(([src, list]) => `<h2>From pack: ${esc(src)}</h2><div class="tool-grid">${list.map(card).join("")}</div>`).join("")}
    <div class="option"><h3>Add a tool</h3>
      <ul>
        <li>Ask Claude: <em>“Use Keel to build a new tool that looks up a customer in our CRM.”</em> The <a href="#/skill/tool-builder">Tool Builder</a> agent designs, writes, tests and installs it with you.</li>
        <li>From a terminal: <code>keel tool new acme-crm-lookup</code> (a Python tool) or <code>keel tool new acme-api --http</code> (a web API call, no code), then <code>keel tool check</code>.</li>
        <li>Private tools for your company or agency go in a <a href="#/packs">pack</a> (a git repository of agents and tools).</li>
      </ul>
      <p class="muted small">Your tools: <code>${esc(t.tools_dir)}</code> · Files tools may read (CSV exports…): <code>${esc(t.files_dir)}</code></p>
    </div>
    <h2>Recent tool runs</h2>
    ${toolRunsTable(t.recent_runs, true)}`;
}

function toolRunsTable(runs, showTool) {
  if (!runs.length) return `<div class="bempty">No tool runs yet.</div>`;
  return `<table class="runs-table"><thead><tr><th>When</th>${showTool ? "<th>Tool</th>" : ""}<th>From</th><th></th><th>Time</th><th>Result</th></tr></thead><tbody>
    ${runs.map((r) => `<tr><td class="small">${esc(r.created_at.replace("T", " ").slice(0, 16))}</td>
      ${showTool ? `<td><a href="#/tools/${esc(r.tool)}">${esc(r.tool)}</a></td>` : ""}
      <td class="small">${esc(r.caller)}${r.run_id ? ` · <a href="#/runs/${r.run_id}">run #${r.run_id}</a>` : ""}</td>
      <td>${r.ok ? "✅" : "❌"}</td><td class="small">${r.duration_ms} ms</td>
      <td class="small mono">${esc(r.summary.slice(0, 140))}</td></tr>`).join("")}</tbody></table>`;
}

function inputField(i) {
  const id = `in-${i.name}`;
  const label = `<span><strong>${esc(i.name)}</strong> <span class="muted">${esc(i.type)}${i.required ? ", required" : ""}</span><br><span class="muted small">${esc(i.description)}</span></span>`;
  let field;
  if (i.type === "boolean") field = `<input type="checkbox" id="${id}" ${i.default ? "checked" : ""}>`;
  else if (i.enum) field = `<select id="${id}">${i.enum.map((v) => `<option ${v === i.default ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;
  else if (i.type === "integer" || i.type === "number") field = `<input type="number" id="${id}" ${i.type === "number" ? 'step="any"' : ""} value="${esc(i.default ?? "")}">`;
  else if (i.type === "array" || i.type === "object") field = `<textarea id="${id}" rows="2" placeholder='${i.type === "array" ? '["a", "b"]' : '{"key": "value"}'}'>${i.default != null ? esc(JSON.stringify(i.default)) : ""}</textarea>`;
  else field = `<input id="${id}" value="${esc(i.default ?? "")}">`;
  return `<label class="tool-input">${label}${field}</label>`;
}

async function viewTool(name) {
  highlightNav("tools");
  const t = await api(`/api/tools/${encodeURIComponent(name)}`);
  state.tool = t;
  $("#main").innerHTML = `
    <p><a href="#/tools">← All tools</a></p>
    <h1>${esc(t.title)} <span class="badge">${esc(t.name)}</span></h1>
    <p class="muted" style="max-width:860px">${esc(t.description)}</p>
    <div class="tool-meta">${effectBadge(t.effects)} <span class="badge">${esc(t.kind)}</span> <span class="badge">from ${esc(t.source)}</span>
      <span class="badge">timeout ${t.timeout}s</span></div>
    ${t.problems.length ? `<div class="warn" style="margin-top:12px">${t.problems.map((x) => `<div>⚠ ${esc(x)}</div>`).join("")}</div>` : ""}
    <div class="tool-cols">
      <div>
        <div class="option"><h3>Try it</h3>
          <form id="tool-run">${t.inputs.map(inputField).join("") || `<p class="muted">No inputs.</p>`}
            ${t.needs_confirm ? `<label class="confirm"><input type="checkbox" id="tool-confirm"> I've checked what this sends, go ahead</label>` : ""}
            <button class="btn primary">Run ${esc(t.name)}</button></form>
          <pre id="tool-output" class="tool-output" hidden></pre>
        </div>
        ${t.secrets.length ? `<div class="option"><h3>Secrets</h3>
          <p class="muted small">Saved on this ${state.setup?.server_mode ? "server" : "computer"} in Keel's <code>secrets.env</code> and only passed to tools that declare them.
            They are never shown again, and Claude never sees them.</p>
          ${t.secrets.map((n) => `<form class="row-form secret-form" data-name="${esc(n)}"><code style="min-width:200px">${esc(n)}</code>
            <span class="badge ${t.secrets_set[n] ? "" : "err"}">${t.secrets_set[n] ? "set" : "not set"}</span>
            <input type="password" placeholder="${t.secrets_set[n] ? "Replace with a new value" : "Paste the value"}" autocomplete="off">
            <button class="btn small primary">Save</button>
            ${t.secrets_set[n] ? `<button type="button" class="btn small" onclick="clearSecret('${esc(n)}')">Remove</button>` : ""}</form>`).join("")}
        </div>` : ""}
        <div class="option"><h3>Recent runs <a class="small" style="font-weight:normal" href="#/logs?tool=${encodeURIComponent(t.name)}&since=30d">all logs for this tool →</a></h3>${toolRunsTable(t.recent_runs, false)}</div>
      </div>
      <div>
        <div class="option md"><h3>How agents should use it</h3>${markdown(t.usage)}</div>
        <div class="option"><h3>Files</h3>
          <p class="muted small"><code>${esc(t.path)}</code></p>
          <p>${t.files.map((f) => `<a class="chip" href="javascript:void 0" onclick="showToolFile('${esc(t.name)}','${esc(f)}')">${esc(f)}</a>`).join(" ")}</p>
          <pre id="tool-file" class="tool-output" hidden></pre>
        </div>
      </div>
    </div>`;
  $("#tool-run").onsubmit = runToolForm;
  document.querySelectorAll(".secret-form").forEach((f) => f.onsubmit = async (e) => {
    e.preventDefault();
    const value = f.querySelector("input").value.trim();
    if (!value) return toast("Paste a value first", true);
    try { await api("/api/secrets", { method: "POST", body: { name: f.dataset.name, value } }); toast(`${f.dataset.name} saved`); route(); }
    catch (ex) { toast(ex.message, true); }
  });
}

async function runToolForm(e) {
  e.preventDefault();
  const t = state.tool;
  const inputs = {};
  try {
    for (const i of t.inputs) {
      const el = $(`#in-${i.name}`);
      if (i.type === "boolean") { inputs[i.name] = el.checked; continue; }
      const v = el.value.trim();
      if (v === "") continue;
      inputs[i.name] = (i.type === "array" || i.type === "object") ? JSON.parse(v) : (i.type === "integer" || i.type === "number") ? Number(v) : v;
    }
  } catch { return toast("Lists and objects must be valid JSON", true); }
  const confirmEl = $("#tool-confirm");
  if (confirmEl && !confirmEl.checked) return toast("Tick the box to confirm: this tool sends something outside Keel", true);
  const out = $("#tool-output");
  out.hidden = false; out.textContent = "Running…";
  const r = await api(`/api/tools/${encodeURIComponent(t.name)}/run`, { method: "POST", body: { inputs, confirm: !!confirmEl?.checked } })
    .catch((ex) => ({ ok: false, error: ex.message }));
  out.classList.toggle("err", !r.ok);
  out.textContent = r.ok ? `${JSON.stringify(r.output, null, 2)}\n\n(${r.duration_ms} ms)` : r.error;
}

window.showToolFile = async (name, file) => {
  const pre = $("#tool-file");
  try { const r = await api(`/api/tools/${encodeURIComponent(name)}/file?path=${encodeURIComponent(file)}`); pre.hidden = false; pre.textContent = r.content; }
  catch (e) { toast(e.message, true); }
};
window.clearSecret = async (name) => {
  if (!confirm(`Remove ${name}? Tools that need it stop working until it is set again.`)) return;
  try { await api("/api/secrets", { method: "POST", body: { name, value: "" } }); toast(`${name} removed`); route(); }
  catch (e) { toast(e.message, true); }
};

// ---------------------------------------------------------------- memory
async function viewMemory() {
  highlightNav("memory");
  const m = await api("/api/memory");
  const title = (name) => name === "business" ? "Whole business (every agent reads this)" : (state.skills.find((s) => s.name === name)?.title || name);
  const groups = {};
  for (const c of m.collections) {
    const g = (groups[c.scope] ??= {});
    g[c.collection] ??= { ...c, agents: [], items: [] };
    g[c.collection].agents.push(c.agent);
  }
  for (const item of m.recent) {
    const g = (groups[item.scope] ??= {});
    (g[item.collection] ??= { collection: item.collection, description: "(no longer declared by any agent)", agents: [], items: [] }).items.push(item);
  }
  const order = ["business", ...Object.keys(groups).filter((k) => k !== "business").sort()];
  const coll = (c) => `
    <div class="mcoll">
      <h4>${esc(c.collection)} ${c.key ? `<span class="badge">by ${esc(c.key)}</span>` : ""} <span class="badge">${c.items.length}</span></h4>
      <p class="muted small">${esc(c.description)}</p>
      ${c.items.length ? `<ul class="mitems">${c.items.map((i) => `<li>
        <div>${i.key ? `<strong>${esc(i.key)}</strong> — ` : ""}${esc(i.content)}
          <div class="bmeta">${esc(i.updated_at.slice(0, 10))}${i.source_run_id ? ` · <a href="#/runs/${i.source_run_id}">run #${i.source_run_id}</a>` : ""}${i.tags ? ` · ${esc(i.tags)}` : ""}</div></div>
        <button class="btn small" title="Forget" onclick="forgetMemory(${i.id})">✕</button></li>`).join("")}</ul>` : `<div class="bempty">Nothing yet</div>`}
    </div>`;
  $("#main").innerHTML = `
    <div style="display:flex;align-items:baseline;gap:12px"><h1>Memory</h1>
      <button class="btn small" style="margin-left:auto" onclick="route()">↻ Refresh</button></div>
    <p class="muted" style="max-width:820px">What the agents remember between runs. Each agent declares its collections in its <code>SKILL.md</code>
      (<code>agent.memory</code>); every agent also has <em>lessons</em>. Agents see the latest entries at the start of every run and save new ones as they learn.
      Ask Claude to <em>“remember that…”</em> or <em>“forget…”</em>, or remove entries here.</p>
    ${order.map((scope) => `<h2>${esc(title(scope))}</h2><div class="mgrid">${Object.values(groups[scope]).map(coll).join("")}</div>`).join("")}`;
}

window.forgetMemory = async (id) => {
  if (!confirm("Forget this memory? Agents won't see it any more.")) return;
  try { await api(`/api/memory/${id}`, { method: "DELETE" }); toast("Forgotten"); route(); }
  catch (e) { toast(e.message, true); }
};

// ---------------------------------------------------------------- board
async function viewBoard() {
  highlightNav("board");
  const b = await api("/api/board");
  const title = (name) => state.skills.find((s) => s.name === name)?.title || name;
  const runCard = (r) => `
    <a class="bcard" href="#/runs/${r.run_id}">
      <div class="bmeta">${esc(title(r.agent))} · #${r.run_id}${r.from_handoff ? ` · from hand-off #${r.from_handoff}` : ""}</div>
      <h4>${esc(r.title)}</h4>
      <div class="bmeta">${r.stage ? `${r.stage_status === "pending" ? "next" : r.stage_status === "draft" ? "review" : "revising"}: <strong>${esc(r.stage)}</strong> · ` : ""}${r.progress} stages</div>
    </a>`;
  const handoffCard = (h) => `
    <div class="bcard handoff">
      <div class="bmeta">for ${esc(title(h.agent))}${h.from_run_id ? ` · from <a href="#/runs/${h.from_run_id}">run #${h.from_run_id}</a>` : ""} · #${h.id}</div>
      <h4>${esc(h.title)}</h4>
      ${h.why ? `<p class="muted small">${esc(h.why)}</p>` : ""}
      <details><summary class="small muted">Brief</summary><div class="small">${markdown(h.brief)}</div></details>
      <div class="try small"><q>Start hand-off #${h.id} in Keel.</q><button class="btn small" onclick="copyText(this)">Copy</button></div>
      <button class="btn small" onclick="dismissHandoff(${h.id})">Dismiss</button>
    </div>`;
  const col = (name, hint, items, render, empty) => `
    <div class="bcol"><h3>${name} <span class="badge">${items.length}</span></h3><p class="muted small">${hint}</p>
      ${items.length ? items.map(render).join("") : `<div class="bempty">${empty}</div>`}</div>`;
  $("#main").innerHTML = `
    <div style="display:flex;align-items:baseline;gap:12px"><h1>Board</h1>
      <button class="btn small" style="margin-left:auto" onclick="route()">↻ Refresh</button></div>
    <p class="muted" style="max-width:820px">Every agent works on its own run and reports here. Ask Claude <em>“What's on my Keel board?”</em> and the orchestrator picks up from this.</p>
    ${b.suggestions.length ? `<div class="suggest">${b.suggestions.map((x) => `<div>💡 ${esc(x)}</div>`).join("")}</div>` : ""}
    <div class="board">
      ${col("Waiting on you", "Drafts to approve or give feedback on in Claude", b.waiting_on_owner, runCard, "Nothing to review")}
      ${col("Handed off", "Work one agent proposed for another", b.proposed_handoffs, handoffCard, "No hand-offs yet — a clarity interview or check-in creates them")}
      ${col("In progress", "Runs with stages still to do", b.in_progress, runCard, "Nothing in progress")}
      ${col("Done (14 days)", "Recently completed", b.recently_completed, (r) => `<a class="bcard" href="#/runs/${r.run_id}"><div class="bmeta">${esc(title(r.agent))} · ${esc(r.completed)}</div><h4>${esc(r.title)}</h4></a>`, "Nothing finished yet")}
    </div>`;
}

window.dismissHandoff = async (id) => {
  const reason = prompt("Dismiss this hand-off? Optional reason:", "");
  if (reason === null) return;
  try { await api(`/api/handoffs/${id}/dismiss`, { method: "POST", body: { reason } }); toast("Dismissed"); route(); }
  catch (e) { toast(e.message, true); }
};

// ---------------------------------------------------------------- app helpers
function dlLink(name, label, cls) {
  if (inAppWindow) return `<button class="${cls}" onclick="saveZip('${name}')">${label}</button>`;
  return `<a class="${cls}" href="/api/package/${name}.zip">${label}</a>`;
}

window.saveZip = async (name) => {
  try { const r = await api(`/api/package/${name}/save`, { method: "POST", body: {} }); toast(`Saved to ${r.saved}`); }
  catch (e) { toast(e.message, true); }
};

window.openInBrowser = async () => {
  try { await api("/api/open", { method: "POST", body: { url: location.origin + "/" + location.hash } }); }
  catch (e) { toast(e.message, true); }
};

function connectButton(info) {
  if (info.extension_installed) return `<span class="tag ok">✓ Extension installed</span>`;
  return info.installed
    ? `<button class="btn" onclick="connectClaude()">Reconnect</button> <span class="tag ok">✓ Connected</span>`
    : `<button class="btn primary" onclick="connectClaude()">Connect to Claude Desktop</button>`;
}

window.connectClaude = async () => {
  try {
    const r = await api("/api/desktop/connect", { method: "POST", body: {} });
    toast(r.note || "Connected — now restart Claude Desktop");
    route();
  } catch (e) { toast(e.message, true); }
};

window.restartClaude = async () => {
  try { await api("/api/desktop/restart", { method: "POST", body: {} }); toast("Restarting Claude Desktop…"); }
  catch (e) { toast(e.message, true); }
};

window.copyText = async (btn, value) => {
  const text = value ?? btn.parentElement.querySelector("q").textContent;
  try { await navigator.clipboard.writeText(text); toast("Copied — paste it into Claude"); }
  catch { toast("Select the text and copy it"); }
};

async function viewWelcome() {
  highlightNav("welcome");
  const s = await api("/api/setup");
  state.setup = s;
  const step = (done, n, title, body) => `
    <div class="step ${done ? "done" : ""}"><div class="dot">${done ? "✓" : n}</div>
      <div><h3>${title}</h3>${body}</div></div>`;
  const prompt = (t) => `<div class="try"><q>${esc(t)}</q><button class="btn small" onclick="copyText(this)">Copy</button></div>`;
  $("#main").innerHTML = `
    <h1>Welcome to Keel</h1>
    <p class="muted" style="max-width:760px">Specialist AI agents for your business — a blogging agent, an event agent and a coordinator —
      that run inside <strong>Claude</strong>. Three steps and you're going. ${s.server_mode
        ? "Everything is stored on your own server, and only people with the password or token can reach it."
        : `Everything stays on this computer${s.app_mode ? ` in <code>${esc(s.home)}</code>` : ""}.`}</p>
    ${s.app_location_ok ? "" : `<p class="warn">Move <strong>Keel</strong> into your <strong>Applications</strong> folder first, then open it from there — Claude Desktop needs to find it in the same place every time.</p>`}
    <div class="steps">
      ${step(s.claude_connected, 1, s.server_mode ? "Connect Claude (or another AI tool)" : "Connect Claude Desktop",
        `<p class="muted">Don't have it yet? <a href="https://claude.ai/download" target="_blank" rel="noopener" onclick="if(inAppWindow){event.preventDefault();api('/api/open',{method:'POST',body:{url:'https://claude.ai/download'}})}">Download Claude Desktop</a> and sign in first.</p>
         ${s.server_mode ? `<a class="btn ${s.claude_connected ? "" : "primary"}" href="#/desktop">${s.claude_connected ? "Connection details" : "Connect Claude to this server"}</a>`
           : s.app_mode || s.claude_connected ? connectButton({ installed: s.claude_connected, extension_installed: false }) : `<a class="btn primary" href="#/desktop">See how to connect</a>`}
         ${s.claude_connected && s.can_restart_claude ? `<button class="btn" onclick="restartClaude()">Restart Claude Desktop</button>` : ""}
         <p class="muted small">${s.server_mode ? "Works with Claude on the web, desktop and phone, Claude Code, Codex and Cursor." : "After connecting, quit and reopen Claude Desktop once."}</p>`)}
      ${step(s.profile_filled, 2, "Tell the agents about your business",
        `<p class="muted">Your customers, offers and tone of voice. Every agent reads this, so posts and events sound like you. Two ways to fill it in:</p>
         <div class="start-grid">
           ${profileInterviewCard({ filled: s.profile_filled, connected: s.claude_connected })}
           <div class="choice">
             <h4>Fill it in yourself</h4>
             <p class="muted small">A short form in plain text — answer what you can, skip the rest. You can always edit it later.</p>
             <a class="btn" href="#/profile">${s.profile_filled ? "Edit business profile" : "Open the profile editor"}</a>
           </div>
         </div>`)}
      ${step(s.runs > 0, 3, "Start talking to your agents",
        `<p class="muted">Open a new chat in Claude and pick one of two ways in. Claude works one step at a time and asks for your OK;
           watch progress on the <a href="#/board">Board</a>. Every agent's prompts: <a href="#/talk">Talk to your agents</a>.</p>
         ${howToStart()}`)}
    </div>
    <p class="muted small" style="margin-top:28px">${s.agents} agents ready · ${s.runs} runs so far · <a href="#/">browse and edit the agents</a></p>`;
}

async function viewProfile() {
  highlightNav("profile");
  const p = await api("/api/profile");
  state.doc = null;
  $("#main").innerHTML = `
    <h1>Business profile</h1>
    <p class="muted" style="max-width:760px">Every agent reads this before it starts. Saved to <code>${esc(p.path)}</code>.</p>
    <div class="start-grid" style="max-width:980px">
      ${profileInterviewCard({ filled: p.filled })}
      <div class="choice"><h4>Or edit it yourself, below</h4>
        <p class="muted small">Answer what you can — short answers are fine — and press <strong>Save</strong>.
          If Claude fills it in, reload this page to see what it wrote.</p></div>
    </div>
    <div class="doc">
      <div class="doc-head"><span class="path">business-profile.md</span>
        <span class="spacer"></span><button class="btn primary" id="save-profile">Save</button></div>
      <textarea class="editor" id="profile-editor" spellcheck="true">${esc(p.content)}</textarea>
    </div>`;
  const ed = $("#profile-editor");
  ed.oninput = () => (state.dirty = true);
  $("#save-profile").onclick = async () => {
    try { await api("/api/profile", { method: "PUT", body: { content: ed.value } }); state.dirty = false; toast("Saved"); }
    catch (e) { toast(e.message, true); }
  };
}

// ---------------------------------------------------------------- dialogs
function wireDialog(dialog, form, submit) {
  form.onsubmit = async (e) => {
    if (e.submitter?.value === "cancel") return;
    e.preventDefault();
    const err = $(".form-error", form);
    err.hidden = true;
    try {
      await submit(Object.fromEntries(new FormData(form)));
      dialog.close();
      form.reset();
    } catch (ex) {
      err.textContent = ex.message;
      err.hidden = false;
    }
  };
}

window.openNewAgent = async () => {
  const sel = $("#new-agent-dest");
  try {
    const { destinations } = await api("/api/packs");
    sel.innerHTML = destinations.map((d) => `<option value="${esc(d.id)}" title="${esc(d.note)}">${esc(d.id === "local" ? "My agents" : `Pack: ${d.title}`)}</option>`).join("");
    const hint = () => ($("#new-agent-dest-note").textContent = destinations.find((d) => d.id === sel.value)?.note || "");
    sel.onchange = hint; hint();
  } catch { sel.innerHTML = `<option value="local">My agents</option>`; }
  $("#new-agent-dialog").showModal();
};
window.openNewStage = (skill) => { state.stageFor = skill; $("#new-stage-dialog").showModal(); };

wireDialog($("#new-agent-dialog"), $("#new-agent-form"), async (v) => {
  const { skill } = await api("/api/agents", { method: "POST", body: { ...v, destination: v.destination || "local" } });
  await loadSkills();
  toast(`Created ${skill.name}`);
  location.hash = `#/skill/${skill.name}`;
});

wireDialog($("#new-stage-dialog"), $("#new-stage-form"), async (v) => {
  const { file } = await api(`/api/agents/${state.stageFor}/stages`, { method: "POST", body: v });
  await loadSkills();
  toast("Stage added — now describe what it should do");
  location.hash = `#/skill/${state.stageFor}/${encodeURIComponent(file)}`;
  setTimeout(() => renderDoc("edit"), 150);
});
$("#new-agent-btn").onclick = window.openNewAgent;

// ---------------------------------------------------------------- logs
const LOG_RANGES = [["15m", "Last 15 minutes"], ["1h", "Last hour"], ["24h", "Last 24 hours"], ["7d", "Last 7 days"],
  ["30d", "Last 30 days"], ["90d", "Last 90 days"], ["", "Everything kept"], ["custom", "Custom range…"]];
const LOG_LEVELS = [["", "All levels"], ["info", "Info and up"], ["warning", "Warnings and errors"], ["error", "Errors only"], ["debug", "Everything (debug)"]];
const LOG_FILTER_KEYS = ["q", "level", "folder", "component", "agent", "tool", "run_id", "event", "since", "until", "archived"];
const logHref = (f) => "#/logs?" + new URLSearchParams(Object.entries(f).filter(([, v]) => v !== "" && v != null)).toString();
const levelBadge = (l) => `<span class="lvl lvl-${esc(l)}">${esc(l)}</span>`;
const fmtTs = (ts) => esc(ts.replace("T", " ").slice(0, 23));
const fmtBytes = (n) => n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;

function logDownload(href, label, cls = "btn") {
  if (inAppWindow) return `<button class="${cls}" onclick="openLogDownload('${esc(href)}')">${label}</button>`;
  return `<a class="${cls}" href="${esc(href)}">${label}</a>`;
}
window.openLogDownload = async (href) => {
  try { await api("/api/open", { method: "POST", body: { url: location.origin + href } }); toast("Opened in your browser to download"); }
  catch (e) { toast(e.message, true); }
};

function logFiltersFromHash() {
  const qs = new URLSearchParams(location.hash.split("?")[1] || "");
  const f = {};
  for (const k of LOG_FILTER_KEYS) f[k] = qs.get(k) || "";
  if (!qs.has("since") && !qs.has("run_id") && !qs.has("until")) f.since = "24h";
  if (f.since === "all") f.since = "";  // "Everything kept"
  return f;
}

async function viewLogs() {
  highlightNav("logs");
  clearInterval(state.logTimer);
  const f = logFiltersFromHash();
  state.logFilters = f;
  const tree = await api("/api/logs/folders");
  state.logTree = tree;
  const stats = await api(`/api/logs/stats?since=${encodeURIComponent(["", "custom"].includes(f.since) || /^\d{4}-/.test(f.since) ? "7d" : f.since)}`);
  state.logStats = stats;
  const opt = (list, v) => list.map(([k, label]) => `<option value="${esc(k)}" ${k === v ? "selected" : ""}>${esc(label)}</option>`).join("");
  const simple = (list, v, all) => `<option value="">${all}</option>` + list.map((k) => `<option ${k === v ? "selected" : ""}>${esc(k)}</option>`).join("");
  const custom = f.since && !LOG_RANGES.some(([k]) => k === f.since) || f.until;
  const range = custom ? "custom" : f.since;
  const level = (n) => (stats.by_level.find((r) => r.level === n) || { n: 0 }).n;
  const problems = level("warning") + level("error") + level("critical");
  const total = stats.by_level.reduce((a, r) => a + r.n, 0);
  const maxDay = Math.max(1, ...stats.per_day.map((d) => d.total));
  $("#main").innerHTML = `
    <h1>Logs</h1>
    <p class="muted" style="max-width:900px">Everything that happens in Keel, time-stamped: agent runs and stages, the orchestrator, hand-offs,
      memory, tool runs, packs, calls from Claude and other AI apps, dashboard changes — and every error with its traceback.
      Search it, follow it live, and export it for reports. Secrets are never written to the log.
      Or ask Claude: <em>“Did anything fail in Keel today, and why?”</em> (the <a href="#/skill/keel-logs">Keel Logs</a> skill).</p>
    <div class="log-summary">
      <div class="stat"><div class="n">${total}</div><div class="muted small">lines, last ${esc(stats.since)}</div></div>
      <div class="stat ${level("error") + level("critical") ? "bad" : ""}" onclick="location.hash='${logHref({ level: "error", since: stats.since })}'">
        <div class="n">${level("error") + level("critical")}</div><div class="muted small">errors</div></div>
      <div class="stat ${level("warning") ? "warnish" : ""}" onclick="location.hash='${logHref({ level: "warning", since: stats.since })}'">
        <div class="n">${level("warning")}</div><div class="muted small">warnings</div></div>
      <div class="days" title="Lines per day (red: warnings and errors)">${stats.per_day.map((d) => `
        <div class="day" title="${esc(d.day)}: ${d.total} lines, ${d.problems} warnings/errors">
          <div class="bar" style="height:${Math.round((d.total / maxDay) * 46) + 2}px"><div class="bad" style="height:${d.total ? Math.round((d.problems / d.total) * 100) : 0}%"></div></div>
          <div class="lbl">${esc(d.day.slice(5))}</div></div>`).join("") || `<span class="muted small">No activity yet.</span>`}</div>
    </div>
    ${problems ? `<details class="log-problems" ${level("error") + level("critical") ? "open" : ""}><summary><strong>Most frequent problems</strong> <span class="muted small">(last ${esc(stats.since)})</span></summary>
      <table class="runs-table">${stats.top_problems.map((r) => `<tr class="clickable" onclick="location.hash='${esc(logHref({ event: r.event, component: r.component, level: "warning", since: stats.since }))}'">
        <td>${r.n}×</td><td>${levelBadge(r.level)}</td><td class="mono small">${esc(r.component)}/${esc(r.event)}</td><td class="small">${esc(r.message.slice(0, 160))}</td></tr>`).join("")}</table></details>` : ""}
    <form id="log-filters" class="log-filters">
      <input name="q" value="${esc(f.q)}" placeholder='Search: words, "a phrase", -exclude' class="grow">
      <select name="level">${opt(LOG_LEVELS, f.level)}</select>
      <select name="folder" title="What one log folder holds">${opt([["", "All folders"], ...tree.folders.filter((x) => x.searchable).map((x) => [x.folder, x.folder + "/"])], f.folder)}</select>
      <select name="component">${simple(stats.components, f.component, "All parts")}</select>
      <select name="agent">${simple(stats.agents, f.agent, "All agents")}</select>
      <select name="tool">${simple(stats.tools, f.tool, "All tools")}</select>
      <input name="run_id" value="${esc(f.run_id)}" placeholder="Run #" size="5">
      <select name="range">${opt(LOG_RANGES, range)}</select>
      <span class="custom-range" ${range === "custom" ? "" : "hidden"}>
        <input name="since" type="datetime-local" value="${esc(/^\d{4}-/.test(f.since) ? f.since.slice(0, 16) : "")}"> –
        <input name="until" type="datetime-local" value="${esc(f.until ? f.until.slice(0, 16) : "")}"> <span class="muted small">UTC</span></span>
      <label class="small inline"><input type="checkbox" name="archived" ${f.archived ? "checked" : ""}> include archives</label>
      ${f.event ? `<span class="chip">event: ${esc(f.event)} <a href="${esc(logHref({ ...f, event: "" }))}">✕</a></span>` : ""}
      <button class="btn primary">Search</button>
      <button type="button" class="btn" id="log-live">● Live</button>
      <a class="small" href="#/logs?since=24h">Reset</a>
    </form>
    <div class="log-bar"><span id="log-count" class="muted small"></span><span class="grow"></span>
      ${logDownload(`/api/logs/export.csv?${logQuery(f)}`, "Export CSV")} ${logDownload(`/api/logs/export.jsonl?${logQuery(f)}`, "Export JSON lines")}</div>
    <div id="log-results"></div>
    <div id="log-more"></div>
    <div id="log-folders"></div>
    <div id="log-maint"></div>`;
  const form = $("#log-filters");
  form.range.onchange = () => { form.querySelector(".custom-range").hidden = form.range.value !== "custom"; if (form.range.value !== "custom") form.requestSubmit(); };
  for (const n of ["level", "folder", "component", "agent", "tool"]) form[n].onchange = () => form.requestSubmit();
  form.archived.onchange = () => form.requestSubmit();
  form.onsubmit = (e) => {
    e.preventDefault();
    const v = Object.fromEntries(new FormData(form));
    const out = { q: v.q, level: v.level, folder: v.folder, component: v.component, agent: v.agent, tool: v.tool, run_id: v.run_id.replace(/\D/g, ""),
      event: f.event, archived: v.archived ? "1" : "" };
    if (v.range === "custom") { out.since = v.since || "all"; out.until = v.until || ""; } else out.since = v.range || "all";
    location.hash = logHref(out);
  };
  $("#log-live").onclick = toggleLive;
  await loadLogs(false);
  renderLogFolders(tree, f);
  renderLogMaintenance(stats.maintenance);
}

function logQuery(f, extra = {}) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries({ ...f, ...extra })) if (v !== "" && v != null && k !== "range") p.set(k, v);
  return p.toString();
}

async function loadLogs(more) {
  const f = state.logFilters;
  const offset = more ? state.logItems.length : 0;
  const r = await api(`/api/logs?${logQuery(f, { limit: 200, offset })}`);
  state.logItems = more ? state.logItems.concat(r.items) : r.items;
  state.logTotal = r.total;
  if (!more) state.logArchived = r.archived || [];
  const rows = state.logItems.concat(state.logArchived);
  $("#log-count").textContent = `${r.total} matching line${r.total === 1 ? "" : "s"} in the database` +
    (state.logArchived.length ? ` + ${state.logArchived.length} from archives` : "") + ` · newest first · times in UTC`;
  $("#log-results").innerHTML = rows.length ? `<table class="log-table"><thead><tr><th>Time (UTC)</th><th>Level</th><th>Where</th><th>What happened</th><th>Took</th></tr></thead>
    <tbody>${rows.map(logRow).join("")}</tbody></table>` : `<div class="bempty">Nothing matches. Try a longer time range, fewer filters, or include archives.</div>`;
  $("#log-more").innerHTML = state.logItems.length < r.total ? `<button class="btn" onclick="loadLogs(true)">Load older (${r.total - state.logItems.length} more)</button>` : "";
  wireLogRows($("#log-results"));
}
window.loadLogs = loadLogs;

function logRow(r) {
  const where = [r.agent ? `<a href="${esc(logHref({ agent: r.agent, since: "7d" }))}">${esc(r.agent)}</a>` : "",
    r.run_id ? `<a href="#/runs/${r.run_id}">run #${r.run_id}</a>` : "",
    r.tool ? `<a href="${esc(logHref({ tool: r.tool, since: "7d" }))}">${esc(r.tool)}</a>` : ""].filter(Boolean).join(" · ");
  return `<tr class="log-row sev-${esc(r.level)} ${r.archived ? "archived" : ""}" data-id="${r.id}" data-archived="${r.archived ? 1 : ""}">
    <td class="mono small nowrap">${fmtTs(r.ts)}</td><td>${levelBadge(r.level)}</td>
    <td class="small"><span class="mono">${esc(r.component)}/${esc(r.event)}</span>${where ? `<br>${where}` : ""}</td>
    <td class="msg">${esc(r.message)}${r.trace ? ` <span class="badge err">traceback</span>` : ""}${r.archived ? ` <span class="badge">archived</span>` : ""}</td>
    <td class="small nowrap muted">${r.duration_ms != null ? `${r.duration_ms} ms` : ""}</td></tr>`;
}

function wireLogRows(root) {
  root.querySelectorAll("tr.log-row").forEach((tr) => (tr.onclick = (e) => {
    if (e.target.closest("a")) return;
    const next = tr.nextElementSibling;
    if (next && next.classList.contains("log-detail")) { next.remove(); return; }
    const r = [...state.logItems, ...(state.logArchived || [])].find((x) => String(x.id) === tr.dataset.id && !!x.archived === !!tr.dataset.archived);
    if (!r) return;
    let data = r.data;
    try { data = JSON.stringify(JSON.parse(r.data), null, 2); } catch { /* keep text */ }
    const t = new Date(r.ts).getTime();
    const around = logHref({ since: new Date(t - 120000).toISOString(), until: new Date(t + 120000).toISOString(), level: "debug" });
    const row = document.createElement("tr");
    row.className = "log-detail";
    row.innerHTML = `<td colspan="5"><div class="log-detail-body">
      <div class="small muted">#${r.id} · ${esc(r.ts)} · process <strong>${esc(r.process || "-")}</strong> · asked by <strong>${esc(r.caller || "-")}</strong>
        · <a href="${esc(around)}">Everything 2 minutes either side</a>
        ${r.run_id ? ` · <a href="${esc(logHref({ run_id: r.run_id, since: "", level: "debug" }))}">Whole run #${r.run_id}</a>` : ""}</div>
      <div class="msg-full">${esc(r.message)}</div>
      ${data ? `<div class="small muted">Details</div><pre class="tool-output">${esc(data)}</pre>` : ""}
      ${r.trace ? `<div class="small muted">Traceback</div><pre class="tool-output trace">${esc(r.trace)}</pre>` : ""}
    </div></td>`;
    tr.after(row);
  }));
}

function toggleLive() {
  const btn = $("#log-live");
  if (state.logTimer) {
    clearInterval(state.logTimer); state.logTimer = null;
    btn.classList.remove("on"); btn.textContent = "● Live";
    return;
  }
  btn.classList.add("on"); btn.textContent = "■ Stop live";
  toast("Following new log lines as they happen");
  const tick = async () => {
    if (!location.hash.startsWith("#/logs")) { clearInterval(state.logTimer); state.logTimer = null; return; }
    const after = Math.max(0, ...state.logItems.map((r) => r.id));
    const { until, ...f } = state.logFilters;
    try {
      const r = await api(`/api/logs/tail?${logQuery(f, { after })}`);
      if (!r.items.length) return;
      state.logItems = r.items.slice().reverse().concat(state.logItems);
      state.logTotal += r.items.length;
      let tbody = $("#log-results tbody");
      if (!tbody) { await loadLogs(false); return; }
      const tmp = document.createElement("tbody");
      tmp.innerHTML = r.items.slice().reverse().map(logRow).join("");
      tmp.querySelectorAll("tr").forEach((tr) => tr.classList.add("fresh"));
      wireLogRows(tmp);
      tbody.prepend(...tmp.children);
      $("#log-count").textContent = `${state.logTotal} matching lines · live`;
    } catch (e) { /* the server may be restarting; try again next tick */ }
  };
  state.logTimer = setInterval(tick, 2000);
}

function renderLogFolders(tree, f) {
  const period = (f.since && f.since !== "custom") ? f.since : "";
  const kept = (d) => d ? `${d} days` : "forever";
  const row = (x) => {
    const depth = x.folder.split("/").length - 1;
    const total = x.bytes + x.archive_bytes;
    const searchLink = x.searchable ? `<a href="${esc(logHref({ folder: x.folder, since: "7d", level: "debug" }))}">search</a>` : "";
    const zipHref = `/api/logs/folder.zip?${new URLSearchParams({ folder: x.folder, ...(period ? { since: period } : {}) })}`;
    const files = x.days.slice(0, 31).map((d) => `<li>${logDownload(`/api/logs/download/file/${d.path.split("/").map(encodeURIComponent).join("/")}`, esc(d.name), "link")}
        <span class="muted small">${fmtBytes(d.bytes)}</span></li>`).join("")
      + (x.days.length > 31 ? `<li class="muted small">… ${x.days.length - 31} older days: use the zip</li>` : "")
      + x.archives.map((a) => `<li>${logDownload(`/api/logs/download/archive/${a.path.split("/").map(encodeURIComponent).join("/")}`, "archive " + esc(a.name), "link")}
        <span class="muted small">${fmtBytes(a.bytes)}</span></li>`).join("");
    return `<tr class="folder-row ${total ? "" : "empty-folder"}" data-folder="${esc(x.folder)}">
      <td class="mono" style="padding-left:${10 + depth * 18}px">${depth ? "└ " : ""}${esc(x.folder.split("/").pop())}/</td>
      <td class="small muted">${esc(x.about || (x.folder.startsWith("agents/") ? "this agent" : x.folder.startsWith("tools/") ? "this tool" : ""))}</td>
      <td class="small nowrap">${x.children != null ? `<span class="muted">${x.children} folder${x.children === 1 ? "" : "s"} below</span>` : x.days.length ? `${x.days.length} day${x.days.length === 1 ? "" : "s"}<br><span class="muted">${esc(x.oldest)} → ${esc(x.newest)}</span>` : `<span class="muted">—</span>`}</td>
      <td class="small nowrap">${x.children != null ? "" : x.archives.length ? `${x.archives.length} month${x.archives.length === 1 ? "" : "s"}` : `<span class="muted">—</span>`}</td>
      <td class="small nowrap">${total ? fmtBytes(total) : ""}</td>
      <td class="small nowrap">${kept(x.retention_days)}</td>
      <td class="small nowrap">${searchLink}${total && x.searchable ? ` · ${logDownload(zipHref, "zip", "link")}` : ""}</td></tr>
      <tr class="folder-files" hidden><td colspan="7"><ul class="files day-files">${files || `<li class="muted small">No files yet.</li>`}</ul></td></tr>`;
  };
  $("#log-folders").innerHTML = `<details class="option log-maint" ${f.folder ? "open" : ""}><summary><strong>Log folders</strong>
      <span class="muted small">— one per agent and tool, plus the orchestrator, hand-offs, memory, packs, system and errors</span></summary>
    <p class="small">Every line is also written to a daily file in its folder (<code>${esc(tree.logs_dir)}/agents/blog-agent/2026-12-20.jsonl</code>);
      warnings and errors are copied to <code>errors/</code> as well. Click a folder for its daily files and archives;
      <em>zip</em> downloads the folder${period ? ` for the chosen period (${esc(period)})` : ""}.</p>
    <table class="runs-table folders-table"><thead><tr><th>Folder</th><th>Holds</th><th>Daily files</th><th>Archived</th><th>Size</th><th>Kept</th><th></th></tr></thead>
      <tbody>${tree.folders.map(row).join("")}</tbody></table></details>`;
  $("#log-folders").querySelectorAll("tr.folder-row").forEach((tr) => (tr.onclick = (e) => {
    if (e.target.closest("a, button")) return;
    tr.nextElementSibling.hidden = !tr.nextElementSibling.hidden;
  }));
}

function renderLogMaintenance(m) {
  const list = (items, kind) => items.length ? `<ul class="files">${items.map((x) => `<li>${logDownload(`/api/logs/download/${kind}/${encodeURIComponent(x.name)}`, esc(x.name), "link")}
    <span class="muted small">${fmtBytes(x.bytes)} · ${esc(x.modified.replace("T", " ").slice(0, 16))}</span></li>`).join("")}</ul>` : `<p class="muted small">None yet.</p>`;
  $("#log-maint").innerHTML = `<details class="option log-maint"><summary><strong>Retention, archives and backups</strong>
      <span class="muted small">— kept ${m.retention_days ? `${m.retention_days} days` : "forever"}, archives ${m.archive_days ? `${m.archive_days} days` : "forever"}</span></summary>
    <p>Lines stay searchable here, and in their folder's daily files, for <strong>${m.retention_days ? `${m.retention_days} days` : "ever"}</strong>
      (or their folder's own period, below; warnings and errors at least as long as <code>errors/</code>). After that they move (once a day, automatically)
      into the folder's compressed monthly archive, still searchable with <em>include archives</em>; archives are deleted after
      <strong>${m.archive_days ? `${m.archive_days} days` : "never"}</strong>. A backup is one zip of everything: the database's lines and the whole folder tree.
      Last tidy-up: ${esc(m.last_prune ? m.last_prune.replace("T", " ").slice(0, 16) + " UTC" : "not yet")}.</p>
    <div class="actions-row"><button class="btn" onclick="logsPrune()">Archive old lines now</button>
      <button class="btn" onclick="logsBackup()">Back up logs now</button></div>
    <div class="maint-grid">
      <div><h3>Backups <span class="muted small">(newest ${m.backups_keep} kept)</span></h3>${list(m.backups, "backup")}</div>
      <div><h3>Retention per folder</h3>${Object.keys(m.folder_retention).length ? `<ul class="files">${Object.entries(m.folder_retention).map(([k, v]) =>
        `<li><code>${esc(k)}/</code><span class="small">${v ? `${v} days` : "forever"}</span></li>`).join("")}</ul>` : `<p class="muted small">Every folder: ${m.retention_days ? `${m.retention_days} days` : "forever"}.</p>`}</div>
    </div>
    <p class="muted small">Change these with settings: <code>KEEL_LOG_RETENTION_DAYS</code> (now ${m.retention_days}),
      <code>KEEL_LOG_FOLDER_RETENTION</code> (e.g. <code>tools=30,errors=365,agents/blog-agent=180</code>),
      <code>KEEL_LOG_ARCHIVE_DAYS</code> (now ${m.archive_days}), <code>KEEL_LOG_BACKUPS</code>, <code>KEEL_LOG_BACKUP_DIR</code>
      (e.g. a synced or mounted folder) and <code>KEEL_LOG_LEVEL</code> (now ${esc(m.level)}). Folder: <code>${esc(m.logs_dir)}</code></p>
  </details>`;
}

window.logsPrune = async () => {
  try {
    const r = await api("/api/logs/prune", { method: "POST", body: {} });
    toast(r.skipped ? r.skipped : `Archived ${r.archived} line${r.archived === 1 ? "" : "s"}` + (r.deleted_archives.length ? `, deleted ${r.deleted_archives.length} old archives` : ""));
    await viewLogs();
  } catch (e) { toast(e.message, true); }
};
window.logsBackup = async () => {
  try {
    const r = await api("/api/logs/backup", { method: "POST", body: {} });
    toast(`Backed up ${r.database_lines} lines to ${r.name}`);
    renderLogMaintenance((await api("/api/logs/stats?since=7d")).maintenance);
    $("#log-maint details").open = true;
  } catch (e) { toast(e.message, true); }
};

// ---------------------------------------------------------------- extensions
// Installed extensions (see docs/extensions.md) can rebrand the dashboard and add pages. A page's
// script registers itself: window.keelPages["<extension>/<page>"] = async (el, keel) => { ... }.
window.keelPages = window.keelPages || {};
const loadedScripts = {};

async function loadExtensions() {
  try { state.ext = await api("/api/extensions"); } catch { state.ext = { branding: {}, extensions: [] }; }
  const b = state.ext.branding || {};
  if (b.app_name) { document.title = b.app_name; $("#brand-name").textContent = b.app_name; }
  if (b.logo) $("#brand-logo").innerHTML = `<img src="${esc(b.logo)}" alt="" class="brand-img">`;
  if (b.accent && /^#[0-9a-fA-F]{3,8}$/.test(b.accent)) document.documentElement.style.setProperty("--accent", b.accent);
  const pages = (state.ext.extensions || []).flatMap((e) => e.pages || []);
  $("#ext-nav").innerHTML = pages.map((p) =>
    `<a href="#/ext/${esc(p.extension)}/${esc(p.id)}" data-nav="ext-${esc(p.extension)}-${esc(p.id)}">${esc(p.title)}</a>`).join("");
}

function loadScript(src) {
  return (loadedScripts[src] ??= new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = src; s.onload = resolve; s.onerror = () => reject(new Error(`Could not load ${src}`));
    document.head.appendChild(s);
  }));
}

async function viewExtensionPage(extName, pageId) {
  highlightNav(`ext-${extName}-${pageId}`);
  const page = (state.ext?.extensions || []).flatMap((e) => e.pages || []).find((p) => p.extension === extName && p.id === pageId);
  if (!page) { $("#main").innerHTML = `<p class="muted">No page ${esc(extName)}/${esc(pageId)}.</p>`; return; }
  await loadScript(page.script);
  const render = window.keelPages[`${extName}/${pageId}`];
  if (typeof render !== "function") throw new Error(`${page.title}: the page script did not register itself`);
  $("#main").innerHTML = "";
  await render($("#main"), { api, esc, toast, markdown, state });
}

// ---------------------------------------------------------------- router
window.route = route;
async function route() {
  if (state.dirty && !confirm("You have unsaved changes. Leave without saving?")) {
    history.replaceState(null, "", state.lastHash);
    return;
  }
  state.dirty = false;
  state.lastHash = location.hash;
  const parts = location.hash.replace(/^#\/?/, "").split("?")[0].split("/");
  if (parts[0] !== "logs") { clearInterval(state.logTimer); state.logTimer = null; }
  if (parts[0] !== "desktop") { clearInterval(state.connTimer); state.connTimer = null; }
  try {
    if (parts[0] === "skill") await viewSkill(parts[1], parts[2] ? decodeURIComponent(parts.slice(2).join("/")) : undefined);
    else if (parts[0] === "runs") await viewRuns(parts[1]);
    else if (parts[0] === "desktop") await viewDesktop();
    else if (parts[0] === "welcome") await viewWelcome();
    else if (parts[0] === "board") await viewBoard();
    else if (parts[0] === "memory") await viewMemory();
    else if (parts[0] === "packs") await viewPacks();
    else if (parts[0] === "tools") await (parts[1] ? viewTool(decodeURIComponent(parts[1])) : viewTools());
    else if (parts[0] === "talk") await viewTalk();
    else if (parts[0] === "profile") await viewProfile();
    else if (parts[0] === "logs") await viewLogs();
    else if (parts[0] === "ext") await viewExtensionPage(parts[1], parts[2]);
    else viewOverview();
  } catch (e) {
    toast(e.message, true);
  }
}

window.addEventListener("hashchange", route);
window.addEventListener("beforeunload", (e) => { if (state.dirty) { e.preventDefault(); e.returnValue = ""; } });
document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === "s" && state.doc && state.dirty) { e.preventDefault(); saveDoc(); }
});

if (inAppWindow) $("#open-browser-btn").hidden = false;
$("#open-browser-btn").onclick = window.openInBrowser;
loadExtensions().then(loadSkills).then(route).catch((e) => toast(e.message, true));
