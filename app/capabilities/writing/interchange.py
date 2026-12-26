"""Writing interchange seam, split out of the service module: one mixin of
WritingService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and setup guard stay in
base.py.
"""

import contextlib
import zlib
from typing import Literal
from uuid import UUID  # noqa: TC003
from zipfile import BadZipFile

from app.capabilities.writing.base import WritingServiceBase
from app.capabilities.writing.errors import (
    ArchiveInvalidError,
    ArchiveTooLargeError,
    FieldRefusedError,
    NotFoundError,
    TargetNotEmptyError,
)
from app.capabilities.writing.schemas import ExportDone
from app.kernel.interchange import (
    ArchiveError,
    ArchiveTree,
    open_zip,
    zip_bytes,
)
from app.kernel.interchange import engine as interchange_engine
from app.kernel.interchange.rooted import (
    InterchangePathError,
    RootedTargetIsFileError,
    open_interchange_root,
    read_rooted_directory,
    remove_rooted_target,
    write_rooted_directory,
)

MAX_ARCHIVE_BYTES = 20_000_000
"""One archive, at most — read whole before it is parsed, so an unbounded
upload would hold the worker for no good novel (the knowledge cap's reason)."""


_ARCHIVE = "<archive>"
"""The whole archive, when no single file is at fault — the engine's own word."""


class InterchangeMixin(WritingServiceBase):
    async def export_novel(
        self, novel_id: UUID, mode: Literal["path", "zip"], path: str | None
    ) -> ExportDone | tuple[str, bytes]:
        """Export one owned novel as a ZIP, or into a directory on disk.

        `zip` returns the title's slug and the deterministic ZIP bytes; `path`
        writes the archive to the target — refusing an existing non-empty
        target, the engine's answer to a thinner re-export — and returns the
        receipt. The kernel engine reads the rows and raises
        `NovelNotFoundError` for a missing or foreign novel, which becomes
        NotFoundError here; the transport's own failures are the caller's
        named fields. Both deliveries leave the export's trace:
        `last_exported_at` is written and committed only after the engine
        has read the rows and, in path mode, the directory write has
        succeeded — the ZIP commits the stamp before the bytes are
        returned — so a refused or failed export sets nothing.
        """
        try:
            slug, files = await interchange_engine.export_novel(
                self.session, self.user_id, novel_id
            )
        except interchange_engine.NovelNotFoundError:
            raise NotFoundError("novel not found") from None
        if mode == "zip":
            payload = zip_bytes(files)
            await self.novels.touch_exported(novel_id)
            await self.session.commit()
            return slug, payload
        if path is None or not path.strip():
            raise FieldRefusedError(("path",), "exporting to a path needs a target path")
        try:
            with open_interchange_root() as (root_fd, root):
                try:
                    written = write_rooted_directory(root_fd, root, path, files)
                except InterchangePathError as error:
                    raise FieldRefusedError(("path",), str(error)) from None
                except RootedTargetIsFileError:
                    # A file is not a target: say so, rather than call it a
                    # non-empty directory the caller could believe debris.
                    raise FieldRefusedError(("path",), f"{path}: is a file") from None
                except ArchiveError:
                    # The target exists and is non-empty.
                    raise TargetNotEmptyError(path) from None
                except (OSError, ValueError) as error:
                    # OSError is the filesystem's answer (an unreachable mount,
                    # a denied permission); ValueError is a malformed file
                    # name. Both are the request's fault and come back named.
                    reason = (
                        error.strerror
                        if isinstance(error, OSError) and error.strerror
                        else str(error)
                    )
                    raise FieldRefusedError(("path",), f"{path}: {reason}") from None
                # Stamp and commit after the directory landed. If the commit
                # fails, roll back and remove only a directory this export
                # created, through the parent dirfd.
                try:
                    await self.novels.touch_exported(novel_id)
                    await self.session.commit()
                except BaseException:
                    with contextlib.suppress(BaseException):
                        await self.session.rollback()
                    if not written.pre_existed:
                        with contextlib.suppress(BaseException):
                            remove_rooted_target(root_fd, written.components)
                    raise
                tree = ArchiveTree(files)
                return ExportDone(
                    # The normalized root plus the relative components; no
                    # post-write pathname resolution on the request path.
                    path=written.receipt_path,
                    chapters=len(tree.chapter_names()),
                    entities=len(tree.kb_names()),
                )
        except InterchangePathError as error:
            raise FieldRefusedError(("path",), str(error)) from None

    async def import_novel(
        self, *, archive: bytes | None, path: str | None, novel_id: UUID | None
    ) -> interchange_engine.ImportReport:
        """Import one archive — upload bytes or a server-side directory — as a
        new novel when `novel_id` is None, merged into the owned novel otherwise.

        Exactly one source is required, named by field when the request breaks
        that; an oversized upload refuses before it is parsed; a malformed one
        refuses with the offending file named. A new-novel import writes rows
        a user must own, so without the setup-created user it refuses as
        `create_novel` does — before the engine's first insert turns the
        missing owner into a foreign-key error. The engine commits once at
        the end, so a refused or failing import writes nothing. A missing or
        foreign target novel is NotFoundError; the corpus-width guard
        (EmbeddingMismatchError) surfaces unchanged, the knowledge router's
        mapping applies to it.
        """
        if novel_id is None:
            await self._require_user()
        tree: ArchiveTree
        if path is not None and archive is not None:
            raise FieldRefusedError(("archive", "path"), "give archive or path, not both")
        if path is not None:
            try:
                with open_interchange_root() as (root_fd, root):
                    tree = read_rooted_directory(root_fd, root, path)
            except InterchangePathError as error:
                raise FieldRefusedError(("path",), str(error)) from None
            except OSError:
                # One answer for every filesystem failure — missing, not a
                # directory, unreadable. Naming the probe's verdict or the
                # OS's strerror would let this form enumerate what the server
                # holds (filesystem oracle, SonarCloud).
                raise FieldRefusedError(("path",), f"{path}: is not a readable directory") from None
            except ArchiveError as error:
                # The directory's files expand past the cap: refused by name,
                # before the read, like the ZIP transport's own refusal.
                raise ArchiveInvalidError(error.path, error.reason) from None
        elif archive is not None:
            if len(archive) > MAX_ARCHIVE_BYTES:
                raise ArchiveTooLargeError
            try:
                tree = open_zip(archive)
            except (BadZipFile, RuntimeError, NotImplementedError, zlib.error, EOFError) as error:
                # BadZipFile is the malformed container; RuntimeError is an
                # encrypted entry (password required), NotImplementedError an
                # unsupported compression method; zlib.error is a damaged or
                # truncated deflate stream and EOFError one that ends before
                # its marker. All are the archive's fault, never the server's.
                raise ArchiveInvalidError(_ARCHIVE, str(error)) from None
            except ArchiveError as error:
                # The entry claiming more than the uncompressed cap: named.
                raise ArchiveInvalidError(error.path, error.reason) from None
        else:
            raise FieldRefusedError(
                ("archive", "path"), "exactly one of archive or path is required"
            )
        before_replace, after_replace = self._import_lifecycle_hooks()
        try:
            return await interchange_engine.import_archive(
                self.session,
                self.user_id,
                tree,
                novel_id,
                before_chapter_replace=before_replace,
                after_chapter_replace=after_replace,
            )
        except interchange_engine.NovelNotFoundError:
            raise NotFoundError("novel not found") from None
        except ArchiveError as error:
            raise ArchiveInvalidError(error.path, error.reason) from None
