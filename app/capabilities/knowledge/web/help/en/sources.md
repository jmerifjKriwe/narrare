---
topic: sources
title: Sources and Research
surfaces: [help-centre, knowledge-sources]
order: 50
---

## Sources and Research

The sources archive (`/novels/$novelId/knowledge/sources`, **Sources & Research**) is the research apparatus: "Manage your primary sources, papers and notes. Find relevant passages in your texts through semantic search." The documents belong to the library, never to a single entity.

### Uploading documents

- **Upload document** ingests text files (.txt, .md) up to the 1 MB limit. An empty file, an oversized file or a wrong type is refused with the reason named before anything is sent.
- **Uploaded documents** lists each document with its file count, chunk count and upload date. Deleting a document confirms that it goes "with {n} chunks" and that search will no longer find its text.

### Semantic search

- The search box runs a **Local vector search (pgvector)** over the chunks: "Enter a search term or a question about the content…" **Search** returns **Search results by relevance**, each hit ranked (**Rank {rank}**, **{n} hits found**) with a path back to the passage. **Show in the original document** is marked "Not available yet".
- Your documents are split into chunks here, and the resulting vectors are stored and searched locally in pgvector. How a chunk becomes a vector depends on the configured embedding profile: a downloaded catalog model computes it on this machine, while a remote (`openai-compatible`) profile sends the chunk text — at ingest and re-embed — and your search text — at search — to the configured endpoint. With a remote profile, only the vector storage is local.
- **Automated fact-check & causality comparison** and **Automatic footnote & citation linking** are marked "Not available yet".

### When the embedding model changes

Documents embedded under an older model sit "on the old generation" and are excluded from search and chat. The page offers **Re-embed ({n})** to move them: moved documents are searchable again immediately, a stopped run keeps what it already moved, and **Start again** resumes. With no embedding model set up, search and ingestion wait for one — the page says exactly that and points to the model catalog.
