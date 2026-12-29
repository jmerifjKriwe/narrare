"""The release compose renderer pins the app image to the verified digest.

```scripts.release_compose``` turns the repository template
```docker-compose.release.yml``` into the per-release asset: one default
image token changes from the moving tag to the release digest, and every other
byte — the pgvector digest pin, comments, environment and volumes — stays
identical. Refusals are pinned here beside the happy path so a malformed digest
or a template with an unexpected app image never produces a release asset.
"""

from __future__ import annotations

import re
import subprocess  # nosec B404 - fixed argv invocation of the module, no shell
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import yaml  # pyright: ignore[reportMissingTypeStubs]

from scripts import release_compose

if TYPE_CHECKING:
    from collections.abc import Mapping

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "docker-compose.release.yml"
DIGEST = "sha256:" + "0123456789abcdef" * 4
HEX = DIGEST.removeprefix("sha256:")
OLD_DEFAULT = "${NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare:latest}"
NEW_DEFAULT = "${NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare@sha256:" + HEX + "}"
PYDIGEST = (
    "pgvector/pgvector@sha256:"
    "982950097fbc56a7e66f3e2a064d767c7421bd58cf879d9ea1e4be403e2bb837"  # pg19
)


def _resolved_image(rendered: str, env: Mapping[str, str]) -> str:
    """Resolve ``${VAR:-default}`` the way Compose interpolates the image line."""
    document = yaml.safe_load(rendered)
    image: str = document["services"]["app"]["image"]
    match = re.fullmatch(r"\$\{(NARRE_IMAGE):-([^}]*)\}", image)
    assert match is not None, image
    variable, default = match.groups()
    return env.get(variable, default)


def test_valid_digest_renders_the_pinned_default() -> None:
    rendered = release_compose.render(TEMPLATE.read_text(encoding="utf-8"), DIGEST)
    assert OLD_DEFAULT not in rendered
    assert NEW_DEFAULT in rendered
    assert f"    image: {NEW_DEFAULT}\n" in rendered


def test_every_other_byte_matches_the_template() -> None:
    template = TEMPLATE.read_text(encoding="utf-8")
    rendered = release_compose.render(template, DIGEST)
    before = template.splitlines(keepends=True)
    after = rendered.splitlines(keepends=True)
    assert len(after) == len(before)
    changed = [(old, new) for old, new in zip(before, after, strict=True) if old != new]
    assert changed == [
        (f"    image: {OLD_DEFAULT}\n", f"    image: {NEW_DEFAULT}\n"),
        (f"    image: {OLD_DEFAULT}\n", f"    image: {NEW_DEFAULT}\n"),
    ]
    # The pgvector pin stays an exact, untouched digest line.
    assert any(line.strip().startswith(f"image: {PYDIGEST}") for line in after)
    assert any(PYDIGEST in line for line in after)
    # NARRE_IMAGE stays an override, never a hard-coded digest.
    assert "${NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare@sha256:" in rendered


def test_crlf_bytes_are_preserved_exactly() -> None:
    template = "services:\r\n  app:\r\n    image: " + OLD_DEFAULT + "\r\n"
    rendered = release_compose.render(template, DIGEST)
    assert rendered == "services:\r\n  app:\r\n    image: " + NEW_DEFAULT + "\r\n"


@pytest.mark.parametrize(
    "digest",
    [
        "sha256:" + HEX.upper(),
        "sha256:0123456789abcdef",
        "sha256:" + HEX + "0",
        "sha256:0123",
        "md5:" + HEX,
        "sha512:" + HEX,
        "ghcr.io/jmerifjkriwe/narrare:latest",
        "0" * 64,
        "sha256:" + "g" * 64,
        " sha256:" + HEX,
        "sha256:" + HEX + "\n",
        "",
    ],
)
def test_bad_digest_shapes_are_refused(digest: str) -> None:
    with pytest.raises(release_compose.RefusalError):
        release_compose.render(TEMPLATE.read_text(encoding="utf-8"), digest)


def test_template_without_the_app_image_default_is_refused() -> None:
    template = "services:\n  app:\n    image: ghcr.io/jmerifjkriwe/narrare:latest\n"
    with pytest.raises(release_compose.RefusalError, match="app-image default"):
        release_compose.render(template, DIGEST)


def test_template_with_an_already_pinned_default_is_refused() -> None:
    template = (
        "services:\n  app:\n    image: "
        "${NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare@sha256:" + HEX + "}\n"
    )
    with pytest.raises(release_compose.RefusalError, match="app-image default"):
        release_compose.render(template, DIGEST)


def test_template_with_two_app_image_defaults_pins_every_one() -> None:
    template = f"services:\n  app:\n    image: {OLD_DEFAULT}\n  worker:\n    image: {OLD_DEFAULT}\n"
    rendered = release_compose.render(template, DIGEST)
    assert OLD_DEFAULT not in rendered
    assert rendered.count(NEW_DEFAULT) == 2


def test_template_with_a_second_narrare_image_reference_is_refused() -> None:
    template = (
        f"services:\n  app:\n    image: {OLD_DEFAULT}\n"
        "  extra:\n    image: ghcr.io/jmerifjkriwe/narrare:v1.2.3\n"
    )
    with pytest.raises(release_compose.RefusalError, match="another"):
        release_compose.render(template, DIGEST)


def test_template_with_a_narrare_image_in_a_comment_is_refused() -> None:
    template = (
        f"# built as ghcr.io/jmerifjkriwe/narrare:latest\n"
        f"services:\n  app:\n    image: {OLD_DEFAULT}\n"
    )
    with pytest.raises(release_compose.RefusalError, match="another"):
        release_compose.render(template, DIGEST)


def test_rendering_twice_with_the_same_digest_is_byte_identical() -> None:
    template = TEMPLATE.read_text(encoding="utf-8")
    first = release_compose.render(template, DIGEST)
    second = release_compose.render(template, DIGEST)
    assert first.encode("utf-8") == second.encode("utf-8")


def test_rendered_app_image_resolves_to_the_digest_and_override_wins() -> None:
    rendered = release_compose.render(TEMPLATE.read_text(encoding="utf-8"), DIGEST)
    assert _resolved_image(rendered, {}) == f"ghcr.io/jmerifjkriwe/narrare@sha256:{HEX}"
    override = "registry.example/narrare@sha256:" + "f" * 64
    assert _resolved_image(rendered, {"NARRE_IMAGE": override}) == override


def test_rendered_compose_keeps_the_template_services_and_volumes() -> None:
    rendered = release_compose.render(TEMPLATE.read_text(encoding="utf-8"), DIGEST)
    document = yaml.safe_load(rendered)
    assert set(document["services"]) == {"app", "migrate", "postgres"}
    assert document["services"]["migrate"]["image"] == document["services"]["app"]["image"]
    assert document["services"]["postgres"]["image"] == PYDIGEST
    assert set(document["volumes"]) == {"pgdata", "pgdata19", "backups", "models", "archives"}


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603  # nosec - fixed argv, no shell
        [sys.executable, "-m", "scripts.release_compose", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_writes_the_rendered_output(tmp_path: Path) -> None:
    output = tmp_path / "docker-compose.release.yml"
    completed = _run_cli("--template", str(TEMPLATE), "--digest", DIGEST, "--output", str(output))
    assert completed.returncode == 0, completed.stderr
    expected = release_compose.render(TEMPLATE.read_text("utf-8"), DIGEST)
    assert output.read_bytes() == expected.encode("utf-8")


def test_cli_refuses_a_bad_digest_nonzero_without_writing(tmp_path: Path) -> None:
    output = tmp_path / "docker-compose.release.yml"
    completed = _run_cli(
        "--template", str(TEMPLATE), "--digest", "sha256:ABC", "--output", str(output)
    )
    assert completed.returncode != 0
    assert not output.exists()
    assert "release_compose" in completed.stderr
    assert "digest" in completed.stderr


def test_cli_refuses_a_template_with_another_image_nonzero(tmp_path: Path) -> None:
    template = tmp_path / "template.yml"
    template.write_text(
        f"services:\n  app:\n    image: {OLD_DEFAULT}\n"
        "  extra:\n    image: ghcr.io/jmerifjkriwe/narrare:latest\n",
        encoding="utf-8",
    )
    output = tmp_path / "out.yml"
    completed = _run_cli("--template", str(template), "--digest", DIGEST, "--output", str(output))
    assert completed.returncode != 0
    assert not output.exists()
    assert "release_compose" in completed.stderr


def test_main_in_process_renders_and_writes_the_template(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "docker-compose.release.yml"
    exit_code = release_compose.main(
        ["--template", str(TEMPLATE), "--digest", DIGEST, "--output", str(output)]
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.err == ""
    expected = release_compose.render(TEMPLATE.read_text(encoding="utf-8"), DIGEST)
    assert output.read_bytes() == expected.encode("utf-8")


def test_main_in_process_refuses_a_bad_digest_without_writing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "docker-compose.release.yml"
    exit_code = release_compose.main(
        ["--template", str(TEMPLATE), "--digest", "sha256:ABC", "--output", str(output)]
    )
    captured = capsys.readouterr()
    assert exit_code == 2
    assert not output.exists()
    assert "release_compose" in captured.err
    assert "digest" in captured.err


def test_main_in_process_refuses_an_unreadable_template(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    template = tmp_path / "missing.yml"
    output = tmp_path / "out.yml"
    exit_code = release_compose.main(
        ["--template", str(template), "--digest", DIGEST, "--output", str(output)]
    )
    captured = capsys.readouterr()
    assert exit_code == 2
    assert not output.exists()
    assert "release_compose" in captured.err
    assert "cannot read template" in captured.err
    assert str(template) in captured.err


def test_main_in_process_refuses_invalid_utf8_template(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    template = tmp_path / "template.yml"
    template.write_bytes(b"\xff\xfe")
    output = tmp_path / "out.yml"
    exit_code = release_compose.main(
        ["--template", str(template), "--digest", DIGEST, "--output", str(output)]
    )
    captured = capsys.readouterr()
    assert exit_code == 2
    assert not output.exists()
    assert "release_compose" in captured.err
    assert "not valid UTF-8" in captured.err


def test_main_in_process_refuses_a_render_refusal_without_writing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    template = tmp_path / "template.yml"
    template.write_text(
        "services:\n  app:\n    image: ghcr.io/jmerifjkriwe/narrare:latest\n",
        encoding="utf-8",
    )
    output = tmp_path / "out.yml"
    exit_code = release_compose.main(
        ["--template", str(template), "--digest", DIGEST, "--output", str(output)]
    )
    captured = capsys.readouterr()
    assert exit_code == 2
    assert not output.exists()
    assert "release_compose" in captured.err
    assert "app-image default" in captured.err


def test_main_in_process_refuses_an_unwritable_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "missing-dir" / "out.yml"
    exit_code = release_compose.main(
        ["--template", str(TEMPLATE), "--digest", DIGEST, "--output", str(output)]
    )
    captured = capsys.readouterr()
    assert exit_code == 2
    assert not output.exists()
    assert "release_compose" in captured.err
    assert "cannot write output" in captured.err
