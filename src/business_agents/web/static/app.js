// Business Agents UI — no framework, no build step.
"use strict";

const state = { skills: [], info: {}, dirty: false };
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
  $("#side-agents").innerHTML = agents().map(link).join("");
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
    <div class="toolbar">
      ${skill.is_agent ? `<button class="btn" onclick="openNewStage('${name}')">+ Add stage</button>` : ""}
      <a class="btn" href="/api/package/${name}.zip">⬇ Download skill (.zip)</a>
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
        <span class="path">skills/${esc(d.path)}</span>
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

async function viewRuns() {
  highlightNav("runs");
  const { runs } = await api("/api/runs");
  if (!runs.length) {
    $("#main").innerHTML = `<h1>Runs</h1><div class="empty" style="margin-top:16px">No runs yet. Start one with <code>make blog BRIEF="..."</code>, <code>make event BRIEF="..."</code> or <code>make chat</code>.<br>Each stage's output appears here as it's saved (folder: <code>${esc(state.info.runs_dir)}</code>).</div>`;
    return;
  }
  $("#main").innerHTML = `<h1>Runs</h1><p class="muted">Outputs saved by agents, newest first. ✓ = stage approved.</p>
    <div class="runs"><div>${runs.map((r) => {
      const skill = state.skills.find((s) => s.name === r.agent);
      const approvedFiles = new Set((skill?.stages || []).filter((s) => r.approved_stages.includes(s.name)).map((s) => s.output));
      return `<div class="run"><h4>${esc(r.title)}</h4><div class="muted" style="font-size:12.5px">${esc(r.agent)} · ${esc(r.created_at)} · ${r.approved_stages.length}/${skill?.stages.length ?? "?"} stages</div>
        <div class="files">${r.files.map((f) => `<a data-file="${esc(r.path + "/" + f)}" class="${approvedFiles.has(f) ? "ok" : ""}">${esc(f)}</a>`).join("")}</div></div>`;
    }).join("")}</div><div id="run-doc"><div class="empty">Pick a file to read it.</div></div></div>`;
  $("#main").querySelectorAll("[data-file]").forEach((a) => (a.onclick = async () => {
    $("#main").querySelectorAll("[data-file]").forEach((x) => x.classList.toggle("active", x === a));
    const { content } = await api(`/api/run-file?path=${encodeURIComponent(a.dataset.file)}`);
    const isJson = a.dataset.file.endsWith(".json");
    $("#run-doc").innerHTML = `<div class="doc"><div class="doc-head"><span class="path">runs/${esc(a.dataset.file)}</span></div>
      <div class="doc-body md">${isJson ? `<pre><code>${esc(content)}</code></pre>` : markdown(content)}</div></div>`;
  }));
}

async function viewDesktop() {
  highlightNav("desktop");
  const info = await api("/api/desktop");
  const dl = state.skills.map((s) => `<a class="btn small" href="/api/package/${s.name}.zip">⬇ ${esc(s.name)}.zip</a>`).join(" ");
  $("#main").innerHTML = `
    <h1>Use these agents in Claude Desktop</h1>
    <p class="muted" style="max-width:820px">The same skill files power the Python runner, this UI and Claude. Pick the option that fits the person using them.</p>

    <div class="option"><h3>Option 1 — Open this folder in Claude Code (inside Claude Desktop) <span class="tag">recommended</span></h3>
      <p>Claude Code reads skills from <code>.claude/skills</code>, which in this repo points to <code>skills/</code>. It can also read your business profile and save each stage into <code>runs/</code>, so the <a href="#/runs">Runs</a> page shows progress live.</p>
      <ol>
        <li>In Claude Desktop, open the <strong>Code</strong> tab and choose this folder:<pre class="cmd">${esc(info.repo_dir)}</pre></li>
        <li>Ask in plain language: <em>“Use the blog agent to help me write a post about how long onboarding takes.”</em> or <em>“Plan a virtual workshop for accountants in March.”</em></li>
        <li>Claude works stage by stage and stops for your review after each one. Edit a stage here, and Claude uses the new version next time.</li>
      </ol></div>

    <div class="option"><h3>Option 2 — Upload the skills to Claude Desktop / Claude.ai chat</h3>
      <p>Best for people who just want to chat. Download a skill, then add it in Claude's settings under <strong>Capabilities → Skills</strong> (skills and code execution must be enabled; menu names can change between versions).</p>
      <p>${dl}</p>
      <ol>
        <li>Upload <code>business-orchestrator.zip</code> plus the agents you want.</li>
        <li>Put your business profile in a Claude <strong>Project</strong> (paste <code>context/business-profile.md</code> into the project knowledge) so every chat knows your voice and offers.</li>
        <li>Outputs stay in the chat; download or paste them where they need to go.</li>
      </ol>
      <p class="muted">The zip leaves out this project's <code>agent:</code> block from <code>SKILL.md</code> (only <code>name</code> and <code>description</code> are kept); the stage table in the body still tells Claude the order.</p></div>

    <div class="option"><h3>Option 3 — Connect Claude Desktop to tools (next step)</h3>
      <p>To let Claude actually <em>do</em> things — publish to Luma, post to your CMS, schedule social posts, design images — add connectors in Claude Desktop (Settings → Connectors) for the tools you use, such as Google Calendar, Google Drive or Canva. The skills already tell Claude to ask before publishing anything.</p>
      <p>A natural next addition to this repo is a small <strong>MCP server</strong> that Claude Desktop can connect to: it would list these agents, serve their stages, and save outputs into <code>runs/</code>, so chat users get the same tracked, resumable runs as the Python runner.</p></div>

    <div class="option"><h3>Prefer the terminal?</h3>
      <pre class="cmd">make blog BRIEF="Customers keep asking how onboarding works"
make event BRIEF="Virtual workshop on AI for accountants, late March"
make chat</pre></div>`;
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

window.openNewAgent = () => $("#new-agent-dialog").showModal();
window.openNewStage = (skill) => { state.stageFor = skill; $("#new-stage-dialog").showModal(); };

wireDialog($("#new-agent-dialog"), $("#new-agent-form"), async (v) => {
  const { skill } = await api("/api/agents", { method: "POST", body: v });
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
    else if (parts[0] === "runs") await viewRuns();
    else if (parts[0] === "desktop") await viewDesktop();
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

loadSkills().then(route).catch((e) => toast(e.message, true));
