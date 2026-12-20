# Tools

A **tool** is an ability an agent can use beyond writing: read a web page, search what Keel
already knows, look things up in a spreadsheet, call a web service, run your own code. Tools
are defined in one standard format, so the same tool works for every agent and every AI app
connected to Keel (Claude, Claude Code, Codex, Cursor, ChatGPT), and you can build your own the
same way the built-in ones are built.

```
agents (skills/*/SKILL.md)         ── declare ──►  agent.tools: [fetch-page, acme-crm-lookup]
Claude / other AI apps             ── MCP ──────►  list_keel_tools · get_tool · run_tool
Keel                               ── runs ─────►  tools/<name>/TOOL.md  (+ code)
                                                      ├─ command: any program, JSON in → JSON out
                                                      └─ http: a web API call, no code
```

## Where tools come from

| Source | Folder | For |
|---|---|---|
| Built-in | `tools/` in this repository (copied to your Keel folder in the app) | Everyone; open source |
| Your own | your Keel folder's `tools/` (in a checkout: this repo's `tools/`) | Things only you need |
| Packs | `tools/` inside any installed [pack](agent-packs.md) | Your company's or agency's private tools, kept in its own git repo |

If two sources have a tool with the same name, the first wins (your own, then packs in name
order) and the dashboard shows a warning, so prefix company tools: `acme-crm-lookup`.

Built-in tools:

| Tool | Effects | What it does |
|---|---|---|
| `fetch-page` | read | Reads a public web page and returns its title and readable text |
| `search-workspace` | read | Searches every agent's saved work, agent memory and the business profile |
| `csv-query` | read | Looks up rows in CSV files you put in Keel's `files/` folder (CRM or store exports…) |
| `slack-notify` | external | Posts a message to a Slack channel through an incoming webhook (an `http` tool, no code) |

## The format

A tool is a folder named after the tool with a `TOOL.md`:

```markdown
---
name: acme-crm-lookup                 # = folder name; lowercase words with hyphens
title: Find a customer in the CRM     # shown in the dashboard
description: Looks up a customer by email and returns their plan and owner. Use before writing to or about a customer.
effects: read                         # read | write | external
command: ["{python}", "tool.py"]      # or http: (below)
timeout: 30                           # seconds, default 60, max 600
secrets: [ACME_CRM_API_KEY]           # what it needs; only these are passed to it
inputs:
  email:
    type: string                      # string, integer, number, boolean, array, object
    description: The customer's email
    required: true
  include_notes:
    type: boolean
    default: false
  mode:
    type: string
    enum: [quick, full]               # optional: allowed values
---

The body: what it returns, when to use it and when not to. The AI reads this every time it
uses the tool, so keep it short and practical.
```

### Effects: what a tool may change

| `effects` | Meaning | Keel does |
|---|---|---|
| `read` | Only looks things up | Runs it when asked |
| `write` | Changes Keel's own data (runs, memory, files) | Runs it when asked |
| `external` | Sends, posts, buys, deletes or changes anything outside Keel | Refuses to run it without `confirm=true`, which the AI may only pass after showing the owner exactly what will be sent and getting a yes. The dashboard asks you to tick a box. |

Be honest here: a tool that can send an email is `external`.

### Command tools: any program

Keel starts the command in the tool's folder, writes the inputs as a JSON object to its stdin
and reads JSON from its stdout (plain text comes back as `{"text": ...}`). A non-zero exit
code is an error; the last lines of stderr become the message. `{python}` means Keel's own
Python, so a Python tool can `import keel`; other programs work too:

```yaml
command: ["{python}", "tool.py"]
command: ["node", "tool.mjs"]
command: ["bash", "tool.sh"]
command: ["./my-binary"]
```

In Python, `keel.toolkit` does the plumbing:

```python
import json, os, urllib.request
from keel.toolkit import fail, run

def main(email: str, include_notes: bool = False):
    key = os.environ["ACME_CRM_API_KEY"]          # declared under secrets
    ...
    if not found:
        return {"found": False}
    return {"found": True, "name": name, "plan": plan}

run(main)    # reads the inputs, calls main(**inputs), prints the result as JSON
```

`fail("message")` stops with an error the AI and the owner see. `keel.toolkit.settings()`
gives you Keel's settings (and `settings().store()` its database), as `search-workspace` uses.

The tool gets a small environment, not everything on the machine: `PATH`, `HOME`, locale and
proxy settings, `KEEL_HOME`, `KEEL_FILES_DIR`, `KEEL_CONTEXT_DIR`, `KEEL_DATABASE_URL`,
`KEEL_TOOL`, and the secrets it declares. Your Anthropic key or another tool's secrets are not
passed.

Prefer the Python standard library (`urllib`, `json`, `csv`, `sqlite3`): it works everywhere
Keel runs, including the Mac app, which carries its own Python. A tool that needs extra
packages should say so in its body, and works when Keel runs from a checkout or on a server
where you can `pip install` them.

### HTTP tools: a web API, no code

Instead of `command`:

```yaml
http:
  method: POST                        # GET (default), POST, PUT, PATCH, DELETE
  url: "https://api.example.com/v1/notes"
  headers: {Authorization: "Bearer {secret.EXAMPLE_API_KEY}"}
  query: {customer: "{input.email}"}  # added to the URL; empty values are left out
  body: {text: "{input.text}", priority: "{input.priority}"}   # sent as JSON
```

`{input.x}` and `{secret.X}` are filled in anywhere. A value that is exactly one placeholder
keeps its type (`"{input.priority}"` stays a number). `body: inputs` sends all inputs as the
JSON body. The result is `{"status": 200, "data": <the JSON>}` or `{"status": 200, "text": ...}`;
an error status becomes an error with the service's message.

## Secrets

Tools declare the secrets they need by name. The owner sets them:

- in the dashboard: **Tools → the tool → Secrets** (write-only: values are never shown again), or
- in a terminal: `keel tool secret ACME_CRM_API_KEY` (asks without echoing), or
- as environment variables (useful on servers and in CI).

They're stored in `secrets.env` in your Keel folder (readable only by you; git-ignored in a
checkout; `/var/lib/keel/secrets.env` on a cloud server). Claude never sees them, and agents are
told never to ask for one in chat.

## Using tools

- **From an agent:** list them in its `SKILL.md` (`agent.tools: [fetch-page, acme-crm-lookup]`)
  and say in its instructions when to use them. `start_run` and `get_agent` then hand the AI each
  tool's inputs and usage notes. Any agent can still use any tool; the list is what it's told about.
- **From Claude directly:** "Use Keel to search what we decided about pricing" →
  `run_tool search-workspace`.
- **From the dashboard:** Tools → a tool → **Try it** (a form built from its inputs), recent runs,
  secrets.
- **From a terminal:**

  ```bash
  keel tool list                                   # every tool, its effects, missing secrets
  keel tool show csv-query                         # inputs and usage
  keel tool run fetch-page url=https://example.com max_chars=500
  keel tool run slack-notify text="Post is live" --confirm
  keel tool runs                                   # recent runs (from Claude, the dashboard and the CLI)
  ```

Every run is logged (tool, caller, run, success, time, the start of the output) and shown on the
dashboard and on the run's activity log.

## Building a tool

- **With Claude:** "Use Keel to build a tool that looks up a customer in our CRM." The
  **Tool Builder** agent works through need → design → build → test → install with you, using
  `validate_tool`, `install_tool` and `run_tool`, and keeps private tools in your pack.
- **By hand:**

  ```bash
  keel tool new acme-crm-lookup              # Python template (or --http for a no-code API call)
  keel tool new acme-crm-lookup --pack acme-agents   # straight into a pack
  # edit tools/acme-crm-lookup/TOOL.md and tool.py
  keel tool check acme-crm-lookup            # format, files and placeholders
  keel tool run acme-crm-lookup email=ana@example.com
  ```

  The template is in `templates/tool/`.

## Sharing tools

- **Open source:** add the tool to this repository's `tools/` and open a pull request (with tests
  if it has logic; see `tests/test_tools.py`).
- **Private:** put it in your pack's `tools/` folder and `keel pack sync` (or ask Claude to sync
  the pack). Anyone who installs the pack gets your agents and tools together.

## Security

Tools run on your computer or server with the same permissions as Keel itself, so only install
packs you trust, as you would any code. Keel keeps the blast radius small: each tool gets only
the secrets it declares and a minimal environment, runs in its own folder with a timeout,
has its inputs checked against its declaration and its output size capped, and `external` tools
need the owner's explicit OK every time.
