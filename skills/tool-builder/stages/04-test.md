---
name: test
title: Test — run it for real
output: 04-test.md
checkpoint: true
---

Goal: proof that it works on the owner's real example.

1. Install it where the owner chose: `install_tool` (destination "local" or the pack name).
   Use overwrite=true when re-installing after a fix.
2. If it needs secrets, ask the owner to add them in the dashboard — Tools → the tool → Secrets
   (or `keel tool secret NAME` in a terminal). Wait until they say it's done. Never ask for the
   value in chat.
3. `run_tool` with the example from stage 1, then with one case that should find nothing and
   one with bad input. For an `external` tool: show exactly what a test run will send, and only
   run it with confirm=true after the owner agrees (suggest a test channel or test record).
4. Fix and re-install until the results match the example.

Write: each test (inputs → result, trimmed), what you changed, and whether it now matches the
expected answer from stage 1.
