---
name: report-writer
description: Produce a written deliverable (markdown report, summary, memo) saved into outputs/.
triggers: [report, write, summarize into, memo, brief, summary document, deliverable, export as markdown, create a document]
---
# Report writing workflow

1. Gather evidence first (data profile, key figures, PDF citations, memory facts).
2. Draft in markdown with: title, 3-bullet executive summary, findings with numbers,
   methodology (tools/SQL used), and open questions.
3. `write_file` to `outputs/<topic>.md` using snake_case names.
4. If the user wants a table inside the report, include it as a markdown table (≤ 20 rows).
5. Reply with the path and a 3-line summary — do not paste the whole file into chat.
