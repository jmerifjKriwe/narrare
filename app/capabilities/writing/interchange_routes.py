"""Novel archive export/import routes, split out of router.py.
The facade in router.py mounts them in the original order."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID  # noqa: TC003

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile

from app.capabilities.writing.deps import ServiceDep  # noqa: TC001
from app.capabilities.writing.schemas import (
    ExportDone,
    ExportRequest,
    FieldRefusalsRead,
    ImportRefusalsRead,
    ImportReportRead,
    WritingErrorRead,
)
from app.capabilities.writing.service import MAX_ARCHIVE_BYTES

router = APIRouter(prefix="/api/writing", tags=["writing"])


@router.post(
    "/novels/{novel_id}/export",
    # The handler answers two bodies under one URL: the path export's JSON
    # receipt and the ZIP bytes for a download. `response_model` would name
    # only the receipt, so both contents are declared explicitly here.
    response_model=None,
    responses={
        200: {
            "description": "Path receipt (JSON), or ZIP/DOCX/ePub bytes with their download name",
            "model": ExportDone,
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/ExportDone"}},
                "application/zip": {"schema": {"type": "string", "format": "binary"}},
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                    "schema": {"type": "string", "format": "binary"}
                },
                "application/epub+zip": {"schema": {"type": "string", "format": "binary"}},
            },
        },
        404: {"model": WritingErrorRead, "description": "Novel not found"},
        409: {
            "description": "The target exists and is non-empty",
            "content": {
                "application/json": {
                    "example": {"detail": {"code": "target_not_empty", "path": "/home/me/export"}}
                }
            },
        },
        422: {
            "model": FieldRefusalsRead,
            "description": (
                "A missing, unwritable or file target path, or a download "
                "mode without a writer — named in `detail[].loc`; or a novel "
                "the format cannot render (an ePub novel with no chapters), "
                "named by `detail.code`"
            ),
        },
    },
)
async def export_novel(
    novel_id: UUID, payload: ExportRequest, service: ServiceDep
) -> ExportDone | Response:
    """Export an owned novel as a ZIP, DOCX or ePub download or into a directory on disk.

    A download answer carries Content-Disposition: attachment named after the
    title's slug with the format's extension; the path answer is the receipt:
    where it went and how much. Respond with HTTP 404 for an absent or
    unowned novel, HTTP 409 when the target exists and is non-empty, or
    HTTP 422 naming the field for a missing, unwritable or file target path
    or a download mode without a writer, or — with the kernel's coded
    refusal — a novel the format cannot render (an ePub with no chapters).
    """
    result = await service.export_novel(novel_id, payload.mode, payload.path)
    if isinstance(result, tuple):
        slug, data = result
        if payload.mode == "docx":
            return Response(
                content=data,
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={"Content-Disposition": f'attachment; filename="{slug}.docx"'},
            )
        if payload.mode == "epub":
            return Response(
                content=data,
                media_type="application/epub+zip",
                headers={"Content-Disposition": f'attachment; filename="{slug}.epub"'},
            )
        return Response(
            content=data,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{slug}.zip"'},
        )
    return result


@router.post(
    "/novels/import",
    response_model=ImportReportRead,
    status_code=201,
    responses={
        404: {"model": WritingErrorRead, "description": "Novel not found"},
        409: {
            "description": ("Setup is required (a new-novel import needs the user setup creates)"),
            "content": {
                "application/json": {
                    "examples": {
                        "setup_required": {"value": {"detail": "setup required"}},
                    }
                }
            },
        },
        413: {"description": "The archive is larger than 20 000 000 bytes"},
        422: {
            "model": ImportRefusalsRead,
            "description": (
                "A source contract break, named in `detail[].loc`; an "
                "unreadable archive whose file is named in `detail.file`; or "
                "a refused foreign container whose class is named in "
                "`detail.code` (unknown format, unreadable, oversized, "
                "encrypted, entity-unsafe, untitled)"
            ),
        },
    },
)
async def import_novel(
    service: ServiceDep,
    archive: Annotated[UploadFile | None, File()] = None,
    path: Annotated[str | None, Form()] = None,
    novel_id: Annotated[UUID | None, Form()] = None,
) -> ImportReportRead:
    """Import one archive as a new novel, or merged into an owned one.

    The upload's format is detected by content, never by its name: a Narrare
    archive, a DOCX or an EPUB. The archive arrives as an upload or as a
    server-side path — exactly one of the two. Respond with HTTP 404 for an absent or
    unowned target novel, HTTP 413 for an oversized archive, HTTP 422 naming
    the field for a source contract break or an unreachable path, HTTP 422
    with the offending file named for an unreadable or malformed archive or a
    refused foreign container, or HTTP 409 for a new-novel import before
    setup (`setup required`).
    """
    # The cap is checked on the upload's reported size before `read()` loads
    # it; the service keeps the authoritative check on the actual bytes.
    # Note (#349): Starlette still buffers the whole multipart part into
    # memory on `archive.read()`; this pre-check avoids only the extra read
    # copy, not the upload buffering itself (framework limit).
    if archive is not None and archive.size is not None and archive.size > MAX_ARCHIVE_BYTES:
        raise HTTPException(status_code=413, detail="archive too large")
    data = await archive.read() if archive is not None else None
    # The upload's name is the title chain's second source (D9): a Word file
    # saved without properties imports under its file name's stem.
    report = await service.import_novel(
        archive=data, path=path, novel_id=novel_id, filename=archive.filename if archive else None
    )
    return ImportReportRead.model_validate(report, from_attributes=True)
