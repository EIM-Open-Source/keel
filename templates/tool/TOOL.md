---
# Folder name and name must match: lowercase words with hyphens. In a pack, prefix it (acme-crm-lookup).
name: my-tool
title: My tool
# What it does and when to use it. The AI reads this to decide when to call the tool.
description: Looks up ... in ... Use it when ...
# read: only looks things up. write: changes things in Keel. external: sends, posts or changes
# something outside Keel (needs the owner's OK every time).
effects: read
# Any program: Keel sends the inputs as JSON on stdin and reads JSON from stdout.
# {python} is Keel's own Python (so `from keel.toolkit import run` works). Other examples:
#   command: ["node", "tool.mjs"]     command: ["bash", "tool.sh"]
command: ["{python}", "tool.py"]
# Or, instead of command, a web API call with no code:
# http:
#   method: GET
#   url: "https://api.example.com/v1/customers"
#   headers: {Authorization: "Bearer {secret.EXAMPLE_API_KEY}"}
#   query: {email: "{input.email}"}
timeout: 60
# Names of secrets the tool needs (API keys...). The owner sets them in the dashboard; the tool
# gets only these, as environment variables (command) or {secret.NAME} (http).
secrets: []
inputs:
  query:
    type: string        # string, integer, number, boolean, array, object
    description: What to look for
    required: true
  limit:
    type: integer
    description: Most results to return
    default: 10
---

What it returns, when to use it, and when not to. Keep it short: the AI reads this every time.
