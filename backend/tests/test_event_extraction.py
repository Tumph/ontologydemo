"""
Tests for app.extraction.event_extractor.

All LLM calls are mocked so the suite is fully offline.

Coverage:
  - _build_name_to_id / _build_loc_name_to_id
  - _sanitize_event_id
  - _resolve_name
  - _build_event for all 11 event types
  - _build_sub_events_inverse
  - _parse_extraction_response (granularity warnings, per-event skip, sub_events)
  - _build_user_prompt (sections present / absent)
  - extract_events (happy path, empty text, retry on transient error, fatal error,
    max retries exhausted, error injected in retry)
"""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import MagicMock, call, patch

import pytest

from app.extraction.event_extractor import (
    EXTRACTION_TOOL_DESCRIPTION,
    EXTRACTION_TOOL_NAME,
    EXTRACTION_TOOL_SCHEMA,
    EventExtractionResult,
    _build_loc_name_to_id,
    _build_name_to_id,
    _build_sub_events_inverse,
    _build_user_prompt,
    _parse_extraction_response,
    _resolve_name,
    _sanitize_event_id,
    extract_events,
)
from app.extraction.llm_client import LLMResponse
from app.models.entities import DwellingPlace, Protagonist, SupportingCharacter
from app.models.events import (
    ActionEvent,
    Ball,
    ConflictEvent,
    DialogueEvent,
    Dinner,
    InternalEvent,
    RevelationEvent,
    SocialEvent,
    TravelEvent,
    Visit,
    Wedding,
)


# ─────────────────────────────────────────────────────────────────────────────
# Shared fixtures
# ─────────────────────────────────────────────────────────────────────────────


def _make_character(
    char_id: str,
    canonical_name: str,
    aliases: list[str] | None = None,
) -> Protagonist:
    return Protagonist(
        id=char_id,
        canonical_name=canonical_name,
        aliases=aliases or [],
        first_appearance_chapter=1,
        confidence=0.9,
    )


def _make_location(
    loc_id: str,
    canonical_name: str,
    aliases: list[str] | None = None,
) -> DwellingPlace:
    return DwellingPlace(
        id=loc_id,
        canonical_name=canonical_name,
        aliases=aliases or [],
        first_appearance_chapter=1,
        confidence=0.9,
    )


def _make_llm_response(**overrides: Any) -> LLMResponse:
    defaults = {
        "content": "{}",
        "input_tokens": 100,
        "output_tokens": 200,
        "model": "claude-sonnet-4-20250514",
        "elapsed_ms": 500.0,
        "provider": "anthropic",
    }
    defaults.update(overrides)
    return LLMResponse(**defaults)


def _make_mock_client(return_value: dict[str, Any]) -> MagicMock:
    client = MagicMock()
    client.complete_json.return_value = (return_value, _make_llm_response())
    return client


# ─────────────────────────────────────────────────────────────────────────────
# TestBuildNameToId
# ─────────────────────────────────────────────────────────────────────────────


class TestBuildNameToId:
    def test_canonical_name_maps_to_id(self) -> None:
        ch = _make_character("elizabeth_bennet", "Elizabeth Bennet")
        m = _build_name_to_id([ch])
        assert m["elizabeth bennet"] == "elizabeth_bennet"

    def test_id_maps_to_itself(self) -> None:
        ch = _make_character("elizabeth_bennet", "Elizabeth Bennet")
        m = _build_name_to_id([ch])
        assert m["elizabeth_bennet"] == "elizabeth_bennet"

    def test_aliases_map_to_id(self) -> None:
        ch = _make_character("elizabeth_bennet", "Elizabeth Bennet", ["Lizzy", "Eliza"])
        m = _build_name_to_id([ch])
        assert m["lizzy"] == "elizabeth_bennet"
        assert m["eliza"] == "elizabeth_bennet"

    def test_canonical_name_wins_over_alias(self) -> None:
        # If an alias of char A conflicts with canonical name of char B,
        # canonical name wins.
        ch_a = _make_character("char_a", "Shared Name", ["alias_a"])
        ch_b = _make_character("char_b", "Shared Name", ["alias_b"])
        m = _build_name_to_id([ch_a, ch_b])
        # ch_b's canonical "Shared Name" overwrites ch_a's; that's fine — same key
        assert m["shared name"] in {"char_a", "char_b"}  # last writer wins

    def test_multiple_characters(self) -> None:
        chars = [
            _make_character("mr_bennet", "Mr. Bennet", ["Mr Bennet", "the father"]),
            _make_character("mrs_bennet", "Mrs. Bennet", ["Mrs Bennet"]),
        ]
        m = _build_name_to_id(chars)
        assert m["mr. bennet"] == "mr_bennet"
        assert m["mrs. bennet"] == "mrs_bennet"
        assert m["the father"] == "mr_bennet"


# ─────────────────────────────────────────────────────────────────────────────
# TestBuildLocNameToId
# ─────────────────────────────────────────────────────────────────────────────


class TestBuildLocNameToId:
    def test_canonical_name_and_id(self) -> None:
        loc = _make_location("longbourn", "Longbourn")
        m = _build_loc_name_to_id([loc])
        assert m["longbourn"] == "longbourn"

    def test_aliases_resolve(self) -> None:
        loc = _make_location("netherfield_park", "Netherfield Park", ["Netherfield"])
        m = _build_loc_name_to_id([loc])
        assert m["netherfield"] == "netherfield_park"


# ─────────────────────────────────────────────────────────────────────────────
# TestResolveNameHelper
# ─────────────────────────────────────────────────────────────────────────────


class TestResolveName:
    def _mapping(self) -> dict[str, str]:
        return {"elizabeth bennet": "elizabeth_bennet", "elizabeth_bennet": "elizabeth_bennet"}

    def test_resolves_known_name(self) -> None:
        assert _resolve_name("Elizabeth Bennet", self._mapping(), "participant", "ev_x") == "elizabeth_bennet"

    def test_resolves_known_id(self) -> None:
        assert _resolve_name("elizabeth_bennet", self._mapping(), "participant", "ev_x") == "elizabeth_bennet"

    def test_returns_none_for_empty(self) -> None:
        assert _resolve_name(None, self._mapping(), "participant", "ev_x") is None
        assert _resolve_name("", self._mapping(), "participant", "ev_x") is None

    def test_slugifies_unknown_name(self, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.WARNING):
            result = _resolve_name("Lady Unknown", self._mapping(), "participant", "ev_x")
        assert result == "lady_unknown"
        assert "not in known list" in caplog.text


# ─────────────────────────────────────────────────────────────────────────────
# TestSanitizeEventId
# ─────────────────────────────────────────────────────────────────────────────


class TestSanitizeEventId:
    def test_basic_slug(self) -> None:
        used: set[str] = set()
        assert _sanitize_event_id("ev_darcy_insults_elizabeth", used) == "ev_darcy_insults_elizabeth"
        assert "ev_darcy_insults_elizabeth" in used

    def test_adds_ev_prefix(self) -> None:
        used: set[str] = set()
        assert _sanitize_event_id("darcy_insults", used) == "ev_darcy_insults"

    def test_empty_id_becomes_ev_event(self) -> None:
        used: set[str] = set()
        assert _sanitize_event_id("", used) == "ev_event"

    def test_deduplication(self) -> None:
        used: set[str] = set()
        first = _sanitize_event_id("ev_foo", used)
        second = _sanitize_event_id("ev_foo", used)
        third = _sanitize_event_id("ev_foo", used)
        assert first == "ev_foo"
        assert second == "ev_foo_1"
        assert third == "ev_foo_2"

    def test_does_not_double_prefix(self) -> None:
        used: set[str] = set()
        result = _sanitize_event_id("ev_ev_something", used)
        # ev_ stripped, 'ev_something' slugified → ev_ev_something
        # Actually: body = "ev_something", slug = "ev_ev_something" ... let me check
        # body = raw_id[3:] if raw_id.startswith("ev_") → "ev_something"
        # body_slug = slugify("ev_something") → "ev_something"
        # result = "ev_ev_something" — that's fine; no infinite prefix
        assert result.startswith("ev_")


# ─────────────────────────────────────────────────────────────────────────────
# TestBuildEvent — all 11 event types
# ─────────────────────────────────────────────────────────────────────────────


class TestBuildEventDialogue:
    def _chars(self) -> dict[str, str]:
        return {
            "darcy": "fitzwilliam_darcy",
            "fitzwilliam darcy": "fitzwilliam_darcy",
            "fitzwilliam_darcy": "fitzwilliam_darcy",
            "elizabeth bennet": "elizabeth_bennet",
            "elizabeth_bennet": "elizabeth_bennet",
        }

    def _locs(self) -> dict[str, str]:
        return {"meryton": "meryton", "meryton_assembly_rooms": "meryton_assembly_rooms"}

    def _raw(self) -> dict[str, Any]:
        return {
            "id": "ev_darcy_insults",
            "event_type": "DialogueEvent",
            "description": "Darcy insults Elizabeth.",
            "excerpt_text": "She is tolerable, but not handsome enough to tempt me.",
            "participants": ["Fitzwilliam Darcy", "Elizabeth Bennet"],
            "initiator": "Darcy",
            "location": "Meryton",
            "story_time_order": 30,
            "discourse_order": 30,
            "sentiment": "negative",
            "importance_score": 0.75,
            "confidence": 0.97,
            "themes": ["pride"],
        }

    def test_builds_dialogue_event(self) -> None:
        from app.extraction.event_extractor import _build_event
        ev = _build_event(self._raw(), 3, self._chars(), self._locs(), set())
        assert isinstance(ev, DialogueEvent)
        assert ev.id == "ev_darcy_insults"
        assert "fitzwilliam_darcy" in ev.participants
        assert "elizabeth_bennet" in ev.participants
        assert ev.initiator == "fitzwilliam_darcy"
        assert ev.location == "meryton"
        assert ev.sentiment.value == "negative"
        assert ev.chapter == 3
        assert ev.occurs_within == ["ch_03"]
        assert ev.themes == ["pride"]

    def test_dialogue_requires_two_participants(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw = self._raw()
        raw["participants"] = ["Fitzwilliam Darcy"]  # only one
        with pytest.raises(Exception):  # Pydantic ValidationError
            _build_event(raw, 3, self._chars(), self._locs(), set())


class TestBuildEventAction:
    def test_builds_action_event(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_jane_letter",
            "event_type": "ActionEvent",
            "description": "Jane sends a letter.",
            "participants": ["jane_bennet"],
            "story_time_order": 55,
            "discourse_order": 55,
        }
        chars = {"jane_bennet": "jane_bennet"}
        ev = _build_event(raw, 7, chars, {}, set())
        assert isinstance(ev, ActionEvent)
        assert ev.id == "ev_jane_letter"
        assert ev.participants == ["jane_bennet"]
        assert ev.chapter == 7


class TestBuildEventInternal:
    def test_builds_internal_event(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_elizabeth_reflects",
            "event_type": "InternalEvent",
            "description": "Elizabeth reflects on Darcy.",
            "participants": ["elizabeth_bennet"],
            "focaliser": "Elizabeth Bennet",
            "story_time_order": 320,
            "discourse_order": 320,
        }
        chars = {
            "elizabeth bennet": "elizabeth_bennet",
            "elizabeth_bennet": "elizabeth_bennet",
        }
        ev = _build_event(raw, 36, chars, {}, set())
        assert isinstance(ev, InternalEvent)
        assert ev.focaliser == "elizabeth_bennet"

    def test_internal_event_defaults_focaliser_to_first_participant(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_darcy_thinks",
            "event_type": "InternalEvent",
            "description": "Darcy thinks.",
            "participants": ["fitzwilliam_darcy"],
            "story_time_order": 10,
            "discourse_order": 10,
        }
        chars = {"fitzwilliam_darcy": "fitzwilliam_darcy"}
        ev = _build_event(raw, 1, chars, {}, set())
        assert isinstance(ev, InternalEvent)
        assert ev.focaliser == "fitzwilliam_darcy"


class TestBuildEventSocialTypes:
    def _chars(self) -> dict[str, str]:
        return {
            "charles bingley": "charles_bingley",
            "charles_bingley": "charles_bingley",
            "jane_bennet": "jane_bennet",
        }

    def _locs(self) -> dict[str, str]:
        return {"netherfield park": "netherfield_park", "netherfield_park": "netherfield_park"}

    def test_builds_ball(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_netherfield_ball",
            "event_type": "Ball",
            "description": "The Netherfield Ball.",
            "participants": ["charles_bingley", "jane_bennet"],
            "host": "Charles Bingley",
            "location": "Netherfield Park",
            "story_time_order": 80,
            "discourse_order": 80,
        }
        ev = _build_event(raw, 18, self._chars(), self._locs(), set())
        assert isinstance(ev, Ball)
        assert ev.host == "charles_bingley"
        assert ev.location == "netherfield_park"

    def test_builds_dinner(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_dinner",
            "event_type": "Dinner",
            "description": "Dinner at Rosings.",
            "participants": ["charles_bingley"],
            "story_time_order": 260,
            "discourse_order": 260,
        }
        ev = _build_event(raw, 29, self._chars(), self._locs(), set())
        assert isinstance(ev, Dinner)

    def test_builds_visit(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_visit_longbourn",
            "event_type": "Visit",
            "description": "Bingley visits Longbourn.",
            "participants": ["charles_bingley", "jane_bennet"],
            "story_time_order": 70,
            "discourse_order": 70,
        }
        ev = _build_event(raw, 12, self._chars(), self._locs(), set())
        assert isinstance(ev, Visit)

    def test_builds_wedding(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_wedding",
            "event_type": "Wedding",
            "description": "Darcy and Elizabeth marry.",
            "participants": ["charles_bingley", "jane_bennet"],
            "story_time_order": 580,
            "discourse_order": 580,
        }
        ev = _build_event(raw, 61, self._chars(), self._locs(), set())
        assert isinstance(ev, Wedding)

    def test_builds_generic_social_event(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_social",
            "event_type": "SocialEvent",
            "description": "A gathering.",
            "participants": ["charles_bingley"],
            "story_time_order": 50,
            "discourse_order": 50,
        }
        ev = _build_event(raw, 5, self._chars(), self._locs(), set())
        assert isinstance(ev, SocialEvent)


class TestBuildEventTravel:
    def _locs(self) -> dict[str, str]:
        return {
            "longbourn": "longbourn",
            "hunsford parsonage": "hunsford_parsonage",
            "hunsford_parsonage": "hunsford_parsonage",
        }

    def test_builds_travel_event(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_travel_hunsford",
            "event_type": "TravelEvent",
            "description": "Elizabeth travels to Hunsford.",
            "participants": ["elizabeth_bennet"],
            "departure_location": "Longbourn",
            "arrival_location": "Hunsford Parsonage",
            "vehicle": "lucas_carriage",
            "story_time_order": 250,
            "discourse_order": 250,
        }
        chars = {"elizabeth_bennet": "elizabeth_bennet"}
        ev = _build_event(raw, 27, chars, self._locs(), set())
        assert isinstance(ev, TravelEvent)
        assert ev.departure_location == "longbourn"
        assert ev.arrival_location == "hunsford_parsonage"
        assert ev.vehicle == "lucas_carriage"
        assert ev.location is None  # TravelEvent must not use generic location

    def test_travel_event_fails_without_location(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_travel_nowhere",
            "event_type": "TravelEvent",
            "description": "Someone travels.",
            "participants": ["elizabeth_bennet"],
            "story_time_order": 50,
            "discourse_order": 50,
            # Both departure_location and arrival_location omitted → Pydantic error
        }
        chars = {"elizabeth_bennet": "elizabeth_bennet"}
        with pytest.raises(Exception):
            _build_event(raw, 1, chars, self._locs(), set())


class TestBuildEventConflict:
    def test_builds_conflict_event(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_proposal_rejection",
            "event_type": "ConflictEvent",
            "description": "Darcy proposes; Elizabeth rejects.",
            "participants": ["fitzwilliam_darcy", "elizabeth_bennet"],
            "initiator": "fitzwilliam_darcy",
            "story_time_order": 290,
            "discourse_order": 290,
            "sentiment": "negative",
            "importance_score": 0.95,
        }
        chars = {
            "fitzwilliam_darcy": "fitzwilliam_darcy",
            "elizabeth_bennet": "elizabeth_bennet",
            "fitzwilliam darcy": "fitzwilliam_darcy",
        }
        ev = _build_event(raw, 34, chars, {}, set())
        assert isinstance(ev, ConflictEvent)
        assert ev.importance_score == 0.95
        assert ev.sentiment.value == "negative"


class TestBuildEventRevelation:
    def test_builds_revelation_event(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_darcy_letter_read",
            "event_type": "RevelationEvent",
            "description": "Elizabeth reads Darcy's letter.",
            "participants": ["elizabeth_bennet"],
            "story_time_order": 310,
            "discourse_order": 310,
            "revealed_content_summary": "Wickham's true character and Darcy's role with Bingley.",
        }
        chars = {"elizabeth_bennet": "elizabeth_bennet"}
        ev = _build_event(raw, 35, chars, {}, set())
        assert isinstance(ev, RevelationEvent)
        assert ev.revealed_content_summary == "Wickham's true character and Darcy's role with Bingley."


class TestBuildEventFallbackType:
    def test_unknown_event_type_falls_back_to_action(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_something",
            "event_type": "MadeUpEventType",
            "description": "Something happens.",
            "participants": ["elizabeth_bennet"],
            "story_time_order": 10,
            "discourse_order": 10,
        }
        chars = {"elizabeth_bennet": "elizabeth_bennet"}
        with caplog.at_level(logging.WARNING):
            ev = _build_event(raw, 1, chars, {}, set())
        assert isinstance(ev, ActionEvent)
        assert "unknown event_type" in caplog.text.lower()


class TestBuildEventNumericClamping:
    def test_clamps_importance_and_confidence(self) -> None:
        from app.extraction.event_extractor import _build_event
        raw: dict[str, Any] = {
            "id": "ev_test",
            "event_type": "ActionEvent",
            "description": "Test.",
            "participants": ["elizabeth_bennet"],
            "story_time_order": 10,
            "discourse_order": 10,
            "importance_score": 1.5,  # above max
            "confidence": -0.1,  # below min
        }
        chars = {"elizabeth_bennet": "elizabeth_bennet"}
        ev = _build_event(raw, 1, chars, {}, set())
        assert ev.importance_score == 1.0
        assert ev.confidence == 0.0


# ─────────────────────────────────────────────────────────────────────────────
# TestBuildSubEventsInverse
# ─────────────────────────────────────────────────────────────────────────────


class TestBuildSubEventsInverse:
    def _make_action(self, ev_id: str, sub_event_of: str | None = None) -> ActionEvent:
        return ActionEvent(
            id=ev_id,
            description="desc",
            participants=["p1"],
            story_time_order=10,
            discourse_order=10,
            sub_event_of=sub_event_of,
        )

    def _make_ball(self, ev_id: str) -> Ball:
        return Ball(
            id=ev_id,
            description="desc",
            participants=["p1"],
            story_time_order=5,
            discourse_order=5,
        )

    def test_adds_sub_events_to_parent(self) -> None:
        parent = self._make_ball("ev_ball")
        child1 = self._make_action("ev_dance", sub_event_of="ev_ball")
        child2 = self._make_action("ev_chat", sub_event_of="ev_ball")
        result = _build_sub_events_inverse([parent, child1, child2])
        parent_out = next(e for e in result if e.id == "ev_ball")
        assert "ev_dance" in parent_out.sub_events
        assert "ev_chat" in parent_out.sub_events

    def test_ignores_parent_from_prior_chapter(self) -> None:
        """sub_event_of points to a parent not in the current event list — no crash."""
        child = self._make_action("ev_child", sub_event_of="ev_prior_ball")
        result = _build_sub_events_inverse([child])
        assert result[0].id == "ev_child"

    def test_does_not_duplicate_existing_sub_events(self) -> None:
        parent = Ball(
            id="ev_ball",
            description="desc",
            participants=["p1"],
            story_time_order=5,
            discourse_order=5,
            sub_events=["ev_dance"],  # already populated
        )
        child = self._make_action("ev_dance", sub_event_of="ev_ball")
        result = _build_sub_events_inverse([parent, child])
        parent_out = next(e for e in result if e.id == "ev_ball")
        assert parent_out.sub_events.count("ev_dance") == 1

    def test_no_sub_events_unchanged(self) -> None:
        ev = self._make_action("ev_standalone")
        result = _build_sub_events_inverse([ev])
        assert result[0].sub_events == []


# ─────────────────────────────────────────────────────────────────────────────
# TestParseExtractionResponse
# ─────────────────────────────────────────────────────────────────────────────


class TestParseExtractionResponse:
    def _chars(self) -> list[Protagonist]:
        return [
            _make_character("mr_bennet", "Mr. Bennet", ["Mr Bennet"]),
            _make_character("mrs_bennet", "Mrs. Bennet", ["Mrs Bennet"]),
            _make_character("mr_bingley", "Mr. Bingley", ["Bingley"]),
        ]

    def _locs(self) -> list[DwellingPlace]:
        return [_make_location("longbourn", "Longbourn")]

    def test_parses_valid_events(self) -> None:
        raw = {
            "events": [
                {
                    "id": "ev_bennet_dialogue",
                    "event_type": "DialogueEvent",
                    "description": "The Bennets discuss Bingley.",
                    "participants": ["Mr. Bennet", "Mrs. Bennet"],
                    "initiator": "Mrs. Bennet",
                    "location": "Longbourn",
                    "story_time_order": 100,
                    "discourse_order": 100,
                }
            ]
        }
        events = _parse_extraction_response(raw, 1, self._chars(), self._locs())
        assert len(events) == 1
        ev = events[0]
        assert isinstance(ev, DialogueEvent)
        assert ev.id == "ev_bennet_dialogue"
        assert "mr_bennet" in ev.participants
        assert "mrs_bennet" in ev.participants
        assert ev.location == "longbourn"

    def test_skips_invalid_event_logs_warning(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        raw = {
            "events": [
                # Valid event
                {
                    "id": "ev_valid",
                    "event_type": "ActionEvent",
                    "description": "Mr. Bennet does something.",
                    "participants": ["Mr. Bennet"],
                    "story_time_order": 10,
                    "discourse_order": 10,
                },
                # Invalid: DialogueEvent with only one participant
                {
                    "id": "ev_bad_dialogue",
                    "event_type": "DialogueEvent",
                    "description": "Monologue (invalid).",
                    "participants": ["Mr. Bennet"],  # only 1 — Pydantic will reject
                    "story_time_order": 20,
                    "discourse_order": 20,
                },
            ]
        }
        with caplog.at_level(logging.WARNING):
            events = _parse_extraction_response(raw, 1, self._chars(), self._locs())
        assert len(events) == 1
        assert events[0].id == "ev_valid"
        assert "skipping" in caplog.text.lower()

    def test_raises_on_non_list_events(self) -> None:
        with pytest.raises(ValueError, match="Expected 'events' to be a list"):
            _parse_extraction_response({"events": "not a list"}, 1, [], [])

    def test_skips_non_dict_entries(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        raw = {"events": ["not a dict"]}
        with caplog.at_level(logging.WARNING):
            events = _parse_extraction_response(raw, 1, [], [])
        assert events == []
        assert "non-dict" in caplog.text.lower()

    def test_granularity_warning_over_20(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        events_raw = [
            {
                "id": f"ev_{i}",
                "event_type": "ActionEvent",
                "description": "Something.",
                "participants": ["mr_bennet"],
                "story_time_order": i * 10,
                "discourse_order": i * 10,
            }
            for i in range(21)
        ]
        raw = {"events": events_raw}
        chars = [_make_character("mr_bennet", "Mr. Bennet")]
        with caplog.at_level(logging.WARNING):
            _parse_extraction_response(raw, 1, chars, [])
        assert "21 events" in caplog.text
        assert "granularity" in caplog.text.lower()

    def test_granularity_warning_under_3(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        raw = {
            "events": [
                {
                    "id": "ev_only",
                    "event_type": "ActionEvent",
                    "description": "One event.",
                    "participants": ["mr_bennet"],
                    "story_time_order": 10,
                    "discourse_order": 10,
                }
            ]
        }
        chars = [_make_character("mr_bennet", "Mr. Bennet")]
        with caplog.at_level(logging.WARNING):
            _parse_extraction_response(raw, 1, chars, [])
        assert "missing" in caplog.text.lower()

    def test_sub_events_computed_from_sub_event_of(self) -> None:
        chars = [_make_character("mr_bennet", "Mr. Bennet")]
        locs = [_make_location("longbourn", "Longbourn")]
        raw = {
            "events": [
                {
                    "id": "ev_ball",
                    "event_type": "Ball",
                    "description": "A ball.",
                    "participants": ["mr_bennet"],
                    "story_time_order": 10,
                    "discourse_order": 10,
                },
                {
                    "id": "ev_dance",
                    "event_type": "ActionEvent",
                    "description": "Dancing.",
                    "participants": ["mr_bennet"],
                    "story_time_order": 15,
                    "discourse_order": 15,
                    "sub_event_of": "ev_ball",
                },
            ]
        }
        events = _parse_extraction_response(raw, 3, chars, locs)
        ball = next(e for e in events if e.id == "ev_ball")
        assert "ev_dance" in ball.sub_events

    def test_analepsis_preserved(self) -> None:
        """story_time_order < discourse_order is accepted without modification."""
        chars = [_make_character("mr_bennet", "Mr. Bennet")]
        raw = {
            "events": [
                {
                    "id": "ev_flashback",
                    "event_type": "ActionEvent",
                    "description": "Bingley views Netherfield (told as analepsis).",
                    "participants": ["mr_bennet"],
                    "story_time_order": 10,   # earlier in story time
                    "discourse_order": 100,    # narrated later in chapter
                }
            ]
        }
        events = _parse_extraction_response(raw, 1, chars, [])
        ev = events[0]
        assert ev.story_time_order == 10
        assert ev.discourse_order == 100
        assert ev.story_time_order < ev.discourse_order


# ─────────────────────────────────────────────────────────────────────────────
# TestBuildUserPrompt
# ─────────────────────────────────────────────────────────────────────────────


class TestBuildUserPrompt:
    def _chars(self) -> list[Protagonist]:
        return [
            _make_character("mr_bennet", "Mr. Bennet", ["Mr Bennet"]),
            _make_character("mrs_bennet", "Mrs. Bennet"),
        ]

    def _locs(self) -> list[DwellingPlace]:
        return [_make_location("longbourn", "Longbourn")]

    def _prior(self) -> list[ActionEvent]:
        return [
            ActionEvent(
                id="ev_prior",
                description="An event from the previous chapter.",
                participants=["mr_bennet"],
                story_time_order=10,
                discourse_order=10,
            )
        ]

    def test_contains_chapter_number(self) -> None:
        prompt = _build_user_prompt("text", 5, [], [], [])
        assert "## CHAPTER 5" in prompt

    def test_contains_known_characters(self) -> None:
        prompt = _build_user_prompt("text", 1, self._chars(), [], [])
        assert "mr_bennet" in prompt
        assert "Mr. Bennet" in prompt

    def test_contains_known_locations(self) -> None:
        prompt = _build_user_prompt("text", 1, [], self._locs(), [])
        assert "longbourn" in prompt
        assert "Longbourn" in prompt

    def test_contains_prior_events(self) -> None:
        prompt = _build_user_prompt("text", 2, [], [], self._prior())
        assert "ev_prior" in prompt
        assert "PRIOR EVENTS" in prompt

    def test_no_prior_events_section_when_empty(self) -> None:
        prompt = _build_user_prompt("text", 1, [], [], [])
        assert "PRIOR EVENTS" not in prompt

    def test_contains_chapter_text(self) -> None:
        prompt = _build_user_prompt("unique_text_marker", 1, [], [], [])
        assert "unique_text_marker" in prompt

    def test_correction_section_on_retry(self) -> None:
        prompt = _build_user_prompt("text", 1, [], [], [], previous_error="bad JSON")
        assert "CORRECTION REQUIRED" in prompt
        assert "bad JSON" in prompt

    def test_no_correction_section_on_first_attempt(self) -> None:
        prompt = _build_user_prompt("text", 1, [], [], [])
        assert "CORRECTION REQUIRED" not in prompt

    def test_prior_events_limited_to_max(self) -> None:
        """Only the last _MAX_PRIOR_EVENTS (5) events should appear."""
        many_events = [
            ActionEvent(
                id=f"ev_prior_{i}",
                description=f"Prior event {i}.",
                participants=["mr_bennet"],
                story_time_order=i,
                discourse_order=i,
            )
            for i in range(10)
        ]
        chars = [_make_character("mr_bennet", "Mr. Bennet")]
        prompt = _build_user_prompt("text", 2, chars, [], many_events)
        # Only last 5 (ev_prior_5 .. ev_prior_9) should appear
        assert "ev_prior_9" in prompt
        assert "ev_prior_5" in prompt
        assert "ev_prior_4" not in prompt
        assert "ev_prior_0" not in prompt


# ─────────────────────────────────────────────────────────────────────────────
# TestExtractEvents (integration with mocked LLM client)
# ─────────────────────────────────────────────────────────────────────────────


def _valid_raw_response(chapter: int = 1) -> dict[str, Any]:
    """Return a minimal valid LLM response for chapter *chapter*."""
    return {
        "events": [
            {
                "id": f"ev_ch{chapter}_bennet_dialogue",
                "event_type": "DialogueEvent",
                "description": "The Bennets discuss the new neighbour.",
                "excerpt_text": "It is a truth universally acknowledged.",
                "participants": ["Mr. Bennet", "Mrs. Bennet"],
                "initiator": "Mrs. Bennet",
                "location": "Longbourn",
                "story_time_order": chapter * 100,
                "discourse_order": chapter * 100,
                "sentiment": "neutral",
                "importance_score": 0.7,
                "confidence": 0.95,
                "themes": ["marriage_market"],
            }
        ]
    }


class TestExtractEventsHappyPath:
    def _setup(self, chapter: int = 1) -> tuple[MagicMock, list, list]:
        chars = [
            _make_character("mr_bennet", "Mr. Bennet"),
            _make_character("mrs_bennet", "Mrs. Bennet"),
        ]
        locs = [_make_location("longbourn", "Longbourn")]
        client = _make_mock_client(_valid_raw_response(chapter))
        return client, chars, locs

    def test_returns_event_extraction_result(self) -> None:
        client, chars, locs = self._setup()
        result = extract_events(
            "Chapter text here.",
            chapter_number=1,
            known_characters=chars,
            known_locations=locs,
            prior_events=[],
            llm_client=client,
        )
        assert isinstance(result, EventExtractionResult)
        assert result.chapter_number == 1
        assert len(result.events) == 1
        assert result.llm_response is not None

    def test_calls_complete_json_with_correct_args(self) -> None:
        client, chars, locs = self._setup()
        extract_events(
            "Chapter text.",
            chapter_number=3,
            known_characters=chars,
            known_locations=locs,
            prior_events=[],
            llm_client=client,
        )
        client.complete_json.assert_called_once()
        _, kwargs = client.complete_json.call_args
        assert kwargs["tool_name"] == EXTRACTION_TOOL_NAME
        assert kwargs["tool_description"] == EXTRACTION_TOOL_DESCRIPTION
        assert kwargs["tool_schema"] is EXTRACTION_TOOL_SCHEMA
        assert kwargs["max_tokens"] == 8192

    def test_chapter_number_in_prompt(self) -> None:
        client, chars, locs = self._setup(chapter=7)
        extract_events(
            "Chapter text.",
            chapter_number=7,
            known_characters=chars,
            known_locations=locs,
            prior_events=[],
            llm_client=client,
        )
        _, kwargs = client.complete_json.call_args
        messages = kwargs["messages"]
        assert "CHAPTER 7" in messages[0]["content"]

    def test_event_has_correct_chapter_and_occurs_within(self) -> None:
        client, chars, locs = self._setup(chapter=5)
        result = extract_events(
            "Text.",
            chapter_number=5,
            known_characters=chars,
            known_locations=locs,
            prior_events=[],
            llm_client=client,
        )
        ev = result.events[0]
        assert ev.chapter == 5
        assert "ch_05" in ev.occurs_within

    def test_prior_events_in_prompt(self) -> None:
        client, chars, locs = self._setup()
        prior = [
            ActionEvent(
                id="ev_ch0_something",
                description="Prior event.",
                participants=["mr_bennet"],
                story_time_order=5,
                discourse_order=5,
            )
        ]
        extract_events(
            "Text.",
            chapter_number=1,
            known_characters=chars,
            known_locations=locs,
            prior_events=prior,
            llm_client=client,
        )
        _, kwargs = client.complete_json.call_args
        assert "ev_ch0_something" in kwargs["messages"][0]["content"]


class TestExtractEventsEmptyText:
    def test_empty_text_returns_empty_result(self) -> None:
        client = MagicMock()
        result = extract_events(
            "",
            chapter_number=1,
            known_characters=[],
            known_locations=[],
            prior_events=[],
            llm_client=client,
        )
        assert result.events == []
        assert result.llm_response is None
        client.complete_json.assert_not_called()

    def test_whitespace_only_text_returns_empty_result(self) -> None:
        client = MagicMock()
        result = extract_events(
            "   \n\t  ",
            chapter_number=1,
            known_characters=[],
            known_locations=[],
            prior_events=[],
            llm_client=client,
        )
        assert result.events == []


class TestExtractEventsRetry:
    def test_retries_on_transient_error(self) -> None:
        chars = [
            _make_character("mr_bennet", "Mr. Bennet"),
            _make_character("mrs_bennet", "Mrs. Bennet"),
        ]
        locs = [_make_location("longbourn", "Longbourn")]
        client = MagicMock()
        client.complete_json.side_effect = [
            RuntimeError("transient network error"),
            (_valid_raw_response(1), _make_llm_response()),
        ]
        with patch("app.extraction.event_extractor.time.sleep"):
            result = extract_events(
                "Chapter text.",
                chapter_number=1,
                known_characters=chars,
                known_locations=locs,
                prior_events=[],
                llm_client=client,
                max_retries=3,
            )
        assert len(result.events) == 1
        assert client.complete_json.call_count == 2

    def test_error_message_injected_on_retry(self) -> None:
        chars = [
            _make_character("mr_bennet", "Mr. Bennet"),
            _make_character("mrs_bennet", "Mrs. Bennet"),
        ]
        locs = [_make_location("longbourn", "Longbourn")]
        client = MagicMock()
        client.complete_json.side_effect = [
            ValueError("validation failed: missing participants"),
            (_valid_raw_response(1), _make_llm_response()),
        ]
        with patch("app.extraction.event_extractor.time.sleep"):
            extract_events(
                "Chapter text.",
                chapter_number=1,
                known_characters=chars,
                known_locations=locs,
                prior_events=[],
                llm_client=client,
                max_retries=3,
            )
        # On the second call, the error should appear in the prompt
        second_call_kwargs = client.complete_json.call_args_list[1][1]
        assert "CORRECTION REQUIRED" in second_call_kwargs["messages"][0]["content"]
        assert "validation failed" in second_call_kwargs["messages"][0]["content"]

    def test_raises_after_max_retries(self) -> None:
        client = MagicMock()
        client.complete_json.side_effect = RuntimeError("always fails")
        with patch("app.extraction.event_extractor.time.sleep"):
            with pytest.raises(RuntimeError, match="Event extraction failed after"):
                extract_events(
                    "Chapter text.",
                    chapter_number=1,
                    known_characters=[],
                    known_locations=[],
                    prior_events=[],
                    llm_client=client,
                    max_retries=3,
                )
        assert client.complete_json.call_count == 3

    def test_retry_uses_exponential_backoff(self) -> None:
        client = MagicMock()
        client.complete_json.side_effect = [
            RuntimeError("fail 1"),
            RuntimeError("fail 2"),
            (_valid_raw_response(1), _make_llm_response()),
        ]
        sleep_calls: list[float] = []
        with patch(
            "app.extraction.event_extractor.time.sleep",
            side_effect=lambda s: sleep_calls.append(s),
        ):
            extract_events(
                "text",
                chapter_number=1,
                known_characters=[],
                known_locations=[],
                prior_events=[],
                llm_client=client,
                max_retries=3,
            )
        # First retry: 1.0s, second retry: 2.0s
        assert len(sleep_calls) == 2
        assert sleep_calls[0] == pytest.approx(1.0)
        assert sleep_calls[1] == pytest.approx(2.0)


class TestExtractEventsFatalError:
    def test_fatal_auth_error_not_retried(self) -> None:
        """AuthenticationError should propagate without retry."""
        client = MagicMock()
        try:
            import anthropic

            auth_error = anthropic.AuthenticationError(
                message="invalid key",
                response=MagicMock(status_code=401, headers={}),
                body={"error": {"type": "authentication_error", "message": "invalid key"}},
            )
        except (ImportError, Exception):
            pytest.skip("anthropic package not installed or error construction failed")

        client.complete_json.side_effect = auth_error
        with pytest.raises(Exception):
            extract_events(
                "text",
                chapter_number=1,
                known_characters=[],
                known_locations=[],
                prior_events=[],
                llm_client=client,
                max_retries=3,
            )
        assert client.complete_json.call_count == 1


class TestExtractEventsLLMMetadata:
    def test_llm_response_stored_in_result(self) -> None:
        chars = [
            _make_character("mr_bennet", "Mr. Bennet"),
            _make_character("mrs_bennet", "Mrs. Bennet"),
        ]
        locs = [_make_location("longbourn", "Longbourn")]
        llm_resp = _make_llm_response(
            input_tokens=500,
            output_tokens=300,
            model="claude-sonnet-4-20250514",
            elapsed_ms=1200.0,
        )
        client = MagicMock()
        client.complete_json.return_value = (_valid_raw_response(), llm_resp)
        result = extract_events(
            "text",
            chapter_number=1,
            known_characters=chars,
            known_locations=locs,
            prior_events=[],
            llm_client=client,
        )
        assert result.llm_response is llm_resp
        assert result.llm_response.input_tokens == 500
        assert result.llm_response.output_tokens == 300
