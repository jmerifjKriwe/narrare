"""The pin check reads every pin from the tree, and its comparisons bite."""

import re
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
        "pgvector",
        "pgvector-pg18",
        "postgres",
    }
    assert re.fullmatch(r"\d+\.\d+\.\d+", states["actionlint"].current)
    assert states["actionlint-digest"].current.startswith("sha256:")
    assert re.fullmatch(r"\d+\.\d+\.\d+", states["zizmor"].current)
    assert re.fullmatch(r"\d+\.\d+\.\d+", states["pip-audit"].current)
    # Eleven blocks across eight files, one digest: read_pins raises otherwise.
    assert states["pgvector"].current.startswith("sha256:")
    assert states["postgres"].current.startswith("sha256:")


def _pgvector_pin() -> check_pins.Pin:
    return next(pin for pin in check_pins.PINS if pin.name == "pgvector")


def _pg18_pin() -> check_pins.Pin:
    return next(pin for pin in check_pins.PINS if pin.name == "pgvector-pg18")


def _postgres_pin() -> check_pins.Pin:
    return next(pin for pin in check_pins.PINS if pin.name == "postgres")


# A real carrier is an `image:` value or a Docker image argument: on its own
# line (`docker run` continuation) or a token on a `docker run` line. A digest
# quoted inside prose or `echo` matches none of these, so a documentation line
# cannot redden the guard.
_CARRIER_LINE = re.compile(
    r"^[ \t]*(?:-[ \t]+)?image:[ \t]*[\"']?"
    r"[A-Za-z0-9][A-Za-z0-9./:_-]*@(sha256:[0-9a-f]{64})",
    flags=re.MULTILINE,
)
_BARE_REF_LINE = re.compile(
    r"^[ \t]*[A-Za-z0-9][A-Za-z0-9./:_-]*@(sha256:[0-9a-f]{64})"
    r"[ \t]*(?:\\[ \t]*)?(?:#.*)?$",
    flags=re.MULTILINE,
)
_RUN_REF = re.compile(r"(?<=\s)[A-Za-z0-9][A-Za-z0-9./:_-]*@(sha256:[0-9a-f]{64})(?=\s|$)")
_DOCKER_IMAGE_CMD = re.compile(r"\bdocker[ \t]+(?:run|pull|create)\b")

_IGNORED_DIRS = {".git", ".venv", "node_modules"}


def _logical_lines(text: str) -> list[str]:
    """Join backslash continuations, so a `docker run` owns its image line."""
    lines: list[str] = []
    pending = ""
    for line in text.splitlines():
        if line.rstrip().endswith("\\"):
            pending += line.rstrip()[:-1] + " "
            continue
        lines.append(pending + line)
        pending = ""
    if pending:
        lines.append(pending)
    return lines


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


def _discovered_refs(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8")
    found = set(_CARRIER_LINE.findall(text))
    found.update(_BARE_REF_LINE.findall(text))
    for line in _logical_lines(text):
        if _DOCKER_IMAGE_CMD.search(line):
            found.update(_RUN_REF.findall(line))
    return found


def _pin_owners(root: Path) -> dict[tuple[str, str], set[str]]:
    owners: dict[tuple[str, str], set[str]] = {}
    for pin in check_pins.PINS:
        for name, _expected in pin.files:
            text = (root / name).read_text(encoding="utf-8")
            for digest in re.findall(pin.pattern, text, flags=re.MULTILINE):
                owners.setdefault((name, digest), set()).add(pin.name)
    return owners


def _unowned_and_shared(
    root: Path,
) -> tuple[list[tuple[str, str]], list[tuple[str, str, set[str]]]]:
    owners = _pin_owners(root)
    unowned: list[tuple[str, str]] = []
    shared: list[tuple[str, str, set[str]]] = []
    for path in _workflow_surface(root):
        name = path.relative_to(root).as_posix()
        for digest in _discovered_refs(path):
            pins = owners.get((name, digest), set())
            if not pins:
                unowned.append((name, digest))
            elif len(pins) > 1:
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
        ".github/workflows/_e2e.yml",
        ".github/workflows/screenshots.yml",
        ".github/workflows/publish.yml",
        ".github/workflows/release-gates.yml",
        ".github/actions/container-smoke/action.yml",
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
        (ROOT / ".github/workflows/publish.yml").read_text(encoding="utf-8"),
        flags=re.MULTILINE,
    )

    assert len(marked) == 1
    assert states["pgvector-pg18"].current == marked[0]
    assert states["pgvector"].current != states["pgvector-pg18"].current
    assert {name for name, _expected in _pg18_pin().files} == {
        ".github/workflows/publish.yml",
        ".github/workflows/release-gates.yml",
    }


def test_a_drifted_pg18_ref_is_reported_by_its_pin(tmp_path: Path) -> None:
    pin = _pg18_pin()
    _copy_pin_files(pin, tmp_path)
    carrier = tmp_path / ".github/workflows/publish.yml"
    carrier.write_text(
        re.sub(
            r"sha256:[0-9a-f]{64} # pg18",
            "sha256:" + "0" * 64 + " # pg18",
            carrier.read_text(encoding="utf-8"),
            count=1,
        ),
        encoding="utf-8",
    )

    with pytest.raises(check_pins.PinError, match="disagreeing"):
        check_pins.read_pins(tmp_path, pins=(pin,))


def test_the_pg17_pin_needs_its_marker_lookahead() -> None:
    """With the lookahead two refs per file; without it the pg18 ref leaks in."""
    pin = _pgvector_pin()
    states = {state.pin.name: state for state in check_pins.read_pins(ROOT)}

    assert states["pgvector"].current != states["pgvector-pg18"].current
    blind = replace(
        pin,
        pattern=r"^[ \t]+(?:image:[ \t]*)?pgvector/pgvector@(sha256:[0-9a-f]{64})",
    )
    with pytest.raises(check_pins.PinError, match=r"expected 2 match\(es\) in .*publish\.yml"):
        check_pins.read_pins(ROOT, pins=(blind,))


def test_a_marker_less_ref_would_enter_the_pg17_pin(tmp_path: Path) -> None:
    """Without its marker the prepared-server ref reads as pg17 drift."""
    pin = _pgvector_pin()
    _copy_pin_files(pin, tmp_path)
    carrier = tmp_path / ".github/workflows/publish.yml"
    carrier.write_text(
        re.sub(r" # pg18[^\n]*", "", carrier.read_text(encoding="utf-8")),
        encoding="utf-8",
    )

    with pytest.raises(check_pins.PinError, match="expected 2 match"):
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


def test_every_discovered_image_digest_belongs_to_exactly_one_pin() -> None:
    """A carrier line no pin reads is drift waiting to happen (postgres:17 was one)."""
    unowned, shared = _unowned_and_shared(ROOT)

    assert not unowned, f"digests no pin reads: {unowned}"
    assert not shared, f"digests two pins claim: {shared}"


def test_a_new_carrier_line_is_unowned(tmp_path: Path) -> None:
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "e" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text(f"    image: evil/db@{digest}\n", encoding="utf-8")

    unowned, shared = _unowned_and_shared(tmp_path)

    assert unowned == [(".github/workflows/extra.yml", digest)]
    assert not shared


def test_a_documentation_reference_is_not_a_carrier(tmp_path: Path) -> None:
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "f" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text(f'    steps:\n      - run: echo "image@{digest}"\n', encoding="utf-8")

    unowned, shared = _unowned_and_shared(tmp_path)

    assert not unowned
    assert not shared


def test_a_continued_docker_run_argument_is_a_carrier(tmp_path: Path) -> None:
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "2" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text(
        "    steps:\n      - run: |\n"
        "          docker run -d \\\n"
        f"            evil/db@{digest} postgres -c fsync=off\n",
        encoding="utf-8",
    )

    unowned, shared = _unowned_and_shared(tmp_path)

    assert unowned == [(".github/workflows/extra.yml", digest)]
    assert not shared


def test_a_docker_pull_argument_is_a_carrier(tmp_path: Path) -> None:
    _copy_all_pin_files(tmp_path)
    digest = "sha256:" + "3" * 64
    extra = tmp_path / ".github/workflows/extra.yml"
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text(f"    steps:\n      - run: docker pull evil/db@{digest}\n", encoding="utf-8")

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
