"""Writing interchange seam, split out of the service module: one mixin of
WritingService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and setup guard stay in
base.py.
"""

import asyncio
import contextlib
import zlib
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import UUID  # noqa: TC003
from zipfile import BadZipFile

from app.capabilities.writing.base import WritingServiceBase
from app.capabilities.writing.errors import (
    ArchiveInvalidError,
    ArchiveTooLargeError,
    FieldRefusedError,
    ForeignContainerError,
    NotFoundError,
    TargetNotEmptyError,
)
from app.capabilities.writing.schemas import ExportDone
from app.kernel.interchange import (
    ArchiveError,
    ArchiveTree,
    open_directory,
    open_zip,
    serialize_archive,
    write_directory,
    write_docx,
    write_epub,
    zip_bytes,
)
from app.kernel.interchange import engine as interchange_engine
from app.kernel.interchange.container import (
    ARCHIVE_FORMAT,
    EPUB_FORMAT,
    ContainerRefusedError,
    sniff_format,
)
from app.kernel.interchange.docx import read_docx
from app.kernel.interchange.epub import read_epub

if TYPE_CHECKING:
    from app.kernel.interchange.report import LossWarning

MAX_ARCHIVE_BYTES = 20_000_000
"""One archive, at most — read whole before it is parsed, so an unbounded
upload would hold the worker for no good novel (the knowledge cap's reason)."""


_ARCHIVE = "<archive>"
"""The whole archive, when no single file is at fault — the engine's own word."""


def _foreign_refusal(error: ContainerRefusedError) -> ForeignContainerError:
    """The kernel's container refusal as the capability's coded 422."""
    return ForeignContainerError(error.code, error.file, error.reason)


class InterchangeMixin(WritingServiceBase):
    async def export_novel(
        self, novel_id: UUID, mode: Literal["path", "zip", "docx", "epub", "pdf"], path: str | None
    ) -> ExportDone | tuple[str, bytes]:
        """Export one owned novel as a download (ZIP/foreign) or to a directory.

        The download modes share the engine build_novel_archive reading; the
        ZIP serializes it, the foreign writers (DOCX, ePub) render it. A
        download mode without a writer refuses by named field here, before
        any read, so it is a 422, never a 500.

        `zip` returns the title's slug and the deterministic ZIP bytes; `path`
        writes the archive to the target — refusing an existing non-empty
        target, the engine's answer to a thinner re-export — and returns the
        receipt. The kernel engine reads the rows and raises
        `NovelNotFoundError` for a missing or foreign novel, which becomes
        NotFoundError here; the transport's own failures are the caller's
        named fields. Every delivery leaves the export's trace:
        `last_exported_at` is written and committed only after the engine
        has read the rows and, in path mode, the directory write has
        succeeded — each download commits the stamp before its bytes are
        returned — so a refused or failed export sets nothing.
        """
        if mode == "pdf":
            raise FieldRefusedError(("mode",), f'export mode "{mode}" has no writer')
        try:
            slug, archive = await interchange_engine.build_novel_archive(
                self.session, self.user_id, novel_id
            )
        except interchange_engine.NovelNotFoundError:
            raise NotFoundError("novel not found") from None
        if mode in ("docx", "epub"):
            # The render is seconds-scale sync work on a big book; off the
            # event loop, so unrelated requests keep moving while it runs.
            writer = write_docx if mode == "docx" else write_epub
            try:
                payload = await asyncio.to_thread(writer, archive)
            except ArchiveError as error:
                # The kernel's own refusal - an ePub novel with no chapters
                # has no valid book - as the capability's coded 422, like
                # the import's.
                raise ArchiveInvalidError(error.path, error.reason) from None
            await self.novels.touch_exported(novel_id)
            await self.session.commit()
            return slug, payload
        files = serialize_archive(archive)
        if mode == "zip":
            payload = zip_bytes(files)
            await self.novels.touch_exported(novel_id)
            await self.session.commit()
            return slug, payload
        if path is None or not path.strip():
            raise FieldRefusedError(("path",), "exporting to a path needs a target path")
        # A file is not a target: say so, rather than call it a non-empty
        # directory the caller could believe a retry's debris.
        if Path(path).is_file():
            raise FieldRefusedError(("path",), f"{path}: is a file")
        # Remember whether the target pre-existed, so a failed stamp/commit
        # cleans up only a directory this export created — never a
        # pre-existing or concurrently modified target (#678, Sourcery).
        target = Path(path)
        pre_existed = target.exists()
        try:
            write_directory(target, files)
        except ArchiveError:
            # write_directory's one refusal: the target exists and is non-empty.
            raise TargetNotEmptyError(path) from None
        except (OSError, ValueError) as error:
            # OSError is the filesystem's answer (an unreachable mount, a denied
            # permission); ValueError is `path` naming nothing (an empty file
            # name). Both are the request's fault and come back named.
            reason = error.strerror if isinstance(error, OSError) and error.strerror else str(error)
            raise FieldRefusedError(("path",), f"{path}: {reason}") from None
        # Stamp and commit after the directory landed. If the commit fails,
        # roll back and remove only a directory this export created, running
        # cleanup even on cancellation or rollback failure.
        try:
            await self.novels.touch_exported(novel_id)
            await self.session.commit()
        except BaseException:
            with contextlib.suppress(BaseException):
                await self.session.rollback()
            if not pre_existed:
                import shutil as _shutil

                _shutil.rmtree(target, ignore_errors=True)
            raise
        tree = ArchiveTree(files)
        return ExportDone(
            # The directory actually written: a relative target is resolved so
            # the receipt names what the user can go and open.
            path=str(Path(path).resolve()),
            chapters=len(tree.chapter_names()),
            entities=len(tree.kb_names()),
        )

    async def import_novel(
        self,
        *,
        archive: bytes | None,
        path: str | None,
        novel_id: UUID | None,
        filename: str | None = None,
    ) -> interchange_engine.ImportReport:
        """Import one archive — upload bytes or a server-side directory — as a
        new novel when `novel_id` is None, merged into the owned novel otherwise.

        The upload's format is detected by content, never by name: a Narrare
        archive reads through the archive transport, a DOCX or an EPUB through
        its foreign reader (`filename` is the D9 title chain's
        second source).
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
        converter_warnings: list[LossWarning] = []
        if path is not None and archive is not None:
            raise FieldRefusedError(("archive", "path"), "give archive or path, not both")
        if path is not None:
            source = Path(path)
            try:
                tree = open_directory(source)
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
                kind = sniff_format(archive)
            except ContainerRefusedError as error:
                # Not a ZIP at all, or a ZIP with neither format's signature.
                raise _foreign_refusal(error) from None
            if kind == ARCHIVE_FORMAT:
                try:
                    tree = open_zip(archive)
                except (
                    BadZipFile,
                    RuntimeError,
                    NotImplementedError,
                    zlib.error,
                    EOFError,
                ) as error:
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
                # The foreign reading is CPU-bound parse work; off the event
                # loop like its mirror, the foreign exports. The reader follows
                # the sniff: a DOCX package or an EPUB book, the refusals and
                # the loss channel the same door.
                reader = read_epub if kind == EPUB_FORMAT else read_docx
                try:
                    hub, converter_warnings = await asyncio.to_thread(
                        reader, archive, source_name=filename or ""
                    )
                except ContainerRefusedError as error:
                    raise _foreign_refusal(error) from None
                tree = ArchiveTree(serialize_archive(hub))
        else:
            raise FieldRefusedError(
                ("archive", "path"), "exactly one of archive or path is required"
            )
        before_replace, after_replace = self._import_lifecycle_hooks()
        try:
            report = await interchange_engine.import_archive(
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
        if converter_warnings:
            # The one receipt: the converter's named losses ride the engine's
            # report — a foreign import answers exactly one object.
            report.warnings.extend(converter_warnings)
        return report
