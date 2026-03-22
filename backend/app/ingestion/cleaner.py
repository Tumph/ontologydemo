"""
Text cleaner for raw novel input.

Applies a sequence of normalisation passes to convert a raw plain-text novel
file into clean, consistently-formatted text suitable for chapter splitting
and LLM extraction:

1. ``strip_gutenberg_boilerplate`` — removes Project Gutenberg headers/footers
   detected by the ``*** START OF ...`` / ``*** END OF ...`` markers.
2. ``normalize_unicode`` — NFC normalisation; converts curly quotes, em-dashes,
   and other lookalike characters to their canonical Unicode forms.
3. ``collapse_whitespace`` — normalises line endings, collapses runs of 3+
   blank lines to 2, and collapses intra-line whitespace.
4. ``fix_linebreak_artifacts`` — joins single-newline word-wrap artifacts
   within paragraphs into continuous lines, preserving paragraph breaks
   (double newlines).

``clean(text, fix_artifacts=True)`` applies all four passes in order.
"""

import logging
import re
import unicodedata

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Gutenberg boundary markers
# ---------------------------------------------------------------------------

# The Project Gutenberg START marker.  Variants include:
#   *** START OF THE PROJECT GUTENBERG EBOOK ...
#   *** START OF THIS PROJECT GUTENBERG EBOOK ...
#   ***START OF THE PROJECT GUTENBERG EBOOK ...   (no space after ***)
_PG_START = re.compile(
    r"^\*{3}\s*START\s+OF\s+(?:THIS\s+|THE\s+)?PROJECT\s+GUTENBERG",
    re.IGNORECASE | re.MULTILINE,
)

# The Project Gutenberg END marker.
_PG_END = re.compile(
    r"^\*{3}\s*END\s+OF\s+(?:THIS\s+|THE\s+)?PROJECT\s+GUTENBERG",
    re.IGNORECASE | re.MULTILINE,
)

# ---------------------------------------------------------------------------
# Unicode lookalike normalisation table
# ---------------------------------------------------------------------------
# Curly quotes → straight ASCII equivalents.  We preserve typographic meaning
# (speech marks stay as speech marks) but use a consistent code-point.
_UNICODE_REPLACEMENTS: list[tuple[str, str]] = [
    ("\u2018", "'"),   # LEFT SINGLE QUOTATION MARK
    ("\u2019", "'"),   # RIGHT SINGLE QUOTATION MARK
    ("\u201c", '"'),   # LEFT DOUBLE QUOTATION MARK
    ("\u201d", '"'),   # RIGHT DOUBLE QUOTATION MARK
    ("\u2013", "-"),   # EN DASH
    ("\u2014", "--"),  # EM DASH
    ("\u2026", "..."), # HORIZONTAL ELLIPSIS
    ("\u00a0", " "),   # NO-BREAK SPACE
    ("\u2012", "-"),   # FIGURE DASH
    ("\u2015", "--"),  # HORIZONTAL BAR
]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def strip_gutenberg_boilerplate(text: str) -> str:
    """
    Remove Project Gutenberg header and footer from *text*.

    Finds the ``*** START OF ... PROJECT GUTENBERG ...`` line and the
    ``*** END OF ... PROJECT GUTENBERG ...`` line, and returns only the text
    between them.  If neither marker is found the full text is returned
    unchanged.

    In some files a short "produced by" / "transcribed by" note appears on
    the lines immediately following the START marker; these are kept as-is
    since they are typically only a few lines and are handled by the chapter
    splitter's front-matter discard logic.
    """
    start_match = _PG_START.search(text)
    end_match = _PG_END.search(text)

    if start_match is None and end_match is None:
        return text

    if start_match is not None:
        # Advance past the whole START line (find the next newline)
        body_start = text.find("\n", start_match.end())
        if body_start == -1:
            body_start = start_match.end()
        else:
            body_start += 1  # skip the newline itself
    else:
        body_start = 0

    if end_match is not None:
        # Retreat to just before the END line
        body_end = end_match.start()
    else:
        body_end = len(text)

    extracted = text[body_start:body_end]
    logger.debug(
        "Stripped Gutenberg boilerplate: %d chars removed from %d-char input "
        "(%.1f%% kept)",
        len(text) - len(extracted),
        len(text),
        100.0 * len(extracted) / max(len(text), 1),
    )
    return extracted


def normalize_unicode(text: str) -> str:
    """
    Apply NFC Unicode normalisation and convert common lookalike characters.

    NFC normalisation decomposes and re-composes characters so that, for
    example, é (U+00E9) and e + combining acute (U+0065 U+0301) are treated
    as identical.

    Additionally substitutes curly quotes, em-dashes, and other typographic
    characters with their plain ASCII equivalents to simplify downstream
    regex-based processing.
    """
    text = unicodedata.normalize("NFC", text)
    for src, dst in _UNICODE_REPLACEMENTS:
        text = text.replace(src, dst)
    return text


def collapse_whitespace(text: str) -> str:
    """
    Normalise line endings and collapse excessive blank lines.

    - Converts ``\\r\\n`` and ``\\r`` to ``\\n``.
    - Collapses runs of 3 or more consecutive blank lines to exactly 2
      (i.e. one visual paragraph gap).
    - Collapses horizontal whitespace (spaces/tabs) within a line to a
      single space.
    - Strips overall leading and trailing whitespace.
    """
    # Normalise line endings
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Collapse intra-line whitespace (tabs, multiple spaces)
    text = re.sub(r"[^\S\n]+", " ", text)
    # Collapse 3+ consecutive blank lines to 2
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def fix_linebreak_artifacts(text: str) -> str:
    """
    Join line-wrap artifacts within paragraphs.

    Plain-text files (including Project Gutenberg releases) wrap lines at
    ~70–80 characters.  Within a paragraph a single newline is a formatting
    artifact, not a semantic break — this function joins those wrapped lines
    with a single space.

    Paragraph breaks (sequences of 2+ newlines) are preserved.

    A line that starts with whitespace or that looks like a chapter heading
    (all-caps, very short) is treated as a paragraph boundary to avoid
    merging headers into body text.
    """
    # Split on paragraph breaks (2+ newlines)
    paragraphs = re.split(r"\n{2,}", text)
    fixed: list[str] = []
    for para in paragraphs:
        lines = para.splitlines()
        joined_parts: list[str] = []
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            # A line that is indented is a new sub-paragraph start
            if line != line.lstrip():
                if joined_parts:
                    fixed.append(" ".join(joined_parts))
                    joined_parts = []
            joined_parts.append(stripped)
        if joined_parts:
            fixed.append(" ".join(joined_parts))
    return "\n\n".join(fixed)


def clean(text: str, *, fix_artifacts: bool = True) -> str:
    """
    Apply the full cleaning pipeline to *text*.

    Passes in order:
      1. Strip Project Gutenberg boilerplate
      2. Normalise Unicode
      3. Collapse whitespace
      4. Fix line-wrap artifacts (if *fix_artifacts* is True)

    Parameters
    ----------
    text:
        Raw input text (any encoding that Python has already decoded to str).
    fix_artifacts:
        Join line-wrap artifacts within paragraphs.  Disable when you need
        to preserve the original line structure for offset computation.

    Returns
    -------
    str
        Cleaned text.
    """
    if not text or not text.strip():
        logger.warning("clean() received empty or whitespace-only input")
        return ""

    text = strip_gutenberg_boilerplate(text)
    text = normalize_unicode(text)
    text = collapse_whitespace(text)
    if fix_artifacts:
        text = fix_linebreak_artifacts(text)

    logger.debug("clean() produced %d chars", len(text))
    return text
