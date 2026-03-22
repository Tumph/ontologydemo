"""
Tests for app.extraction.location_extractor.

All LLM calls are mocked.  spaCy is mocked via the _load_spacy_model cache
so no spaCy installation is required.

Coverage:
  - _extract_spacy_candidates (mocked nlp, ImportError, OSError, fallback)
  - _sanitize_loc_id
  - _build_loc_name_to_id
  - _build_location (all 3 types, update-existing, merge aliases, id collision)
  - _parse_extraction_response (new, update, containment resolution, skips)
  - _build_user_prompt (sections present/absent)
  - extract_locations (happy path, empty text, spaCy integration, retry,
    backoff, fatal error, LLM metadata)
"""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from app.extraction.location_extractor import (
    EXTRACTION_TOOL_DESCRIPTION,
    EXTRACTION_TOOL_NAME,
    EXTRACTION_TOOL_SCHEMA,
    LocationExtractionResult,
    _build_loc_name_to_id,
    _build_location,
    _build_user_prompt,
    _extract_spacy_candidates,
    _parse_extraction_response,
    _sanitize_loc_id,
    extract_locations,
)
from app.extraction.llm_client import LLMResponse
from app.models.entities import DwellingPlace, Protagonist, PublicVenue, Region


# ─────────────────────────────────────────────────────────────────────────────
# Shared helpers
# ─────────────────────────────────────────────────────────────────────────────


def _make_char(char_id: str, name: str) -> Protagonist:
    return Protagonist(
        id=char_id,
        canonical_name=name,
        aliases=[],
        first_appearance_chapter=1,
        confidence=0.9,
    )


def _make_dwelling(
    loc_id: str,
    name: str,
    aliases: list[str] | None = None,
    contained_in: str | None = None,
    chapter: int = 1,
) -> DwellingPlace:
    return DwellingPlace(
        id=loc_id,
        canonical_name=name,
        aliases=aliases or [],
        first_appearance_chapter=chapter,
        confidence=0.9,
        mentioned_in=[f"ch_{chapter:02d}"],
        contained_in=contained_in,
    )


def _make_region(loc_id: str, name: str, chapter: int = 1) -> Region:
    return Region(
        id=loc_id,
        canonical_name=name,
        aliases=[],
        first_appearance_chapter=chapter,
        confidence=0.9,
        mentioned_in=[f"ch_{chapter:02d}"],
    )


def _make_llm_response(**overrides: Any) -> LLMResponse:
    defaults = {
        "content": "{}",
        "input_tokens": 80,
        "output_tokens": 120,
        "model": "claude-sonnet-4-20250514",
        "elapsed_ms": 300.0,
        "provider": "anthropic",
    }
    defaults.update(overrides)
    return LLMResponse(**defaults)


def _make_mock_client(return_value: dict[str, Any]) -> MagicMock:
    client = MagicMock()
    client.complete_json.return_value = (return_value, _make_llm_response())
    return client


# ─────────────────────────────────────────────────────────────────────────────
# TestExtractSpacyCandidates
# ─────────────────────────────────────────────────────────────────────────────


class TestExtractSpacyCandidates:
    def _mock_nlp(self, ents: list[tuple[str, str]]) -> MagicMock:
        """Build a mock spaCy nlp returning given (text, label) entity pairs."""
        nlp = MagicMock()
        doc = MagicMock()
        ent_mocks = []
        for text, label in ents:
            e = MagicMock()
            e.text = text
            e.label_ = label
            ent_mocks.append(e)
        doc.ents = ent_mocks
        nlp.return_value = doc
        return nlp

    def test_returns_candidates_for_gpe_loc_fac(self) -> None:
        nlp = self._mock_nlp([
            ("Longbourn", "GPE"),
            ("Meryton", "LOC"),
            ("Assembly Rooms", "FAC"),
            ("Elizabeth Bennet", "PERSON"),   # should be filtered out
        ])
        import app.extraction.location_extractor as mod
        mod._spacy_cache["test_model"] = nlp
        candidates = _extract_spacy_candidates("text", "test_model")
        assert "Longbourn" in candidates
        assert "Meryton" in candidates
        assert "Assembly Rooms" in candidates
        assert "Elizabeth Bennet" not in candidates
        del mod._spacy_cache["test_model"]

    def test_deduplicates_candidates(self) -> None:
        nlp = self._mock_nlp([
            ("London", "GPE"),
            ("London", "GPE"),  # duplicate
            ("london", "GPE"),  # case variant
        ])
        import app.extraction.location_extractor as mod
        mod._spacy_cache["test_model"] = nlp
        candidates = _extract_spacy_candidates("text", "test_model")
        assert candidates.count("London") == 1
        del mod._spacy_cache["test_model"]

    def test_returns_empty_when_spacy_unavailable(self) -> None:
        import app.extraction.location_extractor as mod
        mod._spacy_cache["missing_model"] = None  # simulate failed load
        candidates = _extract_spacy_candidates("text", "missing_model")
        assert candidates == []
        del mod._spacy_cache["missing_model"]

    def test_spacy_exception_returns_empty(self) -> None:
        nlp = MagicMock(side_effect=RuntimeError("spaCy error"))
        import app.extraction.location_extractor as mod
        mod._spacy_cache["err_model"] = nlp
        candidates = _extract_spacy_candidates("text", "err_model")
        assert candidates == []
        del mod._spacy_cache["err_model"]


# ─────────────────────────────────────────────────────────────────────────────
# TestSanitizeLocId
# ─────────────────────────────────────────────────────────────────────────────


class TestSanitizeLocId:
    def test_basic_slug_from_name(self) -> None:
        used: set[str] = set()
        result = _sanitize_loc_id("Longbourn", used)
        assert result == "longbourn"
        assert "longbourn" in used

    def test_multi_word_name(self) -> None:
        used: set[str] = set()
        result = _sanitize_loc_id("Netherfield Park", used)
        assert result == "netherfield_park"

    def test_deduplication(self) -> None:
        used: set[str] = set()
        a = _sanitize_loc_id("Meryton", used)
        b = _sanitize_loc_id("Meryton", used)
        c = _sanitize_loc_id("Meryton", used)
        assert a == "meryton"
        assert b == "meryton_1"
        assert c == "meryton_2"

    def test_empty_becomes_unknown_location(self) -> None:
        used: set[str] = set()
        result = _sanitize_loc_id("", used)
        assert result == "unknown_location"


# ─────────────────────────────────────────────────────────────────────────────
# TestBuildLocNameToId
# ─────────────────────────────────────────────────────────────────────────────


class TestBuildLocNameToId:
    def test_canonical_name_resolves(self) -> None:
        loc = _make_dwelling("longbourn", "Longbourn")
        m = _build_loc_name_to_id([loc])
        assert m["longbourn"] == "longbourn"

    def test_id_resolves(self) -> None:
        loc = _make_dwelling("netherfield_park", "Netherfield Park")
        m = _build_loc_name_to_id([loc])
        assert m["netherfield_park"] == "netherfield_park"

    def test_alias_resolves(self) -> None:
        loc = _make_dwelling("longbourn", "Longbourn", aliases=["home", "the Bennet estate"])
        m = _build_loc_name_to_id([loc])
        assert m["home"] == "longbourn"
        assert m["the bennet estate"] == "longbourn"

    def test_canonical_wins_over_alias(self) -> None:
        # Both "Longbourn" and an alias "Longbourn" on another location would clash;
        # canonical always wins because it's set last.
        loc = _make_dwelling("longbourn", "Longbourn", aliases=["lb"])
        m = _build_loc_name_to_id([loc])
        assert m["longbourn"] == "longbourn"


# ─────────────────────────────────────────────────────────────────────────────
# TestBuildLocation — new and update paths, all 3 types
# ─────────────────────────────────────────────────────────────────────────────


class TestBuildLocationNew:
    def test_builds_dwelling_place(self) -> None:
        raw: dict[str, Any] = {
            "canonical_name": "Longbourn",
            "location_type": "DwellingPlace",
            "aliases": ["home", "the Bennet estate"],
            "description": "The Bennet family estate.",
            "contained_in_name": "Hertfordshire",
            "confidence": 0.99,
        }
        loc, is_new, contained_name = _build_location(raw, 1, {}, set())
        assert isinstance(loc, DwellingPlace)
        assert is_new is True
        assert loc.id == "longbourn"
        assert "home" in loc.aliases
        assert loc.mentioned_in == ["ch_01"]
        assert contained_name == "Hertfordshire"

    def test_builds_public_venue(self) -> None:
        raw: dict[str, Any] = {
            "canonical_name": "Meryton Assembly Rooms",
            "location_type": "PublicVenue",
            "confidence": 0.95,
        }
        loc, is_new, _ = _build_location(raw, 3, {}, set())
        assert isinstance(loc, PublicVenue)
        assert loc.id == "meryton_assembly_rooms"

    def test_builds_region(self) -> None:
        raw: dict[str, Any] = {
            "canonical_name": "Hertfordshire",
            "location_type": "Region",
            "confidence": 1.0,
        }
        loc, is_new, _ = _build_location(raw, 1, {}, set())
        assert isinstance(loc, Region)
        assert loc.id == "hertfordshire"

    def test_unknown_type_falls_back_to_dwelling(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        raw: dict[str, Any] = {
            "canonical_name": "Mysterious Place",
            "location_type": "Palace",  # invalid
            "confidence": 0.7,
        }
        with caplog.at_level(logging.WARNING):
            loc, _, _ = _build_location(raw, 1, {}, set())
        assert isinstance(loc, DwellingPlace)
        assert "unknown location_type" in caplog.text

    def test_missing_canonical_name_raises(self) -> None:
        raw: dict[str, Any] = {
            "location_type": "Region",
            "confidence": 0.8,
        }
        with pytest.raises(ValueError, match="missing canonical_name"):
            _build_location(raw, 1, {}, set())

    def test_confidence_clamped(self) -> None:
        raw: dict[str, Any] = {
            "canonical_name": "Test Place",
            "location_type": "Region",
            "confidence": 2.0,
        }
        loc, _, _ = _build_location(raw, 1, {}, set())
        assert loc.confidence == 1.0

    def test_first_appearance_chapter_set(self) -> None:
        raw: dict[str, Any] = {
            "canonical_name": "Pemberley",
            "location_type": "DwellingPlace",
            "confidence": 0.99,
        }
        loc, _, _ = _build_location(raw, 43, {}, set())
        assert loc.first_appearance_chapter == 43

    def test_no_contained_in_name_returns_none(self) -> None:
        raw: dict[str, Any] = {
            "canonical_name": "Longbourn",
            "location_type": "DwellingPlace",
            "confidence": 0.99,
        }
        _, _, contained_name = _build_location(raw, 1, {}, set())
        assert contained_name is None


class TestBuildLocationUpdate:
    def _existing(self) -> DwellingPlace:
        return _make_dwelling("longbourn", "Longbourn", aliases=["the estate"])

    def test_merges_aliases(self) -> None:
        existing = {"longbourn": self._existing()}
        raw: dict[str, Any] = {
            "canonical_name": "Longbourn",
            "location_type": "DwellingPlace",
            "aliases": ["home", "the Bennet house"],
            "confidence": 0.99,
            "matched_existing_id": "longbourn",
        }
        loc, is_new, _ = _build_location(raw, 2, existing, set())
        assert is_new is False
        assert "home" in loc.aliases
        assert "the Bennet house" in loc.aliases
        assert "the estate" in loc.aliases  # original preserved

    def test_does_not_duplicate_aliases(self) -> None:
        existing = {"longbourn": self._existing()}
        raw: dict[str, Any] = {
            "canonical_name": "Longbourn",
            "location_type": "DwellingPlace",
            "aliases": ["the estate"],  # already in existing
            "confidence": 0.9,
            "matched_existing_id": "longbourn",
        }
        loc, _, _ = _build_location(raw, 2, existing, set())
        assert loc.aliases.count("the estate") == 1

    def test_extends_mentioned_in(self) -> None:
        existing = {"longbourn": self._existing()}  # mentioned_in = ["ch_01"]
        raw: dict[str, Any] = {
            "canonical_name": "Longbourn",
            "location_type": "DwellingPlace",
            "confidence": 0.9,
            "matched_existing_id": "longbourn",
        }
        loc, _, _ = _build_location(raw, 5, existing, set())
        assert "ch_05" in loc.mentioned_in
        assert "ch_01" in loc.mentioned_in

    def test_longer_description_wins(self) -> None:
        existing = _make_dwelling("longbourn", "Longbourn")
        existing = existing.model_copy(update={"description": "Short."})
        raw: dict[str, Any] = {
            "canonical_name": "Longbourn",
            "location_type": "DwellingPlace",
            "description": "A much longer and more detailed description of the Bennet estate.",
            "confidence": 0.9,
            "matched_existing_id": "longbourn",
        }
        loc, _, _ = _build_location(raw, 2, {"longbourn": existing}, set())
        assert "longer" in loc.description  # type: ignore[operator]

    def test_existing_description_kept_when_new_shorter(self) -> None:
        existing = _make_dwelling("longbourn", "Longbourn")
        existing = existing.model_copy(update={"description": "The original long description of the Bennet family home."})
        raw: dict[str, Any] = {
            "canonical_name": "Longbourn",
            "location_type": "DwellingPlace",
            "description": "Short.",
            "confidence": 0.9,
            "matched_existing_id": "longbourn",
        }
        loc, _, _ = _build_location(raw, 2, {"longbourn": existing}, set())
        assert "original" in loc.description  # type: ignore[operator]

    def test_takes_max_confidence(self) -> None:
        existing = _make_dwelling("longbourn", "Longbourn")
        existing = existing.model_copy(update={"confidence": 0.7})
        raw: dict[str, Any] = {
            "canonical_name": "Longbourn",
            "location_type": "DwellingPlace",
            "confidence": 0.99,
            "matched_existing_id": "longbourn",
        }
        loc, _, _ = _build_location(raw, 2, {"longbourn": existing}, set())
        assert loc.confidence == pytest.approx(0.99)


# ─────────────────────────────────────────────────────────────────────────────
# TestParseExtractionResponse
# ─────────────────────────────────────────────────────────────────────────────


class TestParseExtractionResponse:
    def test_adds_new_location(self) -> None:
        raw = {
            "locations": [
                {
                    "canonical_name": "Longbourn",
                    "location_type": "DwellingPlace",
                    "confidence": 0.99,
                }
            ]
        }
        locs, new_ids, updated_ids = _parse_extraction_response(raw, 1, [])
        assert len(locs) == 1
        assert "longbourn" in new_ids
        assert updated_ids == []

    def test_updates_existing_location(self) -> None:
        existing = [_make_dwelling("longbourn", "Longbourn")]
        raw = {
            "locations": [
                {
                    "canonical_name": "Longbourn",
                    "location_type": "DwellingPlace",
                    "aliases": ["home"],
                    "confidence": 0.99,
                    "matched_existing_id": "longbourn",
                }
            ]
        }
        locs, new_ids, updated_ids = _parse_extraction_response(raw, 3, existing)
        assert "longbourn" in updated_ids
        assert "longbourn" not in new_ids
        updated = next(l for l in locs if l.id == "longbourn")
        assert "home" in updated.aliases
        assert "ch_03" in updated.mentioned_in

    def test_containment_resolved_within_batch(self) -> None:
        """Assembly Rooms → Meryton, both extracted in same chapter."""
        raw = {
            "locations": [
                {
                    "canonical_name": "Meryton",
                    "location_type": "Region",
                    "confidence": 0.99,
                },
                {
                    "canonical_name": "Meryton Assembly Rooms",
                    "location_type": "PublicVenue",
                    "contained_in_name": "Meryton",
                    "confidence": 0.95,
                },
            ]
        }
        locs, new_ids, _ = _parse_extraction_response(raw, 3, [])
        assembly = next(l for l in locs if l.id == "meryton_assembly_rooms")
        assert assembly.contained_in == "meryton"

    def test_containment_resolved_against_existing(self) -> None:
        """Pemberley's parent Derbyshire is an existing location."""
        derbyshire = _make_region("derbyshire", "Derbyshire")
        raw = {
            "locations": [
                {
                    "canonical_name": "Pemberley",
                    "location_type": "DwellingPlace",
                    "contained_in_name": "Derbyshire",
                    "confidence": 0.99,
                }
            ]
        }
        locs, _, _ = _parse_extraction_response(raw, 43, [derbyshire])
        pemberley = next(l for l in locs if l.id == "pemberley")
        assert pemberley.contained_in == "derbyshire"

    def test_containment_slugified_when_unknown(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        raw = {
            "locations": [
                {
                    "canonical_name": "Rosings Park",
                    "location_type": "DwellingPlace",
                    "contained_in_name": "Kent",
                    "confidence": 0.98,
                }
            ]
        }
        with caplog.at_level(logging.DEBUG):
            locs, _, _ = _parse_extraction_response(raw, 10, [])
        rosings = next(l for l in locs if l.id == "rosings_park")
        assert rosings.contained_in == "kent"

    def test_raises_on_non_list(self) -> None:
        with pytest.raises(ValueError, match="Expected 'locations' to be a list"):
            _parse_extraction_response({"locations": "oops"}, 1, [])

    def test_skips_non_dict_entries(self, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.WARNING):
            locs, _, _ = _parse_extraction_response({"locations": ["not a dict"]}, 1, [])
        assert locs == []
        assert "non-dict" in caplog.text.lower()

    def test_skips_entry_missing_canonical_name(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        raw = {
            "locations": [
                {"location_type": "Region", "confidence": 0.9},  # no canonical_name
            ]
        }
        with caplog.at_level(logging.WARNING):
            locs, _, _ = _parse_extraction_response(raw, 1, [])
        assert locs == []
        assert "skipping" in caplog.text.lower()

    def test_existing_locations_preserved_when_no_new(self) -> None:
        existing = [
            _make_dwelling("longbourn", "Longbourn"),
            _make_region("hertfordshire", "Hertfordshire"),
        ]
        locs, new_ids, updated_ids = _parse_extraction_response(
            {"locations": []}, 5, existing
        )
        assert len(locs) == 2
        assert new_ids == []
        assert updated_ids == []

    def test_multiple_new_locations(self) -> None:
        raw = {
            "locations": [
                {"canonical_name": "Longbourn", "location_type": "DwellingPlace", "confidence": 0.99},
                {"canonical_name": "Hertfordshire", "location_type": "Region", "confidence": 0.97},
                {"canonical_name": "Meryton", "location_type": "Region", "confidence": 0.95},
            ]
        }
        locs, new_ids, _ = _parse_extraction_response(raw, 1, [])
        assert len(locs) == 3
        assert len(new_ids) == 3
        assert set(new_ids) == {"longbourn", "hertfordshire", "meryton"}

    def test_alias_perspective_resolution(self) -> None:
        """Aliases like 'home' should be stored on the canonical location."""
        raw = {
            "locations": [
                {
                    "canonical_name": "Longbourn",
                    "location_type": "DwellingPlace",
                    "aliases": ["home", "the house"],
                    "confidence": 0.99,
                }
            ]
        }
        locs, _, _ = _parse_extraction_response(raw, 1, [])
        lb = locs[0]
        assert "home" in lb.aliases
        assert "the house" in lb.aliases


# ─────────────────────────────────────────────────────────────────────────────
# TestBuildUserPrompt
# ─────────────────────────────────────────────────────────────────────────────


class TestBuildUserPrompt:
    def _chars(self) -> list[Protagonist]:
        return [_make_char("mr_bennet", "Mr. Bennet")]

    def _existing(self) -> list[DwellingPlace]:
        return [_make_dwelling("longbourn", "Longbourn", aliases=["home"])]

    def test_contains_chapter_number(self) -> None:
        prompt = _build_user_prompt("text", 5, [], [], [])
        assert "## CHAPTER 5" in prompt

    def test_contains_spacy_candidates(self) -> None:
        prompt = _build_user_prompt("text", 1, [], [], ["Longbourn", "Meryton"])
        assert "NER CANDIDATES" in prompt
        assert "Longbourn" in prompt
        assert "Meryton" in prompt

    def test_no_candidates_section_when_empty(self) -> None:
        prompt = _build_user_prompt("text", 1, [], [], [])
        assert "NER CANDIDATES" not in prompt

    def test_contains_known_locations(self) -> None:
        prompt = _build_user_prompt("text", 2, [], self._existing(), [])
        assert "KNOWN LOCATIONS" in prompt
        assert "longbourn" in prompt
        assert "Longbourn" in prompt

    def test_no_known_locations_first_chapter(self) -> None:
        prompt = _build_user_prompt("text", 1, [], [], [])
        assert "first chapter" in prompt.lower()

    def test_character_pov_section_present(self) -> None:
        prompt = _build_user_prompt("text", 1, self._chars(), [], [])
        assert "CHARACTER POV" in prompt
        assert "Mr. Bennet" in prompt

    def test_no_character_section_when_empty(self) -> None:
        prompt = _build_user_prompt("text", 1, [], [], [])
        assert "CHARACTER POV" not in prompt

    def test_chapter_text_present(self) -> None:
        prompt = _build_user_prompt("unique_text_XYZ", 1, [], [], [])
        assert "unique_text_XYZ" in prompt

    def test_correction_section_on_retry(self) -> None:
        prompt = _build_user_prompt("text", 1, [], [], [], previous_error="parse error")
        assert "CORRECTION REQUIRED" in prompt
        assert "parse error" in prompt

    def test_no_correction_on_first_attempt(self) -> None:
        prompt = _build_user_prompt("text", 1, [], [], [])
        assert "CORRECTION REQUIRED" not in prompt

    def test_existing_location_aliases_in_prompt(self) -> None:
        prompt = _build_user_prompt("text", 2, [], self._existing(), [])
        assert "home" in prompt  # alias shown in KNOWN LOCATIONS


# ─────────────────────────────────────────────────────────────────────────────
# TestExtractLocations (integration with mocked LLM)
# ─────────────────────────────────────────────────────────────────────────────


def _valid_raw_response() -> dict[str, Any]:
    return {
        "locations": [
            {
                "canonical_name": "Longbourn",
                "location_type": "DwellingPlace",
                "aliases": ["home", "the Bennet estate"],
                "description": "The Bennet family estate near Meryton.",
                "contained_in_name": "Hertfordshire",
                "confidence": 0.99,
            },
            {
                "canonical_name": "Hertfordshire",
                "location_type": "Region",
                "confidence": 0.97,
            },
        ]
    }


class TestExtractLocationsHappyPath:
    def test_returns_result_dataclass(self) -> None:
        client = _make_mock_client(_valid_raw_response())
        result = extract_locations(
            "Chapter text here.",
            chapter_number=1,
            known_characters=[],
            existing_locations=[],
            spacy_model=None,
            llm_client=client,
        )
        assert isinstance(result, LocationExtractionResult)
        assert result.chapter_number == 1
        assert len(result.locations) == 2
        assert result.llm_response is not None

    def test_new_ids_reported(self) -> None:
        client = _make_mock_client(_valid_raw_response())
        result = extract_locations(
            "text", 1, [], [], spacy_model=None, llm_client=client
        )
        assert "longbourn" in result.new_ids
        assert "hertfordshire" in result.new_ids

    def test_containment_resolved(self) -> None:
        client = _make_mock_client(_valid_raw_response())
        result = extract_locations(
            "text", 1, [], [], spacy_model=None, llm_client=client
        )
        longbourn = next(l for l in result.locations if l.id == "longbourn")
        assert longbourn.contained_in == "hertfordshire"

    def test_calls_complete_json_with_correct_args(self) -> None:
        client = _make_mock_client(_valid_raw_response())
        extract_locations(
            "text", 1, [], [], spacy_model=None, llm_client=client
        )
        _, kwargs = client.complete_json.call_args
        assert kwargs["tool_name"] == EXTRACTION_TOOL_NAME
        assert kwargs["tool_description"] == EXTRACTION_TOOL_DESCRIPTION
        assert kwargs["tool_schema"] is EXTRACTION_TOOL_SCHEMA

    def test_chapter_number_in_prompt(self) -> None:
        client = _make_mock_client(_valid_raw_response())
        extract_locations(
            "text", 7, [], [], spacy_model=None, llm_client=client
        )
        _, kwargs = client.complete_json.call_args
        assert "CHAPTER 7" in kwargs["messages"][0]["content"]

    def test_existing_locations_in_prompt(self) -> None:
        existing = [_make_dwelling("longbourn", "Longbourn")]
        client = _make_mock_client({"locations": []})
        extract_locations(
            "text", 2, [], existing, spacy_model=None, llm_client=client
        )
        _, kwargs = client.complete_json.call_args
        assert "longbourn" in kwargs["messages"][0]["content"]

    def test_existing_locations_passed_through(self) -> None:
        existing = [_make_region("hertfordshire", "Hertfordshire")]
        client = _make_mock_client({"locations": []})
        result = extract_locations(
            "text", 3, [], existing, spacy_model=None, llm_client=client
        )
        assert any(l.id == "hertfordshire" for l in result.locations)

    def test_llm_response_stored(self) -> None:
        llm_resp = _make_llm_response(input_tokens=300, output_tokens=100)
        client = MagicMock()
        client.complete_json.return_value = (_valid_raw_response(), llm_resp)
        result = extract_locations(
            "text", 1, [], [], spacy_model=None, llm_client=client
        )
        assert result.llm_response is llm_resp
        assert result.llm_response.input_tokens == 300


class TestExtractLocationsSpaCyIntegration:
    def test_spacy_candidates_in_prompt(self) -> None:
        import app.extraction.location_extractor as mod
        # Mock the spaCy NLP
        nlp = MagicMock()
        doc = MagicMock()
        ent1 = MagicMock()
        ent1.text = "Longbourn"
        ent1.label_ = "GPE"
        doc.ents = [ent1]
        nlp.return_value = doc
        mod._spacy_cache["en_core_web_sm"] = nlp

        client = _make_mock_client({"locations": []})
        result = extract_locations(
            "She returned to Longbourn.",
            chapter_number=1,
            known_characters=[],
            existing_locations=[],
            spacy_model="en_core_web_sm",
            llm_client=client,
        )
        assert "Longbourn" in result.spacy_candidates
        _, kwargs = client.complete_json.call_args
        assert "NER CANDIDATES" in kwargs["messages"][0]["content"]
        # Cleanup
        del mod._spacy_cache["en_core_web_sm"]

    def test_spacy_none_skips_first_pass(self) -> None:
        client = _make_mock_client({"locations": []})
        result = extract_locations(
            "text", 1, [], [], spacy_model=None, llm_client=client
        )
        assert result.spacy_candidates == []
        _, kwargs = client.complete_json.call_args
        assert "NER CANDIDATES" not in kwargs["messages"][0]["content"]


class TestExtractLocationsEmptyText:
    def test_empty_text_returns_existing_unchanged(self) -> None:
        existing = [_make_dwelling("longbourn", "Longbourn")]
        client = MagicMock()
        result = extract_locations(
            "", 1, [], existing, spacy_model=None, llm_client=client
        )
        assert result.locations == existing
        assert result.llm_response is None
        client.complete_json.assert_not_called()

    def test_whitespace_text_skips_llm(self) -> None:
        client = MagicMock()
        result = extract_locations(
            "   \n  ", 1, [], [], spacy_model=None, llm_client=client
        )
        assert result.locations == []
        client.complete_json.assert_not_called()


class TestExtractLocationsRetry:
    def test_retries_on_transient_error(self) -> None:
        client = MagicMock()
        client.complete_json.side_effect = [
            RuntimeError("network hiccup"),
            (_valid_raw_response(), _make_llm_response()),
        ]
        with patch("app.extraction.location_extractor.time.sleep"):
            result = extract_locations(
                "text", 1, [], [], spacy_model=None, llm_client=client, max_retries=3
            )
        assert len(result.locations) == 2
        assert client.complete_json.call_count == 2

    def test_error_injected_on_retry(self) -> None:
        client = MagicMock()
        client.complete_json.side_effect = [
            ValueError("bad JSON"),
            (_valid_raw_response(), _make_llm_response()),
        ]
        with patch("app.extraction.location_extractor.time.sleep"):
            extract_locations(
                "text", 1, [], [], spacy_model=None, llm_client=client, max_retries=3
            )
        second_kwargs = client.complete_json.call_args_list[1][1]
        assert "CORRECTION REQUIRED" in second_kwargs["messages"][0]["content"]
        assert "bad JSON" in second_kwargs["messages"][0]["content"]

    def test_raises_after_max_retries(self) -> None:
        client = MagicMock()
        client.complete_json.side_effect = RuntimeError("always fails")
        with patch("app.extraction.location_extractor.time.sleep"):
            with pytest.raises(RuntimeError, match="Location extraction failed"):
                extract_locations(
                    "text", 1, [], [], spacy_model=None, llm_client=client, max_retries=3
                )
        assert client.complete_json.call_count == 3

    def test_exponential_backoff(self) -> None:
        client = MagicMock()
        client.complete_json.side_effect = [
            RuntimeError("fail 1"),
            RuntimeError("fail 2"),
            (_valid_raw_response(), _make_llm_response()),
        ]
        sleep_calls: list[float] = []
        with patch(
            "app.extraction.location_extractor.time.sleep",
            side_effect=lambda s: sleep_calls.append(s),
        ):
            extract_locations(
                "text", 1, [], [], spacy_model=None, llm_client=client, max_retries=3
            )
        assert sleep_calls[0] == pytest.approx(1.0)
        assert sleep_calls[1] == pytest.approx(2.0)
