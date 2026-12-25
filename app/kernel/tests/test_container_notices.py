"""The runtime notices name the components the image actually ships.

THIRD-PARTY-NOTICES.md is a repository document, but the container image is the
place where it becomes a distributed compliance artifact: the Apache-2.0
license texts of asyncpg and python-multipart must travel in `/app/.venv`, and
the built web bundle carries its own generated notices file. This test parses
the Dockerfile's runtime stage and the lockfile and pins the notices to that
inventory so a new runtime package or a rewritten notices section cannot drift
apart from what the image contains.
"""

import re
import shlex
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = ROOT / "Dockerfile"
NOTICES = ROOT / "THIRD-PARTY-NOTICES.md"
UV_LOCK = ROOT / "uv.lock"
PYPROJECT = ROOT / "pyproject.toml"

CONTAINER_HEADING = "## The container image"

# The lockfile records versions, sources and hashes, never licenses (uv.lock
# has no license field). These two runtime packages declare
# `License-Expression: Apache-2.0` in the wheel METADATA installed into the
# image; their license texts are the ones the image build checks for. The
# license file location under each wheel's dist-info is fixed by the wheel; the
# dist-info directory's version is derived from uv.lock so a version bump fails
# here until THIRD-PARTY-NOTICES.md follows. Verified against the installed
# dist-info directories: asyncpg-0.32.0.dist-info/licenses/LICENSE and
# python_multipart-0.0.34.dist-info/licenses/LICENSE.txt.
APACHE_TEXT_PACKAGES = ("asyncpg", "python-multipart")
APACHE_LICENSE_FILES = {
    "asyncpg": "licenses/LICENSE",
    "python-multipart": "licenses/LICENSE.txt",
}

# Components the runtime image does not ship. The container section must not
# name them as part of the image.
UNSHIPPED = {
    "ffmpeg": r"\bffmpeg\b",
    "pgvector server": r"\bpgvector\b",
    "fonts": r"\bfonts?\b",
}


def _dockerfile() -> str:
    return DOCKERFILE.read_text(encoding="utf-8")


FROM_LINE = re.compile(
    r"^FROM\s+(?:--\S+\s+)*(?P<image>\S+)(?:\s+AS\s+(?P<stage>\S+))?\s*$",
    re.IGNORECASE,
)


def _stage(dockerfile: str, name: str) -> str:
    lines = dockerfile.splitlines(keepends=True)
    headers = [
        (index, match)
        for index, line in enumerate(lines)
        if (match := FROM_LINE.match(line.rstrip("\n"))) is not None
    ]
    for position, (line_index, match) in enumerate(headers):
        stage = match.group("stage")
        if stage is not None and stage.lower() == name.lower():
            end = headers[position + 1][0] if position + 1 < len(headers) else len(lines)
            return "".join(lines[line_index:end])
    raise AssertionError(f"Dockerfile has no {name} stage")


def _joined(stage: str) -> str:
    return re.sub(r"\\\r?\n", " ", stage)


def _apt_install_packages(stage: str) -> set[str]:
    joined = _joined(stage)
    installed: set[str] = set()
    purged: set[str] = set()
    for match in re.finditer(r"apt-get\s+(install|purge)\b([^&;|\n]*)", joined):
        tokens = shlex.split(match.group(2))
        packages = {token for token in tokens if not token.startswith("-")}
        if match.group(1) == "install":
            installed |= packages
        else:
            purged |= packages
    return installed - purged


def _instructions(stage: str) -> list[str]:
    lines = stage.splitlines()
    blocks: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip() or line.lstrip().startswith("#"):
            index += 1
            continue
        block = [line]
        heredoc = re.search(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?", line)
        index += 1
        if heredoc:
            delimiter = heredoc.group(1)
            while index < len(lines) and lines[index].strip() != delimiter:
                block.append(lines[index])
                index += 1
            if index < len(lines):
                block.append(lines[index])
                index += 1
        else:
            while block[-1].rstrip().endswith("\\") and index < len(lines):
                block.append(lines[index])
                index += 1
        blocks.append("\n".join(block))
    return blocks


def _heredoc_body(block: str) -> str:
    match = re.search(
        r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?\n(.*?)\n\1\s*$",
        block,
        re.DOTALL,
    )
    assert match is not None, f"RUN block has no heredoc body: {block[:80]}"
    return match.group(2)


def _container_section() -> str:
    text = NOTICES.read_text(encoding="utf-8")
    start = text.find(CONTAINER_HEADING)
    assert start != -1, f"THIRD-PARTY-NOTICES.md has no {CONTAINER_HEADING!r} section"
    rest = text[start + len(CONTAINER_HEADING) :]
    next_section = re.search(r"^##\s", rest, re.MULTILINE)
    return rest[: next_section.start()] if next_section else rest


def test_every_runtime_apt_install_package_is_named_in_the_notices() -> None:
    runtime = _stage(_dockerfile(), "runtime")
    packages = _apt_install_packages(runtime)
    assert "postgresql-client-18" in packages
    section = _container_section()
    missing = sorted(package for package in packages if package not in section)
    assert missing == [], f"THIRD-PARTY-NOTICES.md omits runtime OS packages: {missing}"


def test_the_apache_license_text_packages_are_locked_and_named() -> None:
    locked = {
        package["name"]: package["version"]
        for package in tomllib.loads(UV_LOCK.read_text(encoding="utf-8"))["package"]
    }
    pyproject = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    declared = {
        re.split(r"[<>=!~\[;\s]", dependency, maxsplit=1)[0]
        for dependency in pyproject["project"]["dependencies"]
    }
    section = _container_section()
    for package in APACHE_TEXT_PACKAGES:
        assert package in locked, f"{package} is not in uv.lock"
        assert package in declared, f"{package} is not a runtime dependency in pyproject.toml"
        assert package in section, f"THIRD-PARTY-NOTICES.md does not name {package}"
        normalized = re.sub(r"[-_.]+", "_", package)
        expected_dist_info = f"{normalized}-{locked[package]}.dist-info"
        mentioned_dist_infos = set(
            re.findall(
                rf"/app/\.venv/lib/python3\.14/site-packages/({re.escape(normalized)}-[^/\s]+\.dist-info)",
                section,
            )
        )
        assert mentioned_dist_infos == {expected_dist_info}, (
            f"THIRD-PARTY-NOTICES.md names {sorted(mentioned_dist_infos)} for {package}, "
            f"but uv.lock pins {expected_dist_info}"
        )
        expected_path = (
            f"/app/.venv/lib/python3.14/site-packages/{expected_dist_info}/"
            f"{APACHE_LICENSE_FILES[package]}"
        )
        assert expected_path in section, (
            f"THIRD-PARTY-NOTICES.md does not name the uv.lock path {expected_path}"
        )


def test_container_notices_name_the_web_notices_and_the_release_sbom() -> None:
    section = _container_section()
    assert "/app/web/dist/THIRD-PARTY-NOTICES.txt" in section
    assert "/THIRD-PARTY-NOTICES.txt" in section
    assert "SBOM" in section
    assert "SPDX" in section
    assert "Syft" in section


def test_container_notices_name_the_image_license_label_and_os_copyright_path() -> None:
    assert 'org.opencontainers.image.licenses="MIT"' in _dockerfile()
    section = _container_section()
    assert "MIT" in section
    assert "org.opencontainers.image.licenses" in section
    assert "/usr/share/doc/<package>/copyright" in section


def test_container_notices_claim_no_component_the_image_does_not_ship() -> None:
    section = _container_section()
    for label, pattern in UNSHIPPED.items():
        assert not re.search(pattern, section, re.IGNORECASE), (
            f"THIRD-PARTY-NOTICES.md container section names {label}, which the image does not ship"
        )


def test_the_notices_no_longer_call_the_container_image_future() -> None:
    assert "future container image" not in NOTICES.read_text(encoding="utf-8").lower()


def test_the_dockerfile_checks_the_notices_and_license_texts_before_dropping_privileges() -> None:
    runtime = _stage(_dockerfile(), "runtime")
    assert "USER 99:100" in runtime
    before_user = runtime.split("USER 99:100", 1)[0]
    checks = [
        block
        for block in _instructions(before_user)
        if block.lstrip().startswith("RUN") and "/app/web/dist/THIRD-PARTY-NOTICES.txt" in block
    ]
    assert len(checks) == 1, "expected one RUN step checking the image notices before USER 99:100"
    check = checks[0]
    assert ".venv/bin/python" in check
    assert "importlib.metadata" in check
    assert "licenses" in check
    for package in APACHE_TEXT_PACKAGES:
        assert package in check, f"the Dockerfile check does not verify {package}'s license text"
    body = _heredoc_body(check)
    loop_start = body.index("for package")
    web_check = body[:loop_start]
    license_loop = body[loop_start:]
    assert re.search(r"notices\.is_file\(\)", web_check)
    assert re.search(r"notices\.stat\(\)\.st_size\s*>\s*0", web_check)
    assert "assert license_texts" in license_loop
    assert re.search(r"path\.stat\(\)\.st_size\s*>\s*0", license_loop), (
        "the Dockerfile license loop must reject empty license files"
    )
