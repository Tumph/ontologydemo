"""
Text ingestion package.

Converts raw novel text (plain .txt, possibly from Project Gutenberg) into
structured ``RawChapter`` objects ready for LLM extraction.

Public API
──────────
``clean(text)``
    Strip Gutenberg boilerplate, normalise Unicode, collapse whitespace, and
    optionally join line-wrap artifacts into proper paragraphs.

``split_chapters(text)``
    Detect chapter headings and return a list of ``RawChapter`` dataclasses.
    Falls back to equal-size sections when no headings are found.

``chunk_chapter(chapter, max_words, overlap_words)``
    Split a long ``RawChapter`` into overlapping ``ChapterChunk`` objects that
    fit within an LLM context window.

``estimate_tokens(text)``
    Quick token count estimate: ``word_count × 1.3``.

``ingest(text)``
    Convenience function: clean + split in one call.
"""

from app.ingestion.cleaner import clean
from app.ingestion.chunker import ChapterChunk, chunk_chapter, estimate_tokens
from app.ingestion.splitter import RawChapter, split_chapters


def ingest(text: str, *, fix_artifacts: bool = True) -> list[RawChapter]:
    """
    Clean and split *text* into chapters.

    Parameters
    ----------
    text:
        Raw novel text as a Unicode string.
    fix_artifacts:
        When True (default), join line-wrap artifacts within each chapter
        body so that each paragraph becomes a single long line.  Set to
        False to preserve the original line structure.

    Returns
    -------
    list[RawChapter]
        Ordered list of chapters.  May be empty for blank input.
    """
    from app.ingestion.cleaner import fix_linebreak_artifacts

    cleaned = clean(text, fix_artifacts=False)
    chapters = split_chapters(cleaned)
    if fix_artifacts:
        for ch in chapters:
            ch.text = fix_linebreak_artifacts(ch.text)
    return chapters


__all__ = [
    "clean",
    "split_chapters",
    "chunk_chapter",
    "estimate_tokens",
    "ingest",
    "RawChapter",
    "ChapterChunk",
]
