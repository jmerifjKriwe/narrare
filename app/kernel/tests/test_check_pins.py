"""The pin check reads every pin from the tree, and its comparisons bite."""

import json
import re
import urllib.request
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from scripts import check_pins

ROOT = Path(__file__).resolve().parents[3]


def _pin(name: str, files: tuple[tuple[str, int], ...], pattern: str) -> check_pins.Pin:
    return check_pins.Pin(
        name=name,
        files=files,
        pattern=pattern,
        upstream=("github", f"owner/{name}"),
    )


def test_reads_every_pin_from_the_tree() -> None:
    states = {state.pin.name: state for state in check_pins.read_pins(ROOT)}

    assert set(states) == {
        "actionlint",
        "actionlint-digest",
        "zizmor",
        "pip-audit",
        "syft",
        "pgvector",
        "pgvector-pg18",
        "postgres",
        "just",
    }
    assert re.fullmatch(r"\d+\.\d+\.\d+", states["actionlint"].current)
    assert states["actionlint-digest"].current.startswith("sha256:")
    assert re.fullmatch(r"\d+\.\d+\.\d+", states["zizmor"].current)
    assert re.fullmatch(r"\d+\.\d+\.\d+", states["pip-audit"].current)
    assert re.fullmatch(r"v\d+\.\d+\.\d+", states["syft"].current)
    assert re.fullmatch(r"\d+\.\d+\.\d+", states["just"].current)
    # Eleven blocks across nine files, one digest: read_pins raises otherwise.
    assert states["pgvector"].current.startswith("sha256:")
    assert states["postgres"].current.startswith("sha256:")


def _pgvector_pin() -> check_pins.Pin:
    return next(pin for pin in check_pins.PINS if pin.name == "pgvector")


def _pg18_pin() -> check_pins.Pin:
    return next(pin for pin in check_pins.PINS if pin.name == "pgvector-pg18")


def _postgres_pin() -> check_pins.Pin:
    return next(pin for pin in check_pins.PINS if pin.name == "postgres")


def _just_pin() -> check_pins.Pin:
    return next(pin for pin in check_pins.PINS if pin.name == "just")


# Fail closed: every sha256 digest token in the carrier surface is a carrier
# until an explicit entry says otherwise. Recognising Docker syntax forms is an
# allowlist with a hole per form — two review rounds found the same defect twice,
# and the next form would be a third. The token is the signal, not the syntax.
# Digests are lowercase by definition: Docker writes them that way, an uppercase
# spelling is not a valid digest reference, and every pin pattern keeps the same
# assumption. Widen the token scan and the patterns together or not at all.
_DIGEST_TOKEN = re.compile(r"(sha256:[0-9a-f]{64})")

# Deliberate non-carriers: (path, digest) -> (occurrences, why it is prose or an
# example and not a live pin, the exact line carrying it). The count is how many
# occurrences are exempt and must equal the matching lines; a live reference
# reusing the digest is not covered by it. Binding the entry to the line keeps
# a replacement from passing on an unchanged count. Keep this empty while the
# surface allows it; each entry is an audit trail. None exists today.
_IGNORED_DIGESTS: dict[tuple[str, str], tuple[int, str, str]] = {}

# `mutants` is mutmut's sandbox (a gitignored build dir this tree's mutation
# run creates); it copies docker-compose*.yml and would otherwise surface
# copies of already-pinned digests.
_IGNORED_DIRS = {".git", ".venv", "node_modules", "mutants"}


def _compose_files(root: Path) -> list[Path]:
    return [
        path
        for pattern in ("docker-compose*.yml", "docker-compose*.yaml")
        for path in sorted(root.rglob(pattern))
        if not _IGNORED_DIRS.intersection(path.relative_to(root).parts)
    ]


def _workflow_surface(root: Path) -> list[Path]:
    github = root / ".github"
    return [
        *sorted(github.rglob("*.yml")),
        *sorted(github.rglob("*.yaml")),
        *_compose_files(root),
    ]


def _digest_token_counts(path: Path) -> Counter[str]:
    return Counter(_DIGEST_TOKEN.findall(path.read_text(encoding="utf-8")))


def _pin_coverage(
    root: Path,
) -> tuple[Counter[tuple[str, str]], dict[tuple[str, str], set[str]]]:
    """How many occurrences each pin reads, and which pins read a (file, digest)."""
    covered: Counter[tuple[str, str]] = Counter()
    owners: dict[tuple[str, str], set[str]] = {}
    for pin in check_pins.PINS:
        for name, _expected in pin.files:
            text = (root / name).read_text(encoding="utf-8")
            for digest in re.findall(pin.pattern, text, flags=re.MULTILINE):
                covered[(name, digest)] += 1
                owners.setdefault((name, digest), set()).add(pin.name)
    return covered, owners


def _unowned_and_shared(
    root: Path,
    ignored: dict[tuple[str, str], tuple[int, str, str]] | None = None,
) -> tuple[list[tuple[str, str]], list[tuple[str, str, set[str]]]]:
    ignored = _IGNORED_DIGESTS if ignored is None else ignored
    covered, owners = _pin_coverage(root)
    seen: dict[tuple[str, str], int] = {}
    for path in _workflow_surface(root):
        name = path.relative_to(root).as_posix()
        for digest, count in _digest_token_counts(path).items():
            seen[(name, digest)] = count

    # An entry describes its file exactly: it must exempt at least one
    # occurrence (zero is a silent no-op) and exactly the occurrences no pin
    # reads. Any deviation is an error — an over-declared count would hide a
    # live carrier, an under-declared one is stale, and a zero or negative
    # count waives nothing while still claiming an audit trail.
    for (name, digest), (exempted, reason, prose) in ignored.items():
        if not reason.strip():
            raise AssertionError(f"ignore entry {name} {digest} has no reason")
        if exempted < 1:
            raise AssertionError(
                f"ignore entry {name} {digest} exempts {exempted} occurrence(s); "
                "at least 1 is required"
            )
        remaining = seen.get((name, digest), 0) - covered.get((name, digest), 0)
        if exempted != remaining:
            raise AssertionError(
                f"ignore entry {name} {digest} exempts {exempted} occurrence(s) "
                f"but {remaining} are unowned"
            )
        if digest not in prose:
            raise AssertionError(f"ignore entry {name} {digest} does not name the digest")
        matching_lines = (root / name).read_text(encoding="utf-8").splitlines().count(prose)
        found = matching_lines * prose.count(digest)
        if found != exempted:
            raise AssertionError(
                f"ignore entry {name} {digest} covers {found} digest occurrence(s), "
                f"not {exempted}; a replacement would waive a live carrier"
            )

    unowned: list[tuple[str, str]] = []
    shared: list[tuple[str, str, set[str]]] = []
    for (name, digest), count in seen.items():
        exempted = ignored.get((name, digest), (0, ""))[0]
        missing = count - covered.get((name, digest), 0) - exempted
        unowned.extend([(name, digest)] * max(missing, 0))
        pins = owners.get((name, digest), set())
        if len(pins) > 1:
            shared.append((name, digest, pins))
    return sorted(unowned), sorted(shared)


def _copy_pin_files(pin: check_pins.Pin, tmp_path: Path) -> None:
    for name, _expected in pin.files:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text((ROOT / name).read_text(encoding="utf-8"), encoding="utf-8")


def _copy_all_pin_files(tmp_path: Path) -> None:
    for pin in check_pins.PINS:
        _copy_pin_files(pin, tmp_path)


def test_the_pgvector_pin_reads_every_live_carrier() -> None:
    """A carrier the pin does not list is drift it cannot see."""
    assert {name for name, _expected in _pgvector_pin().files} == {
        ".github/workflows/_test.yml",
        ".github/workflows/mutation.yml",
        ".github/workflows/_e2e.yml",
        ".github/workflows/screenshots.yml",
        ".github/workflows/demo-videos.yml",
        ".github/workflows/e2e-map-pilot.yml",
        ".github/workflows/_container-gates.yml",
        ".github/actions/container-smoke/action.yml",
        ".github/actions/container-upgrade/action.yml",
        "docker-compose.dev.yml",
        "docker-compose.release.yml",
    }


def test_a_drifted_digest_in_a_new_carrier_is_an_error(tmp_path: Path) -> None:
    """The bare ref on a `docker run` line counts like an `image:` site."""
    pin = _pgvector_pin()
    _copy_pin_files(pin, tmp_path)
    carrier = tmp_path / ".github/actions/container-smoke/action.yml"
    carrier.write_text(
        re.sub(
            r"sha256:[0-9a-f]{64}",
            "sha256:" + "0" * 64,
            carrier.read_text(encoding="utf-8"),
            count=1,
        ),
        encoding="utf-8",
    )

    with pytest.raises(check_pins.PinError, match="disagreeing"):
        check_pins.read_pins(tmp_path, pins=(pin,))


def test_the_prepared_server_ref_is_read_by_its_own_pin() -> None:
    """PG18 is the prepared-server topology, not the pg17 storage pin."""
    states = {state.pin.name: state for state in check_pins.read_pins(ROOT)}
    marked = re.findall(
        _pg18_pin().pattern,
        (ROOT / ".github/workflows/_container-gates.yml").read_text(encoding="utf-8"),
        flags=re.MULTILINE,
    )

    assert len(marked) == 1
    assert states["pgvector-pg18"].current == marked[0]
    assert states["pgvector"].current != states["pgvector-pg18"].current
    assert {name for name, _expected in _pg18_pin().files} == {
        ".github/workflows/_container-gates.yml",
    }


def test_a_drifted_pg18_ref_is_read_as_the_drifted_value(tmp_path: Path) -> None:
    # The pg18 pin has one carrier since the gates deduplicated into
    # _container-gates.yml, so there is no second carrier to disagree with:
    # drift shows as the read value departing from the live tree's.
    pin = _pg18_pin()
    _copy_pin_files(pin, tmp_path)
    carrier = tmp_path / ".github/workflows/_container-gates.yml"
    carrier.write_text(
        re.sub(
            r"sha256:[0-9a-f]{64} # pg18",
            "sha256:" + "0" * 64 + " # pg18",
            carrier.read_text(encoding="utf-8"),
            count=1,
        ),
        encoding="utf-8",
    )

    drifted = check_pins.read_pins(tmp_path, pins=(pin,))[0].current
    live = {state.pin.name: state for state in check_pins.read_pins(ROOT)}["pgvector-pg18"].current
    assert drifted == "sha256:" + "0" * 64
    assert drifted != live


@pytest.mark.parametrize("marker", ["# pg18", "#pg18", "#\tpg18"])
def test_the_pg17_pin_needs_its_marker_lookahead(marker: str) -> None:
    """The shipped pattern, not a local copy, must exclude the marked pg18 ref."""
    pin = _pgvector_pin()
    states = {state.pin.name: state for state in check_pins.read_pins(ROOT)}

    assert states["pgvector"].current != states["pgvector-pg18"].current
    marked = re.compile(pin.pattern, flags=re.MULTILINE)
    pg18_line = (
        "            pgvector/pgvector@sha256:"
        + "b" * 64
        + " "
        + marker
        + " prepared-server topology"
    )
    assert marked.search(pg18_line) is None


def test_a_marker_less_ref_would_enter_the_pg17_pin(tmp_path: Path) -> None:
    """Without its marker the prepared-server ref reads as pg17 drift."""
    pin = _pgvector_pin()
    _copy_pin_files(pin, tmp_path)
    carrier = tmp_path / ".github/workflows/_container-gates.yml"
    carrier.write_text(
        re.sub(r" # pg18[^\n]*", "", carrier.read_text(encoding="utf-8")),
        encoding="utf-8",
    )

    with pytest.raises(check_pins.PinError, match="expected 1 match"):
        check_pins.read_pins(tmp_path, pins=(pin,))


def test_the_pg18_pattern_also_reads_the_image_form(tmp_path: Path) -> None:
    digest = "sha256:" + "a" * 64
    (tmp_path / "a.yml").write_text(
        f"    image: pgvector/pgvector@{digest} # pg18\n", encoding="utf-8"
    )
    pin = replace(_pg18_pin(), files=(("a.yml", 1),))

    assert check_pins.read_pins(tmp_path, pins=(pin,))[0].current == digest


def test_the_postgres_pattern_also_reads_the_image_form(tmp_path: Path) -> None:
    digest = "sha256:" + "b" * 64
    (tmp_path / "a.yml").write_text(f"    image: postgres:17@{digest}\n", encoding="utf-8")
    pin = replace(_postgres_pin(), files=(("a.yml", 1),))

    assert check_pins.read_pins(tmp_path, pins=(pin,))[0].current == digest


def test_a_one_sided_edit_of_the_just_pin_is_an_error(tmp_path: Path) -> None:
    """Bumping only one marked line disagrees with the other copy."""
    pin = _just_pin()
    _copy_pin_files(pin, tmp_path)
    carrier = tmp_path / ".mise.toml"
    current = check_pins.read_pins(ROOT, pins=(pin,))[0].current
    parts = current.split(".")
    drifted = f"{parts[0]}.{parts[1]}.{int(parts[2]) + 1}"
    text = carrier.read_text(encoding="utf-8")
    rewritten = text.replace(f'"{current}"', f'"{drifted}"', 1)
    assert rewritten != text, f"fixture did not find {current!r} in .mise.toml"
    carrier.write_text(rewritten, encoding="utf-8")

    with pytest.raises(check_pins.PinError, match="disagreeing"):
        check_pins.read_pins(tmp_path, pins=(pin,))


@pytest.mark.parametrize("quote", ['"', "'"])
def test_a_quoted_image_value_is_read_by_read_pins_and_the_guard(
    tmp_path: Path, quote: str
) -> None:
    """A quoted YAML scalar is the same carrier; both readers must accept it."""
    _copy_all_pin_files(tmp_path)
    quoted = [
        (
            ".github/workflows/_test.yml",
            r"image: (pgvector/pgvector@sha256:[0-9a-f]{64})",
            "image: " + quote + r"\1" + quote,
        ),
        (
            ".github/workflows/_container-gates.yml",
            r"^([ \t]+)(pgvector/pgvector@sha256:[0-9a-f]{64})([ \t]+# pg18\b.*)$",
            r"\1" + quote + r"\2" + quote + r"\3",
        ),
        (
            ".github/workflows/_container-gates.yml",
            r"^([ \t]+)(postgres:17@sha256:[0-9a-f]{64})$",
            r"\1" + quote + r"\2" + quote,
        ),
    ]
    for name, pattern, replacement in quoted:
        path = tmp_path / name
        text = path.read_text(encoding="utf-8")
        rewritten = re.sub(pattern, replacement, text, count=1, flags=re.MULTILINE)
        assert rewritten != text, f"{name}: fixture did not find {pattern}"
        path.write_text(rewritten, encoding="utf-8")

    states = {state.pin.name: state for state in check_pins.read_pins(tmp_path)}

    assert states["pgvector"].current.startswith("sha256:")
    assert states["pgvector-pg18"].current.startswith("sha256:")
    assert states["postgres"].current.startswith("sha256:")
    unowned, shared = _unowned_and_shared(tmp_path)
    assert not unowned, f"quoted image values read as unowned: {unowned}"
    assert not shared, f"quoted image values read as shared: {shared}"


def test_every_digest_in_the_surface_belongs_to_exactly_one_pin() -> None:
    """Fail closed: a token no pin reads is drift waiting to happen (postgres:17 was one)."""
    unowned, shared = _unowned_and_shared(ROOT)

    assert not unowned, f"digests no pin reads: {unowned}"
    assert not shared, f"digests two pins claim: {shared}"


def test_a_digest_two_pins_claim_is_shared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two pins matching one carrier land in shared; a single owner does not."""
    shared_digest = "sha256:" + "c" * 64
    single_digest = "sha256:" + "d" * 64
    carrier = tmp_path / ".github" / "workflows" / "two.yml"
    carrier.parent.mkdir(parents=True)
    carrier.write_text(
        f"    image: shared@{shared_digest}\n    image: only-first@{single_digest}\n",
        encoding="utf-8",
    )
    both = r"^[ \t]+image: (?:shared|only-first)@(sha256:[0-9a-f]{64})"
    only_shared = r"^[ \t]+image: shared@(sha256:[0-9a-f]{64})"
    first = _pin("first", ((".github/workflows/two.yml", 2),), both)
    second = _pin("second", ((".github/workflows/two.yml", 1),), only_shared)
    monkeypatch.setattr(check_pins, "PINS", (first, second))

    unowned, shared = _unowned_and_shared(tmp_path)

    assert not unowned
    assert shared == [(".github/workflows/two.yml", shared_digest, {"first", "second"})]


def test_a_new_carrier_line_is_unowned(tmp_path: Path) -> None:
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "e" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text(f"    image: evil/db@{digest}\n", encoding="utf-8")

    unowned, shared = _unowned_and_shared(tmp_path)

    assert unowned == [(".github/workflows/extra.yml", digest)]
    assert not shared


def test_a_nested_compose_file_is_scanned(tmp_path: Path) -> None:
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "1" * 64
    nested = tmp_path / "deploy" / "stack" / "docker-compose.yaml"
    nested.parent.mkdir(parents=True)
    nested.write_text(f"services:\n  db:\n    image: evil/db@{digest}\n", encoding="utf-8")

    unowned, _shared = _unowned_and_shared(tmp_path)

    assert ("deploy/stack/docker-compose.yaml", digest) in unowned


def test_an_extra_occurrence_of_an_owned_digest_is_unowned(tmp_path: Path) -> None:
    """Ownership is per occurrence: a second ref of the same digest is still a carrier."""
    _copy_all_pin_files(tmp_path)
    carrier = tmp_path / ".github/workflows/_test.yml"
    text = carrier.read_text(encoding="utf-8")
    match = re.search(r"image: pgvector/pgvector@(sha256:[0-9a-f]{64})", text)
    assert match is not None
    digest = match.group(1)
    carrier.write_text(text + f'      - run: docker pull "evil/db@{digest}"\n', encoding="utf-8")

    unowned, shared = _unowned_and_shared(tmp_path)

    assert unowned == [(".github/workflows/_test.yml", digest)]
    assert not shared


@pytest.mark.parametrize(
    "command",
    [
        'docker pull "evil/db@{digest}"',
        "docker container run --rm evil/db@{digest}",
        "docker image pull evil/db@{digest}",
        'API="sha256:{hex}"; docker pull "evil/db@$API"',
        "docker run -d \\\n            evil/db@{digest} postgres -c fsync=off",
    ],
)
def test_an_unusual_docker_form_is_still_found(tmp_path: Path, command: str) -> None:
    """A syntax allowlist leaves a hole per form; the digest token is the signal."""
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "5" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text(
        "    steps:\n      - run: |\n          "
        + command.format(digest=digest, hex=digest.removeprefix("sha256:"))
        + "\n",
        encoding="utf-8",
    )

    unowned, shared = _unowned_and_shared(tmp_path)

    assert unowned == [(".github/workflows/extra.yml", digest)]
    assert not shared


def _prose_line(digest: str) -> str:
    return f'      - run: echo "see image@{digest} in the docs"'


def test_an_ignored_prose_example_is_not_reported(tmp_path: Path) -> None:
    """Prose is the one exception, and it costs an exact entry with a reason."""
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "4" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    prose = _prose_line(digest)
    extra.write_text(f"    steps:\n{prose}\n", encoding="utf-8")
    ignored = {(".github/workflows/extra.yml", digest): (1, "prose example, not a carrier", prose)}

    unowned, shared = _unowned_and_shared(tmp_path)

    assert unowned == [(".github/workflows/extra.yml", digest)]
    allowed, shared = _unowned_and_shared(tmp_path, ignored=ignored)

    assert not allowed
    assert not shared

    extra.write_text(
        extra.read_text(encoding="utf-8") + f'      - run: docker pull "live/db@{digest}"\n',
        encoding="utf-8",
    )

    with pytest.raises(AssertionError, match=r"exempts 1 .*but 2 are unowned"):
        _unowned_and_shared(tmp_path, ignored=ignored)


def test_replacing_an_ignored_prose_line_with_a_live_carrier_is_an_error(tmp_path: Path) -> None:
    """An unchanged count cannot hide a prose line swapped for a live pull."""
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "b" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    prose = _prose_line(digest)
    extra.write_text(f"    steps:\n{prose}\n", encoding="utf-8")
    ignored = {(".github/workflows/extra.yml", digest): (1, "prose example, not a carrier", prose)}
    extra.write_text(f'    steps:\n      - run: docker pull "live/db@{digest}"\n', encoding="utf-8")

    with pytest.raises(AssertionError, match=r"covers 0 digest occurrence\(s\), not 1"):
        _unowned_and_shared(tmp_path, ignored=ignored)


def test_a_prose_line_with_the_digest_twice_exempts_both(tmp_path: Path) -> None:
    """One line can carry two occurrences; the exemption counts occurrences."""
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "d" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    prose = f'      - run: echo "compare image@{digest} with mirror@{digest}"'
    extra.write_text(f"    steps:\n{prose}\n", encoding="utf-8")
    ignored = {(".github/workflows/extra.yml", digest): (2, "prose example", prose)}

    unowned, shared = _unowned_and_shared(tmp_path, ignored=ignored)

    assert not unowned
    assert not shared


def test_an_ignore_entry_must_bind_to_the_digest_line(tmp_path: Path) -> None:
    """Binding to a line without the digest would not describe the exemption."""
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "c" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text(f"    steps:\n{_prose_line(digest)}\n", encoding="utf-8")
    ignored = {(".github/workflows/extra.yml", digest): (1, "prose example", "    steps:")}

    with pytest.raises(AssertionError, match="does not name the digest"):
        _unowned_and_shared(tmp_path, ignored=ignored)


def test_an_under_declared_ignore_count_is_an_error(tmp_path: Path) -> None:
    """An entry that exempts fewer occurrences than the file carries is stale."""
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "9" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    prose = _prose_line(digest)
    extra.write_text(
        f'    steps:\n{prose}\n      - run: echo "and image@{digest} once more"\n',
        encoding="utf-8",
    )
    ignored = {(".github/workflows/extra.yml", digest): (1, "prose example, not a carrier", prose)}

    with pytest.raises(AssertionError, match=r"exempts 1 .*but 2 are unowned"):
        _unowned_and_shared(tmp_path, ignored=ignored)


@pytest.mark.parametrize("exempted", [-1, 0])
def test_a_non_positive_ignore_count_is_an_error(tmp_path: Path, exempted: int) -> None:
    """A count below one waives nothing but still claims an audit trail."""
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "a" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    prose = _prose_line(digest)
    extra.write_text(f"    steps:\n{prose}\n", encoding="utf-8")
    ignored = {(".github/workflows/extra.yml", digest): (exempted, "prose example", prose)}

    with pytest.raises(AssertionError, match="at least 1 is required"):
        _unowned_and_shared(tmp_path, ignored=ignored)


def test_an_over_declared_ignore_count_cannot_waive_a_live_carrier(tmp_path: Path) -> None:
    """An entry may never exempt more occurrences than the file leaves unowned."""
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "6" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    prose = _prose_line(digest)
    extra.write_text(f"    steps:\n{prose}\n", encoding="utf-8")
    ignored = {(".github/workflows/extra.yml", digest): (2, "prose example, not a carrier", prose)}

    with pytest.raises(AssertionError, match=r"exempts 2 .*but 1 are unowned"):
        _unowned_and_shared(tmp_path, ignored=ignored)


def test_a_stale_ignore_entry_is_an_error(tmp_path: Path) -> None:
    """The prose line is gone, so the entry would pre-authorise a later one."""
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "7" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    prose = _prose_line(digest)
    extra.write_text(f"    steps:\n{prose}\n", encoding="utf-8")
    ignored = {(".github/workflows/extra.yml", digest): (1, "prose example, not a carrier", prose)}
    extra.write_text("    steps: []\n", encoding="utf-8")

    with pytest.raises(AssertionError, match=r"exempts 1 .*but 0 are unowned"):
        _unowned_and_shared(tmp_path, ignored=ignored)


def test_an_ignore_entry_without_a_reason_is_an_error(tmp_path: Path) -> None:
    """The reason is the audit trail; an empty one is not an entry."""
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "8" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    prose = _prose_line(digest)
    extra.write_text(f"    steps:\n{prose}\n", encoding="utf-8")
    ignored = {(".github/workflows/extra.yml", digest): (1, "   ", prose)}

    with pytest.raises(AssertionError, match="has no reason"):
        _unowned_and_shared(tmp_path, ignored=ignored)


def test_missing_pin_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "only.yml").write_text("nothing to see\n", encoding="utf-8")
    pin = _pin("missing", (("only.yml", 1),), r"pin=(\d+)")

    with pytest.raises(check_pins.PinError, match=r"expected 1 match\(es\) in only\.yml"):
        check_pins.read_pins(tmp_path, pins=(pin,))


def test_a_missing_file_is_a_pin_error(tmp_path: Path) -> None:
    pin = _pin("absent", (("absent.yml", 1),), r"pin=(\d+)")

    with pytest.raises(check_pins.PinError, match=r"cannot read absent\.yml"):
        check_pins.read_pins(tmp_path, pins=(pin,))


def test_disagreeing_copies_are_an_error(tmp_path: Path) -> None:
    (tmp_path / "a.yml").write_text("image: pin@sha256:aaa\n", encoding="utf-8")
    (tmp_path / "b.yml").write_text("image: pin@sha256:bbb\n", encoding="utf-8")
    pin = _pin("shared", (("a.yml", 1), ("b.yml", 1)), r"^image: pin@(sha256:\w+)")

    with pytest.raises(check_pins.PinError, match="disagreeing"):
        check_pins.read_pins(tmp_path, pins=(pin,))


def test_a_lost_site_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "a.yml").write_text("image: pin@sha256:aaa\n", encoding="utf-8")
    (tmp_path / "b.yml").write_text("image: pin:pg17\n", encoding="utf-8")
    pin = _pin("shared", (("a.yml", 1), ("b.yml", 1)), r"^image: pin@(sha256:\w+)")

    with pytest.raises(check_pins.PinError, match=r"expected 1 match\(es\) in b\.yml"):
        check_pins.read_pins(tmp_path, pins=(pin,))


def test_a_duplicate_cannot_replace_a_lost_site(tmp_path: Path) -> None:
    (tmp_path / "a.yml").write_text(
        "image: pin@sha256:aaa\nimage: pin@sha256:aaa\n", encoding="utf-8"
    )
    (tmp_path / "b.yml").write_text("image: pin:pg17\n", encoding="utf-8")
    pin = _pin("shared", (("a.yml", 2), ("b.yml", 1)), r"^image: pin@(sha256:\w+)")

    with pytest.raises(check_pins.PinError, match=r"expected 1 match\(es\) in b\.yml"):
        check_pins.read_pins(tmp_path, pins=(pin,))


def test_report_names_only_the_behind_pins() -> None:
    stale_pin = _pin("stale", (("x.yml", 1),), r"pin=(\d+)")
    fresh_pin = _pin("fresh", (("y.yml", 1),), r"pin=(\d+)")
    states = [
        check_pins.PinState(pin=stale_pin, current="1"),
        check_pins.PinState(pin=fresh_pin, current="2"),
    ]
    upstreams = {"stale": "2", "fresh": "2"}

    text = check_pins.report(states, upstreams)

    assert text.count("**behind**") == 1
    assert text.count("| current |") == 1
    assert check_pins.behind(states, upstreams) == ["stale"]


def test_action_pins_collects_a_workflow_pin(tmp_path: Path) -> None:
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(
        "      - uses: actions/checkout@1111111111111111111111111111111111111111 # v7\n",
        encoding="utf-8",
    )

    pins = check_pins.action_pins(tmp_path)

    assert pins == {"actions/checkout": {"1111111111111111111111111111111111111111"}}


def test_action_pins_collects_a_quoted_pin(tmp_path: Path) -> None:
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(
        "      - uses: 'actions/checkout@2222222222222222222222222222222222222222'\n",
        encoding="utf-8",
    )

    pins = check_pins.action_pins(tmp_path)

    assert pins == {"actions/checkout": {"2222222222222222222222222222222222222222"}}


def test_action_pins_ignores_commented_uses(tmp_path: Path) -> None:
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(
        "#       - uses: actions/checkout@3333333333333333333333333333333333333333\n",
        encoding="utf-8",
    )

    with pytest.raises(check_pins.PinError, match="no action pins found"):
        check_pins.action_pins(tmp_path)


def test_action_pins_raises_on_an_empty_tree(tmp_path: Path) -> None:
    with pytest.raises(check_pins.PinError, match="no action pins found"):
        check_pins.action_pins(tmp_path)


def test_check_action_pins_raises_when_gh_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(
        "      - uses: actions/checkout@4444444444444444444444444444444444444444\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(check_pins.shutil, "which", lambda _name: None)  # type: ignore[arg-type]

    with pytest.raises(check_pins.PinError, match="gh is not on PATH"):
        check_pins.check_action_pins(tmp_path)


def test_check_action_pins_raises_on_an_unresolvable_sha(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(
        "      - uses: actions/checkout@5555555555555555555555555555555555555555\n",
        encoding="utf-8",
    )

    class _Result:
        returncode = 1
        stdout = ""
        stderr = "No commit found for SHA"

    monkeypatch.setattr(check_pins.shutil, "which", lambda _name: "/usr/bin/gh")  # type: ignore[arg-type]
    monkeypatch.setattr(check_pins.subprocess, "run", lambda *a, **k: _Result())  # type: ignore[arg-type]

    with pytest.raises(check_pins.PinError, match="does not resolve upstream"):
        check_pins.check_action_pins(tmp_path)


def test_check_action_pins_accepts_a_resolving_sha(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha = "6666666666666666666666666666666666666666"
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(
        f"      - uses: actions/checkout@{sha}\n", encoding="utf-8"
    )

    class _Result:
        returncode = 0
        stdout = sha + "\n"
        stderr = ""

    monkeypatch.setattr(check_pins.shutil, "which", lambda _name: "/usr/bin/gh")  # type: ignore[arg-type]
    monkeypatch.setattr(check_pins.subprocess, "run", lambda *a, **k: _Result())  # type: ignore[arg-type]

    assert check_pins.check_action_pins(tmp_path) is None


def test_a_commented_digest_does_not_satisfy_a_pin(tmp_path: Path) -> None:
    (tmp_path / "a.yml").write_text(
        "    image: pgvector/pgvector:pg17 # was pgvector/pgvector@sha256:aaa\n",
        encoding="utf-8",
    )
    pin = _pin(
        "shared",
        (("a.yml", 1),),
        r"^[ \t]+image:[ \t]*pgvector/pgvector@(sha256:\w+)",
    )

    with pytest.raises(check_pins.PinError, match=r"expected 1 match\(es\) in a\.yml"):
        check_pins.read_pins(tmp_path, pins=(pin,))


@pytest.mark.parametrize(
    ("current", "upstream", "is_behind"),
    [
        ("1.30.1", "v1.32.0", True),
        ("2.0.0", "v2.0.0", False),
        ("1.7.12", "v1.7.12", False),
        ("2.0.0", "1.9.9", False),
    ],
)
def test_compare_ignores_the_v_prefix(current: str, upstream: str, is_behind: bool) -> None:
    assert check_pins.compare(current, upstream) is is_behind


def test_a_changed_digest_is_behind() -> None:
    assert check_pins.compare("sha256:aaa", "sha256:bbb")
    assert not check_pins.compare("sha256:aaa", "sha256:aaa")


class _FakeHTTPResponse:
    """The parts of the urlopen response `_ghcr_digest` reads: a JSON body and headers."""

    def __init__(self, payload: object = None, headers: dict[str, str] | None = None) -> None:
        self._payload = payload
        self.headers = headers or {}

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def read(self) -> bytes:
        return json.dumps(self._payload).encode("utf-8")


def _ghcr_pin() -> check_pins.Pin:
    return next(pin for pin in check_pins.PINS if pin.name == "actionlint-digest")


def test_the_ghcr_digest_reads_the_manifest_header(monkeypatch: pytest.MonkeyPatch) -> None:
    """The token request carries the repository scope; the manifest HEAD answers the digest."""
    digest = "sha256:" + "a" * 64
    requests: list[str | urllib.request.Request] = []

    def fake_urlopen(request: str | urllib.request.Request, timeout: float) -> _FakeHTTPResponse:
        requests.append(request)
        if isinstance(request, str):
            return _FakeHTTPResponse({"token": "pull-token"})
        return _FakeHTTPResponse(headers={"Docker-Content-Digest": digest})

    monkeypatch.setattr(check_pins.urllib.request, "urlopen", fake_urlopen)

    assert check_pins.latest(_ghcr_pin(), {"actionlint": "1.17.1"}) == digest
    assert requests[0] == "https://ghcr.io/token?scope=repository:kjanat/actionlint:pull"
    manifest = requests[1]
    assert isinstance(manifest, urllib.request.Request)
    assert manifest.full_url == f"{check_pins.GHCR}/kjanat/actionlint/manifests/1.17.1"
    assert manifest.get_method() == "HEAD"
    assert manifest.get_header("Authorization") == "Bearer pull-token"


def test_the_ghcr_token_endpoint_without_a_token_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_urlopen(request: str | urllib.request.Request, timeout: float) -> _FakeHTTPResponse:
        return _FakeHTTPResponse({"token": ""})

    monkeypatch.setattr(check_pins.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(check_pins.PinError, match="token endpoint answered without a token"):
        check_pins.latest(_ghcr_pin(), {"actionlint": "1.17.1"})


@pytest.mark.parametrize(
    "headers",
    [{}, {"Docker-Content-Digest": "md5:not-a-digest"}],
    ids=["missing", "not-sha256"],
)
def test_a_ghcr_manifest_without_a_sha256_digest_is_an_error(
    monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]
) -> None:
    def fake_urlopen(request: str | urllib.request.Request, timeout: float) -> _FakeHTTPResponse:
        if isinstance(request, str):
            return _FakeHTTPResponse({"token": "pull-token"})
        return _FakeHTTPResponse(headers=headers)

    monkeypatch.setattr(check_pins.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(check_pins.PinError, match="answered without a digest"):
        check_pins.latest(_ghcr_pin(), {"actionlint": "1.17.1"})


def test_a_failed_ghcr_lookup_is_a_pin_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_urlopen(request: str | urllib.request.Request, timeout: float) -> _FakeHTTPResponse:
        raise OSError("connection refused")

    monkeypatch.setattr(check_pins.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(check_pins.PinError, match="lookup failed: connection refused"):
        check_pins.latest(_ghcr_pin(), {"actionlint": "1.17.1"})


def test_latest_asks_ghcr_for_the_version_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    """A GHCR pin resolves its "@" tag from the version pin, then reads that tag's digest."""
    pin = _ghcr_pin()
    asked: dict[str, str] = {}

    def fake_digest(image: str, tag: str) -> str:
        asked.update(image=image, tag=tag)
        return "sha256:" + "b" * 64

    monkeypatch.setattr(check_pins, "_ghcr_digest", fake_digest)

    assert check_pins.latest(pin, {"actionlint": "1.17.1"}) == "sha256:" + "b" * 64
    assert asked == {"image": "kjanat/actionlint", "tag": "1.17.1"}
