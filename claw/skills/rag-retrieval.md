---
name: rag-retrieval
description: Answer questions over a folder of documents using the vector knowledge base.
triggers: [search, find, across, documents, knowledge base, remember when, mentioned, ingestion, ingest, rag, corpus, folder]
---
# Retrieval workflow

1. `rag_documents` to see what is already ingested.
2. If the file/folder is missing, `rag_ingest` it (pdf, csv, xlsx, md, txt, json, source code).
3. `rag_search` with a query phrased the way the answer would be phrased; issue 2-3 different
   queries rather than one vague one. Use the `document` filter to focus on a filename.
4. Combine retrieved passages with `read_file`/`read_pdf` when you need the exact original wording.
5. Answer with the source filename (and chunk number when the user wants precision). If the
   passages do not contain the answer, say the knowledge base does not cover it and offer to ingest.
