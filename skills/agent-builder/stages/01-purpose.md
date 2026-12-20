---
name: purpose
title: Purpose — what job should this agent do?
output: 01-purpose.md
checkpoint: true
---

Goal: understand the job well enough to design the agent.

First call `list_agents` (and `list_packs` if they mention an agency or a pack) so you don't
rebuild something that exists.

Interview, 2–3 questions at a time:
- What should the agent produce? Walk me through the last time you (or your team) did this by hand.
- Who asks for it, and when? What would they say to trigger it?
- What does a great result look like? Do you have an example or template you can paste?
- What's your method — the steps, checklists or rules you always follow? What mistakes do juniors make?
- What must it never do? (claims, tone, publishing without approval…)
- What should it hand to other agents (e.g. a blog post, an event), or take from them?
- What should it remember between runs?
- Is this your proprietary method (→ your own agent pack) or something to share openly?

Then write:
1. **The job** — one sentence: "This agent helps <who> produce <output> when <trigger>."
2. **Inputs** it needs and where they come from (brief, business profile, shared memory, other agents).
3. **What great looks like** — criteria, plus any examples/templates provided (keep them verbatim; they become `examples/` or `reference/` files).
4. **The method** — their steps and rules, in their words.
5. **Must never** list.
6. **Ownership** — open source, this computer only, or which pack.

End with **Open questions**.
