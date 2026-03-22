"""
Chapter chunker for LLM context management.

Splits long ``RawChapter`` objects into overlapping ``ChapterChunk`` windows
that fit within an LLM context limit.  Unlike character-based sliding windows,
this chunker respects **paragraph boundaries** — it never splits a chunk
mid-paragraph, and it adds a configurable word-count overlap at the start of
each continuation chunk so that entities and relationships near a boundary are
captured in at least one complete chunk.

Token estimation
────────────────
A simple heuristic: ``estimated_tokens ≈ word_count × 1.3``.  This matches
the rough BPE behaviour for English prose (average token ≈ 0.77 words).  Use
``estimate_tokens(text)`` for quick planning without a tokenizer dependency.

Usage
─────
    from app.ingestion.chunker import chunk_chapter, estimate_tokens
    from app.ingestion.splitter import RawChapter

    chunks = chunk_chapter(chapter, max_words=2000, overlap_words=200)
    for chunk in chunks:
        print(f"chunk {chunk.chunk_index+1}/{chunk.chunk_total}: "
              f"{chunk.word_count} words, ~{chunk.estimated_tokens} tokens")
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass

from app.ingestion.splitter import RawChapter

logger = logging.getLogger(__name__)

# Default tuning parameters.
_DEFAULT_MAX_WORDS = 2000
_DEFAULT_OVERLAP_WORDS = 200


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


@dataclass
class ChapterChunk:
    """
    A single overlapping window of a chapter's text, sized for LLM ingestion.

    Attributes
    ----------
    chapter_number:
        The chapter's 1-based ordinal (mirrors ``RawChapter.number``).
    chunk_index:
        0-based index of this chunk within the chapter.
    chunk_total:
        Total number of chunks produced for this chapter.  Filled in after
        all chunks for the chapter are assembled.
    text:
        The chunk's plain-text content, including any overlap prefix.
    word_count:
        Approximate word count of ``text``.
    estimated_tokens:
        Estimated LLM token count: ``word_count × 1.3``, rounded up.
    has_overlap_prefix:
        True when this chunk begins with overlap text carried over from the
        end of the preceding chunk (i.e. ``chunk_index > 0``).
    """

    chapter_number: int
    chunk_index: int
    chunk_total: int
    text: str
    word_count: int
    estimated_tokens: int
    has_overlap_prefix: bool


# ---------------------------------------------------------------------------
# Token estimator
# ---------------------------------------------------------------------------


def estimate_tokens(text: str) -> int:
    """
    Estimate the number of LLM tokens in *text*.

    Uses the heuristic ``word_count × 1.3``, which gives a reasonable
    approximation for English prose with typical BPE tokenisation.

    Parameters
    ----------
    text:
        Any Unicode string.

    Returns
    -------
    int
        Estimated token count, rounded up to the nearest integer.
    """
    if not text:
        return 0
    return math.ceil(len(text.split()) * 1.3)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _split_paragraphs(text: str) -> list[str]:
    """Split *text* into non-empty paragraphs (double-newline separated)."""
    return [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]


def _build_overlap_prefix(paragraphs: list[str], overlap_words: int) -> list[str]:
    """
    Return the last N paragraphs of *paragraphs* whose total word count
    first reaches *overlap_words*.

    Walks backward from the end of *paragraphs*, accumulating paragraphs
    until the running total meets or exceeds *overlap_words*.  If the final
    paragraph alone exceeds *overlap_words*, it is returned as-is (never
    split mid-paragraph).

    Returns an empty list when *paragraphs* is empty.
    """
    if not paragraphs or overlap_words <= 0:
        return []

    selected: list[str] = []
    words_so_far = 0

    for para in reversed(paragraphs):
        para_words = len(para.split())
        selected.insert(0, para)
        words_so_far += para_words
        if words_so_far >= overlap_words:
            break

    return selected


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def chunk_chapter(
    chapter: RawChapter,
    max_words: int = _DEFAULT_MAX_WORDS,
    overlap_words: int = _DEFAULT_OVERLAP_WORDS,
) -> list[ChapterChunk]:
    """
    Split *chapter* into overlapping ``ChapterChunk`` objects.

    Chunks are assembled by greedily accumulating paragraphs until adding
    the next paragraph would exceed *max_words*.  Each continuation chunk
    begins with an overlap prefix drawn from the last ~*overlap_words* words
    of the preceding chunk (at paragraph boundaries).

    A chapter that fits within *max_words* is returned as a single chunk
    with ``has_overlap_prefix=False`` and ``chunk_total=1``.

    Parameters
    ----------
    chapter:
        A ``RawChapter`` from ``split_chapters()``.
    max_words:
        Maximum words per chunk.  The overlap prefix is included in this
        count for the purpose of starting a new chunk, but the overlap is
        logically part of the *previous* chunk's context.
    overlap_words:
        Target number of words to repeat at the start of each continuation
        chunk.  Actual overlap may differ slightly since splits occur at
        paragraph boundaries.

    Returns
    -------
    list[ChapterChunk]
        Ordered list of chunks.  Returns a single-element list when the
        chapter is short enough to fit in one chunk.  Returns an empty list
        only when the chapter has no text.

    Edge cases
    ──────────
    - Empty chapter text: returns ``[]``.
    - Single paragraph longer than *max_words*: returned as a single chunk
      (never split mid-paragraph; logs a WARNING).
    - Chapter with only one paragraph: single chunk, no overlap.
    """
    if not chapter.text or not chapter.text.strip():
        logger.warning(
            "chunk_chapter(): chapter %d (%r) has no text — returning [].",
            chapter.number,
            chapter.heading,
        )
        return []

    paragraphs = _split_paragraphs(chapter.text)
    if not paragraphs:
        return []

    total_words = sum(len(p.split()) for p in paragraphs)

    # ── Fast path: chapter fits in one chunk ────────────────────────────────
    if total_words <= max_words:
        text = "\n\n".join(paragraphs)
        wc = len(text.split())
        return [
            ChapterChunk(
                chapter_number=chapter.number,
                chunk_index=0,
                chunk_total=1,
                text=text,
                word_count=wc,
                estimated_tokens=estimate_tokens(text),
                has_overlap_prefix=False,
            )
        ]

    logger.debug(
        "chunk_chapter(): chapter %d has %d words — splitting into chunks "
        "(max_words=%d, overlap_words=%d).",
        chapter.number,
        total_words,
        max_words,
        overlap_words,
    )

    # ── Multi-chunk path ─────────────────────────────────────────────────────
    raw_chunks: list[list[str]] = []   # each entry is a list of paragraphs
    current: list[str] = []
    current_words = 0

    for para in paragraphs:
        para_words = len(para.split())

        # Warn if a single paragraph exceeds the limit — we can't split it.
        if para_words > max_words:
            logger.warning(
                "chunk_chapter(): chapter %d contains a paragraph of %d words "
                "which exceeds max_words=%d.  It will be placed in a single "
                "oversized chunk.",
                chapter.number,
                para_words,
                max_words,
            )

        # Would adding this paragraph push the chunk over the limit?
        if current and current_words + para_words > max_words:
            raw_chunks.append(current)
            # Start the next chunk with the overlap prefix from current chunk.
            overlap = _build_overlap_prefix(current, overlap_words)
            current = overlap[:]
            current_words = sum(len(p.split()) for p in current)

        current.append(para)
        current_words += para_words

    if current:
        raw_chunks.append(current)

    # ── Build ChapterChunk objects (chunk_total is now known) ────────────────
    total = len(raw_chunks)
    chunks: list[ChapterChunk] = []

    for idx, para_list in enumerate(raw_chunks):
        text = "\n\n".join(para_list)
        wc = len(text.split())
        chunks.append(
            ChapterChunk(
                chapter_number=chapter.number,
                chunk_index=idx,
                chunk_total=total,
                text=text,
                word_count=wc,
                estimated_tokens=estimate_tokens(text),
                has_overlap_prefix=(idx > 0),
            )
        )

    logger.debug(
        "chunk_chapter(): chapter %d → %d chunks, word counts: %s",
        chapter.number,
        total,
        [c.word_count for c in chunks],
    )
    return chunks
