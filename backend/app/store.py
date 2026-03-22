"""
In-memory novel state store.

Holds all runtime state for every uploaded novel:
  - Processing status and progress
  - Extraction result (characters, locations, events, relationships)
  - Built RDF graph
  - WebSocket broadcast queues for real-time progress streaming

All state is lost on process restart (no persistence beyond the RDF graph
export functionality).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from app.models.requests import ProcessingStatus


@dataclass
class NovelState:
    """All runtime state for a single uploaded novel."""

    novel_id: str
    title: str | None
    author: str | None
    status: ProcessingStatus = ProcessingStatus.PENDING
    progress: float = 0.0
    current_step: str | None = None
    error: str | None = None
    extraction_result: Any | None = None  # NovelExtractionResult (avoid circular import)
    graph: Any | None = None  # rdflib.Graph
    total_chapters: int = 0

    # WebSocket broadcast queues — each connected client gets one queue
    _ws_queues: list[asyncio.Queue] = field(default_factory=list, repr=False)

    def add_ws_queue(self, q: asyncio.Queue) -> None:
        self._ws_queues.append(q)

    def remove_ws_queue(self, q: asyncio.Queue) -> None:
        try:
            self._ws_queues.remove(q)
        except ValueError:
            pass

    def broadcast(self, message: dict[str, Any]) -> None:
        """Push a message to every connected WebSocket client."""
        for q in list(self._ws_queues):
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:
                pass  # slow consumer; drop the message rather than blocking


class NovelStore:
    """Thread-safe (via GIL) in-memory dict of NovelState objects."""

    def __init__(self) -> None:
        self._novels: dict[str, NovelState] = {}

    def create(self, novel_id: str, title: str | None, author: str | None) -> NovelState:
        state = NovelState(novel_id=novel_id, title=title, author=author)
        self._novels[novel_id] = state
        return state

    def get(self, novel_id: str) -> NovelState | None:
        return self._novels.get(novel_id)

    def all(self) -> list[NovelState]:
        return list(self._novels.values())

    def delete(self, novel_id: str) -> bool:
        if novel_id in self._novels:
            del self._novels[novel_id]
            return True
        return False


# Module-level singleton — initialised on first access
_store: NovelStore | None = None


def get_store() -> NovelStore:
    """Return the application-wide NovelStore singleton."""
    global _store
    if _store is None:
        _store = NovelStore()
    return _store
