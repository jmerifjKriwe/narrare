# Narrare user guide

Narrare is a local-first writing environment for novels. It runs on your own
machine, keeps the manuscript and the knowledge base in your own PostgreSQL, and
needs no account. The model is optional for a first look and configurable when
you want real prose.

This guide covers the application as it exists today: the first-run setup, the
bookshelf, the writing workspace, continuation, Zen mode, providers and the
other surfaces. It is not the generated inventory of screens; that is
[the capability index](INDEX.md). Installation, upgrade and restore are in
[Installing Narrare](install.md). When a message blocks you, the
[troubleshooting page](troubleshooting.md) names the causes and the fixes, and
the [glossary](glossary.md) explains the vocabulary used here and in the
interface.

## Start here

You need a running Narrare instance and a browser. The
[installation page](install.md) covers the container image, the database with
`pgvector`, and the first start. Once it is running, open the address it serves
(`http://localhost:8000` for the compose install) and the application is ready.

There is one local user, one database and one machine. Narrare has no sign-in,
no hosted account and no telemetry. The only feature that sends story content
away from the machine is a configured model provider; with a local endpoint the
prose stays where it is.

A fresh instance lands on the welcome screen. You do not have to configure a
model first: the setup wizard's connection step can connect one, and its
„Ohne KI fortfahren" (continue without AI) way sets Narrare up without one —
normal AI actions then report that AI is switched off and link to
**Settings → AI rules**, while explicitly clicked connection tests there can
still probe a configured provider with a short fixed diagnostic text. Connect a
real provider there when you want the model to write with you;
that is described under [Providers, models, and output profiles](#providers-models-and-output-profiles).

Some controls are visible but disabled and carry a "Not available yet" note.
This guide leaves those out and never presents them as working.

## First run: the setup wizard

![The first-run welcome: start a new work or choose a demo](../../assets/screenshots/24-welcome-setup.png)

The welcome screen offers three ways in:

- **Open a new work** starts the five-step setup: the project basis, the
  dramatic structure, the AI partner rules, the connection, and provisioning.
  It takes a few minutes and ends with a book on the shelf.
- **Explore a curated world** opens the same wizard with one of three demo
  novels preselected. A demo arrives with its chapters and cast already in
  place.
- **Bring an existing manuscript** is disabled in this build and says so. There
  is no manuscript import surface yet.

The wizard's steps:

1. **Project basis and template.** Choose a blank canvas or one of the curated
   templates. On the blank path you enter a working title, one or more genre
   pills, and a target length; the cover preview follows the title as you type.
   On a template path the title and genre come from the template and are shown
   as bound fields.

   ![The basis step: a working title, two genres and the live cover preview](../../assets/screenshots/45-setup-basis.png)

2. **Structure.** Pick one of five dramatic forms: the classic three-act arc,
   the Hero's Journey, the Save the Cat beat sheet, the five-act structure, or
   the seven-point story structure. Also pick an author typology — the Explorer
   (pantser), the Hybrid (plantser) or the Architect (plotter) — which sets the
   posture the assistant is meant to take. The step previews the tension curve
   and the target length.
3. **AI partner and causality rules.** Choose the assistant's role (silent
   archivist and fact-checker, atmospheric co-author, Socratic editor, or
   experimental sparring partner) and a canon strictness from 1 (free) to 5
   (zero tolerance). These are project defaults; the same answers are editable
   later in the atelier defaults on **Settings** and per book in the book
   settings.
4. **Connection („Verbindung").** This step asks which models Narrare uses.
   The **Language model** half takes a preset — its base URL arrives
   prefilled — or your own endpoint entry („Benutzerdefiniert") with base
   URL, API key and model id; **Check connection** asks the endpoint
   and reports the latency or the failure. The **Embedding** half powers the
   source search: pick an entry from the catalogue and download it — the Gemma
   entry unlocks once you accept its licence terms — or switch the half to
   your own endpoint. The step's gate is honest: **Continue to step 5** unlocks
   only once both checks are green. The explicit way past is the **Continue
   without AI** link. It opens a confirmation („Ohne KI fortfahren?") that
   names what stays off — continuation, extraction, the consistency check, the
   interview and the source search — and its acknowledged **Continue** sets
   the instance up without AI. Nothing is lost by it: AI can be turned back on
   at any time under **Settings → AI rules**.
5. **Provisioning and start.** This is the only step that writes. It creates the
   user, the novel and, for a template, its chapters — carrying the connection
   the previous step verified, or, on the without-AI way, the answer that the
   instance continues without AI. If the write is refused, the answers stay in
   place and **Try again** repeats it. When it succeeds, the page offers the
   writing workspace or the lore graph.

A blank manuscript starts with no chapters; create the first chapter in the
workspace. A template starts with its chapter structure and cast. Setup runs
once per instance: an instance that is already set up goes straight to the
bookshelf.

## The bookshelf

![Three novels with the latest-edited one offered for resuming](../../assets/screenshots/37-shelf.png)

The bookshelf is the home surface. The **Currently in Progress** hero is the
most recently edited active book; **Continue Writing** opens its last-edited
scene and names the chapter and scene it will resume. The grid holds the other
books with their cover, progress, word count, chapter count, status and last
edit.

On the shelf you can:

- search by title, genre or figure, and filter by genre, status or the archive;
- open a book's options to duplicate it or move it to the archive (and restore
  it from there); archiving is reversible and asks for confirmation first;
- create a new book with **Create New Book**. The dialog asks for a working
  title, genre pills and a target length, previews the cover, and inherits
  author typology, dramaturgy, AI role and canon strictness from the atelier
  settings. A refusal keeps the answers on screen.

The activity banner is atelier-wide, not per book: it shows the daily goal and
today's net words across all novels, the weekly average, and a thirty-day
sparkline whose marked point is today (the day boundary is UTC). A day with no
writing is reported as such, and a day that removed more words than it added is
reported honestly. The daily goal itself is set in **Settings**, not on the
shelf.

## Writing statistics

**Open Statistics** in the activity banner opens the statistics page. It shows one bar per day for a window of 7, 30, 90 or 365 days, the window's total, mean per day, best day and active days, and, per book, the window total, share, active days and best day. Choosing a book narrows the chart and that book's figures; the atelier-wide figures do not change. The daily goal is atelier-wide, so its line appears only with all books shown. Days end at UTC midnight, as on the banner.

## The writing workspace

![The scene-centric workspace with the explorer, editor and docks together](../../assets/screenshots/20-workspace-rebuilt.png)

Narrare treats a novel as chapters and scenes, not as one long file. The
workspace has three columns:

- the **Manuscript Explorer** on the left: the book's identity, the daily goal,
  the scene tree, and a small shelf card;
- the **editor** in the middle: one scene's prose at a time;
- the **Inspector** on the right: the consistency checker, the knowledge dock
  and the book's metadata.

Selecting a scene in the tree opens it. On arrival the workspace selects the
last-edited scene. **New Chapter** creates an empty chapter; **New Scene** adds
a scene under the active chapter. Chapter and scene menus rename, edit, or
delete; deleting a chapter also deletes its scenes after a named confirmation.
A scene's settings can carry a title, a setting and a story time. The tree can
be reordered by dragging a row's grip, or with the arrow keys while the grip
has focus.

**Autosave** runs after every pause (the debounce is 800 ms). The foot of the
editor reports **Saving**, **Automatically saved**, or **Automatic save
failed**; the shell's save indicator uses the shorter **Saving**, **Saved**, or
**Save failed**. A failed save keeps the words in the editor: retry, and they
are sent again. A failed save also guards a scene switch or a route change —
**Stay** keeps you in place, **Discard and leave** drops the unsaved draft. The
browser's unload prompt covers a tab close.

Emphasis works two ways — select words and press **Fett** or **Kursiv** (or
`Strg+B` / `Strg+I`, `Cmd` on macOS), or type `*Wort*` / `**Wort**` and the
pair converts as it is typed. A single `*` in a sentence is plain text; a
literal asterisk is written `\*` when it would otherwise pair. `---` on its
own line makes the house divider; a typed `***` joins in as soon as a space
follows it, and pasted or imported `***` and `* * *` lines are dividers too.
Stars typed into a sentence stay letters. The marks survive autosave, reload
and export unchanged.

The identity card opens **Book settings**, where the title, author, genre,
manuscript language, blurb, status, target length, series and volume, dramatic
form, typology, AI role and canon strictness can be changed. The daily goal and
each chapter's target are edited from their own small dialogs. Word counts and
progress are read from the scenes themselves.

## Continuation and ghost text

![A chapter open in the scene editor and a grey continuation offered below the prose, with its Tab accept pill](../../assets/screenshots/35-workspace-continuation.png)

**Continue writing** asks the configured model to continue the saved scene. The
answer streams into a grey ghost below the prose. The ghost is provisional: it
is not part of the manuscript until you accept it.

- **Tab** accepts the suggestion and inserts it into the scene.
- **Esc** discards it.
- Typing in the editor dismisses it.
- Switching scenes retires it; a ghost belongs to the scene tail it was asked
  for.
- While the stream runs, **Stop** ends it. A broken stream never leaves half a
  sentence in the manuscript.

The bar above the buttons takes an optional instruction for the next attempt,
up to 2,000 characters; an empty field is the bare continuation. The three
quick pills ask for more tension, deeper dialogue or more detail. The scene is
saved before the model is asked, so the model continues the text the server
actually holds. If that save fails, the ask stays home until the save succeeds.

A failed continuation says that the assistant could not continue and offers a
retry; the existing prose is untouched. When AI is switched off, the notice
wears the „KI ist ausgeschaltet" chip (AI is switched off) — the cause is the
switch, not a broken configuration — and its **Open AI rules** link leads to
**Settings → AI rules**. The task is served by the model bound
to **Continue text** under **Settings → AI rules**.

## Zen mode and keyboard shortcuts

![The prose alone, with the explorer and docks out of the way](../../assets/screenshots/22-zen.png)

Zen mode clears the desk. It shows the prose, the manuscript head, the day's and
the session's counters, a 25-minute pomodoro, the focus presets and a
fullscreen toggle. The prompt bar stays reachable, so continuation works inside
Zen as it does in the workspace.

Enter Zen with **F9** or the **Focus (F9)** door in the editor ribbon. Leave with
**Esc** or the exit chip. Both directions save the pending draft first; a failed
save raises the same stay-or-discard guard instead of dropping words. The first
**Esc** in fullscreen belongs to the browser and leaves fullscreen; the next one
leaves Zen.

The focus presets dim everything except the current paragraph, the current
sentence, or nothing at all. The pomodoro is session-only: it is not stored and
does not survive leaving the room.

| Shortcut | Where it works |
| --- | --- |
| `F9` | Toggle Zen mode in the workspace |
| `Esc` | Discard a standing continuation, close a dialog or menu, or leave Zen |
| `Tab` | Accept a ready continuation |
| `Enter` | Send an instruction in the prompt bar, or an answer in the entity interview |
| `Shift` + `Enter` | Add a new line instead of sending |
| `↑` / `↓` | Move a focused chapter or scene grip one row |
| `Strg` + `B` | Toggle bold on the selection in the editor (`Cmd` on macOS) |
| `Strg` + `I` | Toggle italic on the selection in the editor (`Cmd` on macOS) |

`Esc` is staged: an open confirm answers first, then the menu behind it, then
the surface that holds them. In the shelf search, the first `Esc` clears the
search text and the second closes the panel.

## Offline draft recovery

Narrare deliberately keeps a local copy of unsaved scene text in the browser
profile that wrote it — the offline draft recovery. If a tab crashes or the
connection drops while you write, that copy is what you get back. The copy
belongs to one browser profile on one device: another person at the same
browser can read it, and clearing the browser’s site data removes it.

What is stored: for every scene you type, the latest unsaved text together
with the book’s and scene’s names and a revision marker — never more than
that, and no manuscript text in URLs or diagnostics. A matching server save
removes the copy; what you type later keeps its own copy.

Reading and exporting offline: when the workspace’s recovery strip tells you
local protection is unavailable, open the fixed address `/recovery/` in the
same browser. The rescue page lists the drafts this profile holds — without
contacting the server — and every draft can be read and exported as a UTF-8
text file. Exporting consumes nothing; a compare against the server names
whether the scene still exists, shows both versions side by side and applies
a draft only after your explicit choice. A deleted scene or book is never
recreated automatically.

Switching it off: the rescue page carries the protection switch. Switching
it off asks for a confirmation — it removes every local copy in this browser
profile and stops the local protection until you switch it on again on the
rescue page itself. The switch lives there, not in Settings, because the
copies are browser-local.

Where it works: the rescue page prepares for offline use on secure addresses
only — `https://` and `http://localhost`. On a plain-HTTP LAN address the
browser refuses service workers, so `/recovery/` answers only while the
server is reachable and names that limit instead of pretending; use a trusted
HTTPS proxy for offline recovery on a LAN. The deployment details, including
certificate handling, are in [the reverse proxy page](reverse-proxy.md).

## Providers, models, and output profiles

![The configured provider card and the create-provider form](../../assets/screenshots/29-ai-rules.png)

Open **Settings → AI rules**. The page has three working sections plus a
diagnostics panel:

1. **Providers and interfaces.** Add an OpenAI-compatible endpoint or pick a
   preset. A local endpoint needs no key; a remote endpoint needs one. The key
   is stored in the operating system's keychain when one is available,
   otherwise encrypted with `NARRE_SECRET_KEY`. It is shown in full only once,
   when the provider is created; afterwards the card shows a mask. Replacing a
   key is possible; the stored key is never displayed again.
2. **Registered language models.** A model belongs to a provider and carries
   the model id that provider knows. Register at least one model to use a real
   provider. Exactly one model is the atelier default. **Test connection** asks
   the endpoint and reports the latency or the failure. A provider that still
   has models pointed at it cannot be deleted until those models are moved or
   deleted; the default model cannot be deleted until another model is made
   default.
3. **Cascaded model assignment by task.** Each of the four task rows can point
   at its own model and output profile: **Continue text**, **Chat & research**,
   **Extract entities**, and **Check consistency**. **Chat & research** is
   listed because the entity interview uses the chat task, but its own
   inspector dock is not available in this build. A task with no assignment
   follows the cascade, ending at the default model, or at the environment tier
   on a headless install; when nothing serves, the task reads as not configured
   and links to **Settings → AI rules**. The
   audit row below them is the connection test and is not assignable.

An **output profile** sets how many tokens the answer may reserve:

| Profile | Target |
| --- | --- |
| Quick | 1,024 tokens |
| Balanced | 4,096 tokens |
| Long texts | 12,288 tokens |
| Comprehensive | 32,768 tokens |
| Custom | your own whole number |

A custom value above the model's known output limit is refused rather than
silently clamped. The row shows the effective number the next call will use.

The **System diagnostics** panel reports which driver is active and whether the
last model test passed. With no provider configured, every task reads as not
configured and links to **Settings → AI rules**; the instance starts and the
rest of the application works. Configure a real provider when you want real
model output. A remote provider receives the text it is asked to work on; a
local endpoint keeps it on the machine.

The driver card also carries the master switch for AI itself. **Turn AI off**
(„KI ausschalten") goes through the same confirmation as the project setup:
the „Ohne KI fortfahren?" dialog names what stays off — continuation,
extraction, the consistency check, the interview and the source search — and
only its acknowledged **Continue** switches off. While AI is off, the card
wears the warning face „KI ist ausgeschaltet" (AI is switched off), normal AI
actions report that AI is switched off, and the card's switch reads **Turn AI
back on** („KI wieder einschalten"). The explicit model and embedding
connection tests in this page are not gated by the switch: they still send a
short fixed probe text to the configured provider. Switching on needs no
confirmation; without a configured provider the card then shows **No model
configured** („Kein Modell eingerichtet") and links to the provider section.

Narrare's AI usage accounting stores no prompts, answers or per-call logs.
Usage shows only anonymous per-day totals, and deleting a book removes its AI
data and jobs from the database. Saved conversations, proposals, scenes and
other generated book content stay as book or session content until you delete
them or their book/session; backups and logs outside the app are yours to
expire. See
[retention, deletion, and the limits of backups](install.md#retention-deletion-and-the-limits-of-backups).

## Knowledge, planning, settings, and prompts

The four remaining areas are narrower than the writing surface, but each is
live. Knowledge and Planning read the same books, chapters and scenes as the
workspace, so a change made in one place is visible in the other. Settings and
Prompts configure the application around the manuscript: Settings holds the
atelier-wide preferences, and Prompts edits the instructions the model tasks
receive.

### Knowledge

**Knowledge** opens the book's lore graph. The subbar switches between three
surfaces:

- **Lore graph** — the canon as typed entities and relations. Nodes can be
  searched, filtered, zoomed and selected; a selected node opens its dossier.
  Relations can be drawn, edited and deleted, and duplicate entities can be
  merged (the source disappears, its relations re-point to the survivor).
- **Dossiers** — the same entities as pages. A dossier carries the type,
  description, aliases, tags, status and linked relations. Entities can be
  created by hand from here or from the graph; a new entity can carry up to
  twelve relations, each resolved to an existing entry.
- **Sources** — plain-text reference material (`.txt`, `.md` or `.markdown`,
  up to 1 MB). Uploaded documents are split into chunks and embedded for
  semantic search. The search runs locally on `pgvector`; the results are
  ranked passages with their document and rank.

The **knowledge dock** in the workspace runs two model-backed jobs. **Extract
chapter** reads the active chapter and proposes entities and relations for
review; each proposal is accepted or discarded, and nothing enters the canon
until it is accepted. **Run consistency check** looks for contradictions across
the novel and lists findings; a finding can be acknowledged or dismissed.
The dock's **Run history** section lists the checks and extractions the
book recorded; opening a run shows its outcome, sources, model calls
and cost, and a finding jumps straight to the run that produced it.

The **entity interview** is the guided AI surface. It asks questions that fit
the entity type, collects a name, aliases, tags, description and relations, and
builds a proposal. The proposal is reviewed before **Save as entity**; the
interview itself writes nothing to the knowledge base.

### Planning

**Planning** opens the chronology and shares a subbar with the storyboard and
the causality strip. The views read two sources: the written scenes come from
your manuscript, while conflict, resolution and beats come from the plan behind
a scene.

- **Chronology and events** — events with a free-text date label, an optional
  position, an optional chapter link, a description and the characters
  involved. Events sort by their position; undated fragments stand at the end
  as unordered drafts. Filters narrow by character, chapter or date presence.
  The complete, in-progress and planned counters name plan states; the
  without-plan counter counts written scenes that no plan links.
- **Storyboard and story structure** — chapters as cards in the stages of one
  of the five structures. Cards show scene counts, word progress and status. A
  chapter can be moved between stages, and switching the structure offers a
  remap that keeps each chapter's relative position and proposes its new stage.
  The scene drill-in is where scene planning happens: title, purpose, conflict,
  resolution and beats, saved back to the chapter. Written scenes without a plan
  appear there as unplanned and can be turned into a plan or linked to one.
- **Causality strip** — the chain of your written scenes, each with the conflict
  and resolution of its plan. A written scene without a plan stays visible and
  reads as unplanned; it is never counted as a causality gap. Plans without a
  scene stand after the written scenes, marked as planned-only. Open gaps — a
  plan whose conflict or resolution is still empty — are named.

### Settings

**Settings** holds the atelier-wide choices: interface language (English,
Deutsch, français, or follow the browser), appearance (light, dark, or system),
the author name and email used in manuscript heads and meta notes, the optional
daily word goal, and the interval for the release check. Its **Atelier-Standard**
section holds the four answers a new book inherits — author typology, dramatic
form, AI role and canon strictness. Changing them applies to books created
afterwards, never retroactively; per-book overrides stay in the book settings.
Changes to language and appearance apply at once; a refused write restores the
previous value. The same page links to **AI rules** and **Prompts**.

### Prompts

**Settings → Prompts** is the advanced surface for the prompts behind the
model tasks. Every prompt has a shipped standard. You can save an override
globally or for one novel; a novel override inherits the global standard until
it has one of its own. The editor shows a diff against the standard, the
available variables, and a provider-free preview of what the template renders.

**Test prompt** runs a draft against the live provider. It sends test data to
that provider, and the answer is only a preview: it is never adopted into the
manuscript. Saving is checked. A template with a syntax error, an unknown
variable, a missing required marker, or a forbidden expression is refused with
the reason. **Reset to standard** removes an override. If you do not need to
change the wording, the shipped standard is the safe choice.

## Where to go next

- [Installing Narrare](install.md) — the container, the database, upgrades and
  restore.
- [Troubleshooting](troubleshooting.md) — startup, origins, keys, extensions,
  upgrades, and provider or embedding errors.
- [Glossary](glossary.md) — the terms used by the interface and this guide.
- [Capability index](INDEX.md) — the generated list of the app's surfaces.
- [Feature inventory](../features/INDEX.md) — every feature and whether it
  exists yet.
- [Roadmap](../../ROADMAP.md) — where the product stands and what comes next.
