"""
Chapter splitter for plain-text novels.

Detects chapter boundaries by scanning for isolated heading blocks that match
one of a prioritised list of heading patterns, then groups all text between
consecutive headings as a chapter body.

Supported heading formats
─────────────────────────
  "Chapter 1" / "Chapter I" / "Chapter One"            (keyword + ordinal)
  "CHAPTER 1" / "CHAPTER I" / "CHAPTER ONE"            (all-caps keyword)
  "Chapter 1: The Ball" / "Chapter I -- A Journey"     (with subtitle)
  "Part One" / "Part I" / "Book First" / "Volume II"   (structural divisions)
  "Part One: Title" / "Book II -- The Return"           (with subtitle)
  "I." / "II." / "1." / "2."                           (bare ordinal + period)
  "I" / "II" / "III"                                   (standalone Roman numeral)
  "Letter I" / "Letter 1" / "Epistle II"               (epistolary formats)

Heading detection heuristics
──────────────────────────────
A block is treated as a chapter heading when ALL of the following hold:
  1. It is isolated — surrounded by blank lines (or at the text boundary).
  2. It is short — at most 2 non-empty lines, at most 150 characters total.
  3. It matches one of the compiled heading patterns (case-insensitive).

Fallback
────────
If fewer than 2 heading candidates are found the text is split into sections
of approximately 3000 words each, aligned to paragraph boundaries.  A WARNING
is logged so downstream consumers know the structure was inferred.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


@dataclass
class RawChapter:
    """
    A single chapter extracted from a plain-text novel.

    Attributes
    ----------
    number:
        1-based ordinal assigned in document order.
    heading:
        The raw heading block text (stripped), e.g. ``"Chapter I"`` or
        ``"BOOK FIRST\\nThe Early Years"``.  Empty string for fallback
        sections.
    title:
        Optional subtitle extracted from the heading, e.g. ``"The Early
        Years"``.  ``None`` when the heading has no subtitle.
    text:
        The chapter body text.  Does NOT include the heading line.
    start_line:
        0-based line number in the cleaned source where this chapter's heading
        begins.  -1 for fallback sections.
    end_line:
        0-based line number in the cleaned source where this chapter ends
        (exclusive).  -1 for fallback sections.
    is_fallback:
        True if this chapter was produced by the fallback word-count splitter
        rather than by heading detection.
    """

    number: int
    heading: str
    title: str | None
    text: str
    start_line: int = -1
    end_line: int = -1
    is_fallback: bool = False

    @property
    def word_count(self) -> int:
        """Approximate word count of the chapter body."""
        return len(self.text.split())


# ---------------------------------------------------------------------------
# Heading pattern definitions
# ---------------------------------------------------------------------------

# English cardinal and ordinal number words (covers chapters 1–50).
_CARDINAL_WORDS = (
    "one|two|three|four|five|six|seven|eight|nine|ten|"
    "eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
    "eighteen|nineteen|twenty|twenty-one|twenty-two|twenty-three|"
    "twenty-four|twenty-five|twenty-six|twenty-seven|twenty-eight|"
    "twenty-nine|thirty|thirty-one|thirty-two|forty|forty-one|fifty"
)
_ORDINAL_WORDS = (
    "first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|"
    "eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|"
    "seventeenth|eighteenth|nineteenth|twentieth|twenty-first|twenty-second|"
    "twenty-third|twenty-fourth|thirtieth"
)
_NUMBER_WORDS = f"(?:{_CARDINAL_WORDS}|{_ORDINAL_WORDS})"

# Valid Roman numerals I–MMMMCMXCIX (with positive lookahead to reject empty).
_ROMAN = r"(?=[MDCLXVI])M{0,4}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})"

# Optional subtitle separator: ": ...", "-- ...", "— ...", "– ..."
_SEP = r"(?:\s*(?::|--|--|-|–|—)\s*(?P<subtitle>.+))?"

# Each entry is (pattern_name, compiled_regex).
# Patterns are tried in order; first match wins.
_HEADING_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # "Chapter 1", "Chapter I", "Chapter One", optionally ": Subtitle"
    (
        "chapter_keyword",
        re.compile(
            rf"^chapter\s+(?:{_ROMAN}|\d+|{_NUMBER_WORDS}){_SEP}$",
            re.IGNORECASE,
        ),
    ),
    # "Part One", "Book First", "Volume II", optionally ": Subtitle"
    (
        "part_book_volume",
        re.compile(
            rf"^(?:part|book|volume)\s+(?:{_ROMAN}|\d+|{_NUMBER_WORDS}){_SEP}$",
            re.IGNORECASE,
        ),
    ),
    # "Letter I", "Epistle 1", "Letter One" — epistolary novels
    (
        "letter_epistle",
        re.compile(
            rf"^(?:letter|epistle)\s+(?:{_ROMAN}|\d+|{_NUMBER_WORDS}){_SEP}$",
            re.IGNORECASE,
        ),
    ),
    # "I.", "II.", "1." — bare ordinal followed by a period
    (
        "bare_ordinal_period",
        re.compile(
            rf"^(?:{_ROMAN}|\d+)\.\s*$",
            re.IGNORECASE,
        ),
    ),
    # Standalone Roman numeral on its own (no period) — lowest priority
    (
        "roman_numeral_only",
        re.compile(
            rf"^{_ROMAN}$",
            re.IGNORECASE,
        ),
    ),
]

# Maximum heading block size limits (to avoid false positives on long lines).
_MAX_HEADING_LINES = 2
_MAX_HEADING_CHARS = 150

# Minimum body word count for a heading to be treated as a real chapter.
# Headings whose body is shorter than this (e.g. table-of-contents entries
# whose "body" is only the chapter title on the next line) are silently skipped.
_MIN_CHAPTER_WORDS = 50


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


@dataclass
class _HeadingMatch:
    pattern_name: str
    heading_text: str   # full block text (stripped)
    title: str | None   # inline subtitle, if captured


def _match_heading(block: str) -> _HeadingMatch | None:
    """
    Return a ``_HeadingMatch`` if *block* looks like a chapter heading.

    *block* is a single "paragraph" from the text (content between double
    newlines), with surrounding whitespace already stripped.

    Returns ``None`` if the block does not match any heading pattern.
    """
    block = block.strip()
    if not block:
        return None

    # Reject blocks that are too long to be headings.
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    if len(lines) > _MAX_HEADING_LINES or len(block) > _MAX_HEADING_CHARS:
        return None

    # Pattern matching is done against the first line only; the second line
    # (if present) is treated as a subtitle.
    first_line = lines[0]
    second_line = lines[1] if len(lines) > 1 else None

    for pattern_name, pattern in _HEADING_PATTERNS:
        m = pattern.match(first_line)
        if m:
            inline_subtitle = m.groupdict().get("subtitle") or None
            title = inline_subtitle or second_line
            return _HeadingMatch(
                pattern_name=pattern_name,
                heading_text=block,
                title=title,
            )

    return None


def _split_into_blocks(text: str) -> list[tuple[int, str]]:
    """
    Split *text* on paragraph breaks (2+ newlines).

    Returns a list of ``(start_line, block_text)`` tuples where *start_line*
    is the 0-based line index of the first line in the block.
    """
    blocks: list[tuple[int, str]] = []
    current_line = 0
    for raw_block in re.split(r"\n{2,}", text):
        block = raw_block.strip()
        block_lines = raw_block.splitlines()
        if block:
            blocks.append((current_line, block))
        current_line += len(block_lines) + 1  # +1 for the blank separator
    return blocks


def _fallback_split(text: str, target_words: int = 3000) -> list[RawChapter]:
    """
    Split *text* into roughly equal sections of ~*target_words* words each.

    Splits only at paragraph boundaries to avoid severing sentences.
    Emits a WARNING log so callers know heading detection failed.
    """
    logger.warning(
        "No chapter headings detected — falling back to word-count splitting "
        "with target of ~%d words per section.  The extracted structure may "
        "not match the novel's actual chapter boundaries.",
        target_words,
    )

    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    if not paragraphs:
        return []

    chapters: list[RawChapter] = []
    current: list[str] = []
    current_words = 0

    for para in paragraphs:
        para_words = len(para.split())
        if current and current_words + para_words > target_words:
            chapters.append(
                RawChapter(
                    number=len(chapters) + 1,
                    heading="",
                    title=None,
                    text="\n\n".join(current),
                    is_fallback=True,
                )
            )
            current = []
            current_words = 0
        current.append(para)
        current_words += para_words

    if current:
        chapters.append(
            RawChapter(
                number=len(chapters) + 1,
                heading="",
                title=None,
                text="\n\n".join(current),
                is_fallback=True,
            )
        )

    logger.warning(
        "Fallback split produced %d section(s).", len(chapters)
    )
    return chapters


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def split_chapters(text: str) -> list[RawChapter]:
    """
    Detect chapter headings and split *text* into ``RawChapter`` objects.

    The *text* argument should already have been passed through
    ``app.ingestion.cleaner.clean()`` (or at minimum through
    ``collapse_whitespace``) before calling this function.

    Algorithm
    ─────────
    1. Split the text into "blocks" (content between double newlines).
    2. For each block, test whether it is a chapter heading.
    3. If at least 2 heading blocks are found (or 1 heading that has
       non-trivial body content), use them as chapter boundaries.
    4. Otherwise fall back to word-count splitting with a warning.

    Content before the first detected heading is treated as front matter
    and discarded (with a DEBUG log).  This handles Project Gutenberg
    preambles, tables of contents, and dedication pages that survive
    boilerplate stripping.

    Parameters
    ----------
    text:
        Cleaned novel text (Unicode string, LF line endings).

    Returns
    -------
    list[RawChapter]
        Chapters in document order.  Empty list for blank/empty input.
    """
    if not text or not text.strip():
        logger.warning("split_chapters() received empty input — returning []")
        return []

    blocks = _split_into_blocks(text)
    if not blocks:
        return []

    # ── Phase 1: identify heading blocks ────────────────────────────────────
    heading_indices: list[int] = []
    heading_matches: list[_HeadingMatch] = []

    for i, (_, block) in enumerate(blocks):
        match = _match_heading(block)
        if match is not None:
            heading_indices.append(i)
            heading_matches.append(match)

    # ── Phase 2: decide whether to use headings or fall back ────────────────
    if not heading_indices:
        logger.info("No heading candidates found — using fallback splitter.")
        return _fallback_split(text)

    if len(heading_indices) == 1:
        # One heading: acceptable if there is substantial body content.
        _, heading_block = blocks[heading_indices[0]]
        body_blocks = blocks[heading_indices[0] + 1 :]
        body_text = "\n\n".join(b for _, b in body_blocks).strip()
        if len(body_text.split()) < 50:
            logger.warning(
                "Only one heading candidate found with minimal body content "
                "(%d words) — using fallback splitter.",
                len(body_text.split()),
            )
            return _fallback_split(text)
        logger.info("Single-chapter work detected (heading: %r).", heading_block)
        # Fall through to normal assembly below.

    # ── Phase 3: log any discarded front matter ──────────────────────────────
    first_heading_idx = heading_indices[0]
    if first_heading_idx > 0:
        front_matter = "\n\n".join(b for _, b in blocks[:first_heading_idx])
        fm_words = len(front_matter.split())
        logger.debug(
            "Discarding %d words of front matter before first heading.", fm_words
        )

    # ── Phase 4: assemble chapters ───────────────────────────────────────────
    chapters: list[RawChapter] = []

    for seq, hi in enumerate(heading_indices):
        hm = heading_matches[seq]
        heading_start_line, _ = blocks[hi]

        # Body blocks are everything between this heading and the next.
        body_end_block = (
            heading_indices[seq + 1] if seq + 1 < len(heading_indices) else len(blocks)
        )
        body_blocks = blocks[hi + 1 : body_end_block]
        body_text = "\n\n".join(b for _, b in body_blocks).strip()

        if body_end_block < len(blocks):
            end_start_line, _ = blocks[body_end_block]
            chapter_end_line = end_start_line
        else:
            chapter_end_line = (
                blocks[-1][0] + len(blocks[-1][1].splitlines())
                if blocks
                else -1
            )

        body_word_count = len(body_text.split()) if body_text else 0
        if body_word_count < _MIN_CHAPTER_WORDS:
            logger.debug(
                "Heading %d (%r) has insufficient body content (%d words) — "
                "skipping (likely a table-of-contents entry or section divider).",
                seq + 1,
                hm.heading_text,
                body_word_count,
            )
            continue

        chapters.append(
            RawChapter(
                number=len(chapters) + 1,
                heading=hm.heading_text,
                title=hm.title,
                text=body_text,
                start_line=heading_start_line,
                end_line=chapter_end_line,
                is_fallback=False,
            )
        )

    if not chapters:
        logger.warning(
            "Heading detection found %d heading(s) but all had empty bodies — "
            "using fallback splitter.",
            len(heading_indices),
        )
        return _fallback_split(text)

    logger.info(
        "split_chapters(): detected %d chapter(s) via heading pattern matching.",
        len(chapters),
    )
    return chapters
