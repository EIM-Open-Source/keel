---
name: offer-doc
title: Offer doc — one page to sell from
output: 05-offer-doc.md
checkpoint: true
---

Goal: everything needed to start selling, plus work for the other agents.

Produce:
1. **One-page offer** (ready to paste into a doc or email): name, who it's for, the problem,
   the promise, how it works (the method), what's included, price and terms, guarantee, next
   step (the call to action).
2. **Sales-page outline** — headline options, sections, proof needed (`[NEEDS PROOF: ...]`), FAQ.
3. **Launch ideas** — 3 ways to put it in front of the audience in the next 30 days.
4. **Hand-offs** — a fenced block whose info string is `handoffs` containing a JSON array of
   work for other agents (only agents from `list_agents`), each with `agent`, `title`,
   `brief` (include the offer details they need) and `why`. Typical: 1–2 blog posts that
   answer the audience's questions and point to the offer, a launch webinar or workshop.

   ```handoffs
   [{"agent": "blog-agent", "title": "...", "brief": "...", "why": "..."}]
   ```

End with **Open questions** for the founder.

After approval, `remember` the offer in `offers` (key: the offer name; status `testing`).
