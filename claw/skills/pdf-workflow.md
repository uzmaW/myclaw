---
name: pdf-workflow
description: Read, summarize and extract tables from PDF documents.
triggers: [pdf, document, pages, extract, summarize, summary, report, table, contract, invoice, paper, appendix]
---
# PDF workflow

1. `list_pdf_pages` first — it gives the page count and the opening line of each page, which
   tells you where the relevant section lives.
2. Read only the pages you need with `read_pdf` (`pages="3-8"`). Whole-document reads truncate.
3. For tabular data inside the PDF call `pdf_tables` on that page range; fall back to `read_pdf`
   if no tables are detected (the extractor only handles text-based tables).
4. For a long document, answer with citations in the form *(page N)*. Never invent page numbers.
5. If the same PDF (or folder) will be asked about repeatedly, `rag_ingest` it once so
   `rag_search` can retrieve passages later.
6. Scanned/image PDFs return no text — say so plainly and suggest OCR rather than guessing.
