# Interchange root — design

**Finding:** 19 medium, Section C of the overall report plan (2026-12-18).
**Goal:** Server-side path import and export are confined to one operator-chosen
directory; every component below it is opened without following symlinks and
bound to an already-open directory descriptor, so no request path — including a
swapped path or symlink — can read or write outside the root. ZIP export and
upload import are unchanged, and existing path-mode installs get a documented
migration.

## Operator variable

- **Name:** `NARRE_INTERCHANGE_ROOT`.
- **Default:** unset or whitespace-only → server-side path mode is disabled.
  Path export (`mode="path"`) and path import (`path=...`) are refused with the
  existing field-refusal shape (`FieldRefusalsRead`): HTTP 422, body
  `{"detail":[{"loc":["body","path"],"msg":"...","type":"..."}]}`, a list
  of field errors whose `loc` names `body.path` and whose `msg` says that
  server-side paths are disabled and to set the variable. ZIP export and
  multipart upload import do not consult the root and keep working.
- **Validation (startup, `app/kernel/configuration.py`):** a non-empty value
  must be an absolute POSIX path, contain no NUL, no `..` component, and not be
  the filesystem root `/`. A malformed value raises `RuntimeError` at startup,
  naming the variable and the reason, like the other operator variables.
- **At request time:** the value is read like the other operator variables and
  must be an accessible directory. The configured root itself is operator
  configuration and is opened as a directory once per request; a symlink at the
  configured root path is resolved only for that root open. Everything below
  the root follows the strict rule below. A root that is missing or not an
  accessible directory yields the same 422 path refusal (no host filesystem
  details in the response).

## Request paths and binding

- A request path is either absolute and lexically under the root by whole path
  components (prefix-only lookalikes such as `/archives2` are outside), or
  relative to the root. The root itself, empty paths, NUL and any `..`
  component are refused. The accepted relative components are normalized
  without touching the filesystem.
- The route opens the root once with `O_RDONLY|O_DIRECTORY|O_CLOEXEC`. The
  path is then walked component by component with
  `os.open(component, dir_fd=..., flags=O_NOFOLLOW|O_DIRECTORY|O_CLOEXEC)`
  (missing export parents are created with `mkdirat` and re-opened with
  `O_NOFOLLOW`). No request component is ever resolved by path string, and
  symlinks below the root are refused, whether they point inside or outside.
- **Import:** the directory hand is opened by the walk; the format surface
  (`metadata.json`, direct `chapters/*.md` and `kb/*.md`, same byte caps and
  ignore rules) is read through `openat`/`fstat` with `O_NOFOLLOW` and regular
  file checks, never `Path.is_dir()/glob/read_bytes` on a pathname. A symlink
  named in the format surface refuses the import (422 path); unlisted foreign
  entries stay ignored as before. ZIP import still uses the in-memory parser.
- **Export:** a unique staging directory is created inside the root through the
  parent dirfd; files are written with `openat(O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW)`
  inside it; commit is `os.rename(staging, target, src_dir_fd=parent,
  dst_dir_fd=parent)` after checking the target with `fstatat(AT_SYMLINK_NOFOLLOW)`
  (existing non-empty target → existing 409 `target_not_empty`; a symlink target
  → 422 path refusal). Cleanup after a failed write/commit removes only the
  staging or newly created target tree via dirfd operations — never
  `shutil.rmtree(path)` or `Path.resolve()` on a pathname. The receipt path is
  built from the normalized root and relative components without a post-write
  `resolve()`.
- Error contract: root unset, a path outside the root, or a symlink/boundary
  violation is 422 on field `path` with a fixed safe message (no root or host
  detail). Existing in-root refusals keep their messages and statuses: import
  missing/unreadable `"<path>: is not a readable directory"`, export OS refusal/
  conflict, 409 `target_not_empty`, ZIP errors. No new route, field, surface or
  i18n string.
- Trusted internal callers (`app/kernel/interchange/demos.py` and setup demo
  import) keep using the existing package-directory functions; the rooted
  boundary applies to request-supplied interchange paths.

## Container, Compose, Unraid and migration

- **Image (`Dockerfile`):** create `/archives` owned by UID 99:GID 100, set
  `ENV NARRE_INTERCHANGE_ROOT=/archives`, declare `VOLUME /archives`; update the
  writable-paths comment.
- **`docker-compose.release.yml`:** add named volume `archives` mounted at
  `/archives` on the app service and pass `NARRE_INTERCHANGE_ROOT` with default
  `/archives` (operator override still allowed by env).
- **`deploy/unraid/narrare.xml`:** add the `Archives` path (`/archives`,
  default `/mnt/user/appdata/narrare/archives`, mode `rw`) and the
  `NARRE_INTERCHANGE_ROOT` variable (default `/archives`); keep artifact-pin
  tests aligned.
- **`.env.example` and user docs:** document the variable as optional for
  native installs (must be an absolute existing directory; without it path mode
  is off) and rewrite `docs/user/import-export.md` server-path section:
  packaged installs now have a persistent `archives` volume at `/archives`;
  requests must stay inside it (absolute under `/archives` or relative);
  outside paths and symlinks are refused; ZIP/upload unaffected. Add the
  migration note for existing installs that mounted `/archives` manually:
  the same `/srv/narrare/archives:/archives` mount still works, and custom
  native directories set `NARRE_INTERCHANGE_ROOT` to that absolute directory.
- Update `docs/user/install.md` (volume lists/container examples) and
  `docs/user/troubleshooting.md` (startup refusal of a malformed root).

## Acceptance

1. Root set: valid path export and path import work through the real API on a
   temporary filesystem, including relative and absolute in-root paths; ZIP
   round-trip unchanged.
2. Root unset: path export and path import refuse 422; upload import and ZIP
   export work unchanged.
3. Outside root (absolute sibling, prefix lookalike, `..`, root itself) and
   symlinks (target, parent component, metadata/chapter/kb files, export target)
   are refused and external test files remain byte-identical.
4. A path component swapped to a symlink after lexical checking cannot redirect
   a read or write; binding happens at open time via dirfds.
5. New unit/API tests cover the matrix and a real browser/API E2E node proves
   the configured root path; existing knowledge/writing E2E legs stay green.
6. `just check`, lint, docs/unraid artifact tests and the targeted E2E proof pass.

## Non-goals

No change to ZIP/upload size limits or parsers, no new UI surface, no schema or
migration change, no change to trusted demo/setup package reads. Architecture
session feedback on `configuration.py`/container variables is noted as pending
in the PR (session unavailable by usage limit until 2026-12-25 06:17 UTC);
this design follows the 2026-12-24 17:32 UTC boundary note.
