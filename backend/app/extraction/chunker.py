"""
Text chunker.

Splits a novel's full text into overlapping character windows that fit within
the LLM context limit.  Windows overlap by `chunk_overlap` characters so
that entities and relationships straddling a boundary are captured by at
least one chunk.

The chunker also attempts to honour sentence boundaries — it walks backward
from the nominal split point to find the nearest sentence-ending punctuation
so that chunks don't terminate mid-sentence.
"""

from dataclasses import dataclass

from app.config import get_settings


@dataclass
class TextChunk:
    """A single text window ready for extraction."""

    index: int
    text: str
    start: int   # character offset in the original text
    end: int     # character offset in the original text


class TextChunker:
    """
    Splits novel text into overlapping windows.

    Parameters
    ----------
    chunk_size:
        Maximum number of characters per chunk.  Defaults to the value from
        application settings.
    chunk_overlap:
        Number of characters to repeat at the start of the next chunk.
        Defaults to the value from application settings.
    """

    def __init__(
        self,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
    ) -> None:
        settings = get_settings()
        self.chunk_size = chunk_size or settings.chunk_size
        self.chunk_overlap = chunk_overlap or settings.chunk_overlap

    def chunk(self, text: str) -> list[TextChunk]:
        """Return an ordered list of overlapping chunks for *text*."""
        # TODO: implement sentence-boundary-aware sliding window
        raise NotImplementedError

    def _find_sentence_boundary(self, text: str, position: int) -> int:
        """
        Walk backward from *position* to find the nearest sentence boundary.

        Returns the adjusted split position, or *position* if no boundary is
        found within a reasonable lookback window.
        """
        # TODO: implement lookback search for '.', '!', '?'
        raise NotImplementedError
