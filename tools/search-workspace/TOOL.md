---
name: search-workspace
title: Search everything Keel knows
description: Searches the business's own knowledge in Keel — every agent's saved work (clarity reports, offers, posts, event plans), agent memory and the business profile — for words or a phrase. Use it before asking the owner something they may already have told an agent.
effects: read
command: ["{python}", "tool.py"]
inputs:
  query:
    type: string
    description: Words to look for (every word must appear)
    required: true
  where:
    type: array
    description: Any of documents, memory, profile (default all three)
  limit:
    type: integer
    description: Most results per place
    default: 10
---

Returns matches with a short snippet and where each one came from (run number and agent, memory
collection, or the business profile). Use `read_document` to read a whole document it finds.

Good for: "what did we decide about pricing?", "have we written about onboarding before?",
"what did the clarity interview say about referrals?".
