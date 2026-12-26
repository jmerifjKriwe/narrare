"""Dirfd-bound interchange paths under one operator-chosen root.

The HTTP path modes accept request-supplied paths. Every such path is lexically
confined to `NARRE_INTERCHANGE_ROOT` and then opened component by component
from one root directory descriptor with `O_NOFOLLOW|O_DIRECTORY|O_CLOEXEC`:
no component below the root is resolved by path string or followed through a
symlink. Imports read the format surface with `openat`/`fstat`; exports stage
inside the parent dirfd, write with `O_CREAT|O_EXCL|O_NOFOLLOW` and commit with
`os.rename` between dirfds. Cleanup never walks a request pathname and never
follows a symlink.

The configured root itself is operator configuration, not a request path: it is
opened once per request with its configured pathname, where a symlink at the
root is resolved only for that one open. The trusted package-directory helpers
in `tree.py` stay unchanged for demos and setup.
"""

from __future__ import annotations

import contextlib
import errno
import os
import stat
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING
from uuid import uuid4

from app.kernel.interchange.format import METADATA_NAME, ArchiveError
from app.kernel.interchange.tree import (
    FORMAT_DIRS,
    MAX_UNCOMPRESSED_BYTES,
    TOO_LARGE_MESSAGE,
    ArchiveTree,
)

if TYPE_CHECKING:
    from collections.abc import Generator

INTERCHANGE_ROOT_ENV = "NARRE_INTERCHANGE_ROOT"
"""The operator variable that enables and bounds server-side path mode."""

PATH_MODE_DISABLED_MESSAGE = (
    "server-side paths are disabled; set NARRE_INTERCHANGE_ROOT to enable them"
)
"""The fixed refusal when no interchange root is configured."""

PATH_REFUSED_MESSAGE = "path is not allowed under the interchange root"
"""The one safe refusal for missing roots, escape attempts and symlinks below it."""

_READ_CHUNK = 1_048_576
"""Read size while copying a format surface file through its descriptor."""


class InterchangePathError(Exception):
    """A path-mode request is disabled, outside the root or crosses a symlink."""


class RootedTargetIsFileError(Exception):
    """An export target exists and is a regular file, not a directory."""


@dataclass(frozen=True)
class RootedWriteResult:
    """What a rooted export wrote, for the receipt and rollback cleanup."""

    receipt_path: str
    components: tuple[str, ...]
    pre_existed: bool


def parse_interchange_root(raw: str) -> str | None:
    """The normalized absolute root, `None` when unset/blank, or `ValueError`.

    A configured value must be an absolute POSIX path, contain no NUL and no
    `..` component, and must not name the filesystem root itself. Empty and
    whitespace-only values mean server-side path mode is disabled.
    """
    value = raw.strip()
    if not value:
        return None
    if "\x00" in value:
        raise ValueError("must not contain a NUL byte")
    if not value.startswith("/"):
        raise ValueError("must be an absolute POSIX path")
    parts = value.split("/")
    if ".." in parts:
        raise ValueError("must not contain a '..' component")
    normalized = [part for part in parts if part not in ("", ".")]
    if not normalized:
        raise ValueError("must not be the filesystem root '/'")
    return "/" + "/".join(normalized)


def interchange_root() -> str | None:
    """The configured normalized root read from the environment, or `None`."""
    try:
        return parse_interchange_root(os.environ.get(INTERCHANGE_ROOT_ENV, ""))
    except ValueError:
        raise InterchangePathError(PATH_REFUSED_MESSAGE) from None


@contextlib.contextmanager
def open_interchange_root() -> Generator[tuple[int, str]]:
    """Open the configured root once for one request, yielding fd and root.

    Disabled mode and an inaccessible root both raise `InterchangePathError`;
    the response never carries host filesystem details or the root's pathname.
    """
    root = interchange_root()
    if root is None:
        raise InterchangePathError(PATH_MODE_DISABLED_MESSAGE)
    try:
        root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        raise InterchangePathError(PATH_REFUSED_MESSAGE) from None
    try:
        yield root_fd, root
    finally:
        os.close(root_fd)


def parse_request_path(request_path: str, root: str) -> tuple[str, ...]:
    """The normalized components of a request path relative to `root`.

    Absolute paths must be lexically under `root` by whole components (a
    prefix lookalike such as `/archives2` is outside); relative paths are
    relative to the root. Empty paths, NUL, any `..` component and the root
    itself are refused. `.` and redundant separators normalize away without
    touching the filesystem.
    """
    if not request_path or "\x00" in request_path:
        raise InterchangePathError(PATH_REFUSED_MESSAGE)
    segments = request_path.split("/")
    if ".." in segments:
        raise InterchangePathError(PATH_REFUSED_MESSAGE)
    if request_path.startswith("/"):
        root_parts = tuple(part for part in root.split("/") if part not in ("", "."))
        path_parts = tuple(part for part in segments[1:] if part not in ("", "."))
        if len(path_parts) <= len(root_parts) or path_parts[: len(root_parts)] != root_parts:
            raise InterchangePathError(PATH_REFUSED_MESSAGE)
        relative = path_parts[len(root_parts) :]
    else:
        relative = tuple(part for part in segments if part not in ("", "."))
    if not relative:
        raise InterchangePathError(PATH_REFUSED_MESSAGE)
    return relative


def _open_directory_component(parent_fd: int, name: str) -> int:
    """Open one child directory without following a symlink."""
    try:
        return os.open(  # NOSONAR S2083 fd-bound + O_NOFOLLOW, validated component, no traversal
            name,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
            dir_fd=parent_fd,
        )
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            # Linux reports O_NOFOLLOW|O_DIRECTORY on a symlink as ENOTDIR;
            # distinguish a symlink from a regular-file blocker by lstat.
            with contextlib.suppress(OSError):
                info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode):
                    raise InterchangePathError(PATH_REFUSED_MESSAGE) from None
        raise


def _open_or_create_directory(parent_fd: int, name: str) -> int:
    """Open a child directory, creating it by mkdirat when missing."""
    try:
        return _open_directory_component(parent_fd, name)
    except FileNotFoundError:
        with contextlib.suppress(FileExistsError):
            os.mkdir(name, dir_fd=parent_fd)
        return _open_directory_component(parent_fd, name)


def _walk_directories(root_fd: int, components: tuple[str, ...], *, create: bool) -> int:
    """Walk `components` from `root_fd`, returning a duplicated final fd."""
    current = os.dup(root_fd)
    try:
        for name in components:
            next_fd = (
                _open_or_create_directory(current, name)
                if create
                else _open_directory_component(current, name)
            )
            os.close(current)
            current = next_fd
    except BaseException:
        os.close(current)
        raise
    return current


def _preflight_size(parent_fd: int, name: str) -> int | None:
    """A regular format-surface file's size, `None` when absent/not a file.

    A symlink named on the surface refuses the request; other non-regular
    entries are ignored exactly as the trusted directory reader ignores them.
    """
    try:
        info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode):
        raise InterchangePathError(PATH_REFUSED_MESSAGE)
    if not stat.S_ISREG(info.st_mode):
        return None
    return info.st_size


def _read_regular_file(parent_fd: int, name: str, display_path: str, remaining: int) -> bytes:
    """Read one surface file through openat/fstat, bounded by `remaining`."""
    try:
        fd = os.open(
            name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            dir_fd=parent_fd,
        )
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise InterchangePathError(PATH_REFUSED_MESSAGE) from None
        raise
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise InterchangePathError(PATH_REFUSED_MESSAGE)
        chunks: list[bytes] = []
        budget = remaining
        while True:
            chunk = os.read(fd, min(_READ_CHUNK, budget + 1))
            if not chunk:
                break
            chunks.append(chunk)
            budget -= len(chunk)
            if budget < 0:
                raise ArchiveError(display_path, TOO_LARGE_MESSAGE)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _read_surface(directory_fd: int, display_path: str) -> dict[str, bytes]:
    """Read metadata.json and direct chapters/*.md, kb/*.md from a dirfd."""
    candidates: list[tuple[str, int, str, int]] = []
    opened_dirs: list[int] = []
    try:
        metadata_size = _preflight_size(directory_fd, METADATA_NAME)
        if metadata_size is not None:
            candidates.append((METADATA_NAME, directory_fd, METADATA_NAME, metadata_size))
        for folder in FORMAT_DIRS:
            try:
                folder_fd = _open_directory_component(directory_fd, folder)
            except FileNotFoundError, NotADirectoryError:
                continue
            opened_dirs.append(folder_fd)
            for name in sorted(entry for entry in os.listdir(folder_fd) if entry.endswith(".md")):
                size = _preflight_size(folder_fd, name)
                if size is not None:
                    candidates.append((f"{folder}/{name}", folder_fd, name, size))
        if sum(size for *_, size in candidates) > MAX_UNCOMPRESSED_BYTES:
            raise ArchiveError(display_path, TOO_LARGE_MESSAGE)
        files: dict[str, bytes] = {}
        remaining = MAX_UNCOMPRESSED_BYTES
        for relpath, parent_fd, name, _ in candidates:
            payload = _read_regular_file(parent_fd, name, display_path, remaining)
            remaining -= len(payload)
            files[relpath] = payload
        return files
    finally:
        for folder_fd in opened_dirs:
            os.close(folder_fd)


def read_rooted_directory(root_fd: int, root: str, request_path: str) -> ArchiveTree:
    """Read one request path's format surface through dirfd-bound opens.

    Raises `InterchangePathError` for lexical escape or symlinks below the
    root, `OSError` for a missing/unreadable in-root path, and `ArchiveError`
    when the surface expands past `MAX_UNCOMPRESSED_BYTES`.
    """
    components = parse_request_path(request_path, root)
    directory_fd = _walk_directories(root_fd, components, create=False)
    try:
        return ArchiveTree(_read_surface(directory_fd, request_path))
    finally:
        os.close(directory_fd)


def _target_info(parent_fd: int, name: str) -> os.stat_result | None:
    try:
        return os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _check_export_target(parent_fd: int, target_name: str, display_path: str) -> bool:
    """Inspect the target with fstatat; return whether it pre-existed."""
    info = _target_info(parent_fd, target_name)
    if info is None:
        return False
    if stat.S_ISLNK(info.st_mode):
        raise InterchangePathError(PATH_REFUSED_MESSAGE)
    if stat.S_ISREG(info.st_mode):
        raise RootedTargetIsFileError
    if not stat.S_ISDIR(info.st_mode):
        raise ArchiveError(display_path, "target not empty")
    try:
        target_fd = _open_directory_component(parent_fd, target_name)
    except FileNotFoundError:
        return False
    try:
        if os.listdir(target_fd):
            raise ArchiveError(display_path, "target not empty")
    finally:
        os.close(target_fd)
    return True


def _write_relative_file(staging_fd: int, parts: tuple[str, ...], data: bytes) -> None:
    """Create one file below the staging dirfd with O_NOFOLLOW and O_EXCL."""
    current = os.dup(staging_fd)
    try:
        for part in parts[:-1]:
            try:
                next_fd = _open_directory_component(current, part)
            except FileNotFoundError:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(part, dir_fd=current)
                next_fd = _open_directory_component(current, part)
            os.close(current)
            current = next_fd
        fd = os.open(
            parts[-1],
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o666,
            dir_fd=current,
        )
        try:
            view = memoryview(data)
            while view:
                written = os.write(fd, view)
                view = view[written:]
        finally:
            os.close(fd)
    finally:
        os.close(current)


def _remove_entry_at(parent_fd: int, name: str) -> None:
    """Remove one entry below a dirfd without following symlinks."""
    info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode):
        os.unlink(name, dir_fd=parent_fd)
        return
    try:
        directory_fd = os.open(
            name,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
            dir_fd=parent_fd,
        )
    except OSError as error:
        if error.errno == errno.ELOOP:
            os.unlink(name, dir_fd=parent_fd)
            return
        raise
    try:
        for entry in os.listdir(directory_fd):
            _remove_entry_at(directory_fd, entry)
    finally:
        os.close(directory_fd)
    os.rmdir(name, dir_fd=parent_fd)


def remove_rooted_target(root_fd: int, components: tuple[str, ...]) -> None:
    """Remove a rooted export target through its parent dirfd only."""
    parent_fd = _walk_directories(root_fd, components[:-1], create=False)
    try:
        _remove_entry_at(parent_fd, components[-1])
    finally:
        os.close(parent_fd)


def write_rooted_directory(
    root_fd: int, root: str, request_path: str, files: dict[str, bytes]
) -> RootedWriteResult:
    """Write an export tree through dirfd-bound mkdirat/openat/rename.

    An existing non-empty target refuses with `ArchiveError("target not empty")`;
    a symlink target or parent refuses with `InterchangePathError`; a regular
    file target refuses with `RootedTargetIsFileError`. Staging is created inside the
    parent dirfd and cleaned up through that dirfd on any failure.
    """
    components = parse_request_path(request_path, root)
    target_name = components[-1]
    parent_fd = _walk_directories(root_fd, components[:-1], create=True)
    staging_name = f".{target_name}.tmp-{uuid4().hex}"
    staging_fd: int | None = None
    committed = False
    try:
        pre_existed = _check_export_target(parent_fd, target_name, request_path)
        os.mkdir(staging_name, dir_fd=parent_fd)
        staging_fd = _open_directory_component(parent_fd, staging_name)
        for relpath, data in files.items():
            parts = PurePosixPath(relpath).parts
            if not parts or parts[0] == "/" or ".." in parts or any(part == "" for part in parts):
                raise ArchiveError(relpath, "refuses a path that leaves the archive root")
            _write_relative_file(staging_fd, parts, data)
        # Re-check at commit time so a target swapped during the write is met.
        _check_export_target(parent_fd, target_name, request_path)
        try:
            os.rename(
                staging_name,
                target_name,
                src_dir_fd=parent_fd,
                dst_dir_fd=parent_fd,
            )
        except OSError as error:
            if error.errno in (errno.EEXIST, errno.ENOTEMPTY):
                raise ArchiveError(request_path, "target not empty") from error
            raise
        committed = True
        receipt = str(PurePosixPath(root, *components))
        return RootedWriteResult(
            receipt_path=receipt,
            components=components,
            pre_existed=pre_existed,
        )
    finally:
        if staging_fd is not None:
            os.close(staging_fd)
        if not committed:
            with contextlib.suppress(OSError):
                _remove_entry_at(parent_fd, staging_name)
        os.close(parent_fd)
