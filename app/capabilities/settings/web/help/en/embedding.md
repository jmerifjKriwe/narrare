---
topic: embedding
title: Embedding
surfaces: [help-centre, settings-embedding]
order: 40
---

## Embedding

Section **3. Embedding** of AI rules is the language understanding behind search and knowledge: "choose a model from the catalog or set up your own endpoint." The **Active profile** card shows the current profile's source (app catalog, endpoint or environment), its dimension count and whether its license was accepted.

### The model catalog

**Model catalog** entries are downloaded only when you need them: "The download runs with checksums and needs disk space." Cards distinguish **Not downloaded**, downloading with progress, **Verified**, failed (with **Retry**), partial downloads, and license state — a missing license blocks activation until accepted (**I accept the Gemma terms** where the model's terms require it). **Activate** switches the active profile.

### Your own endpoint

**Create an endpoint profile** targets "Ollama, llama.cpp, vLLM or a cloud endpoint": name, **Base URL**, **Model ID**, optional dimensions and an optional API key ("Stored encrypted; only the mask is ever shown"). Inside the container the host is `host.docker.internal:11434/v1`; outside, `127.0.0.1` — the form's hint says so.

### Profiles and re-embedding

**Profiles** lists every embedding profile with what it has embedded, its last check (**Last checked**, or **Never checked** / **Last check failed**) and **Test** / **Retest** actions; deleting the active profile is refused, with the reason stated. When the profile changes, documents on the old generation are stale: the section reports the move (**Re-embedding is running — {moved} of {total}**), a stop keeps moved documents moved (**Start again** resumes), and finished moves are searchable immediately. With no embedding model set up at all, search and ingestion wait for one.
