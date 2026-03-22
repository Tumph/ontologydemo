"""
Novel management routes.

POST /api/v1/novels/upload
    Accept plain-text novel, start background extraction, return 202 + novel_id.

GET /api/v1/novels/{novel_id}/status
    Poll processing status and progress fraction.

WS  /api/v1/novels/{novel_id}/ws
    WebSocket endpoint streaming real-time progress events.

GET /api/v1/novels
    List all ingested novels with brief metadata.

DELETE /api/v1/novels/{novel_id}
    Remove a novel and all its state.
"""

from __future__ import annotations

import asyncio
import uuid

import structlog
from fastapi import (
    APIRouter,
    BackgroundTasks,
    HTTPException,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)

from app.models.requests import (
    NovelSummary,
    NovelUploadResponse,
    ProcessingStatus,
    ProcessingStatusResponse,
)
from app.store import get_store

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/novels", tags=["novels"])


# ── Background extraction task ────────────────────────────────────────────────


async def _run_extraction(novel_id: str, text: str) -> None:
    """
    Async wrapper that drives the synchronous extraction pipeline in a thread.

    Bridges the sync ``ProgressCallback`` to the async WebSocket broadcast
    mechanism in ``NovelState``.
    """
    # Late imports to avoid loading heavy dependencies at startup
    from app.extraction.orchestrator import (
        NovelExtractionResult,
        ProgressEvent,
        run_extraction_pipeline,
    )
    from app.graph.builder import build_novel_graph

    store = get_store()
    state = store.get(novel_id)
    if state is None:
        return

    state.status = ProcessingStatus.CHUNKING
    state.current_step = "ingestion"
    state.broadcast(
        {
            "type": "status",
            "status": state.status,
            "step": state.current_step,
            "progress": 0.0,
        }
    )

    def _progress_cb(event: ProgressEvent) -> None:
        total = max(event.total_chapters, 1)
        chapter_progress = event.chapters_done / total

        if event.stage == "ingestion":
            st = ProcessingStatus.CHUNKING
            progress = 0.02
        elif event.stage.startswith("post_") or event.stage == "complete":
            st = ProcessingStatus.EXTRACTING
            progress = 0.85 + chapter_progress * 0.05
        else:
            st = ProcessingStatus.EXTRACTING
            progress = 0.05 + chapter_progress * 0.80

        state.status = st
        state.progress = round(min(progress, 0.90), 4)
        state.current_step = event.stage
        state.total_chapters = event.total_chapters

        state.broadcast(
            {
                "type": "progress",
                "status": state.status,
                "step": event.stage,
                "progress": state.progress,
                "chapter": event.chapter,
                "chapters_done": event.chapters_done,
                "total_chapters": event.total_chapters,
                "message": event.message,
                "entity_counts": event.entity_counts,
                "elapsed_ms": event.elapsed_ms,
            }
        )

    try:
        result: NovelExtractionResult = await asyncio.to_thread(
            run_extraction_pipeline,
            text,
            novel_id,
            progress_callback=_progress_cb,
            cache_dir=None,
            spacy_model=None,
        )

        state.extraction_result = result
        state.status = ProcessingStatus.BUILDING_GRAPH
        state.progress = 0.92
        state.current_step = "building_graph"
        state.broadcast(
            {
                "type": "status",
                "status": state.status,
                "step": "building_graph",
                "progress": state.progress,
            }
        )

        build_result = await asyncio.to_thread(
            build_novel_graph,
            novel_id,
            result.characters,
            result.locations,
            result.events,
            result.relationships,
            result.chapters,
        )
        state.graph = build_result.graph

        state.status = ProcessingStatus.COMPLETE
        state.progress = 1.0
        state.current_step = "complete"
        state.broadcast({"type": "complete", "status": state.status, "progress": 1.0})

        logger.info(
            "Extraction complete",
            novel_id=novel_id,
            triples=build_result.total_triples,
            warnings=len(build_result.warnings),
        )

    except Exception as exc:
        logger.exception("Extraction failed", novel_id=novel_id, error=str(exc))
        state.status = ProcessingStatus.FAILED
        state.error = str(exc)
        state.broadcast(
            {"type": "error", "status": state.status, "error": str(exc)}
        )


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.post(
    "/upload",
    response_model=NovelUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload a novel for processing",
)
async def upload_novel(
    file: UploadFile,
    background_tasks: BackgroundTasks,
    title: str | None = None,
    author: str | None = None,
) -> NovelUploadResponse:
    """
    Accept a plain-text novel, assign an ID, and start extraction in the
    background.  Returns 202 with the ``novel_id`` for subsequent polling.
    """
    # Validate content type (browsers may send text/plain or application/octet-stream)
    ct = file.content_type or ""
    if ct and ct not in ("text/plain", "text/plain; charset=utf-8", "application/octet-stream", ""):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported content type '{ct}'. Upload a plain UTF-8 text file.",
        )

    content = await file.read()
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="File could not be decoded as UTF-8.",
        )

    if not text.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Uploaded file is empty.",
        )

    word_count = len(text.split())
    if word_count < 200:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Text is too short to analyse ({word_count} words). "
                "Please upload at least a full chapter (200+ words)."
            ),
        )

    # Use filename as title fallback
    if title is None and file.filename:
        stem = file.filename.rsplit(".", 1)[0]
        title = stem.replace("_", " ").replace("-", " ").title()

    novel_id = uuid.uuid4().hex  # 32-char hex, no hyphens

    store = get_store()
    store.create(novel_id, title, author)

    background_tasks.add_task(_run_extraction, novel_id, text)

    logger.info("Novel accepted", novel_id=novel_id, title=title, size_bytes=len(content))
    return NovelUploadResponse(novel_id=novel_id, title=title)


@router.get(
    "/{novel_id}/status",
    response_model=ProcessingStatusResponse,
    summary="Poll processing status",
)
async def get_status(novel_id: str) -> ProcessingStatusResponse:
    """Return the current processing status and progress fraction for *novel_id*."""
    state = get_store().get(novel_id)
    if state is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Novel not found")

    return ProcessingStatusResponse(
        novel_id=novel_id,
        status=state.status,
        progress=state.progress,
        current_step=state.current_step,
        error=state.error,
    )


@router.websocket("/{novel_id}/ws")
async def novel_progress_ws(websocket: WebSocket, novel_id: str) -> None:
    """
    WebSocket endpoint that streams real-time extraction progress for *novel_id*.

    Message types:
      ``state``    — initial snapshot sent on connect
      ``progress`` — chapter-by-chapter progress updates
      ``status``   — phase transition (CHUNKING → EXTRACTING → BUILDING_GRAPH)
      ``complete`` — extraction finished successfully
      ``error``    — extraction failed; includes ``error`` field
      ``ping``     — keepalive (sent every ~30 s when no progress)
    """
    state = get_store().get(novel_id)
    if state is None:
        await websocket.close(code=4004, reason="Novel not found")
        return

    await websocket.accept()

    # Send current snapshot immediately so the client can render initial state
    await websocket.send_json(
        {
            "type": "state",
            "status": state.status,
            "progress": state.progress,
            "step": state.current_step,
            "total_chapters": state.total_chapters,
        }
    )

    # If already in a terminal state, close right away
    if state.status in (ProcessingStatus.COMPLETE, ProcessingStatus.FAILED):
        await websocket.close()
        return

    q: asyncio.Queue = asyncio.Queue(maxsize=200)
    state.add_ws_queue(q)
    try:
        while True:
            try:
                msg = await asyncio.wait_for(q.get(), timeout=30.0)
                await websocket.send_json(msg)
                if msg.get("type") in ("complete", "error"):
                    break
            except asyncio.TimeoutError:
                try:
                    await websocket.send_json({"type": "ping"})
                except Exception:
                    break
    except WebSocketDisconnect:
        pass
    finally:
        state.remove_ws_queue(q)
        try:
            await websocket.close()
        except Exception:
            pass


@router.get(
    "",
    response_model=list[NovelSummary],
    summary="List all ingested novels",
)
async def list_novels() -> list[NovelSummary]:
    """Return brief metadata for every novel that has been uploaded."""
    summaries: list[NovelSummary] = []
    for state in get_store().all():
        node_count = 0
        edge_count = 0
        if state.extraction_result is not None:
            r = state.extraction_result
            node_count = (
                len(r.characters)
                + len(r.locations)
                + len(r.events)
                + len(r.relationships)
            )
        summaries.append(
            NovelSummary(
                novel_id=state.novel_id,
                title=state.title,
                author=state.author,
                status=state.status,
                node_count=node_count,
                edge_count=edge_count,
            )
        )
    return summaries


@router.delete(
    "/{novel_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a novel and its graph data",
)
async def delete_novel(novel_id: str) -> None:
    """Remove all in-memory state for *novel_id*."""
    if not get_store().delete(novel_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Novel not found")
