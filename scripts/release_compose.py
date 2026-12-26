"""Render the per-release compose artifact from the repository template.

``scripts/release_compose.py`` turns ``docker-compose.release.yml``
into the compose file a release publishes: the app image default changes from
the moving ``:latest`` tag to the digest the release verified, while every
other byte of the template — the pgvector digest pin, comments, environment,
volumes — stays identical.

The replacement is only the default of the ``NARRE_IMAGE`` override:

    ${NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare:latest}
    ${NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare@sha256:<64 hex>}

``NARRE_IMAGE`` remains the override for installs that pin their own image;
the rendered default is what an unset ``NARRE_IMAGE`` resolves to.

Refusal rules (non-zero exit, nothing written):

1. ``--digest`` must be exactly ``sha256:`` followed by 64 lowercase
   hexadecimal digits. A tag, uppercase hex, a shorter or longer digest, another
   algorithm, surrounding whitespace or a trailing newline is refused.
2. The template must contain the exact app-image default token
   ``${NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare:latest}`` at least once.
   Every occurrence is replaced with the same digest-pinned default (the app
   and the one-shot migrate service share it); a template without it, or with
   an already digest-pinned default, is refused.
3. Apart from those tokens, the template must not mention the narrare image
   repository ``ghcr.io/jmerifjkriwe/narrare`` anywhere (case-insensitive):
   a second image tag, another digest pin, or even a comment naming the image is
   refused as another app image reference.
4. The template must be readable and valid UTF-8, and the output must be
   writable.

CLI: ``python scripts/release_compose.py --template docker-compose.release.yml
--digest sha256:<64hex> --output <path>``. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

APP_IMAGE_REPOSITORY = "ghcr.io/jmerifjkriwe/narrare"
APP_IMAGE_DEFAULT = "${NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare:latest}"

DIGEST_PATTERN = re.compile(r"sha256:[0-9a-f]{64}")


class RefusalError(Exception):
    """A digest or template the renderer refuses to turn into a release asset."""


def validate_digest(digest: str) -> str:
    """Return ``digest`` when it is ``sha256:<64 lowercase hex>``, else refuse."""
    if DIGEST_PATTERN.fullmatch(digest) is None:
        raise RefusalError(
            f"digest must be sha256:<64 lowercase hexadecimal digits>, got {digest!r}"
        )
    return digest


def render(template_text: str, digest: str) -> str:
    """Replace every shared app-image default with the digest-pinned one."""
    validate_digest(digest)
    occurrences = template_text.count(APP_IMAGE_DEFAULT)
    if occurrences < 1:
        raise RefusalError(
            f"template must contain at least one app-image default {APP_IMAGE_DEFAULT!r}, "
            f"found {occurrences}"
        )
    remainder = template_text.replace(APP_IMAGE_DEFAULT, "")
    index = remainder.lower().find(APP_IMAGE_REPOSITORY.lower())
    if index != -1:
        line_number = remainder.count("\n", 0, index) + 1
        raise RefusalError(
            "template mentions another narrare image reference "
            f"({APP_IMAGE_REPOSITORY!r}, near line {line_number} after the app-image default)"
        )
    replacement = f"${{NARRE_IMAGE:-{APP_IMAGE_REPOSITORY}@{digest}}}"
    return template_text.replace(APP_IMAGE_DEFAULT, replacement)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="release_compose.py",
        description="Render the release compose file with the app image pinned to a digest.",
    )
    parser.add_argument(
        "--template",
        required=True,
        help="repository compose template to render (docker-compose.release.yml)",
    )
    parser.add_argument(
        "--digest",
        required=True,
        help="verified image digest as sha256:<64 lowercase hexadecimal digits>",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="path to write the rendered compose file",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Render the template; 0 on success, 2 when the digest or template is refused."""
    args = _build_parser().parse_args(argv)
    template_path = Path(args.template)
    output_path = Path(args.output)
    try:
        raw = template_path.read_bytes()
    except OSError as error:
        print(f"release_compose: cannot read template {template_path}: {error}", file=sys.stderr)
        return 2
    try:
        template_text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        print(
            f"release_compose: template {template_path} is not valid UTF-8: {error}",
            file=sys.stderr,
        )
        return 2
    try:
        rendered = render(template_text, args.digest)
    except RefusalError as error:
        print(f"release_compose: {error}", file=sys.stderr)
        return 2
    try:
        output_path.write_bytes(rendered.encode("utf-8"))
    except OSError as error:
        print(f"release_compose: cannot write output {output_path}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
