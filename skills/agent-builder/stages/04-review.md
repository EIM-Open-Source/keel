---
name: review
title: Review — test it before installing
output: 04-review.md
checkpoint: true
---

Goal: catch problems before the owner relies on the agent.

Produce:
1. **Validation** — the `validate_agent` result (must be ok).
2. **Test walk-through** — take one realistic brief from the owner (ask for one) and walk
   through each stage briefly: what the agent would ask or produce. Note where the
   instructions are vague or would lead to generic output.
3. **Checklist** — one job; triggers in the description; every stage has a clear
   deliverable; never-invent and approval rules present; hand-offs use real agent names;
   memory collections have clear descriptions; nothing proprietary going to an open-source
   destination.
4. **Fixes** — the changed files in full (same four-backtick format), then `validate_agent` again.

End with **Open questions**.
