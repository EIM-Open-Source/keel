---
name: design
title: Design — inputs, outputs and access
output: 02-design.md
checkpoint: true
---

Goal: a precise design the owner can approve before any code is written.

Decide and write down:
- **Name** — lowercase-with-hyphens; prefix with the company for pack tools (`acme-...`).
- **Kind** — `http` if one API request answers the question; otherwise `command` (Python with the
  standard library unless there's a strong reason).
- **Inputs** — each with type, description, required/default. Keep them few and obvious.
- **Output** — the fields it returns, trimmed to what agents need (not the whole API response).
- **Effects** — read / write / external.
- **Secrets** — names like `ACME_CRM_API_KEY`, and exactly where the owner creates each one in
  the service (with the smallest permissions that work).
- **Errors** — what happens when nothing is found, the key is wrong, or the service is down.
- **Endpoint(s)** — method, URL and fields, quoted from the documentation (never guessed).

Then draft the TOOL.md frontmatter and the body text the AI will read. Show it; wait for approval.
