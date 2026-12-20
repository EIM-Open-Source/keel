---
name: need
title: Need — what should the agents be able to do?
output: 01-need.md
checkpoint: true
---

Goal: agree on one ability worth building, with a concrete example.

1. Call `list_keel_tools` and recall `integrations` / `tool-ideas` memory. If an existing tool
   (or a CSV export + `csv-query`) already does the job, say so and stop here unless the owner
   still wants a dedicated tool.
2. Ask, a few questions at a time:
   - What should the agent be able to find out or do? Which agent needs it, at which stage?
   - Where does that information live (which service, file or database)? Do they have API
     access, or can they export it?
   - One real example: "Given ___, it should return ___."
   - Does it only read, or would it send, post, buy, change or delete something? (Prefer read.)
   - Is it specific to their company (→ their private pack) or generally useful (→ could be
     shared open source)?
3. If they give API documentation, read the relevant page with `fetch-page`.

Write:
- **The ability** — one sentence.
- **Used by** — agent(s) and stage(s).
- **Example** — input → expected output, from the owner's real case.
- **Source** — service/file, how it's accessed (API, export), documentation link.
- **Effects** — read / write / external, with why.
- **Where it lives** — "My tools" or a named pack.
- **Not in scope** — what this first version won't do.
