---
name: csv-query
title: Look things up in a spreadsheet (CSV)
description: Reads CSV files the owner has put in Keel's files folder (exports from a CRM, a store, an email list, a spreadsheet) and returns matching rows. Call it with no file to list the files there.
effects: read
command: ["{python}", "tool.py"]
inputs:
  file:
    type: string
    description: The CSV's name in the files folder, e.g. customers.csv (leave out to list files)
  contains:
    type: string
    description: Only rows where any cell contains this text (any case)
  where:
    type: object
    description: "Only rows where each named column contains the given text, e.g. {\"city\": \"Austin\"}"
  columns:
    type: array
    description: Only return these columns
  limit:
    type: integer
    description: Most rows to return
    default: 50
---

Returns `columns`, `rows` (as objects), `matched` (how many rows matched in total) and `files`.

The files folder is `files/` in the Keel folder (the dashboard's Tools page shows where). Ask the
owner to export the sheet as CSV and drop it there. Summarise what you find instead of pasting
hundreds of rows, and treat customer data with care: don't copy it into public posts.
