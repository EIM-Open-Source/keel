# Packs: agents and tools from other repositories

A **pack** is a git repository of agents and/or [tools](tools.md) that lives outside this
project — your own, an agency's proprietary ones, or a community collection. Packs are installed
next to the built-in agents and tools, so they show up in Claude Desktop, the dashboard, the
board and memory, while their files stay in (and are versioned by) their own repository.

```
open source (this repo)              private (the agency's repo)
keel/                     acme-agents/
  skills/  ← built-in agents           agent-pack.yaml
  packs/   ← installed packs ────────►  skills/
    acme-agents/ (clone or link)          acme-linkedin-agent/
                                            SKILL.md
                                            stages/01-angle.md …
                                            reference/acme-method.md
                                        tools/
                                          acme-crm-lookup/
                                            TOOL.md
                                            tool.py
```

`packs/` is git-ignored here, so a proprietary pack can never be committed to the open-source
repository by accident. In the Mac app and the extension, packs live in the per-user folder
(`~/Library/Application Support/Keel/packs` on macOS).

## Layout

```
acme-agents/
  agent-pack.yaml
  README.md
  skills/
    <agent-name>/
      SKILL.md
      stages/NN-<stage>.md
      reference/*.md        (optional: method, checklists, tone guide)
      examples/*.md         (optional: examples of great output)
  tools/                    (optional: a pack can hold agents, tools or both)
    <tool-name>/
      TOOL.md               (same format as the built-in tools: docs/tools.md)
      tool.py               (command tools; http tools need only TOOL.md)
```

`agent-pack.yaml`:

```yaml
name: acme-agents            # lowercase-with-hyphens; also the folder name when installed
title: Acme Agency Agents
description: Acme's content and client-onboarding agents.
version: 0.1.0
author: Acme Agency
license: Proprietary         # or MIT, Apache-2.0, ...
```

Each agent uses exactly the same format as the built-in ones (see `templates/agent/` and the
Agent Builder's instructions in `skills/agent-builder/SKILL.md`): `SKILL.md` frontmatter with
`name` (= folder name), `description`, and an `agent:` block with `title`, `stages` and optional
`memory`; one `stages/NN-<stage>.md` per stage.

**Names must be unique across everything installed.** Prefix agents with the pack or agency
name (`acme-linkedin-agent`). If two sources define the same agent name, the first one wins
(local agents first, then packs in alphabetical order) and the clash is reported on the
Packs page and by `keel pack list`.

## Using packs

| | Command line | Dashboard | Claude |
|---|---|---|---|
| Install from git | `keel pack add git@github.com:acme/acme-agents.git` | Packs → Add pack | "Add the agent pack at …" (`add_pack`) |
| Link a working copy | `keel pack add ~/Code/acme-agents` | Packs → Add pack | `add_pack` with the folder |
| Create a new pack | `keel pack new ~/Code/acme-agents --name acme-agents` | Packs → Create a new pack | `new_pack` |
| Get updates | `keel pack update` | Pull updates | `update_pack` |
| Share changes | `keel pack sync acme-agents -m "…"` | Commit & push | `sync_pack` (only when you ask) |
| Uninstall | `keel pack remove acme-agents` | Remove | — |

- **Private repositories** work for anyone whose computer can already `git clone` them (SSH key
  or GitHub login). Keel never stores git credentials; git runs non-interactively, so
  a missing login shows an error instead of a password prompt.
- **Clone vs. link.** A git URL is cloned into `packs/`. A folder is *linked*, so edits made in
  the dashboard or by the Agent Builder go straight into that working copy — the usual setup for
  whoever maintains the pack.
- **Runs, memory and the board stay local** (in your database). A pack only holds agent
  definitions, so sharing a pack never shares your clients' work.

## Building agents

Ask Claude: *"Help me build a new agent."* The **Agent Builder** interviews you (the job, your
method, examples of great output, what it must never do), designs the stages, hand-offs and
memory, writes the files, validates them (`validate_agent`), and installs them
(`install_agent`) into **My agents** or a pack you choose. For a pack, it can then commit and
push the new agent for you (`sync_pack`) once you say so.

## Contributing an agent to the open-source project

Agents that aren't proprietary are welcome in this repository: build them into **My agents**
in a checkout (they land in `skills/`), then open a pull request.
