"""
Tests for app.extraction.relationship_extractor.

All LLM calls are mocked — fully offline suite.

Coverage:
  - _build_name_to_id
  - _sanitize_rel_id
  - _resolve_participant
  - _build_relationship for all 6 types
  - _is_duplicate / _find_existing_match
  - _apply_chapter_update / _add_chapter_mention
  - _parse_extraction_response (deduplication, evolution, updates, skips)
  - _build_user_prompt (sections present / absent)
  - extract_relationships (happy path, empty text, retry, fatal error, metadata)
"""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from app.extraction.relationship_extractor import (
    EXTRACTION_TOOL_DESCRIPTION,
    EXTRACTION_TOOL_NAME,
    EXTRACTION_TOOL_SCHEMA,
    RelationshipExtractionResult,
    _add_chapter_mention,
    _apply_chapter_update,
    _build_name_to_id,
    _build_relationship,
    _build_user_prompt,
    _find_existing_match,
    _is_duplicate,
    _parse_extraction_response,
    _resolve_participant,
    _sanitize_rel_id,
    extract_relationships,
)
from app.extraction.llm_client import LLMResponse
from app.models.entities import Protagonist, SupportingCharacter
from app.models.events import ActionEvent, DialogueEvent
from app.models.relationships import (
    EmploymentRelationship,
    FamilialRelationship,
    FriendshipRelationship,
    RivalryRelationship,
    RomanticRelationship,
    SocialAcquaintance,
)
from app.models.enums import RelationshipSentiment, RomanticStatus


# ─────────────────────────────────────────────────────────────────────────────
# Shared helpers
# ─────────────────────────────────────────────────────────────────────────────


def _make_char(char_id: str, name: str, aliases: list[str] | None = None) -> Protagonist:
    return Protagonist(
        id=char_id,
        canonical_name=name,
        aliases=aliases or [],
        first_appearance_chapter=1,
        confidence=0.9,
    )


def _make_event(ev_id: str, chapter: int = 1) -> ActionEvent:
    return ActionEvent(
        id=ev_id,
        description="An event.",
        participants=["p1"],
        story_time_order=10,
        discourse_order=10,
        chapter=chapter,
    )


def _make_social(rel_id: str, p1: str, p2: str, chapter: int = 1) -> SocialAcquaintance:
    return SocialAcquaintance(
        id=rel_id,
        participants=(p1, p2),
        description="They know each other.",
        phase_label="acquaintance",
        sentiment=RelationshipSentiment.NEUTRAL,
        confidence=0.9,
        mentioned_in=[f"ch_{chapter:02d}"],
    )


def _make_familial(rel_id: str, p1: str, p2: str, role: str = "father;daughter") -> FamilialRelationship:
    return FamilialRelationship(
        id=rel_id,
        participants=(p1, p2),
        familial_role=role,
        description="Family bond.",
        phase_label=role.replace(";", " and "),
        sentiment=RelationshipSentiment.POSITIVE,
        confidence=1.0,
        mentioned_in=["ch_01"],
    )


def _make_llm_response(**overrides: Any) -> LLMResponse:
    defaults = {
        "content": "{}",
        "input_tokens": 100,
        "output_tokens": 200,
        "model": "claude-sonnet-4-20250514",
        "elapsed_ms": 400.0,
        "provider": "anthropic",
    }
    defaults.update(overrides)
    return LLMResponse(**defaults)


def _make_mock_client(return_value: dict[str, Any]) -> MagicMock:
    client = MagicMock()
    client.complete_json.return_value = (return_value, _make_llm_response())
    return client


def _char_map(*chars: Protagonist) -> dict[str, str]:
    m: dict[str, str] = {}
    for ch in chars:
        m[ch.id.lower()] = ch.id
        m[ch.canonical_name.lower()] = ch.id
        for a in ch.aliases:
            if a.lower() not in m:
                m[a.lower()] = ch.id
    return m


# ─────────────────────────────────────────────────────────────────────────────
# TestBuildNameToId
# ─────────────────────────────────────────────────────────────────────────────


class TestBuildNameToId:
    def test_canonical_name_resolves(self) -> None:
        ch = _make_char("mr_bennet", "Mr. Bennet")
        m = _build_name_to_id([ch])
        assert m["mr. bennet"] == "mr_bennet"

    def test_id_resolves_to_itself(self) -> None:
        ch = _make_char("mrs_bennet", "Mrs. Bennet")
        m = _build_name_to_id([ch])
        assert m["mrs_bennet"] == "mrs_bennet"

    def test_alias_resolves(self) -> None:
        ch = _make_char("elizabeth_bennet", "Elizabeth Bennet", ["Lizzy", "Eliza"])
        m = _build_name_to_id([ch])
        assert m["lizzy"] == "elizabeth_bennet"

    def test_canonical_wins_over_alias(self) -> None:
        # Canonical name should always win; order of insertion shouldn't matter
        ch = _make_char("darcy", "Darcy", ["Mr. Darcy"])
        m = _build_name_to_id([ch])
        assert m["darcy"] == "darcy"


# ─────────────────────────────────────────────────────────────────────────────
# TestSanitizeRelId
# ─────────────────────────────────────────────────────────────────────────────


class TestSanitizeRelId:
    def test_basic_slug(self) -> None:
        used: set[str] = set()
        result = _sanitize_rel_id("rel_darcy_elizabeth_1", used)
        assert result == "rel_darcy_elizabeth_1"
        assert result in used

    def test_adds_rel_prefix(self) -> None:
        used: set[str] = set()
        assert _sanitize_rel_id("darcy_elizabeth", used) == "rel_darcy_elizabeth"

    def test_empty_becomes_rel_relationship(self) -> None:
        used: set[str] = set()
        assert _sanitize_rel_id("", used) == "rel_relationship"

    def test_deduplicates(self) -> None:
        used: set[str] = set()
        a = _sanitize_rel_id("rel_foo", used)
        b = _sanitize_rel_id("rel_foo", used)
        c = _sanitize_rel_id("rel_foo", used)
        assert a == "rel_foo"
        assert b == "rel_foo_1"
        assert c == "rel_foo_2"


# ─────────────────────────────────────────────────────────────────────────────
# TestResolveParticipant
# ─────────────────────────────────────────────────────────────────────────────


class TestResolveParticipant:
    def _m(self) -> dict[str, str]:
        return {"mr. bennet": "mr_bennet", "mr_bennet": "mr_bennet"}

    def test_resolves_known_name(self) -> None:
        assert _resolve_participant("Mr. Bennet", self._m(), "p1", "rel_x") == "mr_bennet"

    def test_resolves_by_id(self) -> None:
        assert _resolve_participant("mr_bennet", self._m(), "p1", "rel_x") == "mr_bennet"

    def test_raises_on_empty(self) -> None:
        with pytest.raises(ValueError, match="empty"):
            _resolve_participant(None, self._m(), "p1", "rel_x")

    def test_slugifies_unknown(self, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.WARNING):
            result = _resolve_participant("Lady Unknown", self._m(), "p1", "rel_x")
        assert result == "lady_unknown"
        assert "not in known characters" in caplog.text


# ─────────────────────────────────────────────────────────────────────────────
# TestBuildRelationship — all 6 types
# ─────────────────────────────────────────────────────────────────────────────


class TestBuildFamilialRelationship:
    def _chars(self) -> dict[str, str]:
        return {
            "mr. bennet": "mr_bennet",
            "mr_bennet": "mr_bennet",
            "elizabeth bennet": "elizabeth_bennet",
            "elizabeth_bennet": "elizabeth_bennet",
        }

    def _raw(self) -> dict[str, Any]:
        return {
            "id": "rel_mr_bennet_elizabeth",
            "relationship_type": "FamilialRelationship",
            "participant_1": "Mr. Bennet",
            "participant_2": "Elizabeth Bennet",
            "familial_role": "father;daughter",
            "description": "A warm father-daughter bond.",
            "phase_label": "father and daughter",
            "sentiment": "positive",
            "confidence": 1.0,
        }

    def test_builds_familial(self) -> None:
        rel = _build_relationship(self._raw(), 1, self._chars(), set())
        assert isinstance(rel, FamilialRelationship)
        assert rel.participants == ("mr_bennet", "elizabeth_bennet")
        assert rel.familial_role == "father;daughter"
        assert rel.mentioned_in == ["ch_01"]

    def test_self_relationship_raises(self) -> None:
        raw = self._raw()
        raw["participant_2"] = "Mr. Bennet"  # same as participant_1
        with pytest.raises(ValueError, match="same ID"):
            _build_relationship(raw, 1, self._chars(), set())


class TestBuildRomanticRelationship:
    def _chars(self) -> dict[str, str]:
        return {
            "darcy": "fitzwilliam_darcy",
            "fitzwilliam darcy": "fitzwilliam_darcy",
            "fitzwilliam_darcy": "fitzwilliam_darcy",
            "elizabeth_bennet": "elizabeth_bennet",
            "elizabeth bennet": "elizabeth_bennet",
        }

    def test_builds_romantic_with_status(self) -> None:
        raw: dict[str, Any] = {
            "id": "rel_darcy_elizabeth_1",
            "relationship_type": "RomanticRelationship",
            "participant_1": "Fitzwilliam Darcy",
            "participant_2": "Elizabeth Bennet",
            "status": "interested",
            "description": "Darcy is drawn to Elizabeth.",
            "phase_label": "one-sided interest",
            "sentiment": "ambivalent",
            "confidence": 0.85,
            "is_symmetric": False,
        }
        rel = _build_relationship(raw, 18, self._chars(), set())
        assert isinstance(rel, RomanticRelationship)
        assert rel.status == RomanticStatus.INTERESTED
        assert rel.is_symmetric is False
        assert rel.sentiment == RelationshipSentiment.AMBIVALENT

    def test_invalid_status_falls_back_to_interested(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        raw: dict[str, Any] = {
            "id": "rel_test",
            "relationship_type": "RomanticRelationship",
            "participant_1": "Fitzwilliam Darcy",
            "participant_2": "Elizabeth Bennet",
            "status": "in_love",  # not a valid RomanticStatus
            "description": "desc",
            "phase_label": "love",
            "sentiment": "positive",
            "confidence": 0.9,
        }
        with caplog.at_level(logging.WARNING):
            rel = _build_relationship(raw, 1, self._chars(), set())
        assert isinstance(rel, RomanticRelationship)
        assert rel.status == RomanticStatus.INTERESTED
        assert "unknown romantic status" in caplog.text


class TestBuildFriendshipRelationship:
    def test_builds_friendship_with_intensity(self) -> None:
        chars = {
            "jane_bennet": "jane_bennet",
            "elizabeth_bennet": "elizabeth_bennet",
        }
        raw: dict[str, Any] = {
            "id": "rel_jane_elizabeth",
            "relationship_type": "FriendshipRelationship",
            "participant_1": "jane_bennet",
            "participant_2": "elizabeth_bennet",
            "intensity": 5,
            "description": "Intimate sisterly friendship.",
            "phase_label": "intimate confidants",
            "sentiment": "positive",
            "confidence": 1.0,
        }
        rel = _build_relationship(raw, 3, chars, set())
        assert isinstance(rel, FriendshipRelationship)
        assert rel.intensity == 5

    def test_intensity_clamped(self) -> None:
        chars = {"p1": "p1", "p2": "p2"}
        raw: dict[str, Any] = {
            "id": "rel_test",
            "relationship_type": "FriendshipRelationship",
            "participant_1": "p1",
            "participant_2": "p2",
            "intensity": 99,  # above max
            "description": "d",
            "phase_label": "friends",
            "sentiment": "positive",
            "confidence": 0.9,
        }
        rel = _build_relationship(raw, 1, chars, set())
        assert isinstance(rel, FriendshipRelationship)
        assert rel.intensity == 5

    def test_intensity_defaults_to_3(self) -> None:
        chars = {"p1": "p1", "p2": "p2"}
        raw: dict[str, Any] = {
            "id": "rel_test",
            "relationship_type": "FriendshipRelationship",
            "participant_1": "p1",
            "participant_2": "p2",
            "description": "d",
            "phase_label": "friends",
            "sentiment": "positive",
            "confidence": 0.9,
        }
        rel = _build_relationship(raw, 1, chars, set())
        assert isinstance(rel, FriendshipRelationship)
        assert rel.intensity == 3


class TestBuildRivalryRelationship:
    def test_builds_rivalry(self) -> None:
        chars = {
            "fitzwilliam_darcy": "fitzwilliam_darcy",
            "george_wickham": "george_wickham",
        }
        raw: dict[str, Any] = {
            "id": "rel_darcy_wickham",
            "relationship_type": "RivalryRelationship",
            "participant_1": "fitzwilliam_darcy",
            "participant_2": "george_wickham",
            "description": "Deep mutual antagonism.",
            "phase_label": "enmity",
            "sentiment": "negative",
            "confidence": 0.97,
        }
        rel = _build_relationship(raw, 15, chars, set())
        assert isinstance(rel, RivalryRelationship)
        assert rel.is_symmetric is False  # default for rivalry

    def test_rivalry_is_symmetric_can_be_true(self) -> None:
        chars = {"p1": "p1", "p2": "p2"}
        raw: dict[str, Any] = {
            "id": "rel_test",
            "relationship_type": "RivalryRelationship",
            "participant_1": "p1",
            "participant_2": "p2",
            "description": "Mutual rivalry.",
            "phase_label": "rivals",
            "sentiment": "negative",
            "confidence": 0.9,
            "is_symmetric": True,
        }
        rel = _build_relationship(raw, 1, chars, set())
        assert rel.is_symmetric is True


class TestBuildEmploymentRelationship:
    def test_builds_employment(self) -> None:
        chars = {
            "lady_catherine": "lady_catherine",
            "mr_collins": "mr_collins",
        }
        raw: dict[str, Any] = {
            "id": "rel_catherine_collins",
            "relationship_type": "EmploymentRelationship",
            "participant_1": "lady_catherine",
            "participant_2": "mr_collins",
            "employer_role": "patron",
            "employee_role": "clergyman",
            "description": "Lady Catherine is Collins's patroness.",
            "phase_label": "patron and clergyman",
            "sentiment": "positive",
            "confidence": 0.99,
        }
        rel = _build_relationship(raw, 15, chars, set())
        assert isinstance(rel, EmploymentRelationship)
        assert rel.employer_role == "patron"
        assert rel.employee_role == "clergyman"


class TestBuildSocialAcquaintance:
    def test_builds_social_acquaintance(self) -> None:
        chars = {"p1": "p1", "p2": "p2"}
        raw: dict[str, Any] = {
            "id": "rel_acquaintance",
            "relationship_type": "SocialAcquaintance",
            "participant_1": "p1",
            "participant_2": "p2",
            "description": "Surface level.",
            "phase_label": "acquaintance",
            "sentiment": "neutral",
            "confidence": 0.9,
        }
        rel = _build_relationship(raw, 1, chars, set())
        assert isinstance(rel, SocialAcquaintance)

    def test_unknown_type_falls_back_to_social_acquaintance(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        chars = {"p1": "p1", "p2": "p2"}
        raw: dict[str, Any] = {
            "id": "rel_test",
            "relationship_type": "MadeUpType",
            "participant_1": "p1",
            "participant_2": "p2",
            "description": "desc",
            "phase_label": "unknown",
            "sentiment": "neutral",
            "confidence": 0.5,
        }
        with caplog.at_level(logging.WARNING):
            rel = _build_relationship(raw, 1, chars, set())
        assert isinstance(rel, SocialAcquaintance)
        assert "unknown relationship_type" in caplog.text


class TestBuildRelationshipEvolutionFields:
    def test_evolves_from_and_end_event_stored(self) -> None:
        chars = {"p1": "p1", "p2": "p2"}
        raw: dict[str, Any] = {
            "id": "rel_test_2",
            "relationship_type": "SocialAcquaintance",
            "participant_1": "p1",
            "participant_2": "p2",
            "description": "New phase.",
            "phase_label": "upgraded acquaintance",
            "sentiment": "positive",
            "confidence": 0.9,
            "evolves_from": "rel_test_1",
            "start_event": "ev_intro",
        }
        rel = _build_relationship(raw, 3, chars, set())
        assert rel.evolves_from == "rel_test_1"
        assert rel.start_event == "ev_intro"

    def test_confidence_clamped(self) -> None:
        chars = {"p1": "p1", "p2": "p2"}
        raw: dict[str, Any] = {
            "id": "rel_test",
            "relationship_type": "SocialAcquaintance",
            "participant_1": "p1",
            "participant_2": "p2",
            "description": "d",
            "phase_label": "l",
            "sentiment": "neutral",
            "confidence": 2.5,  # above max
        }
        rel = _build_relationship(raw, 1, chars, set())
        assert rel.confidence == 1.0


# ─────────────────────────────────────────────────────────────────────────────
# TestDuplicateDetection
# ─────────────────────────────────────────────────────────────────────────────


class TestDuplicateDetection:
    def test_same_pair_and_type_is_duplicate(self) -> None:
        existing = {
            "rel_ab": _make_social("rel_ab", "alice", "bob"),
        }
        new_rel = _make_social("rel_ab_new", "alice", "bob")
        assert _is_duplicate(new_rel, existing) is True

    def test_same_pair_different_type_not_duplicate(self) -> None:
        existing = {
            "rel_ab": _make_familial("rel_ab", "alice", "bob", "father;daughter"),
        }
        new_rel = _make_social("rel_ab_social", "alice", "bob")
        assert _is_duplicate(new_rel, existing) is False

    def test_different_pair_not_duplicate(self) -> None:
        existing = {
            "rel_ab": _make_social("rel_ab", "alice", "bob"),
        }
        new_rel = _make_social("rel_ac", "alice", "charlie")
        assert _is_duplicate(new_rel, existing) is False

    def test_reversed_pair_is_duplicate(self) -> None:
        """Relationship pairs are unordered."""
        existing = {
            "rel_ab": _make_social("rel_ab", "alice", "bob"),
        }
        new_rel = _make_social("rel_ba", "bob", "alice")
        assert _is_duplicate(new_rel, existing) is True

    def test_find_existing_match_returns_correct(self) -> None:
        rel = _make_social("rel_ab", "alice", "bob")
        existing = {"rel_ab": rel}
        new_rel = _make_social("rel_ab_new", "bob", "alice")
        found = _find_existing_match(new_rel, existing)
        assert found is rel


# ─────────────────────────────────────────────────────────────────────────────
# TestChapterUpdateHelpers
# ─────────────────────────────────────────────────────────────────────────────


class TestApplyChapterUpdate:
    def test_adds_chapter_mention(self) -> None:
        rel = _make_social("rel_ab", "alice", "bob", chapter=1)
        updated = _apply_chapter_update(rel, {}, "ch_02")
        assert "ch_02" in updated.mentioned_in
        assert "ch_01" in updated.mentioned_in

    def test_does_not_duplicate_existing_mention(self) -> None:
        rel = _make_social("rel_ab", "alice", "bob", chapter=1)
        updated = _apply_chapter_update(rel, {}, "ch_01")
        assert updated.mentioned_in.count("ch_01") == 1

    def test_sets_end_event(self) -> None:
        rel = _make_social("rel_ab", "alice", "bob", chapter=1)
        updated = _apply_chapter_update(rel, {"end_event": "ev_finale"}, "ch_05")
        assert updated.end_event == "ev_finale"

    def test_returns_same_object_when_no_change(self) -> None:
        rel = _make_social("rel_ab", "alice", "bob", chapter=1)
        result = _apply_chapter_update(rel, {}, "ch_01")
        # No change: already mentioned in ch_01, no end_event
        assert result is rel


class TestAddChapterMention:
    def test_adds_mention(self) -> None:
        rel = _make_social("rel_ab", "alice", "bob", chapter=1)
        updated = _add_chapter_mention(rel, "ch_02")
        assert "ch_02" in updated.mentioned_in

    def test_no_duplicate(self) -> None:
        rel = _make_social("rel_ab", "alice", "bob", chapter=1)
        updated = _add_chapter_mention(rel, "ch_01")
        assert updated is rel


# ─────────────────────────────────────────────────────────────────────────────
# TestParseExtractionResponse
# ─────────────────────────────────────────────────────────────────────────────


class TestParseExtractionResponse:
    def _chars(self) -> list[Protagonist]:
        return [
            _make_char("mr_bennet", "Mr. Bennet"),
            _make_char("mrs_bennet", "Mrs. Bennet"),
            _make_char("mr_bingley", "Mr. Bingley", ["Bingley"]),
            _make_char("jane_bennet", "Jane Bennet", ["Miss Bennet"]),
        ]

    def test_adds_new_relationship(self) -> None:
        raw = {
            "relationships": [
                {
                    "id": "rel_bennet_marriage",
                    "relationship_type": "FamilialRelationship",
                    "participant_1": "Mr. Bennet",
                    "participant_2": "Mrs. Bennet",
                    "familial_role": "husband;wife",
                    "description": "Married couple.",
                    "phase_label": "married",
                    "sentiment": "mixed",
                    "confidence": 1.0,
                }
            ]
        }
        rels, new_ids, updated_ids = _parse_extraction_response(raw, 1, self._chars(), [])
        assert len(rels) == 1
        assert "rel_bennet_marriage" in new_ids
        assert updated_ids == []

    def test_updates_existing_mentioned_in(self) -> None:
        existing = [_make_social("rel_bennet_bingley", "mr_bennet", "mr_bingley", chapter=1)]
        raw = {
            "relationships": [
                {
                    "id": "rel_bennet_bingley_new",  # same pair, same type → duplicate
                    "relationship_type": "SocialAcquaintance",
                    "participant_1": "Mr. Bennet",
                    "participant_2": "Mr. Bingley",
                    "description": "Still acquaintances.",
                    "phase_label": "acquaintance",
                    "sentiment": "neutral",
                    "confidence": 0.9,
                }
            ]
        }
        rels, new_ids, updated_ids = _parse_extraction_response(raw, 2, self._chars(), existing)
        # Duplicate: no new relationship, existing gets mentioned_in updated
        assert "rel_bennet_bingley_new" not in new_ids
        assert "rel_bennet_bingley" in updated_ids
        existing_out = next(r for r in rels if r.id == "rel_bennet_bingley")
        assert "ch_02" in existing_out.mentioned_in

    def test_evolution_is_treated_as_new(self) -> None:
        existing = [_make_social("rel_bingley_jane_1", "mr_bingley", "jane_bennet")]
        raw = {
            "relationships": [
                {
                    "id": "rel_bingley_jane_2",
                    "relationship_type": "RomanticRelationship",
                    "participant_1": "Mr. Bingley",
                    "participant_2": "Jane Bennet",
                    "status": "interested",
                    "description": "Bingley is clearly smitten.",
                    "phase_label": "mutual interest",
                    "sentiment": "positive",
                    "confidence": 0.9,
                    "evolves_from": "rel_bingley_jane_1",
                }
            ]
        }
        rels, new_ids, updated_ids = _parse_extraction_response(raw, 3, self._chars(), existing)
        assert "rel_bingley_jane_2" in new_ids
        # Original still in output
        assert any(r.id == "rel_bingley_jane_1" for r in rels)

    def test_sets_end_event_on_existing_via_same_id(self) -> None:
        existing = [_make_social("rel_ab", "mr_bennet", "mr_bingley")]
        raw = {
            "relationships": [
                {
                    "id": "rel_ab",  # same ID as existing → update path
                    "relationship_type": "SocialAcquaintance",
                    "participant_1": "Mr. Bennet",
                    "participant_2": "Mr. Bingley",
                    "description": "Phase ended.",
                    "phase_label": "acquaintance",
                    "sentiment": "neutral",
                    "confidence": 0.9,
                    "end_event": "ev_some_ending",
                }
            ]
        }
        rels, new_ids, updated_ids = _parse_extraction_response(raw, 2, self._chars(), existing)
        assert "rel_ab" in updated_ids
        updated = next(r for r in rels if r.id == "rel_ab")
        assert updated.end_event == "ev_some_ending"

    def test_raises_on_non_list_relationships(self) -> None:
        with pytest.raises(ValueError, match="Expected 'relationships' to be a list"):
            _parse_extraction_response({"relationships": "not a list"}, 1, [], [])

    def test_skips_non_dict_entries(self, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.WARNING):
            rels, _, _ = _parse_extraction_response({"relationships": ["oops"]}, 1, [], [])
        assert rels == []
        assert "non-dict" in caplog.text.lower()

    def test_skips_invalid_self_relationship(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        raw = {
            "relationships": [
                {
                    "id": "rel_self",
                    "relationship_type": "SocialAcquaintance",
                    "participant_1": "Mr. Bennet",
                    "participant_2": "Mr. Bennet",  # same → invalid
                    "description": "d",
                    "phase_label": "l",
                    "sentiment": "neutral",
                    "confidence": 0.5,
                }
            ]
        }
        with caplog.at_level(logging.WARNING):
            rels, _, _ = _parse_extraction_response(raw, 1, self._chars(), [])
        assert rels == []
        assert "skipping" in caplog.text.lower()

    def test_existing_relationships_preserved(self) -> None:
        existing = [
            _make_social("rel_pre1", "mr_bennet", "mr_bingley"),
            _make_familial("rel_pre2", "mr_bennet", "jane_bennet", "father;daughter"),
        ]
        rels, new_ids, updated_ids = _parse_extraction_response(
            {"relationships": []}, 5, self._chars(), existing
        )
        assert len(rels) == 2
        assert new_ids == []
        assert updated_ids == []

    def test_implicit_relationship_low_confidence_accepted(self) -> None:
        """Low-confidence (implicit) relationships should be accepted, not skipped."""
        chars = [
            _make_char("mr_bennet", "Mr. Bennet"),
            _make_char("mrs_bennet", "Mrs. Bennet"),
        ]
        raw = {
            "relationships": [
                {
                    "id": "rel_implicit",
                    "relationship_type": "SocialAcquaintance",
                    "participant_1": "Mr. Bennet",
                    "participant_2": "Mrs. Bennet",
                    "description": "Implied by behaviour.",
                    "phase_label": "acquaintance",
                    "sentiment": "neutral",
                    "confidence": 0.45,  # below 0.5 — implicit
                }
            ]
        }
        rels, new_ids, _ = _parse_extraction_response(raw, 1, chars, [])
        assert "rel_implicit" in new_ids
        assert rels[0].confidence == pytest.approx(0.45)


# ─────────────────────────────────────────────────────────────────────────────
# TestBuildUserPrompt
# ─────────────────────────────────────────────────────────────────────────────


class TestBuildUserPrompt:
    def _chars(self) -> list[Protagonist]:
        return [
            _make_char("mr_bennet", "Mr. Bennet"),
            _make_char("mrs_bennet", "Mrs. Bennet"),
        ]

    def _events(self) -> list[ActionEvent]:
        return [_make_event("ev_ch1_opening", chapter=1)]

    def _existing(self) -> list[SocialAcquaintance]:
        return [_make_social("rel_existing_1", "mr_bennet", "mrs_bennet")]

    def test_contains_chapter_number(self) -> None:
        prompt = _build_user_prompt("text", 5, [], [], [])
        assert "## CHAPTER 5" in prompt

    def test_contains_known_characters(self) -> None:
        prompt = _build_user_prompt("text", 1, self._chars(), [], [])
        assert "mr_bennet" in prompt
        assert "Mr. Bennet" in prompt

    def test_contains_known_events(self) -> None:
        prompt = _build_user_prompt("text", 1, [], self._events(), [])
        assert "ev_ch1_opening" in prompt
        assert "KNOWN EVENTS" in prompt

    def test_events_filtered_to_chapter(self) -> None:
        """Events from a different chapter should not appear."""
        events = [
            _make_event("ev_ch1", chapter=1),
            _make_event("ev_ch2", chapter=2),
        ]
        prompt = _build_user_prompt("text", 1, [], events, [])
        assert "ev_ch1" in prompt
        assert "ev_ch2" not in prompt

    def test_contains_existing_relationships(self) -> None:
        prompt = _build_user_prompt("text", 2, [], [], self._existing())
        assert "rel_existing_1" in prompt
        assert "EXISTING RELATIONSHIPS" in prompt

    def test_no_existing_when_empty(self) -> None:
        prompt = _build_user_prompt("text", 1, [], [], [])
        assert "No relationships extracted yet" in prompt

    def test_contains_chapter_text(self) -> None:
        prompt = _build_user_prompt("unique_marker_xyz", 1, [], [], [])
        assert "unique_marker_xyz" in prompt

    def test_correction_section_on_retry(self) -> None:
        prompt = _build_user_prompt("text", 1, [], [], [], previous_error="bad input")
        assert "CORRECTION REQUIRED" in prompt
        assert "bad input" in prompt

    def test_no_correction_on_first_attempt(self) -> None:
        prompt = _build_user_prompt("text", 1, [], [], [])
        assert "CORRECTION REQUIRED" not in prompt


# ─────────────────────────────────────────────────────────────────────────────
# TestExtractRelationships (integration with mocked LLM)
# ─────────────────────────────────────────────────────────────────────────────


def _valid_raw_response(chapter: int = 1) -> dict[str, Any]:
    return {
        "relationships": [
            {
                "id": f"rel_ch{chapter}_bennet_marriage",
                "relationship_type": "FamilialRelationship",
                "participant_1": "Mr. Bennet",
                "participant_2": "Mrs. Bennet",
                "familial_role": "husband;wife",
                "description": "The Bennet marriage.",
                "phase_label": "married",
                "sentiment": "mixed",
                "confidence": 1.0,
            }
        ]
    }


class TestExtractRelationshipsHappyPath:
    def _chars(self) -> list[Protagonist]:
        return [
            _make_char("mr_bennet", "Mr. Bennet"),
            _make_char("mrs_bennet", "Mrs. Bennet"),
        ]

    def test_returns_result_dataclass(self) -> None:
        client = _make_mock_client(_valid_raw_response())
        result = extract_relationships(
            "Chapter text.",
            chapter_number=1,
            known_characters=self._chars(),
            known_events=[],
            existing_relationships=[],
            llm_client=client,
        )
        assert isinstance(result, RelationshipExtractionResult)
        assert result.chapter_number == 1
        assert len(result.relationships) == 1
        assert result.llm_response is not None

    def test_calls_complete_json_with_correct_args(self) -> None:
        client = _make_mock_client(_valid_raw_response())
        extract_relationships(
            "Chapter text.",
            chapter_number=1,
            known_characters=self._chars(),
            known_events=[],
            existing_relationships=[],
            llm_client=client,
        )
        _, kwargs = client.complete_json.call_args
        assert kwargs["tool_name"] == EXTRACTION_TOOL_NAME
        assert kwargs["tool_description"] == EXTRACTION_TOOL_DESCRIPTION
        assert kwargs["tool_schema"] is EXTRACTION_TOOL_SCHEMA

    def test_chapter_in_prompt(self) -> None:
        client = _make_mock_client(_valid_raw_response(chapter=7))
        extract_relationships(
            "text",
            chapter_number=7,
            known_characters=self._chars(),
            known_events=[],
            existing_relationships=[],
            llm_client=client,
        )
        _, kwargs = client.complete_json.call_args
        assert "CHAPTER 7" in kwargs["messages"][0]["content"]

    def test_existing_relationships_in_prompt(self) -> None:
        existing = [_make_social("rel_prior", "mr_bennet", "mrs_bennet")]
        client = _make_mock_client({"relationships": []})
        extract_relationships(
            "text",
            chapter_number=2,
            known_characters=self._chars(),
            known_events=[],
            existing_relationships=existing,
            llm_client=client,
        )
        _, kwargs = client.complete_json.call_args
        assert "rel_prior" in kwargs["messages"][0]["content"]

    def test_new_ids_reported(self) -> None:
        client = _make_mock_client(_valid_raw_response())
        result = extract_relationships(
            "text",
            chapter_number=1,
            known_characters=self._chars(),
            known_events=[],
            existing_relationships=[],
            llm_client=client,
        )
        assert len(result.new_ids) == 1

    def test_existing_relationships_passed_through(self) -> None:
        existing = [_make_familial("rel_pre", "mr_bennet", "mrs_bennet", "husband;wife")]
        client = _make_mock_client({"relationships": []})
        result = extract_relationships(
            "text",
            chapter_number=3,
            known_characters=self._chars(),
            known_events=[],
            existing_relationships=existing,
            llm_client=client,
        )
        assert any(r.id == "rel_pre" for r in result.relationships)


class TestExtractRelationshipsEmptyText:
    def test_empty_text_returns_existing_unchanged(self) -> None:
        existing = [_make_social("rel_pre", "p1", "p2")]
        client = MagicMock()
        result = extract_relationships(
            "",
            chapter_number=1,
            known_characters=[],
            known_events=[],
            existing_relationships=existing,
            llm_client=client,
        )
        assert result.relationships == existing
        assert result.llm_response is None
        client.complete_json.assert_not_called()

    def test_whitespace_text_skips_llm(self) -> None:
        client = MagicMock()
        result = extract_relationships(
            "   \n   ",
            chapter_number=1,
            known_characters=[],
            known_events=[],
            existing_relationships=[],
            llm_client=client,
        )
        assert result.events if hasattr(result, "events") else result.relationships == []
        client.complete_json.assert_not_called()


class TestExtractRelationshipsRetry:
    def _chars(self) -> list[Protagonist]:
        return [
            _make_char("mr_bennet", "Mr. Bennet"),
            _make_char("mrs_bennet", "Mrs. Bennet"),
        ]

    def test_retries_on_transient_error(self) -> None:
        client = MagicMock()
        client.complete_json.side_effect = [
            RuntimeError("transient"),
            (_valid_raw_response(), _make_llm_response()),
        ]
        with patch("app.extraction.relationship_extractor.time.sleep"):
            result = extract_relationships(
                "text",
                chapter_number=1,
                known_characters=self._chars(),
                known_events=[],
                existing_relationships=[],
                llm_client=client,
                max_retries=3,
            )
        assert len(result.relationships) == 1
        assert client.complete_json.call_count == 2

    def test_error_injected_in_retry_prompt(self) -> None:
        client = MagicMock()
        client.complete_json.side_effect = [
            ValueError("bad structure"),
            (_valid_raw_response(), _make_llm_response()),
        ]
        with patch("app.extraction.relationship_extractor.time.sleep"):
            extract_relationships(
                "text",
                chapter_number=1,
                known_characters=self._chars(),
                known_events=[],
                existing_relationships=[],
                llm_client=client,
                max_retries=3,
            )
        second_kwargs = client.complete_json.call_args_list[1][1]
        assert "CORRECTION REQUIRED" in second_kwargs["messages"][0]["content"]
        assert "bad structure" in second_kwargs["messages"][0]["content"]

    def test_raises_after_max_retries(self) -> None:
        client = MagicMock()
        client.complete_json.side_effect = RuntimeError("always fails")
        with patch("app.extraction.relationship_extractor.time.sleep"):
            with pytest.raises(RuntimeError, match="Relationship extraction failed"):
                extract_relationships(
                    "text",
                    chapter_number=1,
                    known_characters=[],
                    known_events=[],
                    existing_relationships=[],
                    llm_client=client,
                    max_retries=3,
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
            "app.extraction.relationship_extractor.time.sleep",
            side_effect=lambda s: sleep_calls.append(s),
        ):
            extract_relationships(
                "text",
                chapter_number=1,
                known_characters=self._chars(),
                known_events=[],
                existing_relationships=[],
                llm_client=client,
                max_retries=3,
            )
        assert sleep_calls[0] == pytest.approx(1.0)
        assert sleep_calls[1] == pytest.approx(2.0)


class TestExtractRelationshipsLLMMetadata:
    def _chars(self) -> list[Protagonist]:
        return [
            _make_char("mr_bennet", "Mr. Bennet"),
            _make_char("mrs_bennet", "Mrs. Bennet"),
        ]

    def test_llm_response_stored(self) -> None:
        llm_resp = _make_llm_response(input_tokens=400, output_tokens=150)
        client = MagicMock()
        client.complete_json.return_value = (_valid_raw_response(), llm_resp)
        result = extract_relationships(
            "text",
            chapter_number=1,
            known_characters=self._chars(),
            known_events=[],
            existing_relationships=[],
            llm_client=client,
        )
        assert result.llm_response is llm_resp
        assert result.llm_response.input_tokens == 400
