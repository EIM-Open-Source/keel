---
name: my-new-agent
description: One or two sentences on what this agent produces and when to use it. Claude uses this to decide when to load the skill, so name the triggers (e.g. "Use when someone wants a newsletter, email campaign...").
agent:
  title: My New Agent
  stages:
    - first-stage
  # What this agent remembers between runs (optional). No database changes needed: every agent
  # stores memory in the same table, grouped by these collections. Every agent also has "lessons".
  #   key:    field that identifies an entry; saving the same key again replaces it
  #   shared: true = business-wide memory that every agent reads (e.g. customer-voice)
  memory:
    - collection: examples
      description: What goes in this collection and when the agent should save to it.
  # How people talk to it — shown on the dashboard's "Talk to agents" page and to Claude.
  guide:
    summary: One plain sentence on what you get.
    when: When to use it.
    time: About 20 minutes.
    bring:
      - What to have ready
    prompts:
      - Use my New Agent to …
---

# My New Agent

Copy this folder (`templates/agent/`) to `skills/<your-agent-name>/`, rename it in the frontmatter (the `name`
must match the folder name) and describe the role here.

## Principles

- What does great work look like for this agent?
- What must it never do (invent facts, publish without approval, ...)?

## Workflow

| # | Stage | File | Produces |
|---|-------|------|----------|
| 1 | First stage | `stages/01-first-stage.md` | ... |

After each stage, stop and present the result for review.

## Memory

At the start of each run the agent is given its memory (`memory.known`) and the collections it
may save to. Save with `remember` when something will help future runs — and say so to the owner.
