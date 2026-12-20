# Business Agents

**Connect the AI tools you already use to an agent system you own.**

Business Agents is an open-source **agentic operating structure**: a layer that runs on your
laptop or on your own cloud server and holds everything your AI tools need to do real work for
your business. That means the agents and their step-by-step playbooks, your business profile,
work in progress, what each agent has learned, and who is handing what to whom.

You keep using the AI you like: Claude (web, desktop, phone), Claude Code, Codex, Cursor,
ChatGPT. They all plug into the same structure through [MCP](https://modelcontextprotocol.io),
so whichever one you open picks up where the last one stopped. The AI does the thinking. The
structure holds the memory, the process and the rules, and it stays under your control.

```mermaid
flowchart TB
    tools["<b>Your AI tools</b><br/>Claude (web · desktop · phone) · Claude Code<br/>Codex · Cursor · ChatGPT"]
    you(["You"])

    subgraph system["The structure: on your laptop or your own cloud server"]
        mcp["<b>MCP server</b><br/>30 tools + a prompt per agent"]
        ui["<b>Dashboard</b><br/>guide · edit agents · board"]
        cli["<b>CLI</b>"]
        core["<b>Agent service</b><br/>runs stages · checkpoints · hand-offs"]
        agents["<b>Agents</b><br/>markdown skills"]
        profile["<b>Business profile</b><br/>voice · audience · offers"]
        runs["<b>Runs</b><br/>every stage, versioned"]
        board["<b>Board + hand-offs</b><br/>agents propose work<br/>to each other"]
        memory["<b>Memory</b><br/>one standard store<br/>for all agents"]
        db[("SQLite or Postgres")]
    end

    sources["<b>Where agents come from</b><br/>built-in (open source) · agent packs<br/>(private git repos) · the Agent Builder"]
    out["<b>Publishing</b><br/>Luma, blogs, more<br/>only after you approve"]

    tools -- "MCP: local, or HTTPS + token" --> mcp
    you -- browser --> ui
    mcp --> core
    ui --> core
    cli --> core
    core --> agents
    core --> profile
    core --> runs
    core --> board
    core --> memory
    runs --> db
    board --> db
    memory --> db
    sources --> agents
    core --> out
```

**What's in the structure**

| Part | What it does |
|---|---|
| **Agents** | Each agent is plain markdown (a Claude skill): a role, plus one file per stage. Edit it in the dashboard or any editor; there's no code to change. |
| **Agent packs** | Private agents live in their own git repos (yours or an agency's) and plug in without being copied into this open-source repo. The **Agent Builder** agent writes new ones with you. |
| **Runs** | Work moves one stage at a time and waits for your OK at each checkpoint. Every version is saved. |
| **Board and hand-offs** | Agents suggest work for each other (the clarity interview leads to an offer, which leads to a blog post). The **Orchestrator** and the board keep track. |
| **Memory** | One standard store that every agent, including ones other people write, uses to remember what it learned. |
| **Business profile** | Your voice, audience and offers, read by every agent. |
| **Ways in** | An MCP server for AI tools, a dashboard that shows you what to say to each agent, and a CLI. |
| **Where it runs** | Your laptop (Mac app, Claude Desktop extension, or `make`), or your own server on AWS, Google Cloud or DigitalOcean with one command ([deploy/README.md](deploy/README.md)). |

It ships with seven agents (Clarity, Offer, Daily Check-in, Blogging, Event, Agent Builder and
the Orchestrator), and adding more is just markdown.

Because each agent is a set of **Claude skills** (plain markdown), you can also use the agents
without the server:

1. **Inside Claude Code / Claude.ai**: the skills in `skills/` load automatically in this
   repo (via `.claude/skills`). Just ask: *"Help me write a blog post about our new onboarding
   process"* or *"Plan a virtual workshop for March"*.
2. **As a Python program**: `business-agents run blog-agent` walks through every stage with
   Claude via the API, saves each step to disk, and stops for your review between stages.

The markdown is the single source of truth: improve a stage file once and every way of using it gets better.

## The agents

```
                        ┌──────────────────────────────┐
   "What's going on?"   │    Business Orchestrator     │  reads the board, routes requests,
   "Plan our launch"    │  (chief of staff)            │  starts hand-offs, reports back
                        └──────────────┬───────────────┘
                                       │ the board: waiting on you · hand-offs · in progress · done
     ┌──────────────┬──────────────────┼──────────────────┬──────────────┐
┌────▼─────┐  ┌─────▼──────┐     ┌─────▼─────┐      ┌─────▼─────┐  ┌─────▼─────┐
│ Clarity  │  │ Daily      │     │  Offer    │      │   Blog    │  │   Event   │
│ interview│  │ check-in   │     │  creation │      │   agent   │  │   agent   │
└────┬─────┘  └─────┬──────┘     └─────▲─────┘      └─────▲─────┘  └─────▲─────┘
     │ profile,     │ ideas            │                  │              │
     └──hand-offs───┴──────────────────┴──────────────────┴──────────────┘
```

| Agent | Stages | Ends with |
|---|---|---|
| `agent-builder` | **Purpose** (interview: the job, your method, examples) → **Design** (stages, hand-offs, memory, where it lives) → **Write** → **Review** (validate + test walk-through) → **Install** | A new agent in *My agents* or an agent pack |
| `clarity-agent` | Founder interview: **Current state** → **Struggles** → **Outreach** (how customers find you, systems) → **Customer journey** → **Strengths** → **Clarity report** | Updated business profile + hand-offs (offer, blog, events) |
| `daily-check-in` | **Check-in** (what happened, what's on your mind, what customers said) → **Ideas** | Hand-offs, mostly to the blog agent |
| `offer-agent` | **Audience & problem** → **Offer core** → **Pricing** → **Validation** → **Offer doc** | One-page offer + launch hand-offs |
| `blog-agent` | **Clarity** (what are customers asking, what are we working on, which topic) → **Outline** (tone, structure, sections, CTA) → **Draft** → **Edit** → **SEO** → **Media** (images + short video script) → **Publish** (platform-ready JSON) → **Promote** (social, email, 14-day plan) | `publish-package.json` + `<slug>.md` |
| `event-agent` | **Concept** (goal, audience, virtual / in-person / hybrid) → **Logistics** (date, time zone, venue, capacity, budget) → **Program** (itinerary, run-of-show, speakers) → **Listing** (event page) → **Emails** (invite, reminders, speakers, follow-ups) → **Promote** → **Publish** (Luma-ready listing + checklists) | `event-listing.json` |

### How agents work together: hand-offs and the board

Each agent works on its own **run** (usually its own Claude conversation), so several can be in
progress at once. They report back through **the board** (dashboard → Board, or ask Claude
*"What's on my business agents board?"*):

- **Hand-offs.** When an approved stage contains a ```` ```handoffs ```` block (a JSON list of
  `{agent, title, brief, why}`), each item lands on the board as *proposed* work for that agent,
  linked to the run it came from. The clarity report hands off to the offer, blog and event
  agents; the daily check-in hands off post ideas. Start one with *"Start hand-off #3"* or
  dismiss it.
- **Profile updates.** An approved ```` ```business-profile ```` block replaces
  `business-profile.md` (the previous version is kept in the run), so every agent picks up what
  the clarity interview learned.
- **The orchestrator** reads the board first: what's waiting for your review, which hand-off is
  most valuable, and nudges such as "no check-in today".

### Talking to the agents

Claude Desktop (or another AI tool, below) is where you talk to the agents; the dashboard is
the guide. Its **Talk to agents** page lists every agent with copy-ready example requests,
what to have ready, how long it takes and what it remembers, plus phrases that work with any
agent ("approve it", "continue my blog post", "remember that…"). Each agent defines this in
its `SKILL.md` under `agent.guide`, and Claude gets the same guide from `list_agents`.

### Other AI tools

The agents are a standard MCP server, so any MCP client can use them — all sharing the same
runs, board and memory:

| Tool | How |
|---|---|
| Claude Desktop | `make install-desktop`, the Mac app's Connect button, or the `.mcpb` extension |
| Claude Code | `.mcp.json` in this folder (already set up) |
| OpenAI Codex | add the `[mcp_servers.business-agents]` block from the dashboard's **Connect** page to `~/.codex/config.toml` |
| Cursor, VS Code, Windsurf, … | the same JSON entry as Claude Desktop, in that tool's MCP settings |
| Tools that connect to a URL | `business-agents mcp --http` → `http://127.0.0.1:8766/mcp` (this computer only) |
| ChatGPT | needs an internet-reachable server with sign-in — not built yet (see roadmap) |

Other tools don't load Claude skills, but the server hands them each agent's instructions
stage by stage, so they follow the same workflow; quality depends on the model.

### Your own agents and agency agents: agent packs

Ask Claude *"Help me build a new agent"* and the **Agent Builder** interviews you, writes the
agent and installs it. Agents you don't want in this open-source repo — an agency's proprietary
method, say — live in an **agent pack**: a separate (private) git repository with an
`agent-pack.yaml` and a `skills/` folder in the same format. Install one with
`business-agents pack add <git-url>` (or Packs → Add pack in the dashboard); its agents appear
next to the built-in ones. Installed packs live in the git-ignored `packs/` folder, cloning uses
your own git login (so private repos just work), and runs and memory stay local. Full spec:
[docs/agent-packs.md](docs/agent-packs.md).

### Agent memory

All agents share **one** `memories` table, so nobody adds tables when they add an agent.
Each agent declares what it remembers in its `SKILL.md`:

```yaml
agent:
  memory:
    - collection: speakers
      key: name              # same key = replace the entry (optional)
      description: Speakers and partners — who, topic, whether they confirmed.
    - collection: customer-voice
      shared: true           # business-wide: every agent reads it
      description: Exact words customers use about their problems.
```

Every agent also gets `lessons` (your preferences and corrections). At the start of each run the
agent receives its collections and latest entries; Claude saves with `remember`, searches with
`recall` and removes with `forget` (or use the dashboard's **Memory** page). Some memory is saved
by code: published posts and events are remembered automatically. Entries are plain text
(what agents read) plus optional JSON `data` for structured details.

Every stage ends with **Open questions** — decisions only the business owner can make — and
the agents never invent facts, quotes, stats or confirmed speakers.

## Install without a terminal

Two downloads, from the [Releases page](https://github.com/EIM-Open-Source/business-agents/releases)
(built by `.github/workflows/package.yml`). Pick **one**: both use the same data folder, and
installing both would give Claude the same tools twice.

| | **Mac app** (`.dmg`) | **Claude Desktop extension** (`.mcpb`) |
|---|---|---|
| Install | Open the DMG, drag **Business Agents** to **Applications**, open it | Double-click the file (or drag it onto Claude Desktop → Settings → Extensions) and click Install |
| Connect Claude | Click **Connect to Claude Desktop** in the app, then **Restart Claude Desktop** | Nothing — it is already connected |
| Dashboard | Built into the app window (**Open in browser ↗** if you prefer) | Ask Claude to *"open the business agents dashboard"* |
| Platforms | macOS 12+, Apple silicon | macOS, Windows, Linux (Claude Desktop installs Python for it) |

Then, in Claude Desktop: *"Use my business agents to write a blog post answering the question
customers ask us most."* The first time, Claude can interview you and save your business profile.

Your agents, profile and runs live in one folder, which updates never overwrite:
`~/Library/Application Support/Business Agents` (macOS), `%APPDATA%\Business Agents` (Windows),
`~/.local/share/business-agents` (Linux).

> **Unsigned builds:** until the project has an Apple Developer ID, macOS will warn that the app
> is from an unidentified developer. Right-click the app → **Open** → **Open** the first time
> (or System Settings → Privacy & Security → **Open Anyway**). Add the signing secrets listed in
> the workflow file to build signed, notarized DMGs.

### Building the packages yourself

```bash
make mcpb    # dist/business-agents-<version>.mcpb   (needs Node.js for the mcpb packer)
make dmg     # dist/business-agents-<version>-macos-arm64.dmg   (on a Mac)
make app-dev # run the app from source (native window with pywebview, otherwise your browser)
```

The app is one program with two modes: double-clicked it shows the dashboard; started as
`Business Agents mcp` (which is what Claude Desktop runs after you click Connect) it is the
MCP server. Pushing a tag like `v0.2.0` builds both packages in CI and attaches them to a release.

## Run it on your own cloud server

Want your agents available from anywhere (Claude on your phone, a whole team, Claude Code on
several machines)? One command creates a small server on **AWS**, **Google Cloud** or
**DigitalOcean** with HTTPS, a password on the dashboard and a secret token on the MCP server:

```bash
make deploy-do      # or deploy-gcp, deploy-aws   (DRY_RUN=1 to preview the cloud commands)
```

It prints the dashboard URL, password and token; the dashboard's **Connect** page then shows
how to connect Claude, Claude Code, Codex, Cursor and ChatGPT. About $12–15/month. Full guide,
custom domains, private packs, backups and security notes: [deploy/README.md](deploy/README.md).

## Quick start (developers)

```bash
git clone <this repo> && cd business-agents
make setup            # venv + dependencies + context/business-profile.md + .env
make install-desktop  # connect the agents to Claude Desktop (then quit & reopen it)
make ui               # http://localhost:8765 — see agents, edit skills, watch runs
```

In Claude Desktop, click **+** → **business-agents** → *Blogging Agent*, *Event Agent* or
*Business Orchestrator*, or just ask *"Use my business agents to plan a workshop in March."*
Claude does the writing (no API key needed); every draft, revision and approval is saved
in your local database and shows up in the UI.

Prefer the terminal (uses the Claude API — `make auth` or `ANTHROPIC_API_KEY` in `.env`)?

```bash
make blog  BRIEF="Customers keep asking how long onboarding takes"
make event BRIEF="Virtual workshop on AI for accountants, late March"
make chat         # the orchestrator picks the right agent
make help         # all targets
```

Prefer plain Python? `python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"`,
then use the `business-agents` command directly (`business-agents list`, `run`, `chat`).

At every stage you can **approve**, **revise** (type feedback or answers to the open
questions), or **stop**. You can also edit the saved markdown file directly before approving.

```bash
business-agents runs                                   # list runs (from any source)
business-agents run blog-agent --resume 12             # pick up run #12 where you left off
business-agents run blog-agent --resume 12 --only seo  # redo one stage
business-agents run blog-agent --brief "..." --auto    # no checkpoints
business-agents export 12                              # write run #12 as markdown files to runs/
business-agents publish-event 7 --platform dry-run
```

## Local UI

`make ui` opens http://localhost:8765 — a small local app (standard library only, no login,
listens on your machine only) where you can:

- **See the agents**: the orchestrator and every specialist, with each one's stages as a workflow.
- **Read and edit the Claude skills**: preview or edit `SKILL.md` and every stage file; saves
  are checked so you can't break an agent (bad frontmatter or a missing stage is refused).
- **Create agents and add stages** from the template, right in the browser.
- **Browse runs**: every stage output saved under `runs/`, with approved stages ticked —
  whether it came from the Python runner or from Claude Code.
- **Download skills as .zip** for Claude Desktop / Claude.ai, with a step-by-step guide.

Use `make ui PORT=9000` for another port.

## Using the agents in Claude Desktop

```
 Claude Desktop ──(MCP, stdio)──► business-agents MCP server ──► database ◄── local UI (make ui)
      │                              │                         (SQLite or      ▲
      └─ does the thinking/writing   └─ serves skills/ stages,  Postgres)      └─ you watch & edit
                                        stores drafts/approvals
```

1. **MCP server (recommended):** `make install-desktop` adds the server to Claude Desktop's
   `claude_desktop_config.json` (macOS, Windows or Linux; other servers are kept and the old
   file is backed up). Restart Claude Desktop. Claude gets tools such as `list_agents`,
   `start_run`, `save_stage_output`, `approve_stage`, `request_revision`, `get_run` and
   `list_runs`, plus one prompt per agent in the **+** menu. `make desktop-config` prints the
   snippet if you'd rather paste it yourself.
2. **Claude Code:** open this folder; skills load from `.claude/skills` and `.mcp.json`
   connects the same MCP server (Claude Code asks you to approve it once).
3. **Skills only, no MCP:** `make package-skills` (or the UI's download buttons) zips each
   skill for Settings → Capabilities → Skills. Work then stays in the chat.

Add Claude Desktop connectors for the tools you publish to (calendar, drive, design tools…);
the agents ask before publishing anything.

## Where state lives: SQLite or Postgres

All state — runs, every version of every stage output, approvals, feedback and an activity
log — goes through one storage layer (`store.py`, SQLAlchemy), so the database is a setting:

| | **SQLite** (default) | **Postgres** (optional) |
|---|---|---|
| Setup | nothing — a file in `data/` | Docker: `make db-up` |
| Best for | one person on one computer (the giveaway default) | a team sharing state, or a future hosted version |
| Switch | `make db-down` | `make db-up` (sets `BUSINESS_AGENTS_DATABASE_URL` in `.env`) |

After switching, run `make install-desktop` again so Claude Desktop uses the same database.
Data isn't copied between them. The skills themselves stay as markdown files in `skills/`
(easy to edit, review and version in Git) — only run state goes in the database.

## Configuration

| Variable | Default | |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | or use `ant auth login` |
| `BUSINESS_AGENTS_MODEL` | `claude-opus-5-5` | any Claude model id |
| `BUSINESS_AGENTS_EFFORT` | `high` | `low` … `max`; lower = faster/cheaper |
| `BUSINESS_AGENTS_FALLBACKS` | `default` | server-side refusal fallbacks; `off` to disable |
| `BUSINESS_AGENTS_DATABASE_URL` | SQLite file in `data/` | e.g. `postgresql+psycopg://agents:agents@localhost:5432/business_agents` |
| `BUSINESS_AGENTS_RUNS_DIR` | `./runs` | where `export` writes markdown copies |
| `LUMA_API_KEY` | — | for the (stub) Luma publisher |

## Repository layout

```
skills/                       ← Claude skills: the brains of every agent
  business-orchestrator/      top-level router
  blog-agent/  SKILL.md + stages/01-clarity.md … 08-promote.md
  event-agent/ SKILL.md + stages/01-concept.md … 07-publish.md
.claude/skills → ../skills    so Claude Code picks the skills up in this repo
templates/agent/              copy this to make a new agent
context/business-profile.example.md   your voice, audience, offers (read by every agent)
src/business_agents/
  skills.py        loads SKILL.md + stages from disk
  pipeline.py      runs stages, checkpoints, revisions, resume
  orchestrator.py  top-level agent (Claude tool use → specialist agents)
  mcp_server.py    MCP server for Claude Desktop / Claude Code
  service.py       run operations shared by the MCP server and the UI
  store.py         database layer (SQLite or Postgres via SQLAlchemy)
  desktop.py       installs the MCP server into Claude Desktop's config
  llm.py           Claude API wrapper (streaming, adaptive thinking, fallbacks)
  review.py        console / auto-approve reviewers
  workspace.py     a run: brief, stage documents (versioned), approvals
  agents/          optional Python hooks per agent (validate & export JSON)
  integrations/    publishers: dry-run, Luma (stub)
  web/             local UI server + static page (make ui)
  cli.py
deploy/            cloud server scripts: install.sh (any Ubuntu VM), aws.sh, gcp.sh, digitalocean.sh
docker-compose.yml optional Postgres (make db-up)
.mcp.json          MCP server config for Claude Code
tests/             run without an API key (fake LLM); store tests also run on Postgres
                   when BUSINESS_AGENTS_TEST_PG_URL is set
Makefile           setup, test, and run shortcuts (`make help`)
```

## Add a new agent

1. `cp -r templates/agent skills/newsletter-agent`
2. Set `name: newsletter-agent` in `SKILL.md`, write the role, list the stages under `agent.stages`.
3. Write one `stages/NN-<name>.md` per stage (frontmatter `name`, `title`, `output`).
4. Done: `business-agents list` shows it, the orchestrator can delegate to it, and Claude Code can use it as a skill.
5. Optional: add Python hooks in `src/business_agents/agents/` for validation or publishing.

## Status / roadmap

- [x] Blog and event agents, orchestrator, CLI, resumable runs
- [ ] Luma publisher (stub — needs endpoint and fields from Luma's API docs)
- [ ] CMS publishers (WordPress, Webflow, Ghost)
- [ ] Image/video generation hooks (e.g. Canva) for the media stage
- [x] Local UI to browse, edit and create agents and view runs
- [x] MCP server for Claude Desktop, with runs stored in SQLite or Postgres
- [x] One-click Claude Desktop extension (.mcpb) and a Mac app (.dmg) so non-technical users skip the terminal
- [ ] Signed + notarized Mac builds (needs an Apple Developer ID), Intel/universal build, Windows installer
- [ ] Database migrations (Alembic) once the schema starts changing
- [x] Clarity, offer and daily check-in agents; hand-offs + board; shared agent memory
- [x] Agent Builder + agent packs (agents from separate, private git repos)
- [x] Your own cloud server (AWS, Google Cloud, DigitalOcean) with HTTPS, password and MCP token
- [ ] Per-user sign-in (OAuth) on hosted servers, for teams
- [ ] Pack version requirements and a shared index of community packs
- [ ] Scheduled daily check-in (reminder from the Mac app or Claude scheduled tasks)
- [ ] Memory search by meaning (embeddings) once memory grows past a few hundred entries
- [ ] More agents: newsletter, social, webinar follow-up, case study, sales one-pager

## License

MIT
