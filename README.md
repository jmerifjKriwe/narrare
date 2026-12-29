<p align="center">
  <img src="assets/logo/icon.svg" alt="" width="96">
</p>

# Narrare

[![CI](https://github.com/jmerifjKriwe/narrare/actions/workflows/ci.yml/badge.svg)](https://github.com/jmerifjKriwe/narrare/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.14+](https://img.shields.io/badge/Python-3.14%2B-blue.svg)](https://www.python.org/downloads/)
[![GHCR Pulls](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fghcr-badge.elias.eu.org%2Fapi%2Fjmerifjkriwe%2Fnarrare&query=downloadCount&label=GHCR%20Pulls&logo=docker&color=2496ed)](https://github.com/jmerifjKriwe/narrare/pkgs/container/narrare)

> Local-first, AI-assisted creative writing. Bring your own model — cloud or local.

**Pre-1.0** · Available as a container image only. No desktop app or installer. [Roadmap](ROADMAP.md) · [Quick start](#quick-start)

Narrare is a writing environment for novels that runs on your machine or a server you operate.
Draft a scene, check a character's history and trace the consequences of a plot twist
without leaving your book.

<img src="assets/screenshots/20-workspace-rebuilt.png" alt="The scene-centric workspace with the explorer, editor and docks together" width="800">

<img src="assets/screenshots/21-workspace-rebuilt-dark.png" alt="The same workspace in the reader's stored dark theme" width="800">

## Writing & Zen

Pick a demo novel from the shelf or start your own. Arrange chapters and scenes in
the explorer, set a daily word goal and track your progress. The editor saves as you
pause. Press `F9` to hide the panels and focus on the prose.

<img src="assets/screenshots/22-zen.png" alt="The prose alone, with the explorer and docks out of the way" width="800">

**Continue writing** suggests the next lines in grey. Give it a direction like
“more tension”, then press `Tab` to keep the suggestion or `Esc` to dismiss it.
[Watch: Keep the good line](assets/video/writing-continuation.mp4)

## Knowledge

Keep dossiers on people and places, map relationships in the lore graph and search
your reference material. Review facts extracted from a chapter before adding them
to a dossier, or check the whole novel for contradictions.

<img src="assets/screenshots/25-dossiers.png" alt="The novel's knowledge organized as dossiers with a character's dossier open" width="800">

[Watch: From conversation to canon](assets/video/entity-interview.mp4)

## Planning

Arrange chapters on a storyboard, link events on the timeline to their chapters and
follow the chain of cause and effect. For each scene, sketch the goal, conflict,
resolution and beats before you write.

<img src="assets/screenshots/27-causality.png" alt="The planned chain of cause and effect behind the story" width="800">

[Watch: Keep the plot honest](assets/video/keep-the-plot-honest.mp4)

## Settings & prompts

Choose a language and theme, assign models to individual tasks and set AI rules
for each book. Compare a prompt with the original, preview it with its variables
filled in and test it with your model before saving.

<img src="assets/screenshots/28-settings-hub.png" alt="Language, appearance and the author profile" width="800">

<img src="assets/screenshots/30-prompts.png" alt="The prompt catalog beside the selected prompt's editor and template" width="800">

## AI assistant

The **entity interview** asks about a character, place or object and drafts an entry
for your knowledge base that you can review before saving.

<img src="assets/screenshots/33-entity-interview.png" alt="An answered interview and the proposal it built" width="800">

[Browse all screenshots, including dark mode](docs/screenshots/README.md)

<details>
<summary>How the screenshots and videos were made</summary>

The videos use the English interface. The writing and interview demos use
deterministic model stand-ins. The planning demo makes no provider calls.

Some frames use deterministic stand-ins at the model boundary (the development fake,
which now serves only under `NARRE_ALLOW_FAKE=1`): the dossiers frame shows extraction
output from the fake extraction provider, the knowledge-dock frame shows a finding from
the fake consistency provider and the extracted cast, the AI-rules frame shows the fake
provider card, both interview frames show stand-in replies, both graph frames show the
extracted cast, and the continuation frame uses the chat stand-in.

</details>

## Why local

Your manuscripts, notes and embeddings live in your own PostgreSQL database with
`pgvector`. Narrare has no accounts, hosted service or telemetry. You can write
without AI, or run language and embedding models on your machine or home network.
No cloud provider is required, and there is no local-only lock: Narrare is usable
cloud-free, including with your own LAN model, and can also combine local and
external services.

**Two data paths.** Text and embeddings are configured separately and resolve
independently:

- **On your machine or home network.** Point an OpenAI-compatible text or
  embedding endpoint at `localhost`, `127.0.0.1`, `::1`, `host.docker.internal`
  or a LAN host running Ollama, LM Studio, llama.cpp, vLLM or another
  OpenAI-compatible server. Prompts, source text and embeddings stay on that
  machine or network. The embedding catalogue also offers an in-process ONNX
  model that needs no network once downloaded.
- **Optional external providers.** You can choose a cloud provider for a task or
  for embeddings. A cloud text model receives the prompts and relevant text of
  that task; a cloud embedding service receives the text it indexes, every
  search query and every chat question. External top models may give better
  results on some tasks than a smaller local model; that advantage depends on
  the task and the model, and it is a choice, not a requirement.

**Which provider serves.** The fallback is only a cascade; Narrare has no
automatic switch between cloud and local and does not retry a failed call on
another provider.

- **Text, per task:** with AI switched off, the user's switch answers before
  every tier: every task row reads as not configured with no token allowance,
  normal AI actions (continuation, chat, extraction, the consistency check, the
  interview) are refused with the AI-switched-off error, and the diagnostics
  driver reads *AI disabled*. Explicitly clicked connection tests in
  **Settings → AI rules** are not gated by the switch: they still send a short
  fixed probe text to the configured model. Otherwise the task's own assignment
  wins, then an assignment on another task of the same capability segment, then
  the default model, then the environment tier, then nothing and the surface
  says no model is configured.
- **Embeddings:** with AI switched off, embedding resolution answers AI disabled
  before the active profile or the environment tier, so source search and
  ingestion are refused; explicitly clicked embedding tests in **Settings → AI
  rules** are not gated by the switch and still send a short fixed probe text to
  the configured endpoint. Otherwise the active embedding profile serves, then
  the environment tier, then unconfigured and search and ingestion say so.

**Endpoint rules.** Only `localhost`, `127.0.0.1`, `::1` and
`host.docker.internal` work without a key; every other host needs one,
including another private IP literal on the LAN even over `http://`. For a
provider profile, `http://` is accepted only for a private IP literal or an
exact local name, while public and suffix-named hosts need `https://`; the
environment tier accepts `http://` on any host, keyless for those four and
with a key elsewhere. The exact rules are in the
[installation guide](docs/user/install.md#data-paths-and-providers).

**Settings → AI rules** shows what answers: the tasks section resolves each
task row through the same cascade and shows its effective chip (a stored model's
name on hover, the offline fake mark, or *Not configured*); **Embeddings** shows
the active profile or that the environment serves; and the diagnostics panel
reports the driver state (configured, fake, unconfigured or AI disabled). A task
row that falls through to an environment-backed real text model has no stored
profile name, so its chip shows only the effective token allowance (the balanced
4,096-token default) with no hover name, no fake mark and no *Not configured*
label, and the diagnostics driver reads *configured*; verify that model and
endpoint in the deployment's `NARRE_LLM_MODEL` and `NARRE_LLM_BASE_URL`.
The setup details and endpoint examples are in
[Installation](docs/user/install.md#data-paths-and-providers).

If you choose a cloud provider for a task, it receives the prompts and relevant
text for that task. A cloud embedding service also receives the text it indexes.
Narrare's AI usage accounting stores no prompts, answers or per-call logs: usage
is kept as anonymous totals. Saved conversations, proposals, scenes and other
generated book content stay as book or session data under their own deletion
rules, and deleting a book removes its AI records and jobs from the database,
while backups and logs outside the app keep older copies until you rotate them
([retention, deletion, and the limits of backups](docs/user/install.md#retention-deletion-and-the-limits-of-backups)).
[Watch: From first open to ready](assets/video/first-start.mp4)

## Quick start

Install Docker with Compose. Download `docker-compose.release.yml` from the
[GitHub Release](https://github.com/jmerifjKriwe/narrare/releases) into an empty
directory. Follow [The Compose installation](docs/user/install.md#the-compose-installation)
to set the key and database credentials, then [New installation](docs/user/install.md#new-installation)
to initialise the database and remove the one-time declaration after startup.

If this is an existing PostgreSQL 17 installation, follow [the manual move](docs/user/install.md#moving-an-existing-installation-from-postgresql-17)
instead. After successful startup, open <http://localhost:8000>. You can skip
AI setup and add models later under **Settings → AI rules**. Keep a separate copy
of `NARRE_SECRET_KEY` in a password manager; without it, you cannot decrypt saved
provider keys.

## Documentation

- [User guide](docs/user/guide.md) — setup, writing and model providers
- [Installation](docs/user/install.md) — databases, Unraid, upgrades and restores
- [Reverse proxy and TLS](docs/user/reverse-proxy.md) — securing remote access
- [Import and export](docs/user/import-export.md) — shelf exports and API imports
- [Glossary](docs/user/glossary.md) — terms used in the app
- [Troubleshooting](docs/user/troubleshooting.md) — startup and connection errors
- [App index](docs/user/INDEX.md) — screens and requirements, including Notes

## Contributing

See the [contributor quickstart](docs/dev/QUICKSTART.md) and [contribution guide](CONTRIBUTING.md).
Run [targeted checks](TESTING.md#local-feedback) locally. PR CI runs the broader checks.

## Security

Report vulnerabilities privately as described in the [security policy](SECURITY.md).
Narrare has no login. Keep its port private.

## License

[MIT License](LICENSE) · © 2026 Narrare Contributors

## Acknowledgements

See [third-party notices](THIRD-PARTY-NOTICES.md) for the open-source projects Narrare uses.
