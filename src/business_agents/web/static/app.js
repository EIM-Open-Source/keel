// Business Agents UI — no framework, no build step.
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
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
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
    `<div class="side-label">Pack: ${esc(src)}</div><ul>${list.map(link).join("")}</ul>`).join("")
    + `<ul><li><a href="#/packs" data-nav="packs" class="side-packs-link">⊕ Agent packs<small>bring in agents from other repos</small></a></li></ul>`;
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
      In Claude Desktop, pick an agent from the <strong>+</strong> menu under <em>business-agents</em> (see <a href="#/desktop">setup</a>),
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

function viewServerConnect(info) {
  const secret = (v) => `<span class="secret" data-v="${esc(v)}">••••••••••••</span> <button class="btn small" onclick="revealSecret(this)">Show</button>`;
  const codex = `[mcp_servers.business-agents]\nurl = "${info.mcp_url}"\nbearer_token_env_var = "BUSINESS_AGENTS_TOKEN"`;
  const json = JSON.stringify({ mcpServers: { "business-agents": { url: info.mcp_url, headers: { Authorization: "Bearer <token>" } } } }, null, 2);
  const dl = state.skills.map((s) => dlLink(s.name, `⬇ ${esc(s.name)}.zip`, "btn small")).join(" ");
  $("#main").innerHTML = `
    <h1>Connect AI tools to this server</h1>
    <p class="muted" style="max-width:840px">This Business Agents server runs at <code>${esc(info.public_url)}</code>. Every tool you connect shares the same agents, runs, board and memory.
      The token is like a password: anyone with it can use and change your agents. To change it, run <code>sudo business-agents-rotate-token</code> on the server.</p>
    <div class="option"><h3>Token</h3><p>${secret(info.mcp_token)}</p></div>
    <div class="option"><h3>Claude Desktop / claude.ai <span class="tag">easiest</span></h3>
      <ol><li>Open <strong>Settings → Connectors → Add custom connector</strong>.</li>
        <li>Name it <em>Business Agents</em> and paste this URL (it contains the token, so keep it private): <p>${secret(info.connector_url)}</p></li>
        <li>Start a new chat and say <em>“What's on my business agents board?”</em> — see <a href="#/talk">Talk to agents</a>.</li></ol>
      <p class="muted small">The connector is used from Anthropic's servers, so this works anywhere you use Claude, including the web and mobile apps.</p></div>
    <div class="option"><h3>Claude Code</h3>
      <pre class="cmd">claude mcp add --transport http business-agents ${esc(info.mcp_url)} --header "Authorization: Bearer $BUSINESS_AGENTS_TOKEN"</pre></div>
    <div class="option"><h3>OpenAI Codex</h3><p>Add to <code>~/.codex/config.toml</code> and set <code>BUSINESS_AGENTS_TOKEN</code> in your shell:</p><pre class="cmd">${esc(codex)}</pre></div>
    <div class="option"><h3>Cursor, VS Code and other MCP clients</h3><pre class="cmd">${esc(json)}</pre>
      <p class="muted small">Tools that only accept a URL can use the private connector URL above instead.</p></div>
    <div class="option"><h3>ChatGPT</h3><p>Where your ChatGPT plan allows custom MCP connectors (developer mode), add one with the private connector URL above. ChatGPT's support changes often; check its current settings.</p></div>
    <div class="option"><h3>Skills only (no server)</h3><p>${dl}</p></div>`;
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
          ? `<li>${connectButton(info)} It adds <code>business-agents</code> to <code>${esc(info.config_path)}</code> (your other servers are kept and the old file is backed up).</li>
             <li><strong>Quit and reopen Claude Desktop.</strong> ${info.can_restart_claude ? `<button class="btn small" onclick="restartClaude()">Restart Claude Desktop for me</button>` : ""}</li>`
          : `<li>In a terminal, in this folder, run:<pre class="cmd">make install-desktop</pre>
          It adds <code>business-agents</code> to <code>${esc(info.config_path)}</code> (your other servers are kept and the old file is backed up).
          Or install the one-click extension: <code>make mcpb</code> and double-click <code>dist/business-agents.mcpb</code>.</li>
        <li><strong>Quit and reopen Claude Desktop.</strong></li>`}
        <li>Start a chat, click <strong>+</strong> and pick <em>business-agents → Blogging Agent / Event Agent / Business Orchestrator</em>, or just ask:
          <em>“Use my business agents to plan a virtual workshop for accountants in March.”</em></li>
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

    <div class="option"><h3>Other AI tools (MCP)</h3>
      <p>The agents are an <strong>MCP server</strong>, the open standard many AI tools use to connect to tools and data, so Claude Desktop isn't the only option.
        Every tool shares the same agents, runs, board and memory on this computer.</p>
      <ul>
        <li><strong>Claude Code</strong> — ${info.app_mode ? "add the server with the JSON below" : "already configured in this folder's <code>.mcp.json</code>"}.</li>
        <li><strong>OpenAI Codex</strong> (CLI / IDE extension) — add this to <code>~/.codex/config.toml</code>:<pre class="cmd">${esc(info.codex_snippet)}</pre></li>
        <li><strong>Cursor, VS Code, Windsurf and other MCP clients</strong> — add the same entry as Claude Desktop (JSON below) to that tool's MCP settings.
          <details><summary class="muted">Show JSON</summary><pre class="cmd">${esc(info.snippet)}</pre></details></li>
        <li><strong>Tools that connect to a URL</strong> — ${info.app_mode ? "from a developer checkout, run" : "run"} <code>business-agents mcp --http</code> and point them at <code>http://127.0.0.1:8766/mcp</code> (this computer only).</li>
        <li><strong>ChatGPT</strong> — ChatGPT connects to MCP servers on the internet, not on your computer, so it needs a hosted version of these agents with a login. That's a separate step we haven't built yet.</li>
      </ul>
      <p class="muted small">Other tools don't load the Claude skills on their own, but the server gives them each agent's instructions and stages, so they follow the same steps. How well they do depends on the model.</p>
    </div>

    <div class="option"><h3>Then: connect your tools</h3>
      <p>Add Claude Desktop connectors for the tools you publish to (calendar, drive, design tools…). The agents ask before publishing anything.</p></div>`;
}

// ---------------------------------------------------------------- talking to agents (the Claude guide)
const tryLine = (t) => `<div class="try"><q>${esc(t)}</q><button class="btn small" onclick="copyText(this)">Copy</button></div>`;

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
          ${remembers.length ? `<h4>It remembers</h4><p class="small">${remembers.map((m) => `<span class="chip" title="${esc(m.description)}">${esc(m.collection)}${m.shared ? " · shared" : ""}</span>`).join(" ")} <span class="muted">+ your feedback (lessons)</span></p>` : ""}
        </div>
      </div>
    </div>`;
}

async function viewTalk() {
  highlightNav("talk");
  const o = orchestrator();
  const phrases = [
    ["Start", "Use my <agent> to …  ·  or pick it from the + menu → business-agents"],
    ["Approve a step", "Looks good, approve it."],
    ["Change something", "Make the tone warmer and cut the second section."],
    ["Pause and resume", "Let's stop here.  →  later: Continue my blog post about VAT."],
    ["See everything", "What's on my business agents board?"],
    ["Teach it", "Remember that we never use the word 'leverage'."],
    ["Forget", "Forget what you know about Sam Lee."],
    ["Watch along", "Open the business agents dashboard."],
  ];
  $("#main").innerHTML = `
    <h1>Talk to your agents</h1>
    <p class="muted" style="max-width:840px">You work with the agents in <strong>Claude Desktop</strong> (or another connected AI tool — see <a href="#/desktop">Connect</a>).
      Start a new chat for each piece of work and say what you want in plain words; the examples below are a good start. This dashboard is where you watch progress, read and edit drafts, and tune the agents.</p>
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
      <div class="toolbar">
        ${k.git?.remote ? `<button class="btn small" onclick="packAction('update','${k.name}')">⟳ Pull updates</button>` : ""}
        ${k.git ? `<button class="btn small" onclick="syncPack('${k.name}')">⇪ Commit & push</button>` : ""}
        <button class="btn small" onclick="removePack('${k.name}', ${k.linked})">Remove</button>
      </div>
    </div>`;
  $("#main").innerHTML = `
    <h1>Agent packs</h1>
    <p class="muted" style="max-width:820px">A pack is a separate git repository of agents — yours, an agency's, or a community one — with an
      <code>agent-pack.yaml</code> and a <code>skills/</code> folder. Installed packs live in <code>${esc(p.packs_dir)}</code> (kept out of this repository),
      and their agents appear alongside the built-in ones. Private repositories work: cloning uses this computer's git login.</p>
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
      <div class="try small"><q>Start hand-off #${h.id} with my business agents.</q><button class="btn small" onclick="copyText(this)">Copy</button></div>
      <button class="btn small" onclick="dismissHandoff(${h.id})">Dismiss</button>
    </div>`;
  const col = (name, hint, items, render, empty) => `
    <div class="bcol"><h3>${name} <span class="badge">${items.length}</span></h3><p class="muted small">${hint}</p>
      ${items.length ? items.map(render).join("") : `<div class="bempty">${empty}</div>`}</div>`;
  $("#main").innerHTML = `
    <div style="display:flex;align-items:baseline;gap:12px"><h1>Board</h1>
      <button class="btn small" style="margin-left:auto" onclick="route()">↻ Refresh</button></div>
    <p class="muted" style="max-width:820px">Every agent works on its own run and reports here. Ask Claude <em>“What's on my business agents board?”</em> and the orchestrator picks up from this.</p>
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

window.copyText = async (btn) => {
  const text = btn.parentElement.querySelector("q").textContent;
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
    <h1>Welcome to Business Agents</h1>
    <p class="muted" style="max-width:760px">Specialist AI agents for your business — a blogging agent, an event agent and a coordinator —
      that run inside <strong>Claude</strong>. Three steps and you're going. ${s.server_mode
        ? "Everything is stored on your own server, and only people with the password or token can reach it."
        : `Everything stays on this computer${s.app_mode ? ` in <code>${esc(s.home)}</code>` : ""}.`}</p>
    ${s.app_location_ok ? "" : `<p class="warn">Move <strong>Business Agents</strong> into your <strong>Applications</strong> folder first, then open it from there — Claude Desktop needs to find it in the same place every time.</p>`}
    <div class="steps">
      ${step(s.profile_filled, 1, "Tell the agents about your business",
        `<p class="muted">Your customers, offers and tone of voice. Every agent reads this, so posts and events sound like you.</p>
         <a class="btn ${s.profile_filled ? "" : "primary"}" href="#/profile">${s.profile_filled ? "Edit business profile" : "Fill in business profile"}</a>
         <span class="muted small">— or skip it and Claude will interview you the first time.</span>`)}
      ${step(s.claude_connected, 2, s.server_mode ? "Connect Claude (or another AI tool)" : "Connect Claude Desktop",
        `<p class="muted">Don't have it yet? <a href="https://claude.ai/download" target="_blank" rel="noopener" onclick="if(inAppWindow){event.preventDefault();api('/api/open',{method:'POST',body:{url:'https://claude.ai/download'}})}">Download Claude Desktop</a> and sign in first.</p>
         ${s.server_mode ? `<a class="btn ${s.claude_connected ? "" : "primary"}" href="#/desktop">${s.claude_connected ? "Connection details" : "Connect Claude to this server"}</a>`
           : s.app_mode || s.claude_connected ? connectButton({ installed: s.claude_connected, extension_installed: false }) : `<a class="btn primary" href="#/desktop">See how to connect</a>`}
         ${s.claude_connected && s.can_restart_claude ? `<button class="btn" onclick="restartClaude()">Restart Claude Desktop</button>` : ""}
         <p class="muted small">${s.server_mode ? "Works with Claude on the web, desktop and phone, Claude Code, Codex and Cursor." : "After connecting, quit and reopen Claude Desktop once."}</p>`)}
      ${step(s.runs > 0, 3, "Ask Claude for something",
        `<p class="muted">In a new Claude chat, try one of these. Claude works one stage at a time and asks for your OK; watch progress on the <a href="#/board">Board</a>. More prompts for every agent: <a href="#/talk">Talk to your agents</a>.</p>
         ${prompt("Use my business agents: run the clarity interview with me.")}
         ${prompt("Let's do my daily check-in.")}
         ${prompt("Use my business agents to write a blog post answering the question customers ask us most.")}
         ${prompt("Use my business agents to plan a free 45-minute webinar for new customers next month.")}
         ${prompt("What's on my business agents board?")}`)}
    </div>
    <p class="muted small" style="margin-top:28px">${s.agents} agents ready · ${s.runs} runs so far · <a href="#/">browse and edit the agents</a></p>`;
}

async function viewProfile() {
  highlightNav("profile");
  const p = await api("/api/profile");
  state.doc = null;
  $("#main").innerHTML = `
    <h1>Business profile</h1>
    <p class="muted" style="max-width:760px">Every agent reads this before it starts. Fill in what you can — short answers are fine. Saved to <code>${esc(p.path)}</code>.</p>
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

// ---------------------------------------------------------------- router
window.route = route;
async function route() {
  if (state.dirty && !confirm("You have unsaved changes. Leave without saving?")) {
    history.replaceState(null, "", state.lastHash);
    return;
  }
  state.dirty = false;
  state.lastHash = location.hash;
  const parts = location.hash.replace(/^#\/?/, "").split("/");
  try {
    if (parts[0] === "skill") await viewSkill(parts[1], parts[2] ? decodeURIComponent(parts.slice(2).join("/")) : undefined);
    else if (parts[0] === "runs") await viewRuns(parts[1]);
    else if (parts[0] === "desktop") await viewDesktop();
    else if (parts[0] === "welcome") await viewWelcome();
    else if (parts[0] === "board") await viewBoard();
    else if (parts[0] === "memory") await viewMemory();
    else if (parts[0] === "packs") await viewPacks();
    else if (parts[0] === "talk") await viewTalk();
    else if (parts[0] === "profile") await viewProfile();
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
loadSkills().then(route).catch((e) => toast(e.message, true));
