---
name: clarity-report
title: Clarity report — what to build next
output: 04-clarity-report.md
checkpoint: true
---

Goal: turn the session into a clear direction, an updated business profile, and work for
the other agents. Use only what the founder said in the earlier stages of this run. Keep the
report about the focus they chose; don't pad it with areas you didn't discuss.

Write:

1. **What we looked at**: the focus and the outcome the founder wanted, in one or two lines.
2. **In one sentence**: the main insight from this session.
3. **What's working** / **what's not**: up to 3 bullets each, with evidence.
4. **What to do next**: the 1–3 most valuable moves (an offer, an outreach system, a
   content rhythm, a referral process, a new agent…), each with *why*, *first step* and
   *how we'll know it worked*.
5. **90-day focus**: one goal, the weekly rhythm to get there, and what to stop doing.
6. **Next clarity session**: the area worth exploring next time, if one came up.
7. **Updated business profile**: a complete replacement for the business profile, in the
   same headings as the current one. Keep everything already there and add or correct only
   what this session learned. Put it in a fenced block whose info string is `business-profile`:

   ```business-profile
   # Business profile
   ...
   ```

8. **Hand-offs**: work for other agents, as a fenced block whose info string is `handoffs`,
   containing a JSON array. Use only agents from `list_agents` (e.g. `offer-agent`,
   `blog-agent`, `event-agent`). For an agent or tool idea from the insights that no agent
   covers, hand off to `agent-builder` (a new agent) or `tool-builder` (a tool to reach a system
   or data), with the repeated work described in the brief. Each item needs `agent`, `title`,
   `brief` (everything that agent needs to start, including the relevant facts and customer
   quotes from this session) and `why`:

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
customer quotes to `customer-voice` and the key findings (focus, real issue, what works, decisions)
to `insights` with `remember`, so every agent can use them.

End with **Open questions** for the founder.
