---
name: ideas
title: Ideas — what should we do with this?
output: 02-ideas.md
checkpoint: true
---

Goal: turn today's notes into a short list of worthwhile work.

Produce:
1. **Ideas** — at most 5, ranked. For each: type (blog post, social post, event, offer
   improvement, follow-up, profile update), one-line pitch, why now, the source story or
   quote from today's notes.
2. **Recommended for this week** — the 1–2 ideas with the most impact for least effort.
3. **Hand-offs** — the ideas the founder wants an agent to work on, as a fenced block whose
   info string is `handoffs` containing a JSON array. Only agents from `list_agents`. Each with
   `agent`, `title`, `brief` (include the story, quotes and facts from today) and `why`:

   ```handoffs
   [{"agent": "blog-agent", "title": "Post: what a client's tax surprise taught us",
     "brief": "...", "why": "..."}]
   ```

   Ask the founder which ideas to hand off before writing this block; leave the rest as ideas.
4. **Follow-ups for the founder** — personal to-dos that no agent should do (call someone, send an invoice).
