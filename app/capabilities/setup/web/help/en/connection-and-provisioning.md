---
topic: connection-and-provisioning
title: Connection and Provisioning
surfaces: [help-centre, setup-connection, setup-provisioning]
order: 40
---

## Connection and Provisioning

The last two steps connect the models and bind the book.

### Step 4 — Connection & models (`/setup/connection`)

Two faces, probed by value:

- **Language model** — choose how the atelier reaches a model: a catalog model downloaded locally, or your own endpoint (**Base URL**, **Model**, optional **API key** — "Stored encrypted; only the mask is ever shown"). The step tests the connection before it accepts it; a failed probe says why, and the gate hint explains what remains blocked until a model answers.
- **Embedding** — "For source search in the knowledge base": a catalog model (downloaded with checksums; some require accepting their terms, e.g. "I accept the Gemma terms") or your own endpoint by Model ID, with optional dimensions and key. Inside the container the hint names `host.docker.internal:11434/v1`; outside, `127.0.0.1`.

**Continue without AI** is an honest door: the wizard can be finished with the local fake driver, and models can be configured later under AI rules.

### Step 5 — Provisioning & start (`/setup/provisioning`)

Provisioning posts the one setup write and shows the bound checklist filling in: novel basis & metadata loaded, chapter structure taken from the template (or created blank), tonality matrix & causality guardian active, page layout & typography calibrated — **Ready (100%)** when the last item lands. Failures name their cause (the local service is not reachable, answered with a status, or did not answer in time) and offer **Retry**; a re-run that races an already-completed setup is recognised rather than duplicated.

**Back to step 1 (basis)** is the way out if something is wrong. When provisioning completes, the finish doors lead to the workspace and the lore graph, and every setup address redirects to the bookshelf from then on.
