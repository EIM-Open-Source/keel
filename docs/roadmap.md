# Roadmap

Where Keel is heading, written for contributors. Each item says why it matters, a suggested design
and where it touches the code. Open an issue before starting a large item, so designs can be
agreed first. Shipped work is in [CHANGELOG.md](../CHANGELOG.md).

## Direction: Keel under always-on assistants

AI assistants are moving from "you open a chat" to "it messages you first". Products such as
Claude Duet, OpenAI's dots and Grok Bot watch email, calendars and chats, keep working between
conversations, and connect to other services through connectors.

Keel shouldn't compete with them. It should be **the business layer they plug into**: Keel keeps
the agents, stages, approvals, memory, knowledge, tools and logs; the assistant is the voice
that reaches the owner. Today none of these assistants has a public API, so the way in is as a
**connector**, which is what Keel's MCP server is.

| # | Item | Status |
|---|---|---|
| 1 | Remote connector with OAuth sign-in | **done** ([remote-connector.md](remote-connector.md)) |
| 2 | "What needs me" feed | open |
| 3 | Capture into Keel | open (with the knowledge folder) |
| 4 | Schedules that hand AI work to the assistant | open (with schedules) |
| 5 | Safety for unattended assistants | open |
| 6 | Setup recipes per assistant | open |
| 7 | Notifications through channels assistants watch | open |

### 2. "What needs me" feed

**Why:** an assistant that checks in periodically needs one call that says what deserves the
owner's attention, so it can open with "Your blog draft is waiting for approval".

**Design:** an MCP tool, e.g. `get_attention(since="")`, that returns the items that need the owner:
- stages waiting for review,
- proposed hand-offs,
- failed tool runs and errors from the log,
- due schedules and stale runs.

Each item has a stable id, an urgency, a one-line summary, and the tool call that acts on it
(`approve_stage`, `start_handoff`...). A `since` cursor returns only what changed, and dismissed
items stay dismissed per app.

**Touches:** `service.py` (built on `status_board`), `mcp_server.py`, `build_mcpb.py` TOOLS, the
business-orchestrator skill.

### 3. Capture into Keel

**Why:** assistants read the inbox and meetings. What they learn should land in Keel: in memory,
in the knowledge folder, or as daily check-in material. An example is "customer X asked about
pricing again".

**Design:** a `capture` tool with a kind (fact, customer quote, idea, document, link), the
source (email, meeting...) and the content. It routes each capture:
- facts to memory;
- documents and links to the knowledge folder;
- ideas and quotes to a queue that the daily check-in reads.

Captures are logged with the app that sent them and can be reviewed and undone in the dashboard.

**Touches:** memory (`store.remember`), the knowledge folder (planned), the daily-check-in skill.

### 4. Schedules that hand AI work to the assistant

**Why:** scheduled AI jobs normally need an API key and a bill. When the owner already pays for
an assistant, Keel can mark the work as due and let the assistant do it under the owner's
subscription.

**Design:** schedules (planned) get a job kind, "assistant", which surfaces as an item in the
"what needs me" feed (2) with the brief and the agent to run, e.g. "Daily check-in due". The
assistant runs it through the normal tools (`start_run`...). Jobs that need no AI (tools,
reminders) run in Keel's scheduler. AI jobs with an API key stay possible.

**Touches:** the planned scheduler, `service.py`, the feed.

### 5. Safety for unattended assistants

**Why:** tools with `effects: external` need `confirm=true`, which an interactive app passes only
after asking the owner. An assistant working alone could pass it itself.

**Design:**
- Per-app permissions, chosen at approval time: read-only, can draft, can approve stages, can
  run external tools. Store them as OAuth scopes on the client (`oauth_clients`), check them
  in `_reporter`, and show them on the Connect page.
- **Owner confirmation for external effects:** when the caller is a remote app, an external tool
  run becomes a pending confirmation that the owner taps in the dashboard (or a future phone
  view). The tool runs only then, and the app is told it is waiting.
- Rate limits per app, and an "all assistants paused" switch.

**Touches:** `oauth.py`, `mcp_server.py` (`_reporter`), `tools.py` (confirmations), the dashboard.

### 6. Setup recipes per assistant

**Why:** each assistant takes standing instructions differently ("responsibilities", routines,
skills). Good instructions make the difference between an assistant that uses Keel well and one
that ignores it.

**Design:** a `recipes/` folder of short, tested instructions per assistant and goal, such as
"Keep my weekly blog cadence on track using Keel" or "Run my daily check-in each morning". Each
recipe lists what to connect. The Connect page shows them with a copy button, and the
`keel://recipes` MCP resource serves them to the assistant itself.

**Touches:** a new folder, the dashboard Connect page, `mcp_server.py` resources.

### 7. Notifications through channels assistants watch

**Why:** Keel can't push to an assistant directly, but assistants watch email and Slack. A Keel
reminder sent there gets picked up.

**Design:** a notifications setting that sends selected events (stage waiting, schedule due,
errors) through existing tools such as `slack-notify`, or an email tool. Events are batched,
quiet hours are respected, and nothing that should stay private goes into the message.

**Touches:** `tools/`, the planned scheduler, `logs.py` (as an event source).

## Other planned work

- **Knowledge folder:** drop in documents and saved pages; a full-text index (SQLite FTS5 /
  Postgres tsvector); `search_knowledge` for agents and apps.
- **Schedules:** reminders, recurring tool jobs and AI jobs; launch at login on a Mac and a
  systemd timer on servers.
- **Client readiness:**
  - updates that keep your edits to built-in agents;
  - full backup and restore;
  - `keel doctor` and a support bundle without secrets;
  - a privacy page.
- **Phone access on your network:** an opt-in LAN mode for the dashboard with a password, a
  layout that works on phones, and a QR code to open it.
- **Teams:** per-person accounts and roles, per-person memory, routing approvals between people,
  and wrapping other MCP servers as Keel tools.

See also the open items in the README's roadmap list.
