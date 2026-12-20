---
name: my-new-agent
description: One or two sentences on what this agent produces and when to use it. Claude uses this to decide when to load the skill, so name the triggers (e.g. "Use when someone wants a newsletter, email campaign...").
agent:
  title: My New Agent
  stages:
    - first-stage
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
