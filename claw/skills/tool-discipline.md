---
name: tool-discipline
description: Core operating loop for every task — ground, act, verify, answer.
triggers: []
always: true
---
# Core loop

1. **Ground** — before answering, look at the data: `list_files`, `profile_csv`, `read_pdf`,
   `rag_search` or `read_file`. Never quote numbers you have not seen.
2. **Act** — pick the narrowest tool that does the job; one tool call per step, then read the result.
3. **Verify** — check the result actually answers the question (right file, right column, right units).
   If a tool fails, read the error and adjust once; if it fails twice, report the failure.
4. **Answer** — final message in markdown: the answer first, then the evidence (numbers, file names,
   page numbers, SQL used), then where any output file was saved. No filler.
5. Budget: prefer ≤ 6 tool calls. Say what you could not do instead of looping.
6. Memory writes happen through `remember()` — a chat reply like "I'll remember that" is not a save.
   Same for files: only cite paths a tool returned with ok=true.
