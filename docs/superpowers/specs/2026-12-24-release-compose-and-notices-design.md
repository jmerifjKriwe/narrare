# Release Compose Artifact and Runtime Notices Design

Date: 2026-12-24
Status: drafted for finding 24, Lane A (after finding 10, which this builds on)

## Intent

The release compose file in the repository defaults to the moving tag
`ghcr.io/jmerifjkriwe/narrare:latest`; nothing a user downloads per release pins the bytes that
release promoted. The runtime license notes in `THIRD-PARTY-NOTICES.md` still call the container
image a future thing and miss what the image actually ships.

This change makes every release publish a versioned compose asset that pins the app image to the
digest the release verified (finding 10) while keeping the `NARRE_IMAGE` override, documents the
explicit update and rollback path with compatible database state, and reconciles the runtime
notices with the components the image actually delivers.

Finding: Gesamtplan Abschnitt B, 24 ("Bewegliches Image fest pinnen und Lizenzhinweise mit
ausgelieferten Komponenten abgleichen. Rebuild und dokumentierter Updateweg."). Detail:
2026-12-18-gesamtbericht-etappe-2.md, Abschnitt "24 · Reproduzierbare Release-Auswahl".

## Behaviour

### 1. A per-release compose artifact that pins the approved digest

- `scripts/release_compose.py` (stdlib) renders the repository `docker-compose.release.yml` for a
  release: it replaces the app image default
  `${NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare:latest}` with
  `${NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare@sha256:<DIGEST>}`, keeps the `NARRE_IMAGE` override
  and every other line (pgvector digest pin included) byte-identical, and refuses anything that is
  not `sha256:<64 hex>`, a template without exactly one such app image default, or a template that
  mentions another app image.
- The digest comes only from the build: `publish.yml` runs the renderer inside the `publish` job
  with `DIGEST=${{ needs.container.outputs.digest }}` after the version tag was promoted and read
  back, and before the draft is published. No step resolves a tag to build the artifact (no
  self-reference before the build: the artifact is derived from the digest the workflow already
  verified).
- The rendered file is uploaded to the still-draft GitHub Release as the asset
  `docker-compose.release.yml` (`gh release upload "$TAG" <file>`), so it becomes public together
  with the release. A retry with the same digest re-renders byte-identical content and replaces the
  asset (`--clobber`), which is the rebuild path.
- The repository `docker-compose.release.yml` stays the template (moving default for source
  checkouts); two installations that download the same release's artifact resolve the same digest.

### 2. Explicit update and rollback path

`docs/user/install.md` documents, for Compose installations and for the single container:

- **Install**: download the `docker-compose.release.yml` asset of the chosen Release (vX.Y.Z) into
  the install directory; its default pins that release's digest. `NARRE_IMAGE` remains the override
  for people who pin their own digest. `docker compose -f docker-compose.release.yml pull` then
  `up -d`; verify with `docker image inspect` / `docker compose images` that the running image repo
  digest equals the release's digest (the digest is also in the release notes since v0.6.2).
- **Upgrade**: take a backup first (the startup dump plus the daily backup from the operations
  guide); download the new release's compose asset over the old one (reapply proxy/LAN settings);
  `pull` and `up -d`. The running digest must equal the new release's digest.
- **Rollback**: keep the previous release's compose asset (or its `@sha256:` digest) and run it
  only with a database state compatible with that version: the database state after an upgrade that
  migrated the schema is not compatible, so restore the pre-upgrade backup (the dump the upgrade
  took or the nightly backup) into the database before starting the older image; without a schema
  change the previous compose asset starts against the existing database. Exact commands for both
  cases in the guide.
- The single-container path replaces `:latest` in its examples with the release digest, pulls it
  and recreates the container as before.

### 3. Runtime notices aligned with the shipped components

`THIRD-PARTY-NOTICES.md` gets a container section that names what the image actually contains:

- Narrare itself under MIT (the image's `org.opencontainers.image.licenses` label).
- The built web app bundle and its generated notices (`/app/web/dist/THIRD-PARTY-NOTICES.txt`,
  served at `/THIRD-PARTY-NOTICES.txt`).
- The Python packages installed in `/app/.venv` from `uv.lock`, each with its license files in its
  dist-info; the Apache-2.0 packages `asyncpg` and `python-multipart` need their license texts in
  the image. The Dockerfile carries a check step that fails the build when a required license file
  or the web notices file is missing from the image.
- The runtime operating-system packages installed in the runtime stage (`postgresql-client-18`
  from PGDG, plus the Debian base), whose license/copyright files travel in the image under
  `/usr/share/doc/<package>/copyright`; the release SBOM (Syft SPDX, published with the release)
  lists every component and its license.
- The outdated "future container image" paragraph is removed.

A test checks the notices against the shipped inventory: the runtime apt packages parsed from the
Dockerfile, the Python packages whose licenses require texts, and the image labels; it fails if a
shipped component that needs mention is missing from the notices or if the notices claim a component
the image does not ship.

## Non-goals

- No change to the image build, its base images or the pgvector pin.
- No change to the publish digest identity, signature or shared-tag behaviour from finding 10
  beyond attaching the compose asset.
- No new required check; the `settings` smoke suite stays the harness proof for the workflow
  change (CONSTRAINTS rule 2).
- No real release, tag or registry publish in tests; the release-asset upload is tested with a stub
  `gh`.

## Alternatives

- Changing `docker-compose.release.yml` in the repository to a digest: impossible before the build,
  since the next release's digest does not exist yet; the per-release asset solves it without a
  self-referential build.
- Pinning `:latest` in the repository file: still a mutable tag; rejected.
- Leaving the notices as they are and relying on the SBOM: the image redistributes Apache-2.0 code
  whose license texts must travel with it; an SBOM does not replace the texts.