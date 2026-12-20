---
name: write
title: Write — the agent's files
output: 03-write.md
checkpoint: true
---

Goal: write every file of the approved design, following "The agent format" exactly.

For each file, give a heading with its path and its full content in a fence of FOUR
backticks (stage files can contain three-backtick blocks):

### SKILL.md
````markdown
---
name: ...
...
````

### stages/01-<stage>.md
````markdown
...
````

Rules:
- `name` in SKILL.md equals the agent name; every entry in `agent.stages` has a stage file
  with the same `name`; outputs are numbered `NN-<stage>.md`.
- Each stage: a one-sentence goal, interview questions if it is an interview stage, a
  numbered "Produce" list, and "End with **Open questions**".
- SKILL.md body: role, principles (including "never invent facts" and "never publish without
  approval"), the workflow table, and how to use the business-agents tools.
- Put the owner's method, checklists and examples into `reference/` and `examples/` files
  verbatim, and point to them from SKILL.md and the relevant stages.

Then call `validate_agent` with the name and the files map, and report any problems (fix
them in this same stage before asking for approval).
