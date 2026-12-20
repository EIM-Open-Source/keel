---
name: clarity-report
title: Clarity report — what to build next
output: 06-clarity-report.md
checkpoint: true
---

Goal: turn the interview into a clear direction, an updated business profile, and work for
the other agents. Use only what the founder said in the earlier stages of this run.

Write:

1. **In one sentence** — what this business is best at and for whom.
2. **What's working** / **what's not** — 3 bullets each, with evidence.
3. **The main constraint** and why it matters most.
4. **What to build next** — the 1–3 most valuable things (an offer, an outreach system, a
   content engine, a referral process, an event series…), each with *why*, *first step* and
   *how we'll know it worked*.
5. **90-day focus** — one goal, the weekly rhythm to get there, and what to stop doing.
6. **Updated business profile** — a complete replacement for the business profile, in the
   same headings as the current one, filled in from everything learned. Put it in a fenced
   block whose info string is `business-profile`:

   ```business-profile
   # Business profile
   ...
   ```

7. **Hand-offs** — work for other agents, as a fenced block whose info string is `handoffs`,
   containing a JSON array. Use only agents from `list_agents` (e.g. `offer-agent`,
   `blog-agent`, `event-agent`). Each item needs `agent`, `title`, `brief` (everything that
   agent needs to start, including the relevant facts and customer quotes from this
   interview) and `why`:

   ```handoffs
   [
     {"agent": "offer-agent", "title": "Package the bookkeeping clean-up as a fixed-price offer",
      "brief": "...", "why": "..."},
     {"agent": "blog-agent", "title": "Post: 5 signs your books need a clean-up",
      "brief": "...", "why": "..."}
   ]
   ```

When the founder approves this stage, the profile is updated and the hand-offs go on the
board. Tell them that before asking for approval. After approval, save the most useful
customer quotes to `customer-voice` and the key findings (constraint, what works, decisions)
to `insights` with `remember`, so every agent can use them.

End with **Open questions** for the founder.
