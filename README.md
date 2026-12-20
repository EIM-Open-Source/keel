# Business Agents

Open-source AI agents that actually get business work done — a **Blogging Agent**, an
**Event Agent**, and a top-level **Business Orchestrator** that decides which one to use.

Each agent is written as a set of **Claude skills** (plain markdown), so you can use them two ways:

1. **Inside Claude Code / Claude.ai** — the skills in `skills/` load automatically in this
   repo (via `.claude/skills`). Just ask: *"Help me write a blog post about our new onboarding
   process"* or *"Plan a virtual workshop for March"*.
2. **As a Python program** — `business-agents run blog-agent` walks through every stage with
   Claude via the API, saves each step to disk, and stops for your review between stages.

The markdown is the single source of truth: improve a stage file once and both ways get better.

## The agents

```
                 ┌─────────────────────────┐
  "Plan our      │  Business Orchestrator  │  understands the goal, picks specialists,
   launch event" │  skills/business-…      │  writes their briefs, connects outputs
                 └───────────┬─────────────┘
              ┌──────────────┴──────────────┐
   ┌──────────▼──────────┐       ┌──────────▼──────────┐
   │     Blog Agent      │       │     Event Agent     │     … more agents
   │ clarity → outline → │       │ concept → logistics │     (newsletter, sales,
   │ draft → edit → SEO →│       │ → program/speakers →│      social, hiring, …)
   │ media → publish →   │       │ listing → emails →  │
   │ promote             │       │ promote → publish   │
   └─────────────────────┘       └─────────────────────┘
```

| Agent | Stages | Ends with |
|---|---|---|
| `blog-agent` | **Clarity** (what are customers asking, what are we working on, which topic) → **Outline** (tone, structure, sections, CTA) → **Draft** → **Edit** → **SEO** → **Media** (images + short video script) → **Publish** (platform-ready JSON) → **Promote** (social, email, 14-day plan) | `publish-package.json` + `<slug>.md` |
| `event-agent` | **Concept** (goal, audience, virtual / in-person / hybrid) → **Logistics** (date, time zone, venue, capacity, budget) → **Program** (itinerary, run-of-show, speakers) → **Listing** (event page) → **Emails** (invite, reminders, speakers, follow-ups) → **Promote** → **Publish** (Luma-ready listing + checklists) | `event-listing.json` |

Every stage ends with **Open questions** — decisions only the business owner can make — and
the agents never invent facts, quotes, stats or confirmed speakers.

## Quick start

```bash
git clone <this repo> && cd business-agents
make setup        # venv + dependencies + context/business-profile.md + .env
make auth         # sign in to Claude in your browser (or set ANTHROPIC_API_KEY in .env)
# fill in context/business-profile.md, then:
make blog  BRIEF="Customers keep asking how long onboarding takes"
make event BRIEF="Virtual workshop on AI for accountants, late March"
make chat         # talk to the orchestrator; it delegates to the right agent
make ui           # local web UI: see the agents, edit their skills, read run outputs
make help         # all targets (test, list, check, clean, ...)
```

Prefer plain Python? `python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"`,
then use the `business-agents` command directly (`business-agents list`, `run`, `chat`).

At every stage you can **approve**, **revise** (type feedback or answers to the open
questions), or **stop**. You can also edit the saved markdown file directly before approving.

```bash
business-agents run blog-agent --resume runs/blog-agent/20261220-...   # pick up where you left off
business-agents run blog-agent --resume <dir> --only seo               # redo one stage
business-agents run blog-agent --brief "..." --auto                    # no checkpoints
business-agents publish-event runs/event-agent/<dir> --platform dry-run
```

Outputs land in `runs/<agent>/<timestamp>-<title>/` — one markdown file per stage.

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

1. **Claude Code in Claude Desktop (recommended):** open this folder in the Code tab. The
   skills load from `.claude/skills`, Claude reads `context/business-profile.md`, and it saves
   each stage under `runs/` — open `make ui` alongside to watch the run fill in.
2. **Claude Desktop / Claude.ai chat:** `make package-skills` (or the download buttons in the
   UI) creates one zip per skill in `dist/skills/`. Upload them under Settings → Capabilities →
   Skills, and put your business profile in a Claude Project so every chat knows your business.
3. **Connectors:** add Claude Desktop connectors for the tools you publish to (calendar,
   drive, design tools…). The skills tell Claude to ask before publishing anything.

## Configuration

| Variable | Default | |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | or use `ant auth login` |
| `BUSINESS_AGENTS_MODEL` | `claude-opus-5-5` | any Claude model id |
| `BUSINESS_AGENTS_EFFORT` | `high` | `low` … `max`; lower = faster/cheaper |
| `BUSINESS_AGENTS_FALLBACKS` | `default` | server-side refusal fallbacks; `off` to disable |
| `BUSINESS_AGENTS_RUNS_DIR` | `./runs` | where outputs go |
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
  llm.py           Claude API wrapper (streaming, adaptive thinking, fallbacks)
  review.py        console / auto-approve reviewers
  workspace.py     run folders on disk
  agents/          optional Python hooks per agent (validate & export JSON)
  integrations/    publishers: dry-run, Luma (stub)
  web/             local UI server + static page (make ui)
  cli.py
tests/             run without an API key (fake LLM)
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
- [ ] MCP server so Claude Desktop chats can list agents and save runs into `runs/`
- [ ] More agents: newsletter, social, webinar follow-up, case study, sales one-pager

## License

MIT
