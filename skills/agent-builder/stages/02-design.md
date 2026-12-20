---
name: design
title: Design — stages, hand-offs and memory
output: 02-design.md
checkpoint: true
---

Goal: a design the owner can approve before any files are written.

Produce:
1. **Name and title** — `name` in lowercase-with-hyphens (prefix with the agency/pack name for
   packs, e.g. `acme-…`), a human title, and the `description` (what + "Use when…").
2. **Stages** — table: # → stage name → what happens (interview or produce) → output file →
   what the owner approves. 3–8 stages; the first usually gets clarity, the last packages or
   hands off.
3. **Hand-offs** — which other agents it hands work to (by name from `list_agents`) and when.
4. **Memory** — collections (name, key if any, shared or not, what goes in), plus which shared
   collections it reads.
5. **Reference files** — checklists, method docs or examples to include.
6. **Guide** — how people will talk to it: a one-line summary, when to use it, what to have
   ready, 3 example requests in the owner's own words, and roughly how long it takes.
7. **Destination** — `local` or a pack from `list_packs`. If they need a new pack, propose
   its name and where to create it (`new_pack`).

End with **Open questions**.
