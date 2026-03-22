"""
Tests for the character extraction module.

All LLM calls are mocked — no real API calls are made.  Tests cover:

  - LLMClient provider selection and factory
  - Prompt construction (known character list, disambiguation instructions)
  - Response parsing and Pydantic model construction
  - Alias merging for existing characters
  - Retry behaviour on transient errors
  - Coreference merge-plan parsing
  - apply_merges() correctness (alias union, type promotion, field merging)
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.extraction.character_extractor import (
    CharacterExtractionResult,
    _build_user_prompt,
    _parse_extraction_response,
    _slugify_for_id,
    extract_characters,
)
from app.extraction.coreference import (
    CoreferenceResult,
    MergeGroup,
    _build_character_manifest,
    _parse_coreference_response,
    apply_merges,
    resolve_coreferences,
)
from app.extraction.llm_client import LLMResponse, get_llm_client
from app.models.entities import Antagonist, Protagonist, SupportingCharacter
from app.models.enums import CharacterType

# ---------------------------------------------------------------------------
# Test fixtures
# ---------------------------------------------------------------------------

_CHAPTER_1_TEXT = """\
It is a truth universally acknowledged, that a single man in possession of a
good fortune, must be in want of a wife.

"My dear Mr. Bennet," said his lady to him one day, "have you heard that
Netherfield Park is let at last?"

Mr. Bennet replied that he had not.

"Bingley."

"Is he married or single?"

"Oh! single, my dear, to be sure! A single man of large fortune."
"""


def _make_llm_response(content: dict | str, **kwargs: Any) -> LLMResponse:
    """Helper to build a mock LLMResponse."""
    if isinstance(content, dict):
        content_str = json.dumps(content)
    else:
        content_str = content
    return LLMResponse(
        content=content_str,
        input_tokens=kwargs.get("input_tokens", 800),
        output_tokens=kwargs.get("output_tokens", 250),
        model=kwargs.get("model", "claude-sonnet-4-20250514"),
        elapsed_ms=kwargs.get("elapsed_ms", 1200.0),
        provider=kwargs.get("provider", "anthropic"),
    )


def _make_protagonist(
    id_: str = "elizabeth_bennet",
    name: str = "Elizabeth Bennet",
    aliases: list[str] | None = None,
    chapter: int = 1,
) -> Protagonist:
    return Protagonist(
        id=id_,
        canonical_name=name,
        aliases=aliases or ["Lizzy", "Miss Bennet"],
        character_type=CharacterType.PROTAGONIST,
        confidence=0.99,
        first_appearance_chapter=chapter,
    )


def _make_supporting(
    id_: str,
    name: str,
    aliases: list[str] | None = None,
    chapter: int = 1,
) -> SupportingCharacter:
    return SupportingCharacter(
        id=id_,
        canonical_name=name,
        aliases=aliases or [],
        character_type=CharacterType.SUPPORTING,
        confidence=0.95,
        first_appearance_chapter=chapter,
    )


# ---------------------------------------------------------------------------
# LLM Client factory tests
# ---------------------------------------------------------------------------


class TestGetLLMClient:
    def test_returns_anthropic_by_default(self) -> None:
        from app.extraction.llm_client import AnthropicLLMClient

        with patch("app.extraction.llm_client.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                llm_provider="anthropic",
                anthropic_api_key="sk-test",
                extraction_model="claude-sonnet-4-20250514",
            )
            # Patch the Anthropic constructor inside the llm_client module scope
            with patch("app.extraction.llm_client.AnthropicLLMClient") as MockCls:
                MockCls.return_value.provider_name = "anthropic"
                MockCls.return_value.model_id = "claude-sonnet-4-20250514"
                client = get_llm_client()
                MockCls.assert_called_once_with(
                    api_key="sk-test", model="claude-sonnet-4-20250514"
                )

    def test_returns_gemini_when_provider_is_gemini(self) -> None:
        from app.extraction.llm_client import GeminiLLMClient

        with patch("app.extraction.llm_client.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                llm_provider="gemini",
                google_api_key="AIza-test",
                gemini_model="gemini-3-flash-preview",
            )
            with patch("app.extraction.llm_client.GeminiLLMClient") as MockCls:
                MockCls.return_value.provider_name = "gemini"
                MockCls.return_value.model_id = "gemini-3-flash-preview"
                client = get_llm_client("gemini")
                MockCls.assert_called_once_with(
                    api_key="AIza-test", model="gemini-3-flash-preview"
                )

    def test_explicit_provider_overrides_settings(self) -> None:
        from app.extraction.llm_client import AnthropicLLMClient

        with patch("app.extraction.llm_client.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                llm_provider="gemini",  # settings say gemini
                anthropic_api_key="sk-test",
                extraction_model="claude-sonnet-4-20250514",
            )
            with patch("app.extraction.llm_client.AnthropicLLMClient") as MockCls:
                # Explicit argument wins over settings
                get_llm_client("anthropic")
                MockCls.assert_called_once()

    def test_unknown_provider_raises(self) -> None:
        with patch("app.extraction.llm_client.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                llm_provider="openai",
                anthropic_api_key="sk-test",
            )
            with pytest.raises(ValueError, match="Unknown LLM provider"):
                get_llm_client()

    def test_gemini_without_api_key_raises(self) -> None:
        with patch("app.extraction.llm_client.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                llm_provider="gemini",
                google_api_key=None,
            )
            with pytest.raises(RuntimeError, match="GOOGLE_API_KEY"):
                get_llm_client()


# ---------------------------------------------------------------------------
# Prompt construction tests
# ---------------------------------------------------------------------------


class TestBuildUserPrompt:
    def test_includes_chapter_number(self) -> None:
        prompt = _build_user_prompt(_CHAPTER_1_TEXT, 1, [])
        assert "CHAPTER 1" in prompt

    def test_includes_chapter_text(self) -> None:
        prompt = _build_user_prompt(_CHAPTER_1_TEXT, 1, [])
        assert "Netherfield Park is let at last" in prompt

    def test_no_known_characters_shows_first_chapter_note(self) -> None:
        prompt = _build_user_prompt(_CHAPTER_1_TEXT, 1, [])
        assert "first chapter" in prompt.lower() or "no characters" in prompt.lower()

    def test_known_characters_appear_in_prompt(self) -> None:
        known = [_make_protagonist()]
        prompt = _build_user_prompt(_CHAPTER_1_TEXT, 2, known)
        assert "elizabeth_bennet" in prompt
        assert "Elizabeth Bennet" in prompt

    def test_known_character_aliases_appear(self) -> None:
        known = [_make_protagonist(aliases=["Lizzy", "Miss Bennet", "Eliza"])]
        prompt = _build_user_prompt(_CHAPTER_1_TEXT, 2, known)
        assert "Lizzy" in prompt
        assert "Miss Bennet" in prompt

    def test_previous_error_included_on_retry(self) -> None:
        prompt = _build_user_prompt(
            _CHAPTER_1_TEXT, 1, [], previous_error="'character_type' field missing"
        )
        assert "character_type" in prompt
        assert "CORRECTION" in prompt.upper() or "fix" in prompt.lower()

    def test_no_error_section_on_first_attempt(self) -> None:
        prompt = _build_user_prompt(_CHAPTER_1_TEXT, 1, [], previous_error=None)
        assert "CORRECTION" not in prompt.upper()

    def test_multiple_known_characters(self) -> None:
        known = [
            _make_protagonist(),
            _make_supporting("mr_bennet", "Mr. Bennet", aliases=["Bennet"]),
        ]
        prompt = _build_user_prompt(_CHAPTER_1_TEXT, 2, known)
        assert "elizabeth_bennet" in prompt
        assert "mr_bennet" in prompt


# ---------------------------------------------------------------------------
# Slug generation
# ---------------------------------------------------------------------------


class TestSlugifyForId:
    def test_simple_name(self) -> None:
        assert _slugify_for_id("Elizabeth Bennet") == "elizabeth_bennet"

    def test_honorific_stripped_by_slugify(self) -> None:
        # slugify lowercases and replaces non-alnum with underscores
        result = _slugify_for_id("Mr. Darcy")
        assert result == "mr_darcy"

    def test_empty_name_returns_fallback(self) -> None:
        assert _slugify_for_id("") == "unknown_character"

    def test_special_chars_removed(self) -> None:
        result = _slugify_for_id("O'Brien")
        assert " " not in result
        assert result.islower()


# ---------------------------------------------------------------------------
# Response parsing tests
# ---------------------------------------------------------------------------


class TestParseExtractionResponse:
    def test_parses_new_protagonist(self) -> None:
        raw = {
            "characters": [
                {
                    "canonical_name": "Elizabeth Bennet",
                    "aliases": ["Lizzy", "Miss Bennet"],
                    "character_type": "Protagonist",
                    "description": "The witty second Bennet daughter.",
                    "gender": "female",
                    "social_class": "gentry",
                    "confidence": 0.99,
                    "matched_existing_id": None,
                }
            ]
        }
        characters, new_ids, updated_ids = _parse_extraction_response(raw, 1, [])
        assert len(characters) == 1
        assert isinstance(characters[0], Protagonist)
        assert characters[0].canonical_name == "Elizabeth Bennet"
        assert "Lizzy" in characters[0].aliases
        assert "elizabeth_bennet" in new_ids
        assert not updated_ids

    def test_parses_antagonist(self) -> None:
        raw = {
            "characters": [
                {
                    "canonical_name": "George Wickham",
                    "aliases": ["Wickham"],
                    "character_type": "Antagonist",
                    "confidence": 0.92,
                    "matched_existing_id": None,
                }
            ]
        }
        characters, new_ids, _ = _parse_extraction_response(raw, 1, [])
        assert isinstance(characters[0], Antagonist)

    def test_parses_supporting_character(self) -> None:
        raw = {
            "characters": [
                {
                    "canonical_name": "Mr. Bennet",
                    "aliases": ["Bennet"],
                    "character_type": "SupportingCharacter",
                    "confidence": 0.97,
                    "matched_existing_id": None,
                }
            ]
        }
        characters, new_ids, _ = _parse_extraction_response(raw, 1, [])
        assert isinstance(characters[0], SupportingCharacter)

    def test_merges_aliases_for_existing_character(self) -> None:
        existing = _make_protagonist(aliases=["Lizzy"])
        raw = {
            "characters": [
                {
                    "canonical_name": "Elizabeth Bennet",
                    "aliases": ["Miss Elizabeth Bennet", "Eliza"],
                    "character_type": "Protagonist",
                    "confidence": 0.99,
                    "matched_existing_id": "elizabeth_bennet",
                }
            ]
        }
        characters, new_ids, updated_ids = _parse_extraction_response(raw, 3, [existing])
        # Should update, not create new
        elizabeth = next(ch for ch in characters if ch.id == "elizabeth_bennet")
        assert "Lizzy" in elizabeth.aliases  # original alias preserved
        assert "Eliza" in elizabeth.aliases  # new alias added
        assert "elizabeth_bennet" in updated_ids
        assert "elizabeth_bennet" not in new_ids

    def test_known_characters_always_present_in_output(self) -> None:
        existing = _make_protagonist()
        raw = {"characters": []}  # LLM found no NEW characters
        characters, _, _ = _parse_extraction_response(raw, 5, [existing])
        assert any(ch.id == "elizabeth_bennet" for ch in characters)

    def test_skips_entry_without_canonical_name(self) -> None:
        raw = {
            "characters": [
                {"aliases": ["Lizzy"], "character_type": "Protagonist", "confidence": 0.9}
            ]
        }
        characters, new_ids, _ = _parse_extraction_response(raw, 1, [])
        assert len(characters) == 0

    def test_invalid_characters_field_raises(self) -> None:
        with pytest.raises(ValueError, match="list"):
            _parse_extraction_response({"characters": "not a list"}, 1, [])

    def test_first_appearance_chapter_set_correctly(self) -> None:
        raw = {
            "characters": [
                {
                    "canonical_name": "Jane Bennet",
                    "aliases": ["Miss Bennet", "Jane"],
                    "character_type": "SupportingCharacter",
                    "confidence": 0.96,
                    "matched_existing_id": None,
                }
            ]
        }
        characters, _, _ = _parse_extraction_response(raw, 4, [])
        assert characters[0].first_appearance_chapter == 4

    def test_mentioned_in_set_to_current_chapter(self) -> None:
        raw = {
            "characters": [
                {
                    "canonical_name": "Charlotte Lucas",
                    "aliases": [],
                    "character_type": "SupportingCharacter",
                    "confidence": 0.9,
                    "matched_existing_id": None,
                }
            ]
        }
        characters, _, _ = _parse_extraction_response(raw, 6, [])
        assert "ch_06" in characters[0].mentioned_in

    def test_confidence_clamped_to_0_1(self) -> None:
        raw = {
            "characters": [
                {
                    "canonical_name": "Mystery Person",
                    "aliases": [],
                    "character_type": "SupportingCharacter",
                    "confidence": 1.5,  # out of range
                    "matched_existing_id": None,
                }
            ]
        }
        characters, _, _ = _parse_extraction_response(raw, 1, [])
        assert characters[0].confidence == 1.0


# ---------------------------------------------------------------------------
# extract_characters integration (mocked LLM)
# ---------------------------------------------------------------------------


class TestExtractCharacters:
    def _make_mock_client(self, response_data: dict[str, Any]) -> MagicMock:
        """Return a mock LLMClient whose complete_json returns response_data."""
        mock = MagicMock()
        mock.complete_json.return_value = (
            response_data,
            _make_llm_response(response_data),
        )
        return mock

    def test_returns_extraction_result(self) -> None:
        mock_client = self._make_mock_client(
            {
                "characters": [
                    {
                        "canonical_name": "Elizabeth Bennet",
                        "aliases": ["Lizzy"],
                        "character_type": "Protagonist",
                        "confidence": 0.99,
                        "matched_existing_id": None,
                    }
                ]
            }
        )
        result = extract_characters(_CHAPTER_1_TEXT, 1, [], llm_client=mock_client)
        assert isinstance(result, CharacterExtractionResult)
        assert result.chapter_number == 1
        assert any(ch.id == "elizabeth_bennet" for ch in result.characters)

    def test_llm_called_once_on_success(self) -> None:
        mock_client = self._make_mock_client({"characters": []})
        extract_characters(_CHAPTER_1_TEXT, 1, [], llm_client=mock_client)
        assert mock_client.complete_json.call_count == 1

    def test_prompt_contains_chapter_number(self) -> None:
        mock_client = self._make_mock_client({"characters": []})
        extract_characters(_CHAPTER_1_TEXT, 7, [], llm_client=mock_client)
        _, kwargs = mock_client.complete_json.call_args
        messages: list[dict] = kwargs.get("messages") or mock_client.complete_json.call_args[0][1]
        user_content = messages[0]["content"]
        assert "7" in user_content

    def test_known_characters_passed_to_prompt(self) -> None:
        known = [_make_protagonist()]
        mock_client = self._make_mock_client({"characters": []})
        extract_characters(_CHAPTER_1_TEXT, 2, known, llm_client=mock_client)
        _, kwargs = mock_client.complete_json.call_args
        messages = kwargs.get("messages") or mock_client.complete_json.call_args[0][1]
        user_content = messages[0]["content"]
        assert "elizabeth_bennet" in user_content

    def test_empty_chapter_text_returns_unchanged_list(self) -> None:
        known = [_make_protagonist()]
        mock_client = self._make_mock_client({"characters": []})
        result = extract_characters("", 1, known, llm_client=mock_client)
        assert result.characters == known
        mock_client.complete_json.assert_not_called()

    def test_retries_on_transient_error(self) -> None:
        mock_client = MagicMock()
        # First two calls raise, third succeeds
        mock_client.complete_json.side_effect = [
            RuntimeError("connection timeout"),
            RuntimeError("rate limit"),
            ({"characters": []}, _make_llm_response({"characters": []})),
        ]
        with patch("app.extraction.character_extractor.time.sleep"):
            result = extract_characters(
                _CHAPTER_1_TEXT, 1, [], llm_client=mock_client, max_retries=3
            )
        assert mock_client.complete_json.call_count == 3

    def test_raises_after_max_retries(self) -> None:
        mock_client = MagicMock()
        mock_client.complete_json.side_effect = RuntimeError("always fails")
        with patch("app.extraction.character_extractor.time.sleep"):
            with pytest.raises(RuntimeError, match="failed after 3 attempts"):
                extract_characters(
                    _CHAPTER_1_TEXT, 1, [], llm_client=mock_client, max_retries=3
                )
        assert mock_client.complete_json.call_count == 3

    def test_retry_includes_previous_error_in_prompt(self) -> None:
        """On the retry attempt, the previous error is fed back to the model."""
        call_args_list: list[list] = []

        def side_effect(*args: Any, **kwargs: Any) -> Any:
            call_args_list.append(list(kwargs.get("messages", args[1] if args else [])))
            if len(call_args_list) == 1:
                raise ValueError("'character_type' field missing from entry 0")
            return ({"characters": []}, _make_llm_response({"characters": []}))

        mock_client = MagicMock()
        mock_client.complete_json.side_effect = side_effect
        with patch("app.extraction.character_extractor.time.sleep"):
            extract_characters(_CHAPTER_1_TEXT, 1, [], llm_client=mock_client, max_retries=2)

        # Second call's user message should contain the error
        second_messages = call_args_list[1]
        second_user_content = second_messages[0]["content"]
        assert "character_type" in second_user_content

    def test_new_and_updated_ids_reported(self) -> None:
        existing = _make_protagonist()
        mock_client = self._make_mock_client(
            {
                "characters": [
                    {
                        "canonical_name": "Elizabeth Bennet",
                        "aliases": ["New Alias"],
                        "character_type": "Protagonist",
                        "confidence": 0.99,
                        "matched_existing_id": "elizabeth_bennet",
                    },
                    {
                        "canonical_name": "Mr. Bennet",
                        "aliases": [],
                        "character_type": "SupportingCharacter",
                        "confidence": 0.95,
                        "matched_existing_id": None,
                    },
                ]
            }
        )
        result = extract_characters(_CHAPTER_1_TEXT, 2, [existing], llm_client=mock_client)
        assert "mr_bennet" in result.new_ids
        assert "elizabeth_bennet" in result.updated_ids

    def test_llm_response_metadata_captured(self) -> None:
        mock_client = self._make_mock_client({"characters": []})
        result = extract_characters(_CHAPTER_1_TEXT, 1, [], llm_client=mock_client)
        assert result.llm_response is not None
        assert result.llm_response.input_tokens == 800
        assert result.llm_response.elapsed_ms == 1200.0


# ---------------------------------------------------------------------------
# Coreference: character manifest
# ---------------------------------------------------------------------------


class TestBuildCharacterManifest:
    def test_contains_all_character_ids(self) -> None:
        chars = [
            _make_protagonist(),
            _make_supporting("mr_bennet", "Mr. Bennet", aliases=["Bennet"]),
        ]
        manifest = _build_character_manifest(chars)
        assert "elizabeth_bennet" in manifest
        assert "mr_bennet" in manifest

    def test_contains_aliases(self) -> None:
        chars = [_make_protagonist(aliases=["Lizzy", "Miss Bennet", "Eliza"])]
        manifest = _build_character_manifest(chars)
        assert "Lizzy" in manifest
        assert "Miss Bennet" in manifest


# ---------------------------------------------------------------------------
# Coreference: response parsing
# ---------------------------------------------------------------------------


class TestParseCoreferenceResponse:
    def _make_chars(self) -> list[SupportingCharacter]:
        return [
            _make_supporting("jane_bennet", "Jane Bennet", aliases=["Jane", "Miss Bennet"]),
            _make_supporting("miss_bennet_alias", "Miss Bennet", aliases=["Miss Bennet"]),
            _make_supporting("mrs_bingley", "Mrs. Bingley", aliases=["Jane Bingley"]),
        ]

    def test_parses_valid_merge_group(self) -> None:
        chars = self._make_chars()
        raw = {
            "merge_groups": [
                {
                    "primary_id": "jane_bennet",
                    "duplicate_ids": ["miss_bennet_alias", "mrs_bingley"],
                    "canonical_name": "Jane Bennet",
                    "unified_aliases": ["Jane", "Miss Bennet", "Mrs. Bingley", "Jane Bingley"],
                    "title_change_notes": ["Miss Bennet became Mrs. Bingley after marriage"],
                }
            ]
        }
        groups = _parse_coreference_response(raw, chars)
        assert len(groups) == 1
        assert groups[0].primary_id == "jane_bennet"
        assert "miss_bennet_alias" in groups[0].duplicate_ids
        assert "Mrs. Bingley" in groups[0].unified_aliases

    def test_skips_group_with_unknown_primary_id(self) -> None:
        chars = self._make_chars()
        raw = {
            "merge_groups": [
                {
                    "primary_id": "nonexistent_id",
                    "duplicate_ids": ["jane_bennet"],
                    "canonical_name": "Jane Bennet",
                    "unified_aliases": [],
                }
            ]
        }
        groups = _parse_coreference_response(raw, chars)
        assert len(groups) == 0

    def test_skips_unknown_duplicate_ids(self) -> None:
        chars = self._make_chars()
        raw = {
            "merge_groups": [
                {
                    "primary_id": "jane_bennet",
                    "duplicate_ids": ["ghost_id", "miss_bennet_alias"],
                    "canonical_name": "Jane Bennet",
                    "unified_aliases": ["Jane"],
                }
            ]
        }
        groups = _parse_coreference_response(raw, chars)
        assert len(groups) == 1
        # ghost_id removed; miss_bennet_alias kept
        assert "ghost_id" not in groups[0].duplicate_ids
        assert "miss_bennet_alias" in groups[0].duplicate_ids

    def test_skips_group_where_no_valid_duplicates(self) -> None:
        chars = self._make_chars()
        raw = {
            "merge_groups": [
                {
                    "primary_id": "jane_bennet",
                    "duplicate_ids": ["no_such_id_1", "no_such_id_2"],
                    "canonical_name": "Jane Bennet",
                    "unified_aliases": [],
                }
            ]
        }
        groups = _parse_coreference_response(raw, chars)
        assert len(groups) == 0

    def test_empty_merge_groups(self) -> None:
        chars = self._make_chars()
        raw = {"merge_groups": []}
        groups = _parse_coreference_response(raw, chars)
        assert groups == []

    def test_primary_id_not_included_in_duplicates(self) -> None:
        chars = self._make_chars()
        raw = {
            "merge_groups": [
                {
                    "primary_id": "jane_bennet",
                    # LLM mistakenly includes the primary in duplicates
                    "duplicate_ids": ["jane_bennet", "miss_bennet_alias"],
                    "canonical_name": "Jane Bennet",
                    "unified_aliases": ["Jane"],
                }
            ]
        }
        groups = _parse_coreference_response(raw, chars)
        assert "jane_bennet" not in groups[0].duplicate_ids


# ---------------------------------------------------------------------------
# apply_merges tests
# ---------------------------------------------------------------------------


class TestApplyMerges:
    def _make_merge_result(
        self,
        primary_id: str,
        dup_ids: list[str],
        canonical_name: str,
        unified_aliases: list[str],
        title_notes: list[str] | None = None,
    ) -> CoreferenceResult:
        return CoreferenceResult(
            merge_groups=[
                MergeGroup(
                    primary_id=primary_id,
                    duplicate_ids=dup_ids,
                    canonical_name=canonical_name,
                    unified_aliases=unified_aliases,
                    title_change_notes=title_notes or [],
                )
            ]
        )

    def test_duplicates_removed_from_output(self) -> None:
        chars = [
            _make_supporting("jane_bennet", "Jane Bennet", aliases=["Jane"]),
            _make_supporting("miss_bennet", "Miss Bennet", aliases=["Miss Bennet"]),
        ]
        result = self._make_merge_result(
            "jane_bennet", ["miss_bennet"], "Jane Bennet",
            ["Jane", "Miss Bennet"]
        )
        merged = apply_merges(chars, result)
        ids = [ch.id for ch in merged]
        assert "jane_bennet" in ids
        assert "miss_bennet" not in ids

    def test_aliases_unified_after_merge(self) -> None:
        chars = [
            _make_supporting("jane_bennet", "Jane Bennet", aliases=["Jane"]),
            _make_supporting("miss_bennet", "Miss Bennet", aliases=["Miss Bennet"]),
        ]
        result = self._make_merge_result(
            "jane_bennet", ["miss_bennet"], "Jane Bennet",
            ["Jane", "Miss Bennet", "Mrs. Bingley"]
        )
        merged = apply_merges(chars, result)
        jane = next(ch for ch in merged if ch.id == "jane_bennet")
        assert "Jane" in jane.aliases
        assert "Miss Bennet" in jane.aliases
        assert "Mrs. Bingley" in jane.aliases

    def test_canonical_name_updated(self) -> None:
        chars = [
            _make_supporting("miss_bennet", "Miss Bennet", aliases=[]),
            _make_supporting("jane_bennet_alt", "Jane", aliases=["Jane Bennet"]),
        ]
        result = self._make_merge_result(
            "miss_bennet", ["jane_bennet_alt"], "Jane Bennet",
            ["Miss Bennet", "Jane", "Jane Bennet"]
        )
        merged = apply_merges(chars, result)
        primary = next(ch for ch in merged if ch.id == "miss_bennet")
        assert primary.canonical_name == "Jane Bennet"

    def test_type_promotion_protagonist_wins(self) -> None:
        # Duplicate is a Protagonist; primary is SupportingCharacter
        primary = _make_supporting("jane_bennet", "Jane Bennet")
        duplicate = _make_protagonist("jane_protagonist", "Jane B.")
        result = self._make_merge_result(
            "jane_bennet", ["jane_protagonist"], "Jane Bennet", []
        )
        merged = apply_merges([primary, duplicate], result)
        jane = next(ch for ch in merged if ch.id == "jane_bennet")
        assert isinstance(jane, Protagonist)

    def test_first_appearance_chapter_is_minimum(self) -> None:
        chars = [
            _make_supporting("jane_bennet", "Jane Bennet", chapter=3),
            _make_supporting("miss_bennet", "Miss Bennet", chapter=1),
        ]
        result = self._make_merge_result(
            "jane_bennet", ["miss_bennet"], "Jane Bennet", []
        )
        merged = apply_merges(chars, result)
        jane = next(ch for ch in merged if ch.id == "jane_bennet")
        assert jane.first_appearance_chapter == 1

    def test_description_longest_wins(self) -> None:
        chars = [
            SupportingCharacter(
                id="jane_bennet", canonical_name="Jane Bennet", aliases=[],
                confidence=0.9, character_type=CharacterType.SUPPORTING,
                description="Jane.",
            ),
            SupportingCharacter(
                id="miss_bennet", canonical_name="Miss Bennet", aliases=[],
                confidence=0.9, character_type=CharacterType.SUPPORTING,
                description="Jane Bennet, the eldest Bennet daughter, known for her gentle disposition.",
            ),
        ]
        result = self._make_merge_result(
            "jane_bennet", ["miss_bennet"], "Jane Bennet", []
        )
        merged = apply_merges(chars, result)
        jane = next(ch for ch in merged if ch.id == "jane_bennet")
        assert "eldest" in jane.description  # longer description won

    def test_no_merges_returns_input_unchanged(self) -> None:
        chars = [_make_protagonist(), _make_supporting("mr_bennet", "Mr. Bennet")]
        result = CoreferenceResult(merge_groups=[])
        merged = apply_merges(chars, result)
        assert len(merged) == 2

    def test_unaffected_characters_preserved(self) -> None:
        chars = [
            _make_supporting("jane_bennet", "Jane Bennet", aliases=["Jane"]),
            _make_supporting("miss_bennet", "Miss Bennet", aliases=[]),
            _make_protagonist(),  # not in any merge group
        ]
        result = self._make_merge_result(
            "jane_bennet", ["miss_bennet"], "Jane Bennet", []
        )
        merged = apply_merges(chars, result)
        assert any(ch.id == "elizabeth_bennet" for ch in merged)

    def test_confidence_maximum_preserved(self) -> None:
        chars = [
            SupportingCharacter(
                id="a", canonical_name="Jane Bennet", aliases=[],
                character_type=CharacterType.SUPPORTING, confidence=0.7
            ),
            SupportingCharacter(
                id="b", canonical_name="Miss Bennet", aliases=[],
                character_type=CharacterType.SUPPORTING, confidence=0.95
            ),
        ]
        result = self._make_merge_result("a", ["b"], "Jane Bennet", [])
        merged = apply_merges(chars, result)
        assert merged[0].confidence == 0.95


# ---------------------------------------------------------------------------
# resolve_coreferences integration (mocked LLM)
# ---------------------------------------------------------------------------


class TestResolveCoreferences:
    def _make_mock_client(self, response_data: dict[str, Any]) -> MagicMock:
        mock = MagicMock()
        mock.complete_json.return_value = (
            response_data,
            _make_llm_response(response_data),
        )
        return mock

    def test_returns_coreference_result(self) -> None:
        chars = [
            _make_supporting("jane_bennet", "Jane Bennet"),
            _make_supporting("miss_bennet", "Miss Bennet"),
        ]
        mock_client = self._make_mock_client(
            {
                "merge_groups": [
                    {
                        "primary_id": "jane_bennet",
                        "duplicate_ids": ["miss_bennet"],
                        "canonical_name": "Jane Bennet",
                        "unified_aliases": ["Jane", "Miss Bennet"],
                    }
                ]
            }
        )
        result = resolve_coreferences(chars, llm_client=mock_client)
        assert isinstance(result, CoreferenceResult)
        assert len(result.merge_groups) == 1

    def test_skips_call_for_single_character(self) -> None:
        chars = [_make_protagonist()]
        mock_client = self._make_mock_client({"merge_groups": []})
        result = resolve_coreferences(chars, llm_client=mock_client)
        mock_client.complete_json.assert_not_called()
        assert result.merge_groups == []

    def test_retries_on_transient_error(self) -> None:
        chars = [
            _make_supporting("jane_bennet", "Jane Bennet"),
            _make_supporting("miss_bennet", "Miss Bennet"),
        ]
        mock_client = MagicMock()
        mock_client.complete_json.side_effect = [
            RuntimeError("timeout"),
            ({"merge_groups": []}, _make_llm_response({"merge_groups": []})),
        ]
        with patch("app.extraction.coreference.time.sleep"):
            result = resolve_coreferences(chars, llm_client=mock_client, max_retries=3)
        assert mock_client.complete_json.call_count == 2
        assert result.merge_groups == []

    def test_raises_after_max_retries(self) -> None:
        chars = [
            _make_supporting("a", "A"), _make_supporting("b", "B")
        ]
        mock_client = MagicMock()
        mock_client.complete_json.side_effect = RuntimeError("always fails")
        with patch("app.extraction.coreference.time.sleep"):
            with pytest.raises(RuntimeError, match="failed after"):
                resolve_coreferences(chars, llm_client=mock_client, max_retries=3)

    def test_llm_metadata_captured(self) -> None:
        chars = [
            _make_supporting("a", "Alice"),
            _make_supporting("b", "Bob"),
        ]
        mock_client = self._make_mock_client({"merge_groups": []})
        result = resolve_coreferences(chars, llm_client=mock_client)
        assert result.llm_response is not None
        assert result.llm_response.provider == "anthropic"
