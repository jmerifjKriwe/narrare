# Glossary

The vocabulary the interface and the [user guide](guide.md) use. Each entry
names the meaning the application gives the word, not a general literary
definition.

**Atelier** — the whole local Narrare installation and the one user's workspace
inside it. "Atelier settings" are the choices that apply to every book, as
opposed to a book's own settings.

**Autosave** — the workspace's automatic save of the active scene. It runs after
a short pause in typing (800 ms), reports **Saving**, **Automatically saved** or
**Automatic save failed**, and keeps an unsaved draft in the editor when a write
fails. It is not a revision history.

**Beat** — one short planning entry in a scene's row in the storyboard's scene
drill-in. A beat is committed with Enter or a comma and describes a turn the
scene should take.

**Canon** — the facts about the story world that the knowledge base treats as
settled: entities, their descriptions, and their relations. Extraction
proposals enter the canon only when accepted.

**Canon strictness** — a project setting from 1 (free, experimental deviations
allowed) to 5 (zero tolerance for contradictions). It states how strictly
contradictions with established facts should be treated.

**Causality** — the cause-and-effect relation between scenes: one scene's
conflict and resolution force the next, rather than a sequence of "and then"
events. Canon strictness states how contradictions with established facts are
treated; the planning causality strip lists the written scenes in manuscript
order and joins each to its plan's conflict and resolution. A written scene
without a plan stays visible as unplanned with no causality finding, and plans
without a written scene follow marked as not yet written.

**Chapter** — a container for scenes, with a title, a position in the novel and
an optional word target. A chapter may be empty.

**Chunk** — a passage of an uploaded source, stored and embedded so semantic
search can find it. The source page reports the chunk count per document.

**Consistency check** — a model-backed job that reads the novel and lists
contradictions as findings. A finding can be acknowledged or dismissed; the
check does not change the manuscript.

**Continuation** — prose that a model writes below the current scene. It arrives
as ghost text and is not part of the manuscript until accepted.

**Demo template** — one of the curated example novels offered during setup. A
demo arrives with its chapters and cast; its title and genre are fixed by the
template.

**Dossier** — the page for one entity: its type, description, aliases, tags,
status, and the relations linked to it.

**Dramatic form** — the structure chosen for a novel: classic three-act, the
Hero's Journey, the Save the Cat beat sheet, five-act, or seven-point. The
storyboard arranges chapters in that form's stages.

**Embedding** — the vector representation of text that makes semantic search
possible. The embedding model is configured separately from the text model; if
it changes, the stored corpus must be embedded again before search and upload
work.

**Entity** — one typed entry in the knowledge base, such as a character, place,
object, faction, event, system, timeline or generic entry. Entities are linked
by relations.

**Extraction** — the job that reads a chapter and proposes entities and
relations. Each proposal is accepted or discarded in the knowledge dock before
it reaches the canon.

**Ghost text** — the grey, provisional continuation shown below the prose. `Tab`
accepts it, `Esc` discards it, and typing dismisses it. It is never an unsaved
edit to the manuscript.

**Lore graph** — the visual surface of the knowledge base: entities as nodes,
relations as edges, with search, filters, zoom and a dossier for the selected
node.

**Model** — a language model registered under a provider, identified by the
provider's model id. One model is the atelier default; tasks may point at their
own.

**Narratrix** — the writing assistant's own name: the persona behind the entity interview on the lore graph and the editor's continuation ghost. A proper noun, identical in every language; never translated, never given an article. In the writing workspace's dock, Narratrix also holds a free conversation: it answers from the novel's sources, shows them while the answer streams in, and a stopped answer is not saved.

**Output profile** — the token budget assigned to a task's answers: Quick,
Balanced, Long texts, Comprehensive, or a custom whole number. The effective
number is shown beside the task.

**Override** — a saved prompt that replaces the shipped standard, either
globally or for one novel. A novel override inherits the global standard until
it has one of its own.

**Prompt** — the instruction a model task receives. In **Settings → Prompts**
it is an editable template with variables, a preview and a save check. In the
workspace, the prompt bar's instruction is the short optional steer for the next
continuation.

**Prompt bar** — the floating bar in the workspace and in Zen mode that starts a
continuation, carries an optional instruction and offers the three quick pills
(more tension, deeper dialogue, more detail).

**Provider** — a configured endpoint that serves models, such as an
OpenAI-compatible service or a local server. A provider carries a name, an
endpoint URL and, for a remote service, an API key.

**Relation** — a typed link between two entities, such as "ally of", "located
in" or "mentor of". A relation has a direction, a type and an optional note.

**Scene** — the unit of writing. A scene belongs to a chapter, carries the prose
and its own setting and story time, and is what autosave, continuation and the
word count work on.

**Scene planning** — the storyboard's scene drill-in: a scene's title, purpose,
conflict, resolution and beats, saved to the chapter before or while the prose
is written.

**Shelf** — the home surface that lists the novels as covers with their
progress, word count, status and last edit. It is also where a new book is
created.

**Source** — an uploaded plain-text reference document (`.txt`, `.md` or
`.markdown`, up to 1 MB). Sources are chunked, embedded and searchable; they are
not entities.

**Storyboard** — the planning surface that shows chapters as cards in the stages
of the chosen dramatic form, with scene counts, word progress and status, a
structure remap and a scene drill-in.

**Task** — one of the model jobs that can be assigned a model and output
profile, such as **Continue text**, **Extract entities** or **Check
consistency**.

**Timeline** — the chronology surface: events with a free-text date label, an
optional position and chapter link, a description and the characters involved.
Events without a position stand at the end as unordered drafts.

**Typology** — the author posture chosen during setup: the Explorer (pantser),
the Hybrid (plantser) or the Architect (plotter). It is a project setting, not a
writing mode.

**Unconfigured instance** — an instance with no model or embedding provider
configured. It starts and the non-AI surfaces work; every AI action says that no
model is configured and links to **Settings → AI rules**.

**Workspace** — the three-column writing surface: manuscript explorer, editor
and inspector. It is where scenes are written and where continuation and Zen
mode live.

**Zen** — the focus room that hides the workspace chrome and shows the prose, the
counters, the pomodoro, the focus presets and the prompt bar.
