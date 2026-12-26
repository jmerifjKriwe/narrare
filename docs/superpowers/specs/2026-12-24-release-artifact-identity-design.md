# Release Artifact Identity Design

Date: 2026-12-24
Status: drafted for finding 10 (with the release-queue part of finding 32), Lane A

## Intent

The publish pipeline currently hands a mutable candidate tag (`ghcr.io/<repo>:sha-<commit>`) from the
build to the three container gates, promotes that tag to the version tag and the shared tags before it
signs anything, resolves the digest for signing from the version tag it just moved, never verifies the
signature, SBOM or provenance, never reads a moved tag back, and can overwrite a version tag that
already names other bytes. Shared-tag updates are serialized inside the whole publish job, so a
displaced release waits behind another release's full publication.

This change makes the digest the only identity carried from the build to every later step: the gates
and publication work on that digest, the signature, SBOM and provenance attest that digest and are
verified before any tag moves, the version tag is immutable once it names bytes, and the shared tags
are updated in a separate serialized job from the versions that were successfully verified.

Findings: Gesamtplan Abschnitt B, 10 (detail 2026-12-18-gesamtbericht-etappe-2.md, "10 · Identität
bis zur Promotion") and the release-queue part of 32 ("Wartende Releases und Werkzeugdownload").

## Behaviour

### 1. One digest from the build to the gates and to publication

- `publish.yml` container job: after pushing `$SOURCE` (`$IMAGE:sha-<commit>`), it reads the
  digest this run's push recorded on the local image (`docker image inspect "$SOURCE" --format
  '{{range .RepoDigests}}{{println .}}{{end}}'`, requiring exactly one `<image>@sha256:<64 hex>`
  entry), not the shared mutable `sha-<commit>` tag another run can move, and emits it as a job
  output `digest`. The release-gates container job uses the same read. No later step resolves the
  candidate tag again.
- `container-gates` receives `$IMAGE@$DIGEST` as `image` (both in `publish.yml` and, for the
  release-PR gate, in `release-gates.yml`, whose `container` job emits the same `digest` output).
- `_container-gates.yml` accepts an image reference only with `@sha256:<64 hex>` (a bare tag fails
  closed before pulling), pulls that digest, and verifies the pulled image's repo digest equals the
  requested one.
- The three gates (`container-e2e`, `container-upgrade`, `container-external`) still each pull
  `inputs.image`; the caller's test pin asserts they receive a digest reference.

### 2. Sign, attest and verify the tested digest before any tag moves

The `publish` job works on `$IMAGE@$DIGEST` only and in this order:

1. `cosign sign --yes "$IMAGE@$DIGEST"` (keyless, the job's existing OIDC identity).
2. SBOM of exactly that digest with Syft (`image: $IMAGE@$DIGEST`), attached as an in-toto
   attestation with subject-digest `$DIGEST`, and build provenance attestation with the same
   subject-digest; the SBOM file must be non-empty before it is attested.
3. Verify all three before any tag: `cosign verify` against the workflow identity
   (`--certificate-identity-regexp` anchored to `https://github.com/$GITHUB_REPOSITORY/.github/workflows/publish.yml@`,
   `--certificate-oidc-issuer https://token.actions.githubusercontent.com`), `cosign verify-attestation`
   for the SPDX SBOM predicate type and for the SLSA provenance predicate type with the same identity
   constraints.
4. Any failure in 1-3 exits the job before a promotion step exists: no tag has moved and the draft
   stays private (the existing failure warning still lands on the draft).

### 3. Immutable version tag and idempotent re-runs

- `resolve` validates that the tag's version is strict `MAJOR.MINOR.PATCH` (no prerelease or
  malformed tag) before any build or publication; `shared-tags` keeps the same check as a
  safeguard.
- Before moving `$IMAGE:$VERSION`: if the tag exists, read its digest. Equal to `$DIGEST` ->
  continue (a re-run of the same release resumes idempotently). Different -> fail, naming both digests;
  an existing version tag that names other bytes is never overwritten.
- Move with `docker buildx imagetools create --tag "$IMAGE:$VERSION" "$IMAGE@$DIGEST"`.
- Read the target back (`imagetools inspect "$IMAGE:$VERSION"`) and compare with `$DIGEST`; a
  mismatch fails the job.
- Record the digest in the draft notes (existing block, now written from `$DIGEST` instead of a
  re-resolution), then publish the draft as the last step of this job with `--latest=false`.
- A failure after the version tag moved is retried with the same digest: the existing tag matches and
  the run continues; a run interrupted between version tag and draft publication resumes the same way.

### 4. Shared tags in a separate serialized job

- `publish` no longer decides or moves `:latest` or `:<major.minor>`.
- A new job `shared-tags` (`needs: publish`) owns the global, non-cancelling concurrency group
  `publish-promote` (was the `publish` job's group). `publish` has no job-level lane, so a version's
  immutable publication (version tag, signature, attestations, draft) completes without waiting behind
  another release's shared tags.
- Inside its critical section `shared-tags` lists the active GHCR version tags (the existing choose
  logic, unchanged parser: strict MAJOR.MINOR.PATCH, aliases and `sha-*` ignored), computes the newest
  version overall and the newest version in every active `MAJOR.MINOR` line (the candidate's own
  published version included), resolves each chosen version's digest from its version tag, moves
  `:latest` to the digest of the newest version overall and `:<major.minor>` for every active
  `MAJOR.MINOR` line to the digest of that line's newest version, reads each moved tag back and
  compares, and sets the GitHub Latest designation separately from the newest published (non-draft)
  release listed with `gh release list --exclude-drafts` (`gh release edit
  "v<newest-published>" --latest=true`; other releases are public with false), so a newer version
  tag whose draft publication failed is never selected.
- Because the decision is recomputed inside the critical section from active version tags, a late or
  older re-run never downgrades a shared tag, and a displaced waiting run that GitHub cancels from the
  pending slot is harmless when the executing run lists the displaced release's published version
  tag after it publishes and places `:latest` and every active line's `:<major.minor>` tag
  accordingly. A running job can list tags before the displaced release publishes, and the
  replacement pending job may fail before selection, so the running job cannot update the displaced
  release's line tag; operators check the shared tags and rerun the failed `shared-tags` job when
  needed. All three overlapping releases stay reachable under their version tags.

### 5. Failure and overlap semantics

- Error before signing/verification finished: no tag changed, draft private.
- Error during version promotion: the read-back and retry rules above make a retry with the same digest
  idempotent; a different digest for an existing version tag is refused.
- Error in the shared-tags job: version tags and published releases stay as published, but the
  shared tags may be partially updated when the job fails (including after a read-back mismatch):
  `:latest` moves first, then the line tags, then GitHub Latest, so a later failure leaves earlier
  moves in place and the failing target may already have changed. Retry the failed `shared-tags`
  job (not the whole workflow, whose `resolve` rejects an already-public Release) or let a later
  release reconcile the shared tags; the failure is reported by the existing notify-failure job.
- Three overlapping releases, a displaced waiting run and a late retry are simulated in the workflow
  tests with an isolated fake registry (no real registry, tag, signature or publish).

## Rollout

- Before switching, the owner finishes or stops active old promotion runs on GitHub (old and new job
  shapes must not hold the `publish-promote` group at the same time).
- No real tag, image or release is produced by tests; all publish tests run against stubs.

## Non-goals

- No change to what the gates test or how the image is built.
- No change to the release-PR gate's approval binding (finding 09).
- No change to the just checksum pin (finding 32 tool part, done in #1538).
- No new user-visible surface: workflow and test changes only; the `settings` smoke suite stays the
  harness proof for the `.github/workflows/` change (CONSTRAINTS rule 2).

## Alternatives

- Keeping one serialized job and only reordering its steps: fixes the signing order but leaves a
  displaced release waiting for the whole publication of another release and keeps shared tags and
  the version in one critical path; rejected by the plan's split requirement.
- A separate workflow for shared tags triggered by `workflow_run`: removes the dependency but adds a
  second workflow and cross-workflow state; a second job in the same workflow with its own
  concurrency group gives the same guarantee with less machinery.
- Moving `:latest` from the candidate tag directly: keeps the mutable tag in the path; rejected.