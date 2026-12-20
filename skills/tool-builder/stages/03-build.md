---
name: build
title: Build — write and check the files
output: 03-build.md
checkpoint: true
---

Goal: complete, valid files.

1. Write the files: `TOOL.md` and, for a command tool, the code (`tool.py` using
   `keel.toolkit`). Keep the output small and readable. Handle the error cases from the design
   with `fail("...")` messages that tell the owner what to fix.
2. Never put a secret value in any file. Read secrets from the environment (command tools) or
   `{secret.NAME}` (http tools).
3. Call `validate_tool` with the name and files map. Fix every problem and validate again.

Write: the full content of each file (in code blocks, labelled with the file name) and the
validation result. Explain in two or three plain sentences what the code does.
