# Import and export

A book leaves an instance through the bookshelf's quick menu and enters one
through the bookshelf's import door — both doors live in this build's
interface. The menu downloads a book as a Narrare archive (ZIP), a Word
manuscript (DOCX) or an ePub; the door takes a Narrare archive, a DOCX or
an ePub and turns it into a new book on the shelf. PDF export and Scrivener
import are not part of this build yet — they follow in a later release.

## Import a manuscript

Choose a file at the shelf's import door. The door reads the file by its
content, never by its name: a Narrare archive, a Word manuscript or an ePub
all work, whatever the file is called. The import always creates a new
book — it never merges into or overwrites an existing one — and answers
with a report that names what was not taken over (below) and the new book,
which opens straight from the report.

What the readers understand:

- **Word manuscript (DOCX).** Heading 1 opens a chapter, Heading 2 a scene;
  the scene prose — paragraphs, hard breaks, emphasis and strong runs,
  lists, thematic breaks — is taken over. Tables drop, and the report says
  so.
- **ePub.** The spine is the chapter order, one content document with
  prose or a heading one chapter, and the same heading rule splits the
  scenes inside a chapter. An image-only cover page opens no chapter; its
  image is reported as a lost image. A chapter that carries no title of its
  own comes back under the book's title. Tables, images, scripts and
  embedded media drop, and the report names every class with its count.
- **Narrare archive.** The format an export writes (below): the whole book
  with its knowledge entries, moved between instances with conflicts
  reported.

A file that carries no title of its own — a Word file saved without
properties, an ePub without a package title — imports under the file
name's stem: `Mein Import.docx` becomes the book "Mein Import". Nothing is
invented, and a missing title is never a refusal.

An upload over 20 MB is refused before it is read. The import door always
creates a new book; merging an archive into an existing book is the API's
own form, described under [Move a project between
instances](#move-a-project-between-instances).

## Export a manuscript

Open a book's quick menu on the bookshelf — from the shelf hero or a book
card — and choose **Export**. The menu lists the formats, the download
starts at once, named after the title's slug (`<title-slug>.zip`, `.docx`
or `.epub`), and the menu's last-export line shows the export date.

**Narrare archive (ZIP).** The archive holds the whole book in Narrare's
interchange format: a `metadata.json` index (title, author, genre, blurb
and language when present — plus a display-only `title_en` when present —
the chapters in their order, and the relations between knowledge-base
entries by name), one Markdown file per chapter under `chapters/` whose
frontmatter carries the chapter's title and position, and its `id` and
`updated` stamp when it has them, and one Markdown file per knowledge-base
entry under `kb/` whose frontmatter carries its type, name, aliases and
tags, likewise with `id` and `updated` when present. Nothing else is
packed: the ZIP is the book's text and its knowledge entries, readable
outside Narrare as plain files.

**Word manuscript (DOCX).** Heading 1 is a chapter, Heading 2 a titled
scene; an untitled scene among titled ones carries an empty Heading 2, a
lone untitled scene carries none, and a chapter without scenes carries its
Heading 1 alone. The core properties carry the title, the author and the
language when present. The scene prose is the subset above; an ordered
list keeps its start number.

**ePub.** An EPUB 3 book: the package carries the novel's title, author
and language, the spine is the chapter order, and the chapter documents
follow the same heading rule as the Word export. An ordered list keeps its
start number. An ePub exported from a book
with no language writes the undetermined language tag `und` as its one
`dc:language` — the package's honest absence statement, not an invented
language; importing such a book brings no language.

## What the import does not take over

The import is honest about losses. The report names what was not taken
over, per class and with a count — tables, images, scripts, embedded
media, and anything else outside the understood subset while its words are
kept as plain prose. Nothing vanishes silently, and nothing is invented:
the book the door creates carries exactly what the report says.

## Move a project between instances

Moving a project means exporting it on the source instance and importing
the archive on the target instance. The export half is the shelf download
above; on a server you control you can also export straight into a
directory. The upload half is the shelf's import door for a person at the
browser, and an API call for scripts and automation.

### Server paths in the packaged installation

A server path is a path as seen inside Narrare's container, not a path on
the host. The packaged image runs as UID 99 (GID 100), and the release
compose file mounts only the `backups` volume at `/backups` and the `models`
volume at `/var/lib/narrare/models`: there is no general data directory for
archives, and a directory that exists only on the host is invisible to the
API. A path export into an unmounted, unwritable location is refused as
unwritable, and a path import from one is refused as not a readable
directory. Mount an archives directory of your own before using path mode:

Create the directory on the host, owned by the container's UID 99 and
GID 100 so Narrare can write exports into it and read imports from it —
for example with `install -d -o 99 -g 100 /srv/narrare/archives`, run by a
user allowed to set that ownership — then add this line to the `volumes`
list of the `app` service in `docker-compose.release.yml`, beside the
existing `backups` and `models` lines:

```yaml
      - /srv/narrare/archives:/archives
```

For the single container, pass `-v /srv/narrare/archives:/archives`
instead. The container paths used below — `/archives/exports/…` and
`/archives/imports/…` — are then the same directories on the host under
`/srv/narrare/archives/…`: retrieve a path export there, and place an
import directory there, readable by UID 99. Outside a container, use any
directory the Narrare process can write to (export) or read (import) in
place of the mounted `/archives`.

On a server with that mount you can export straight into a directory:

```bash
curl -X POST http://localhost:8000/api/writing/novels/<novel_id>/export \
  -H 'Content-Type: application/json' \
  -d '{"mode": "path", "path": "/archives/exports/my-book"}'
```

Path mode answers with a JSON receipt naming the directory written and how
many chapters and entries it holds. The target must not already hold files:
an existing non-empty directory is refused rather than overwritten, so an
export never shrinks what a previous one wrote.

The import half has the shelf's import door for uploads; as an API call,
creating a new book:

```bash
curl -X POST http://localhost:8000/api/writing/novels/import \
  -F archive=@my-book.zip
```

From a server-side directory holding the same layout instead — place the
exported directory on the host at `/srv/narrare/archives/imports/my-book`,
readable by UID 99, and name its container path:

```bash
curl -X POST http://localhost:8000/api/writing/novels/import \
  -F path=/archives/imports/my-book
```

Naming an existing book merges the archive into it instead of creating a
new one — add `novel_id` to either form:

```bash
curl -X POST http://localhost:8000/api/writing/novels/import \
  -F archive=@my-book.zip -F novel_id=<existing_novel_id>
```

Exactly one source is required — an `archive` upload or a server `path`, not
both. Without `novel_id` the archive becomes a new book; with it, its
chapters and entries merge into the named book. A successful import answers
`201` with a report of what was new, revised, already current, renamed, or
refused as a conflict.

Two size limits bound an import, and they measure different things. An
uploaded archive file may be at most 20,000,000 bytes; larger uploads are
refused before parsing with `413`. Whatever the source, the archive's files
together may expand to at most 100,000,000 bytes — a ZIP of mostly text can
expand far past its uploaded size, so the expanded total is capped
separately and refused by name when it is exceeded.

The refusals an operator meets, on import:

- `404` — the merge target named by `novel_id` does not exist or is not yours.
- `409` — `setup required`: a new-book import arrived before the first-run
  setup created the user its rows belong to. Finish setup, then retry.
- `413` — the uploaded archive is larger than 20,000,000 bytes; the limit is
  on the archive file itself, and re-exporting the same book gives the same
  archive, so it stays over the limit. Put the exported directory into the
  target instance's mounted archives directory — on the host under
  `/srv/narrare/archives/imports/…`, named in the container as
  `/archives/imports/…`, as in the
  [Server paths](#server-paths-in-the-packaged-installation) section above
  — and import it by that server path instead: the 20 MB check
  applies to uploads only, while the 100,000,000-byte expanded cap still
  applies.
- `422` — the request or the archive is at fault, and the body says which:
  a named field when both or neither of `archive`/`path` were given or the
  server path is not a readable directory, or the offending archive file
  with the reason when the archive is unreadable or malformed — including
  one whose files expand past 100,000,000 bytes.

On a path export the matching refusals are `404` for a book that does not
exist, `409` with the code `target_not_empty` when the target directory
already holds files, and `422` naming the `path` field when no path is
given, the path is unwritable, or it names an existing file. A target
directory that does not exist yet is created.

## Not in this build

PDF export and Scrivener import follow in a later release; this page
describes what the build ships. The setup wizard's **Bring an existing manuscript** card
stays disabled and says so — the shelf's import door above is this build's
manuscript import, not the wizard's (see the
[user guide's setup section](guide.md#first-run-the-setup-wizard)). The
archive import on this page moves Narrare's own format; a loose manuscript
file is read by the door's DOCX and ePub readers, never as an archive.
