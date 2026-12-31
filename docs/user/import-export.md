# Import and export

Narrare can take a book out of an instance as a portable archive, and an
operator can bring such an archive into another instance over the API. Only
the way out has a door in the interface: **there is no import button in this
build**. Exporting from the shelf is the normal user path; importing, and
exporting to a directory on the server, are operator operations described
below.

## Export a manuscript

Open a book's quick menu on the bookshelf — from the shelf hero or a book
card — and choose **Export** (**Exportieren** or **Exporter**, depending on
the interface language). The book downloads as a ZIP file named
`<title-slug>.zip` (its title's slug), and the menu's last-export line shows
the export date.

The archive holds the whole book in Narrare's interchange format: a
`metadata.json` index (title, author, genre, blurb and language when present
— plus a display-only `title_en` when present — the chapters in their order,
and the relations between knowledge-base entries by name), one Markdown file per
chapter under `chapters/` whose frontmatter carries the chapter's title and
position, and its `id` and `updated` stamp when it has them, and one Markdown
file per knowledge-base entry under `kb/` whose frontmatter carries its type,
name, aliases and tags, likewise with `id` and `updated` when present.
Nothing else is packed: the ZIP is the book's text and its knowledge entries,
readable outside Narrare as plain files.

## Move a project between instances

Moving a project means exporting it on the source instance and importing the
archive on the target instance. The export half is the shelf download above;
on a server you control you can also export straight into a directory.

### Server paths in the packaged installation

A server path is a path as seen inside Narrare's container, not a path on
the host. The packaged image runs as UID 99 (GID 100). The release compose
file, the single container and the Unraid template provide a persistent
`archives` volume at `/archives` and set `NARRE_INTERCHANGE_ROOT=/archives`,
so server-side path mode is enabled and confined to that directory. The
container's `/archives/exports/…` and `/archives/imports/…` below are then
the same directories on the host under the volume (for the compose file,
the `archives` named volume mounted at `/archives`; for a single container,
the host directory passed with `-v /srv/narrare/archives:/archives`; for
Unraid, the **Archives** path, by default
`/mnt/user/appdata/narrare/archives`): retrieve a path export there, and
place an import directory there, readable by UID 99.

Path mode accepts an absolute path under the configured root or a path
relative to it; the root itself is refused. A path outside the root —
including a prefix lookalike such as `/archives2` or any `..` component — and
any symbolic link below the root, whether it points inside or outside, is
refused with `422` on the `path` field and neither reads nor writes the
target. Without `NARRE_INTERCHANGE_ROOT`, path mode is disabled: both path
export and path import are refused with `422` on `path`, while ZIP export and
multipart upload import keep working unchanged.

On a packaged install you can export straight into a directory under
`/archives`:

```bash
curl -X POST http://localhost:8000/api/writing/novels/<novel_id>/export \
  -H 'Content-Type: application/json' \
  -d '{"mode": "path", "path": "/archives/exports/my-book"}'
```

Path mode answers with a JSON receipt naming the directory written and how
many chapters and entries it holds. The target must not already hold files:
an existing non-empty directory is refused rather than overwritten, so an
export never shrinks what a previous one wrote.

**Upgrading from a manual archives mount:** an existing install that mounted
a host directory or volume at `/archives` keeps that container path, and the
image's default `NARRE_INTERCHANGE_ROOT=/archives` keeps working with it.
Keep the old `- /srv/narrare/archives:/archives` (or equivalent) mount in
place, or copy its contents into the new `archives` named volume and drop
the manual mount. Native installs and individual directories set
`NARRE_INTERCHANGE_ROOT` to the absolute directory the Narrare process can
read and write; a malformed value refuses startup, and in a container the
directory must exist and be accessible to UID 99/GID 100.

The import half has no surface in the interface — it is an API call. As an
upload, creating a new book:

```bash
curl -X POST http://localhost:8000/api/writing/novels/import \
  -F archive=@my-book.zip
```

From a server-side directory holding the same layout instead — place the
exported directory in the archives volume under `imports/my-book`, readable
by UID 99, and name its container path:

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

A merging import that revises a chapter replaces that chapter's scenes with
the archive's scenes under new scene ids. The current text of every replaced
scene is kept in the book as a rescue copy and can be restored as a new scene
from the **Replaced scenes** dialog in the workspace. The ZIP format itself is
unchanged: exports contain only manuscript and knowledge, never versions,
comments or rescue copies. Deleting the book removes its rescue copies too.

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
  target instance's configured archives volume — under `imports/my-book`
  at `/archives/imports/my-book`, as in the
  [Server paths](#server-paths-in-the-packaged-installation) section above
  — and import it by that server path instead: the 20 MB check
  applies to uploads only, while the 100,000,000-byte expanded cap still
  applies.
- `422` — the request or the archive is at fault, and the body says which:
  a named field when both or neither of `archive`/`path` were given, when
  server-side path mode is disabled (`NARRE_INTERCHANGE_ROOT` unset), when
  the server path is outside the root or crosses a symlink, or when it is
  not a readable directory; or the offending archive file with the reason
  when the archive is unreadable or malformed — including one whose files
  expand past 100,000,000 bytes, or one where two chapter files (or two
  knowledge-base files) carry the same frontmatter `id`.

On a path export the matching refusals are `404` for a book that does not
exist, `409` with the code `target_not_empty` when the target directory
already holds files, and `422` naming the `path` field when no path is
given, path mode is disabled, the path is outside the root or crosses a
symlink, the path is unwritable, or it names an existing file. A target
directory that does not exist yet is created inside the root.

## What this is not

This page is about moving a Narrare project archive between instances. It is
not manuscript import: bringing an existing manuscript into a new book is a
separate feature that this build does not surface yet — the setup wizard's
**Bring an existing manuscript** stays disabled and says so, as the
[user guide's setup section](guide.md#first-run-the-setup-wizard) records.
An archive import expects Narrare's own format, the one an export writes;
it does not read a loose manuscript file.
