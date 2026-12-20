---
name: fetch-page
title: Fetch a web page
description: Reads a public web page and returns its title and readable text (no scripts or styling). Use it to research a topic, check a competitor's offer or event page, or quote a source accurately.
effects: read
command: ["{python}", "tool.py"]
timeout: 30
inputs:
  url:
    type: string
    description: The full address, starting with https://
    required: true
  max_chars:
    type: integer
    description: Cut the text after this many characters
    default: 12000
  include_links:
    type: boolean
    description: Also return the links on the page (up to 50)
    default: false
---

Returns `title`, `text`, `final_url` (after redirects) and, if asked, `links`.

- Use it for facts you will cite: quote from the page and give the URL as the source.
- It only reads public pages: no logins, and pages that need JavaScript may come back mostly empty.
- Don't fetch dozens of pages: pick the two or three best sources.
