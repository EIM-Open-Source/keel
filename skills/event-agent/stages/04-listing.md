---
name: listing
title: Listing — the public event page
output: 04-listing.md
checkpoint: true
---

Goal: write the event page that makes the right people register.

Produce:
1. **Event page copy** in Markdown: title, subtitle/hook, "Who it's for", "What you'll learn
   / get", agenda summary, speakers (bios as placeholders if not supplied), logistics,
   FAQ (3–5), registration CTA.
2. **Cover image brief:** concept + generator prompt (1:1 and 16:9) + alt text.
3. A fenced ```json block, the structured listing used by publishing integrations, with keys:
   `name`, `summary` (≤ 160 chars), `description_markdown`, `format` ("virtual" | "in_person" | "hybrid"),
   `start_at` and `end_at` (ISO 8601 with offset, or null if not yet confirmed), `timezone`
   (IANA, e.g. "America/New_York"), `location` ({"type": "virtual"|"venue", "address": str|null,
   "meeting_url": str|null}), `capacity` (int|null), `ticketing` ({"type": "free"|"paid",
   "tiers": [{"name","price","currency"}]}), `require_approval` (bool),
   `registration_questions` (list of str), `tags` (list of str), `cover_image_alt`.
