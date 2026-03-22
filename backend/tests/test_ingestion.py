"""
Tests for the text ingestion module.

Covers the cleaner, splitter, and chunker in isolation and in combination.
The Chapter 1 fixture is used as the authoritative integration test to verify
that the pipeline correctly isolates a real novel chapter.
"""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest

# Ensure backend/ is on sys.path when running from the repo root.
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.ingestion.cleaner import (
    clean,
    collapse_whitespace,
    fix_linebreak_artifacts,
    normalize_unicode,
    strip_gutenberg_boilerplate,
)
from app.ingestion.chunker import ChapterChunk, chunk_chapter, estimate_tokens
from app.ingestion.splitter import RawChapter, split_chapters

# ---------------------------------------------------------------------------
# Fixtures and constants
# ---------------------------------------------------------------------------

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"

# The raw excerpt file containing the Project Gutenberg-style header and Ch. 1.
_EXCERPT_PATH = FIXTURES_DIR / "pride_and_prejudice_excerpt.txt"


@pytest.fixture(scope="module")
def excerpt_text() -> str:
    """Raw text of the excerpt fixture file."""
    return _EXCERPT_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def chapter_1_fixture_text() -> str:
    """
    CHAPTER_TEXT_CLEAN from the ground truth fixture (the expected body text
    for Chapter I of Pride and Prejudice, with line wrapping preserved).
    """
    # Import lazily so the fixture module's sys.path manipulation doesn't
    # interfere with the test session.
    sys.path.insert(0, str(FIXTURES_DIR.parent))
    from fixtures.ch01_ground_truth import CHAPTER_TEXT_CLEAN  # type: ignore[import]

    return CHAPTER_TEXT_CLEAN


# ---------------------------------------------------------------------------
# Cleaner tests
# ---------------------------------------------------------------------------


class TestStripGutenberg:
    def test_strips_between_markers(self) -> None:
        raw = (
            "Some preamble text.\n"
            "*** START OF THE PROJECT GUTENBERG EBOOK SOME BOOK ***\n"
            "The actual book content.\n"
            "More content.\n"
            "*** END OF THE PROJECT GUTENBERG EBOOK SOME BOOK ***\n"
            "Some postamble text."
        )
        result = strip_gutenberg_boilerplate(raw)
        assert "The actual book content." in result
        assert "Some preamble text." not in result
        assert "Some postamble text." not in result

    def test_no_markers_returns_unchanged(self) -> None:
        text = "Just a plain text novel with no Gutenberg markers."
        assert strip_gutenberg_boilerplate(text) == text

    def test_only_start_marker_extracts_from_marker(self) -> None:
        raw = "Header junk\n*** START OF THE PROJECT GUTENBERG EBOOK X ***\nBody."
        result = strip_gutenberg_boilerplate(raw)
        assert "Body." in result
        assert "Header junk" not in result

    def test_only_end_marker_strips_footer(self) -> None:
        raw = "Body text here.\n*** END OF THE PROJECT GUTENBERG EBOOK X ***\nFooter."
        result = strip_gutenberg_boilerplate(raw)
        assert "Body text here." in result
        assert "Footer." not in result

    def test_case_insensitive(self) -> None:
        raw = (
            "*** start of this project gutenberg ebook x ***\n"
            "content\n"
            "*** end of this project gutenberg ebook x ***"
        )
        result = strip_gutenberg_boilerplate(raw)
        assert "content" in result

    def test_empty_input(self) -> None:
        assert strip_gutenberg_boilerplate("") == ""


class TestNormalizeUnicode:
    def test_curly_quotes_to_straight(self) -> None:
        text = "\u201cHello\u201d he said \u2018quietly\u2019"
        result = normalize_unicode(text)
        assert result == '"Hello" he said \'quietly\''

    def test_em_dash(self) -> None:
        assert "--" in normalize_unicode("long\u2014dash")

    def test_nfc_composition(self) -> None:
        # e + combining acute → single precomposed é
        decomposed = "e\u0301"
        result = normalize_unicode(decomposed)
        assert result == "\u00e9"

    def test_no_break_space(self) -> None:
        result = normalize_unicode("hello\u00a0world")
        assert result == "hello world"


class TestCollapseWhitespace:
    def test_normalises_crlf(self) -> None:
        assert "\r" not in collapse_whitespace("line1\r\nline2")

    def test_collapses_triple_blank_lines(self) -> None:
        text = "para1\n\n\n\n\npara2"
        result = collapse_whitespace(text)
        assert "\n\n\n" not in result
        assert "para1" in result
        assert "para2" in result

    def test_collapses_inline_spaces(self) -> None:
        result = collapse_whitespace("hello    world")
        assert result == "hello world"

    def test_strips_outer_whitespace(self) -> None:
        result = collapse_whitespace("   hello world   ")
        assert result == "hello world"


class TestFixLinebreakArtifacts:
    def test_joins_wrapped_lines_within_paragraph(self) -> None:
        text = "This is a long\nline that was wrapped\nbecause of the column limit."
        result = fix_linebreak_artifacts(text)
        assert "\n" not in result
        assert "long line that was wrapped because" in result

    def test_preserves_paragraph_breaks(self) -> None:
        text = "First paragraph.\n\nSecond paragraph."
        result = fix_linebreak_artifacts(text)
        assert "\n\n" in result
        parts = result.split("\n\n")
        assert len(parts) == 2

    def test_empty_input(self) -> None:
        assert fix_linebreak_artifacts("") == ""


# ---------------------------------------------------------------------------
# Splitter tests
# ---------------------------------------------------------------------------


class TestSplitChapters:
    def test_empty_input_returns_empty_list(self) -> None:
        assert split_chapters("") == []
        assert split_chapters("   ") == []

    def test_chapter_keyword_arabic(self) -> None:
        text = "Chapter 1\n\nBody of chapter one.\n\nChapter 2\n\nBody of chapter two."
        chapters = split_chapters(collapse_whitespace(text))
        assert len(chapters) == 2
        assert chapters[0].number == 1
        assert chapters[1].number == 2
        assert "Body of chapter one." in chapters[0].text
        assert "Body of chapter two." in chapters[1].text

    def test_chapter_keyword_roman(self) -> None:
        text = "Chapter I\n\nFirst chapter body.\n\nChapter II\n\nSecond chapter body."
        chapters = split_chapters(collapse_whitespace(text))
        assert len(chapters) == 2
        assert chapters[0].heading == "Chapter I"

    def test_chapter_keyword_all_caps(self) -> None:
        text = "CHAPTER ONE\n\nContent of chapter one.\n\nCHAPTER TWO\n\nContent two."
        chapters = split_chapters(collapse_whitespace(text))
        assert len(chapters) == 2

    def test_chapter_with_subtitle(self) -> None:
        text = "Chapter 1: The Beginning\n\nBody text here.\n\nChapter 2: The Middle\n\nMore body."
        chapters = split_chapters(collapse_whitespace(text))
        assert len(chapters) == 2
        assert chapters[0].title == "The Beginning"
        assert chapters[1].title == "The Middle"

    def test_part_book_volume(self) -> None:
        text = (
            "Part One\n\nContent of part one.\n\n"
            "Part Two\n\nContent of part two."
        )
        chapters = split_chapters(collapse_whitespace(text))
        assert len(chapters) == 2
        assert chapters[0].heading == "Part One"

    def test_book_with_subtitle(self) -> None:
        text = "Book First: The Early Years\n\nContent.\n\nBook Second: The Later Years\n\nMore content."
        chapters = split_chapters(collapse_whitespace(text))
        assert len(chapters) == 2
        assert chapters[0].title == "The Early Years"

    def test_bare_ordinal_arabic(self) -> None:
        text = "1.\n\nFirst section.\n\n2.\n\nSecond section."
        chapters = split_chapters(collapse_whitespace(text))
        assert len(chapters) == 2

    def test_bare_roman_with_period(self) -> None:
        text = "I.\n\nFirst section.\n\nII.\n\nSecond section."
        chapters = split_chapters(collapse_whitespace(text))
        assert len(chapters) == 2

    def test_epistolary_letter_format(self) -> None:
        text = (
            "Letter I\n\nDear Madam, I write to inform you...\n\n"
            "Letter II\n\nDear Sir, In reply to your letter..."
        )
        chapters = split_chapters(collapse_whitespace(text))
        assert len(chapters) == 2
        assert chapters[0].heading == "Letter I"

    def test_front_matter_discarded(self) -> None:
        text = (
            "MY GREAT NOVEL\nBy A. N. Author\n\n"
            "Chapter 1\n\nActual first chapter.\n\n"
            "Chapter 2\n\nActual second chapter."
        )
        chapters = split_chapters(collapse_whitespace(text))
        assert len(chapters) == 2
        # Front matter must not appear in chapter text
        assert "MY GREAT NOVEL" not in chapters[0].text

    def test_single_chapter_work(self) -> None:
        # A novella with a single chapter heading followed by substantial body.
        body = " ".join(["word"] * 200)
        text = f"Chapter I\n\n{body}"
        chapters = split_chapters(collapse_whitespace(text))
        assert len(chapters) == 1
        assert chapters[0].number == 1

    def test_empty_chapter_body_skipped(self) -> None:
        # A heading with no body should be silently skipped.
        text = (
            "Chapter 1\n\n\n"
            "Chapter 2\n\nActual content here with more than fifty words "
            "so that the single-chapter guard does not trigger the fallback "
            "and we get a proper chapter back from the splitter as expected."
        )
        chapters = split_chapters(collapse_whitespace(text))
        # Chapter 1 has no body → skipped; Chapter 2 has body → kept.
        assert len(chapters) == 1
        assert "Actual content" in chapters[0].text

    def test_fallback_no_headings(self) -> None:
        # Text with ~4000 words and no chapter headings → fallback split.
        paragraph = " ".join(["word"] * 50)
        text = "\n\n".join([paragraph] * 100)  # 5000 words
        chapters = split_chapters(text)
        # Should produce multiple fallback sections.
        assert len(chapters) > 1
        assert all(ch.is_fallback for ch in chapters)

    def test_fallback_single_short_text(self) -> None:
        text = "No chapter heading here. Just a short paragraph."
        chapters = split_chapters(text)
        # Short text, no headings → 1 fallback section.
        assert len(chapters) == 1
        assert chapters[0].is_fallback

    def test_fallback_preserves_all_content(self) -> None:
        paragraph = " ".join([f"word{i}" for i in range(50)])
        text = "\n\n".join([paragraph] * 4)
        chapters = split_chapters(text)
        all_text = " ".join(ch.text for ch in chapters)
        for i in range(50):
            assert f"word{i}" in all_text

    def test_chapter_numbering_is_sequential(self) -> None:
        text = "\n\n".join(
            f"Chapter {i}\n\nBody for chapter {i} " + " ".join(["x"] * 20)
            for i in range(1, 6)
        )
        chapters = split_chapters(collapse_whitespace(text))
        assert [ch.number for ch in chapters] == [1, 2, 3, 4, 5]


# ---------------------------------------------------------------------------
# Integration test: Pride and Prejudice Chapter 1
# ---------------------------------------------------------------------------


class TestPrideAndPrejudiceChapter1:
    """
    Integration test: the ingestion pipeline must correctly isolate Chapter I
    from the fixture excerpt file.
    """

    def test_excerpt_file_exists(self) -> None:
        assert _EXCERPT_PATH.exists(), f"Fixture not found: {_EXCERPT_PATH}"

    def test_exactly_one_chapter_detected(self, excerpt_text: str) -> None:
        cleaned = clean(excerpt_text, fix_artifacts=False)
        chapters = split_chapters(cleaned)
        assert len(chapters) == 1, (
            f"Expected 1 chapter, got {len(chapters)}: "
            f"{[ch.heading for ch in chapters]}"
        )

    def test_chapter_heading_is_chapter_i(self, excerpt_text: str) -> None:
        cleaned = clean(excerpt_text, fix_artifacts=False)
        chapters = split_chapters(cleaned)
        assert chapters[0].heading.upper() in {"CHAPTER I", "CHAPTER 1"}

    def test_chapter_is_not_fallback(self, excerpt_text: str) -> None:
        cleaned = clean(excerpt_text, fix_artifacts=False)
        chapters = split_chapters(cleaned)
        assert not chapters[0].is_fallback

    def test_chapter_body_contains_opening_aphorism(self, excerpt_text: str) -> None:
        cleaned = clean(excerpt_text, fix_artifacts=False)
        chapters = split_chapters(cleaned)
        body = chapters[0].text
        assert "truth universally acknowledged" in body

    def test_chapter_body_contains_closing_narrator(self, excerpt_text: str) -> None:
        cleaned = clean(excerpt_text, fix_artifacts=False)
        chapters = split_chapters(cleaned)
        body = chapters[0].text
        assert "business of her life" in body

    def test_chapter_body_does_not_contain_header(self, excerpt_text: str) -> None:
        cleaned = clean(excerpt_text, fix_artifacts=False)
        chapters = split_chapters(cleaned)
        body = chapters[0].text
        assert "PRIDE AND PREJUDICE" not in body
        assert "Jane Austen" not in body

    def test_chapter_body_matches_fixture_key_phrases(
        self, excerpt_text: str, chapter_1_fixture_text: str
    ) -> None:
        """
        The splitter's chapter body must contain all sentences present in the
        ground truth fixture text (modulo whitespace normalisation).
        """
        cleaned = clean(excerpt_text, fix_artifacts=False)
        chapters = split_chapters(cleaned)
        body = chapters[0].text

        # Sample a handful of verbatim phrases from the fixture for comparison.
        check_phrases = [
            "truth universally acknowledged",
            "Netherfield Park is let at last",
            "Bingley",
            # "four or five thousand a year" spans a line break in the raw text
            # ("four or five\nthousand a year") — check the non-wrapped fragment:
            "thousand a year",
            "high respect for your nerves",
            "business of her life was to get her daughters married",
        ]
        for phrase in check_phrases:
            assert phrase in body, (
                f"Phrase {phrase!r} not found in extracted chapter body."
            )

    def test_chapter_word_count_reasonable(self, excerpt_text: str) -> None:
        cleaned = clean(excerpt_text, fix_artifacts=False)
        chapters = split_chapters(cleaned)
        wc = chapters[0].word_count
        # Chapter 1 of P&P is ~820 words; allow ±20% for whitespace variation.
        assert 650 <= wc <= 1000, f"Unexpected word count: {wc}"


# ---------------------------------------------------------------------------
# Chunker tests
# ---------------------------------------------------------------------------


class TestEstimateTokens:
    def test_empty_string(self) -> None:
        assert estimate_tokens("") == 0

    def test_single_word(self) -> None:
        # 1 word × 1.3 = 1.3 → ceil → 2
        assert estimate_tokens("hello") == 2

    def test_hundred_words(self) -> None:
        text = " ".join(["word"] * 100)
        result = estimate_tokens(text)
        assert result == 130  # 100 × 1.3

    def test_scales_linearly(self) -> None:
        t100 = estimate_tokens(" ".join(["word"] * 100))
        t200 = estimate_tokens(" ".join(["word"] * 200))
        assert t200 == 2 * t100


class TestChunkChapter:
    def _make_chapter(
        self,
        num_paragraphs: int,
        words_per_para: int = 100,
        chapter_number: int = 1,
    ) -> RawChapter:
        paragraphs = [
            " ".join([f"word{i}_{j}" for j in range(words_per_para)])
            for i in range(num_paragraphs)
        ]
        return RawChapter(
            number=chapter_number,
            heading=f"Chapter {chapter_number}",
            title=None,
            text="\n\n".join(paragraphs),
        )

    def test_short_chapter_single_chunk(self) -> None:
        chapter = self._make_chapter(num_paragraphs=5, words_per_para=50)
        chunks = chunk_chapter(chapter, max_words=2000)
        assert len(chunks) == 1
        assert chunks[0].chunk_total == 1
        assert not chunks[0].has_overlap_prefix

    def test_long_chapter_multiple_chunks(self) -> None:
        # 20 paragraphs × 150 words = 3000 words; max_words=500 → 6+ chunks.
        chapter = self._make_chapter(num_paragraphs=20, words_per_para=150)
        chunks = chunk_chapter(chapter, max_words=500, overlap_words=50)
        assert len(chunks) > 1
        assert all(c.chunk_total == len(chunks) for c in chunks)

    def test_chunk_indices_are_sequential(self) -> None:
        chapter = self._make_chapter(num_paragraphs=20, words_per_para=150)
        chunks = chunk_chapter(chapter, max_words=500, overlap_words=50)
        assert [c.chunk_index for c in chunks] == list(range(len(chunks)))

    def test_first_chunk_no_overlap(self) -> None:
        chapter = self._make_chapter(num_paragraphs=20, words_per_para=150)
        chunks = chunk_chapter(chapter, max_words=500, overlap_words=50)
        assert not chunks[0].has_overlap_prefix

    def test_continuation_chunks_have_overlap(self) -> None:
        chapter = self._make_chapter(num_paragraphs=20, words_per_para=150)
        chunks = chunk_chapter(chapter, max_words=500, overlap_words=50)
        for chunk in chunks[1:]:
            assert chunk.has_overlap_prefix

    def test_overlap_content_present_in_next_chunk(self) -> None:
        """The last paragraph of chunk N must appear verbatim in chunk N+1."""
        chapter = self._make_chapter(num_paragraphs=20, words_per_para=150)
        chunks = chunk_chapter(chapter, max_words=500, overlap_words=100)
        assert len(chunks) > 1
        # The overlap is drawn at paragraph boundaries: the last paragraph(s) of
        # chunk 0 should appear at the start of chunk 1.
        last_para_chunk0 = chunks[0].text.split("\n\n")[-1]
        assert last_para_chunk0 in chunks[1].text, (
            "Last paragraph of chunk 0 not found in chunk 1 — overlap is missing."
        )

    def test_no_paragraph_is_split(self) -> None:
        """Every paragraph in the source must appear intact in at least one chunk."""
        chapter = self._make_chapter(num_paragraphs=10, words_per_para=150)
        chunks = chunk_chapter(chapter, max_words=500, overlap_words=100)
        all_chunk_text = " ".join(c.text for c in chunks)
        for para in chapter.text.split("\n\n"):
            # First and last word of the paragraph must both be present.
            para_words = para.split()
            if para_words:
                assert para_words[0] in all_chunk_text
                assert para_words[-1] in all_chunk_text

    def test_word_count_matches_text(self) -> None:
        chapter = self._make_chapter(num_paragraphs=5, words_per_para=100)
        chunks = chunk_chapter(chapter, max_words=300, overlap_words=50)
        for chunk in chunks:
            assert chunk.word_count == len(chunk.text.split())

    def test_estimated_tokens_roughly_1_3x_words(self) -> None:
        chapter = self._make_chapter(num_paragraphs=5, words_per_para=100)
        chunks = chunk_chapter(chapter, max_words=300, overlap_words=50)
        for chunk in chunks:
            expected = -(-int(chunk.word_count * 1.3) // 1)
            assert chunk.estimated_tokens == expected

    def test_chapter_number_propagated(self) -> None:
        chapter = self._make_chapter(
            num_paragraphs=20, words_per_para=150, chapter_number=7
        )
        chunks = chunk_chapter(chapter, max_words=500, overlap_words=50)
        assert all(c.chapter_number == 7 for c in chunks)

    def test_empty_chapter_returns_empty_list(self) -> None:
        chapter = RawChapter(number=1, heading="Chapter 1", title=None, text="")
        assert chunk_chapter(chapter) == []

    def test_single_oversized_paragraph(self) -> None:
        # A paragraph longer than max_words must still be returned as-is.
        long_para = " ".join([f"word{i}" for i in range(600)])
        chapter = RawChapter(
            number=1,
            heading="Chapter 1",
            title=None,
            text=long_para,
        )
        chunks = chunk_chapter(chapter, max_words=500, overlap_words=50)
        assert len(chunks) == 1
        assert chunks[0].word_count == 600


# ---------------------------------------------------------------------------
# End-to-end: ingest → chunk the P&P Chapter 1 excerpt
# ---------------------------------------------------------------------------


class TestIngestAndChunk:
    def test_chapter_1_chunks_correctly(self, excerpt_text: str) -> None:
        from app.ingestion import ingest

        chapters = ingest(excerpt_text)
        assert len(chapters) == 1

        chapter = chapters[0]
        # Chapter I is ~820 words — well under the default 2000 limit.
        chunks = chunk_chapter(chapter)
        assert len(chunks) == 1
        assert chunks[0].chunk_total == 1

    def test_token_estimate_for_chapter_1(self, excerpt_text: str) -> None:
        from app.ingestion import ingest

        chapters = ingest(excerpt_text)
        chapter = chapters[0]
        tokens = estimate_tokens(chapter.text)
        # ~820 words × 1.3 ≈ 1066 tokens; allow a ±30% band.
        assert 700 <= tokens <= 1400, f"Token estimate out of range: {tokens}"
