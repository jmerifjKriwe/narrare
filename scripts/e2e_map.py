"""Measured coverage map: schema, local trust chain and candidate ranking.

The pilot artifact is derived from a recording run (scripts.e2e_map_record)
and consumed locally only through a previously imported, verified copy: the
import step checks the hosted run metadata against the artifact content and
stamps the copy it writes. load_map then re-checks schema, age, source
commit and envelope before any node is trusted. rank_nodes turns recorded
hits into an ordered candidate list inside the caller's allowlist and never
returns a required proof; a missing hit is not evidence of safety, so the
map only ever adds candidates, and nothing here changes what CI owes.

The trust chain pins one repository: this one. The import CLI resolves its
run metadata from the forge (pinned with -R and by the API URL) and refuses
anything that is not a completed, successful workflow_dispatch run of the
pilot workflow on the repository's default branch; the artifact must agree
with that metadata before the stamped copy is installed atomically. A local
recording is identity-untrusted and can never pass the chain.

The artifact stores repo-relative paths, node ids, tiers and observed
durations only: no HTTP payloads, credentials, absolute host paths or
fixture corpora. Stdlib only.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess  # nosec B404 - fixed argv git/gh invocations, no shell
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence

MAP_SCHEMA_VERSION = 1
MAX_MAP_BYTES = 20 * 1024 * 1024
DEFAULT_TTL = timedelta(days=7)
TRUSTED_REPOSITORY = "jmerifjKriwe/narrare"
TRUSTED_BRANCH = "main"
PILOT_WORKFLOW_NAME = "E2E map pilot"
PILOT_WORKFLOW_PATH = ".github/workflows/e2e-map-pilot.yml"
PILOT_EVENT = "workflow_dispatch"
WRONG_SOURCE_REASON = "wrong source commit"
GIT = shutil.which("git") or "git"
GH = shutil.which("gh") or "gh"
DEFAULT_MAP_PATH = Path.home() / ".cache" / "narrare" / "e2e-map.json"
# S8705: every argv value is validated before any subprocess runs, so a
# dash-leading or traversal-shaped value can never become a gh option.
_ARTIFACT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


@dataclass(frozen=True)
class MapRunIdentity:
    """The hosted run a recording claims to come from."""

    repository: str
    workflow_name: str
    workflow_path: str
    run_id: int
    branch: str
    event: str
    conclusion: str


@dataclass(frozen=True)
class FileChange:
    """One changed path, with the old-file line numbers the diff touched."""

    path: str
    old_lines: frozenset[int] = frozenset()


@dataclass(frozen=True)
class CoverageMap:
    """The validated, import-stamped artifact content."""

    schema_version: int
    source_commit: str
    collector_version: str
    identity: MapRunIdentity
    built_at: datetime
    suites: tuple[str, ...]
    nodes: tuple[str, ...]
    complete: bool
    file_hits: Mapping[str, frozenset[str]]
    line_hits: Mapping[str, Mapping[str, frozenset[int]]]
    durations: Mapping[str, float]


@dataclass(frozen=True)
class MapLoadResult:
    """A validated map, or the reason the artifact was refused."""

    map: CoverageMap | None
    reason: str | None


def _load_failure(reason: str) -> MapLoadResult:
    return MapLoadResult(map=None, reason=reason)


def _str_list(payload: object) -> list[str] | None:
    if not isinstance(payload, list):
        return None
    items = cast("list[object]", payload)
    return [item for item in items if isinstance(item, str)]


def _parse_built_at(payload: object) -> datetime | None:
    if not isinstance(payload, str):
        return None
    try:
        moment = datetime.fromisoformat(payload)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment


def _hex_sha(payload: object) -> str | None:
    """A full lowercase git SHA-1, or None."""
    if not isinstance(payload, str):
        return None
    if len(payload) != 40 or any(c not in "0123456789abcdef" for c in payload):
        return None
    return payload


def _positive_int(payload: object) -> int | None:
    if not isinstance(payload, int) or isinstance(payload, bool) or payload <= 0:
        return None
    return payload


_IDENTITY_KEYS = ("repository", "workflow_name", "workflow_path", "branch", "event", "conclusion")


def _parse_identity(payload: object) -> MapRunIdentity | None:
    if not isinstance(payload, dict):
        return None
    record = cast("dict[str, object]", payload)
    strings = {key: record.get(key) for key in _IDENTITY_KEYS}
    if not all(isinstance(value, str) and value for value in strings.values()):
        return None
    run_id = _positive_int(record.get("run_id"))
    if run_id is None:
        return None
    return MapRunIdentity(
        repository=cast("str", strings["repository"]),
        workflow_name=cast("str", strings["workflow_name"]),
        workflow_path=cast("str", strings["workflow_path"]),
        run_id=run_id,
        branch=cast("str", strings["branch"]),
        event=cast("str", strings["event"]),
        conclusion=cast("str", strings["conclusion"]),
    )


def _pilot_chain_holds(identity: MapRunIdentity) -> bool:
    """Whether this identity names a successful dispatch run of the pilot.

    The repository, branch, conclusion, workflow name, workflow path and
    event must all name a successful workflow_dispatch run of this
    repository's pilot workflow on the default branch; anything else fails
    the chain with its own refusal reason at the caller.
    """
    return (
        identity.repository == TRUSTED_REPOSITORY
        and identity.workflow_name == PILOT_WORKFLOW_NAME
        and identity.workflow_path == PILOT_WORKFLOW_PATH
        and identity.event == PILOT_EVENT
        and identity.branch == TRUSTED_BRANCH
        and identity.conclusion == "success"
    )


def _chain_failure(identity: MapRunIdentity) -> str | None:
    """The refusal reason for the first pilot-chain requirement that fails."""
    if identity.repository != TRUSTED_REPOSITORY:
        return "untrusted repository"
    if (
        identity.workflow_name != PILOT_WORKFLOW_NAME
        or identity.workflow_path != PILOT_WORKFLOW_PATH
    ):
        return "not the pilot workflow"
    if identity.event != PILOT_EVENT:
        return "not a dispatch run"
    if identity.branch != TRUSTED_BRANCH:
        return "not a default-branch run"
    if identity.conclusion != "success":
        return "run did not succeed"
    return None


def load_map(
    path: Path,
    *,
    expected_commit: str,
    expected_nodes: Collection[str],
    now: datetime,
    ttl: timedelta = DEFAULT_TTL,
) -> MapLoadResult:
    """Read and validate one artifact; refuse anything the chain cannot vouch for.

    The chain: well-formed JSON under the size cap, schema v1, an identity
    and an import envelope that agree with each other and name a successful
    workflow_dispatch run of the pilot workflow on this repository's default
    branch at the expected commit, a fresh build time, a complete recording,
    and hits that only reference known nodes with positive line numbers.
    Anything else is a refusal with a reason, never a partially trusted map.

    expected_commit is the commit the artifact must have been recorded at.
    The local runner passes the merge base of the current branch, so a
    trusted default-branch artifact loads and ranks on a feature branch
    whose HEAD has moved on: exact old-line evidence stays valid against the
    recorded base while the working tree differs. WRONG_SOURCE_REASON is the
    one refusal that means "the artifact is from another commit" - a caller
    may retry without the pin and fall back to file evidence only.
    """
    try:
        if path.stat().st_size > MAX_MAP_BYTES:
            return _load_failure("artifact exceeds the size cap")
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return _load_failure(f"unreadable: {exc}")
    try:
        parsed = json.loads(text)
    except ValueError:
        return _load_failure("malformed JSON")
    if not isinstance(parsed, dict):
        return _load_failure("malformed JSON")
    record = cast("dict[str, object]", parsed)

    version = record.get("schema_version")
    if version != MAP_SCHEMA_VERSION:
        return _load_failure("unknown schema version")

    identity = _parse_identity(record.get("identity"))
    verified_payload = record.get("verified")
    envelope = _parse_identity(verified_payload)
    if identity is None or envelope is None or not isinstance(verified_payload, dict):
        return _load_failure("missing import stamp")
    verified = cast("dict[str, object]", verified_payload)
    head_sha = _hex_sha(verified.get("head_sha"))
    verified_at = _parse_built_at(verified.get("verified_at"))
    workflow_id = _positive_int(verified.get("workflow_id"))
    if head_sha is None or verified_at is None or workflow_id is None:
        return _load_failure("missing import stamp")
    failure = _chain_failure(identity)
    if failure is not None:
        return _load_failure(failure)
    if _chain_failure(envelope) is not None or not _pilot_chain_holds(envelope):
        return _load_failure("untrusted run identity")
    if identity != envelope:
        return _load_failure("envelope does not match content identity")

    source_commit = _hex_sha(record.get("source_commit"))
    if source_commit is None:
        return _load_failure("missing source commit")
    if head_sha != source_commit:
        return _load_failure("stamp does not match source commit")
    if expected_commit and source_commit != expected_commit:
        return _load_failure(WRONG_SOURCE_REASON)

    built_at = _parse_built_at(record.get("built_at"))
    if built_at is None:
        return _load_failure("missing build time")
    if built_at > now:
        return _load_failure("built in the future")
    if now - built_at > ttl:
        return _load_failure("map is stale")

    if record.get("complete") is not True:
        return _load_failure("recording incomplete")

    nodes = _str_list(record.get("nodes"))
    suites = _str_list(record.get("suites"))
    if not nodes or suites is None:
        return _load_failure("missing inventory")
    known = set(nodes)
    if len(known) != len(nodes):
        return _load_failure("duplicate nodes")
    if any(node.startswith("-") or " " in node for node in nodes):
        return _load_failure("injected node spelling")
    if any(node not in known for node in expected_nodes):
        return _load_failure("map does not cover the expected nodes")

    raw_file_hits = record.get("file_hits")
    raw_line_hits = record.get("line_hits")
    raw_durations = record.get("durations")
    if not isinstance(raw_file_hits, dict) or not isinstance(raw_line_hits, dict):
        return _load_failure("missing hits")
    if not isinstance(raw_durations, dict):
        return _load_failure("missing durations")
    raw_file_hits = cast("dict[str, object]", raw_file_hits)
    raw_line_hits = cast("dict[str, object]", raw_line_hits)
    raw_durations = cast("dict[str, object]", raw_durations)

    file_hits: dict[str, frozenset[str]] = {}
    for hit_path, hit_nodes in raw_file_hits.items():
        if hit_path.startswith("/"):
            return _load_failure("non-relative path in hits")
        hit_list = _str_list(hit_nodes)
        if hit_list is None or any(node not in known for node in hit_list):
            return _load_failure("unknown node in file hits")
        file_hits[hit_path] = frozenset(hit_list)

    line_hits: dict[str, dict[str, frozenset[int]]] = {}
    for line_path, per_node in raw_line_hits.items():
        if line_path.startswith("/") or not isinstance(per_node, dict):
            return _load_failure("malformed line hits")
        per_node_map = cast("dict[str, object]", per_node)
        tiers: dict[str, frozenset[int]] = {}
        for node, numbers in per_node_map.items():
            if node not in known or not isinstance(numbers, list):
                return _load_failure("unknown node in line hits")
            numbers_list = cast("list[object]", numbers)
            if any(
                not isinstance(number, int) or isinstance(number, bool) or number < 1
                for number in numbers_list
            ):
                return _load_failure("invalid line number in line hits")
            tiers[node] = frozenset(cast("list[int]", numbers))
        line_hits[line_path] = tiers

    durations: dict[str, float] = {}
    for node, seconds in raw_durations.items():
        if node not in known:
            return _load_failure("unknown node in durations")
        if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds < 0:
            return _load_failure("invalid duration")
        durations[node] = float(seconds)

    return MapLoadResult(
        map=CoverageMap(
            schema_version=MAP_SCHEMA_VERSION,
            source_commit=source_commit,
            collector_version=str(record.get("collector_version") or ""),
            identity=identity,
            built_at=built_at,
            suites=tuple(suites),
            nodes=tuple(nodes),
            complete=True,
            file_hits=file_hits,
            line_hits=line_hits,
            durations=durations,
        ),
        reason=None,
    )


def rank_nodes(
    changes: Sequence[FileChange],
    graph: CoverageMap,
    *,
    eligible: Collection[str],
    required: Sequence[str],
    exact_lines: bool,
) -> list[str]:
    """Order optional candidates: line evidence first, then file hits.

    Only nodes the caller marked eligible are returned, never a required
    proof. Old-line numbers at or below zero never contribute, and with
    exact_lines off the line tier is skipped entirely - a stale or foreign
    basis must not look like evidence. Ties break by measured duration,
    then by node id, so the order is deterministic.
    """
    required_set = set(required)
    allowed = set(eligible)
    tiers: dict[str, int] = {}
    for change in changes:
        hits = graph.file_hits.get(change.path)
        if not hits:
            continue
        line_evidence: set[str] = set()
        if exact_lines:
            wanted = {number for number in change.old_lines if number >= 1}
            if wanted:
                for node, hit_lines in (graph.line_hits.get(change.path) or {}).items():
                    if wanted & hit_lines:
                        line_evidence.add(node)
        for node in hits:
            if node in required_set or node not in allowed:
                continue
            tier = 0 if node in line_evidence else 1
            tiers[node] = min(tiers.get(node, tier), tier)
    ordered = sorted(
        tiers.items(),
        key=lambda item: (item[1], graph.durations.get(item[0], float("inf")), item[0]),
    )
    return [node for node, _tier in ordered]


def _strip_diff_path(token: str) -> str | None:
    """The repo path behind a +++/--- token; None for /dev/null."""
    if token == "/dev/null":
        return None
    for prefix in ("a/", "b/"):
        if token.startswith(prefix):
            return token[len(prefix) :]
    return token


def changed_files(
    basis: str, *, runner: Callable[..., subprocess.CompletedProcess[str]] | None = None
) -> list[FileChange]:
    """The worktree change set against basis, with old-file line numbers.

    The parser reads both header paths of every file boundary: '--- a/old'
    names the old file, '+++ b/new' the new one, and a deletion has no
    '+++ b/' at all ('+++ /dev/null') - its old lines belong to the file the
    header deletes. Every 'diff --git' line resets the active paths, so a
    deleted file can never lend its lines to the file before it. Pure
    insertions touch no old lines and carry an empty set, so they only ever
    reach the file-hit tier. Any git failure returns nothing: without a
    readable diff the ranking falls back to file hits of nothing.
    """
    run = runner if runner is not None else subprocess.run
    try:
        proc = run(
            [GIT, "diff", "-U0", "--no-renames", basis],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=30,
        )
        if proc.returncode != 0:
            return []
        output = proc.stdout or ""
    except OSError, subprocess.TimeoutExpired:
        return []
    changes: dict[str, set[int]] = {}
    current: str | None = None
    old_path: str | None = None
    in_hunks = False  # header lines only count before the file's first @@
    for line in output.splitlines():
        if line.startswith("diff --git "):
            current = None  # every file boundary resets the attribution
            old_path = None
            in_hunks = False
            continue
        if not line.startswith("@@"):
            # body text is never hunk metadata; headers only count before
            # the file's first @@, so a body line that renders as ---
            # or +++ cannot hijack the active path
            if not in_hunks and line.startswith("--- "):
                old_path = _strip_diff_path(line[4:].strip())
            elif not in_hunks and line.startswith("+++ "):
                new_path = _strip_diff_path(line[4:].strip())
                current = new_path if new_path is not None else old_path
                if current is not None:
                    changes.setdefault(current, set())
            continue
        in_hunks = True
        if current is None:
            continue
        old_part = line.split()[1]
        old_part = old_part[1:]
        start_text, comma, count_text = old_part.partition(",")
        try:
            start = int(start_text)
            count = int(count_text) if comma else 1
        except ValueError:
            continue
        if count > 0:
            changes[current].update(range(start, start + count))
    return [
        FileChange(path=path, old_lines=frozenset(number for number in numbers if number >= 1))
        for path, numbers in sorted(changes.items())
    ]


def verify_and_import(
    artifact: Path,
    metadata: Mapping[str, object],
    *,
    destination: Path,
    now: datetime,
) -> str | None:
    """Stamp one hosted artifact into the local cache after identity checks.

    metadata carries the hosted run facts exactly as the forge reported
    them: repository, workflow name and path, workflow id, run id, branch,
    event, conclusion, status, head sha and the repository's default
    branch. Nothing is substituted here - the artifact content must agree
    with that metadata, and the whole artifact must pass load_map's chain
    before the stamped copy replaces the cache atomically (a refusal never
    touches the previous copy). The forge answer is the only trust anchor.
    Returns the refusal reason, or None when the copy was written.
    """
    if metadata.get("repository") != TRUSTED_REPOSITORY:
        return "untrusted repository"
    if metadata.get("branch") != TRUSTED_BRANCH or metadata.get("default_branch") != TRUSTED_BRANCH:
        return "not a default-branch run"
    if metadata.get("event") != PILOT_EVENT:
        return "not a dispatch run"
    if (
        metadata.get("workflow_name") != PILOT_WORKFLOW_NAME
        or metadata.get("workflow_path") != PILOT_WORKFLOW_PATH
    ):
        return "not the pilot workflow"
    if metadata.get("conclusion") != "success" or metadata.get("status") != "completed":
        return "run did not succeed"
    head_sha = _hex_sha(metadata.get("head_sha"))
    if head_sha is None:
        return "missing head sha"
    run_id = _positive_int(metadata.get("run_id"))
    workflow_id = _positive_int(metadata.get("workflow_id"))
    if run_id is None or workflow_id is None:
        return "incomplete run identity"

    try:
        payload = json.loads(artifact.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"unreadable artifact: {exc}"
    if not isinstance(payload, dict):
        return "malformed artifact"
    content = cast("dict[str, object]", payload)
    if content.get("source_commit") != head_sha:
        return "stamp does not match source commit"
    identity = _parse_identity(content.get("identity"))
    if identity is None:
        return "artifact identity is not the hosted run"
    as_identity = {
        "repository": identity.repository,
        "workflow_name": identity.workflow_name,
        "workflow_path": identity.workflow_path,
        "run_id": identity.run_id,
        "branch": identity.branch,
        "event": identity.event,
        "conclusion": identity.conclusion,
    }
    claimed: dict[str, object] = {
        "repository": metadata.get("repository"),
        "workflow_name": metadata.get("workflow_name"),
        "workflow_path": metadata.get("workflow_path"),
        "run_id": run_id,
        "branch": metadata.get("branch"),
        "event": metadata.get("event"),
        "conclusion": metadata.get("conclusion"),
    }
    if claimed != as_identity:
        return "artifact identity is not the hosted run"

    verified: dict[str, object] = {
        **as_identity,
        "workflow_id": workflow_id,
        "head_sha": head_sha,
        "verified_at": now.isoformat(),
    }
    stamped = {**content, "verified": verified}
    destination.parent.mkdir(parents=True, exist_ok=True)
    # a unique staging file in the destination's directory: distinct from
    # the destination even for a .staging-suffixed --path (a rejected
    # import must never touch the installed copy) and collision-free
    # between concurrent or same-stem imports
    descriptor, staging_name = tempfile.mkstemp(
        dir=destination.parent, prefix=f"{destination.name}.", suffix=".staging"
    )
    os.close(descriptor)
    staged = Path(staging_name)
    staged.write_text(json.dumps(stamped), encoding="utf-8")
    result = load_map(staged, expected_commit="", expected_nodes=(), now=now)
    if result.map is None:
        staged.unlink(missing_ok=True)
        return result.reason or "artifact failed validation"
    os.replace(staged, destination)
    return None


def _utc_now() -> datetime:
    """The importer's calendar clock (tests freeze it; the TTL applies to it)."""
    return datetime.now(UTC)


def _validated_artifact(name: str) -> str | None:
    """The artifact name, or None when it could be read as a gh option.

    A plain name only: ASCII letters, digits, dot, underscore, hyphen, no
    leading dash, no separators. Anything else - dash-leading, traversal
    shaped, empty - is refused before any subprocess runs.
    """
    if _ARTIFACT_PATTERN.fullmatch(name):
        return name
    return None


def _validated_cache_path(raw: str) -> Path | None:
    """The caller's explicit cache destination, or None when implausible.

    The path is the caller's explicit choice and need not exist (missing
    parents are created at install time); it is refused when it cannot
    name a file: an existing directory, the filesystem root, or a value
    ending in a separator.
    """
    if not raw or raw.endswith(("/", os.sep)):
        return None
    resolved = Path(raw).expanduser().resolve()
    if resolved.is_dir() or resolved == Path(resolved.anchor):
        return None
    return Path(raw).expanduser()


def main(
    argv: Sequence[str] | None = None,
    *,
    gh_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> int:
    """Entry point that may touch the network: import a hosted artifact.

    Every gh call is pinned to this repository - the download by -R, the
    metadata by the API URL - so no invocation can answer for a different
    repository. The run facts come from the forge's answer alone; none of
    them is substituted from local constants.
    """
    import argparse
    import tempfile

    parser = argparse.ArgumentParser(
        prog="scripts.e2e_map",
        description="Import a verified E2E map artifact from a hosted pilot run.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    imp = sub.add_parser("import", help="download (gh) and stamp one pilot artifact")
    imp.add_argument("--run-id", type=int, required=True, help="the workflow run id")
    imp.add_argument(
        "--artifact",
        default="e2e-map-pilot",
        help="artifact name (letters, digits, dot, underscore, hyphen; no leading dash)",
    )
    imp.add_argument("--path", default=str(DEFAULT_MAP_PATH), help="local cache file path")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    if args.command != "import":  # pragma: no cover - argparse required=True
        return 2
    # S8705: validate every argv value that could reach a subprocess BEFORE
    # any gh invocation; a refusal exits 2 without touching the network.
    artifact = _validated_artifact(args.artifact)
    if artifact is None:
        print(
            "e2e-map: --artifact must be a plain name (ASCII letters, digits, "
            "dot, underscore, hyphen; no leading dash)",
            file=sys.stderr,
        )
        return 2
    if args.run_id <= 0:
        print("e2e-map: --run-id must be a positive integer", file=sys.stderr)
        return 2
    destination = _validated_cache_path(args.path)
    if destination is None:
        print(f"e2e-map: --path does not name a plausible file: {args.path}", file=sys.stderr)
        return 2
    run = gh_runner if gh_runner is not None else subprocess.run

    def _api(path: str) -> dict[str, object] | None:
        try:
            proc = run(  # nosec  # fixed argv gh invocation
                [GH, "api", path],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"e2e-map: run metadata failed: {exc}", file=sys.stderr)
            return None
        if proc.returncode != 0:
            print(f"e2e-map: run metadata failed: {proc.stdout}", file=sys.stderr)
            return None
        try:
            return cast("dict[str, object]", json.loads(proc.stdout or "{}"))
        except ValueError:
            print("e2e-map: run metadata malformed", file=sys.stderr)
            return None

    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        try:
            proc = run(  # nosec  # fixed argv gh invocation
                [
                    GH,
                    "run",
                    "download",
                    str(args.run_id),
                    "-n",
                    artifact,
                    "-D",
                    str(workdir),
                    "-R",
                    TRUSTED_REPOSITORY,
                ],
                cwd=Path.cwd(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"e2e-map: download failed: {exc}", file=sys.stderr)
            return 2
        if proc.returncode != 0:
            print(f"e2e-map: download failed: {proc.stdout}", file=sys.stderr)
            return 2
        run_json = _api(f"repos/{TRUSTED_REPOSITORY}/actions/runs/{args.run_id}")
        if run_json is None:
            return 2
        repo_json = _api(f"repos/{TRUSTED_REPOSITORY}")
        if repo_json is None:
            return 2
        try:
            repository = cast("dict[str, object]", run_json["repository"])
            metadata: dict[str, object] = {
                "repository": repository["full_name"],
                "workflow_name": run_json["name"],
                "workflow_path": run_json["path"],
                "workflow_id": run_json["workflow_id"],
                "run_id": run_json["id"],
                "branch": run_json["head_branch"],
                "event": run_json["event"],
                "conclusion": run_json["conclusion"],
                "status": run_json["status"],
                "head_sha": run_json["head_sha"],
                "default_branch": repo_json["default_branch"],
            }
        except KeyError, TypeError:
            print("e2e-map: run metadata incomplete", file=sys.stderr)
            return 2
        if metadata["run_id"] != args.run_id:
            print("e2e-map: the forge answered for another run", file=sys.stderr)
            return 2
        artifacts = list(workdir.iterdir())
        if len(artifacts) != 1:
            print("e2e-map: expected exactly one artifact file", file=sys.stderr)
            return 2
        refusal = verify_and_import(
            artifacts[0],
            metadata,
            destination=destination,
            now=_utc_now(),
        )
        if refusal:
            print(f"e2e-map: import refused: {refusal}", file=sys.stderr)
            return 2
        print(f"e2e-map: imported verified map to {args.path}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
