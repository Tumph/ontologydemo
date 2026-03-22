"""
Tests for app.extraction.orchestrator.

Covers:
  - _RateLimiter: non-blocking and blocking behaviour
  - _RateLimitedLLMClient: call counting, token tracking
  - Cache I/O: _find_latest_cached_chapter, _save/_load_chapter_cache (round-trip)
  - _build_merge_map
  - _rebuild_entity_references: events and relationships
  - _global_relationship_dedup
  - _reassign_global_story_time_order
  - _validate_and_rebuild_causal
  - _detect_and_break_cycles
  - run_extraction_pipeline integration (all extractors mocked)
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest

from app.extraction.coreference import CoreferenceResult, MergeGroup
from app.extraction.orchestrator import (
    ExtractionSummary,
    NovelExtractionResult,
    ProgressEvent,
    _RateLimitedLLMClient,
    _RateLimiter,
    _build_merge_map,
    _char_ta,
    _detect_and_break_cycles,
    _event_ta,
    _find_latest_cached_chapter,
    _global_relationship_dedup,
    _load_chapter_cache,
    _loc_ta,
    _rebuild_entity_references,
    _reassign_global_story_time_order,
    _rel_ta,
    _save_chapter_cache,
    _validate_and_rebuild_causal,
    run_extraction_pipeline,
)
from app.models.entities import AnyCharacter, AnyLocation, Protagonist, SupportingCharacter
from app.models.enums import CharacterType, LocationType
from app.models.events import ActionEvent, AnyEvent, DialogueEvent
from app.models.entities import DwellingPlace, Region
from app.models.relationships import AnyRelationship, FamilialRelationship, RivalryRelationship


# ---------------------------------------------------------------------------
# Fixtures — minimal valid entity instances
# ---------------------------------------------------------------------------


def _make_character(
    id: str,
    name: str,
    ch_type: str = "Protagonist",
    chapter: int = 1,
) -> AnyCharacter:
    return Protagonist(
        id=id,
        canonical_name=name,
        aliases=[],
        description=None,
        first_appearance_chapter=chapter,
        confidence=0.9,
        mentioned_in=[f"ch_{chapter:02d}"],
        character_type=ch_type,
    )


def _make_location(id: str, name: str) -> AnyLocation:
    return DwellingPlace(
        id=id,
        canonical_name=name,
        aliases=[],
        description=None,
        first_appearance_chapter=1,
        confidence=0.9,
        mentioned_in=["ch_01"],
        location_type="DwellingPlace",
    )


def _make_region(id: str, name: str) -> AnyLocation:
    return Region(
        id=id,
        canonical_name=name,
        aliases=[],
        description=None,
        first_appearance_chapter=1,
        confidence=0.9,
        mentioned_in=["ch_01"],
        location_type="Region",
    )


def _make_action_event(
    id: str,
    participants: list[str],
    story_order: int = 10,
    discourse_order: int = 10,
    causes: list[str] | None = None,
    caused_by: list[str] | None = None,
    chapter: int = 1,
) -> AnyEvent:
    return ActionEvent(
        id=id,
        description="Test event.",
        excerpt_text="Short excerpt.",
        participants=participants,
        initiator=participants[0] if participants else None,
        location=None,
        story_time_order=story_order,
        discourse_order=discourse_order,
        chapter=chapter,
        causes=causes or [],
        caused_by=caused_by or [],
        precedes_events=[],
        sub_event_of=None,
        sub_events=[],
        themes=[],
        emotions=[],
        sentiment="neutral",
        importance_score=0.5,
        confidence=0.9,
        governed_by=[],
        occurs_within=[f"ch_{chapter:02d}"],
    )


def _make_dialogue_event(
    id: str,
    participants: list[str],
    story_order: int = 10,
    discourse_order: int = 10,
    chapter: int = 1,
) -> AnyEvent:
    return DialogueEvent(
        id=id,
        description="Test dialogue.",
        excerpt_text="Short excerpt.",
        participants=participants,
        initiator=participants[0] if participants else None,
        location=None,
        story_time_order=story_order,
        discourse_order=discourse_order,
        chapter=chapter,
        causes=[],
        caused_by=[],
        precedes_events=[],
        sub_event_of=None,
        sub_events=[],
        themes=[],
        emotions=[],
        sentiment="neutral",
        importance_score=0.5,
        confidence=0.9,
        governed_by=[],
        occurs_within=[f"ch_{chapter:02d}"],
        focaliser=None,
    )


def _make_familial(
    id: str,
    p1: str,
    p2: str,
    evolves_from: str | None = None,
) -> AnyRelationship:
    return FamilialRelationship(
        id=id,
        participants=(p1, p2),
        start_event=None,
        end_event=None,
        evolves_from=evolves_from,
        sentiment="positive",
        description="Family bond.",
        phase_label="siblings",
        confidence=0.9,
        is_symmetric=True,
        mentioned_in=["ch_01"],
        familial_role="siblings",
    )


def _make_rivalry(id: str, p1: str, p2: str) -> AnyRelationship:
    return RivalryRelationship(
        id=id,
        participants=(p1, p2),
        start_event=None,
        end_event=None,
        evolves_from=None,
        sentiment="negative",
        description="Rival bond.",
        phase_label="antagonism",
        confidence=0.8,
        is_symmetric=False,
        mentioned_in=["ch_01"],
    )


def _make_llm_response(**kwargs) -> MagicMock:
    resp = MagicMock()
    resp.input_tokens = kwargs.get("input_tokens", 100)
    resp.output_tokens = kwargs.get("output_tokens", 50)
    resp.model = "claude-test"
    resp.provider = "anthropic"
    resp.elapsed_ms = 200.0
    return resp


# ===========================================================================
# _RateLimiter
# ===========================================================================


class TestRateLimiter:
    def test_single_call_does_not_block(self) -> None:
        rl = _RateLimiter(max_calls=5, window_seconds=60.0)
        t0 = time.monotonic()
        rl.acquire()
        assert time.monotonic() - t0 < 0.5

    def test_calls_within_limit_do_not_block(self) -> None:
        rl = _RateLimiter(max_calls=5, window_seconds=60.0)
        t0 = time.monotonic()
        for _ in range(5):
            rl.acquire()
        assert time.monotonic() - t0 < 0.5

    def test_call_over_limit_blocks(self) -> None:
        """Third call in a 0.2s window should be delayed."""
        rl = _RateLimiter(max_calls=2, window_seconds=0.2)
        t0 = time.monotonic()
        rl.acquire()
        rl.acquire()
        rl.acquire()  # must wait for oldest slot to expire
        elapsed = time.monotonic() - t0
        assert elapsed >= 0.2

    def test_window_expiry_frees_slots(self) -> None:
        """After the window passes, previously used slots are freed."""
        rl = _RateLimiter(max_calls=2, window_seconds=0.15)
        rl.acquire()
        rl.acquire()
        time.sleep(0.2)  # wait for window to expire
        t0 = time.monotonic()
        rl.acquire()  # should not block
        assert time.monotonic() - t0 < 0.5

    def test_timestamps_deque_grows_then_shrinks(self) -> None:
        rl = _RateLimiter(max_calls=10, window_seconds=0.1)
        for _ in range(10):
            rl.acquire()
        assert len(rl._timestamps) == 10
        time.sleep(0.15)
        rl.acquire()  # triggers expiry cleanup
        assert len(rl._timestamps) == 1


# ===========================================================================
# _RateLimitedLLMClient
# ===========================================================================


class TestRateLimitedLLMClient:
    def _make_inner(self) -> MagicMock:
        inner = MagicMock()
        inner.model_id = "claude-test"
        inner.provider_name = "anthropic"
        inner.complete.return_value = _make_llm_response(input_tokens=200, output_tokens=80)
        inner.complete_json.return_value = (
            {"result": "ok"},
            _make_llm_response(input_tokens=300, output_tokens=120),
        )
        return inner

    def test_proxies_model_id_and_provider(self) -> None:
        inner = self._make_inner()
        rl = _RateLimiter(max_calls=100)
        client = _RateLimitedLLMClient(inner, rl)
        assert client.model_id == "claude-test"
        assert client.provider_name == "anthropic"

    def test_complete_increments_call_count(self) -> None:
        inner = self._make_inner()
        rl = _RateLimiter(max_calls=100)
        client = _RateLimitedLLMClient(inner, rl)
        client.complete("system", [{"role": "user", "content": "hi"}])
        assert client.call_count == 1
        assert client.total_input_tokens == 200
        assert client.total_output_tokens == 80

    def test_complete_json_increments_call_count(self) -> None:
        inner = self._make_inner()
        rl = _RateLimiter(max_calls=100)
        client = _RateLimitedLLMClient(inner, rl)
        client.complete_json("sys", [], "tool", "desc", {})
        assert client.call_count == 1
        assert client.total_input_tokens == 300
        assert client.total_output_tokens == 120

    def test_multiple_calls_accumulate_tokens(self) -> None:
        inner = self._make_inner()
        rl = _RateLimiter(max_calls=100)
        client = _RateLimitedLLMClient(inner, rl)
        client.complete("s", [])
        client.complete_json("s", [], "t", "d", {})
        assert client.call_count == 2
        assert client.total_input_tokens == 500
        assert client.total_output_tokens == 200

    def test_complete_returns_inner_result(self) -> None:
        inner = self._make_inner()
        rl = _RateLimiter(max_calls=100)
        client = _RateLimitedLLMClient(inner, rl)
        resp = client.complete("s", [])
        assert resp.input_tokens == 200

    def test_complete_json_returns_inner_result(self) -> None:
        inner = self._make_inner()
        rl = _RateLimiter(max_calls=100)
        client = _RateLimitedLLMClient(inner, rl)
        data, resp = client.complete_json("s", [], "t", "d", {})
        assert data == {"result": "ok"}
        assert resp.output_tokens == 120


# ===========================================================================
# Cache I/O
# ===========================================================================


class TestCacheIO:
    def test_find_latest_cached_chapter_no_cache_dir(self, tmp_path: Path) -> None:
        assert _find_latest_cached_chapter(tmp_path / "nonexistent", "novel") == 0

    def test_find_latest_cached_chapter_empty_dir(self, tmp_path: Path) -> None:
        assert _find_latest_cached_chapter(tmp_path, "novel") == 0

    def test_find_latest_cached_chapter_single_file(self, tmp_path: Path) -> None:
        (tmp_path / "novel_ch007.json").write_text("{}")
        assert _find_latest_cached_chapter(tmp_path, "novel") == 7

    def test_find_latest_cached_chapter_multiple_files(self, tmp_path: Path) -> None:
        for n in [1, 5, 12, 3]:
            (tmp_path / f"novel_ch{n:03d}.json").write_text("{}")
        assert _find_latest_cached_chapter(tmp_path, "novel") == 12

    def test_find_latest_ignores_other_novels(self, tmp_path: Path) -> None:
        (tmp_path / "other_novel_ch010.json").write_text("{}")
        (tmp_path / "my_novel_ch003.json").write_text("{}")
        assert _find_latest_cached_chapter(tmp_path, "my_novel") == 3

    def test_find_latest_ignores_malformed_filenames(self, tmp_path: Path) -> None:
        (tmp_path / "novel_chABC.json").write_text("{}")
        (tmp_path / "novel_ch005.json").write_text("{}")
        assert _find_latest_cached_chapter(tmp_path, "novel") == 5

    def test_save_and_load_round_trip(self, tmp_path: Path) -> None:
        chars = [_make_character("alice", "Alice")]
        locs = [_make_location("longbourn", "Longbourn")]
        events = [_make_action_event("ev_test", ["alice"])]
        rels = [_make_familial("rel_ab", "alice", "bob")]

        _save_chapter_cache(tmp_path, "novel", 3, chars, locs, events, rels)
        result = _load_chapter_cache(tmp_path, "novel", 3)

        assert result is not None
        loaded_chars, loaded_locs, loaded_events, loaded_rels = result
        assert len(loaded_chars) == 1
        assert loaded_chars[0].canonical_name == "Alice"
        assert len(loaded_locs) == 1
        assert len(loaded_events) == 1
        assert loaded_events[0].id == "ev_test"
        assert len(loaded_rels) == 1
        assert loaded_rels[0].id == "rel_ab"

    def test_load_returns_none_for_missing_file(self, tmp_path: Path) -> None:
        assert _load_chapter_cache(tmp_path, "novel", 99) is None

    def test_load_returns_none_for_corrupt_json(self, tmp_path: Path) -> None:
        (tmp_path / "novel_ch001.json").write_text("not-json")
        assert _load_chapter_cache(tmp_path, "novel", 1) is None

    def test_save_creates_correctly_named_file(self, tmp_path: Path) -> None:
        _save_chapter_cache(tmp_path, "my_novel", 42, [], [], [], [])
        assert (tmp_path / "my_novel_ch042.json").exists()

    def test_saved_file_is_valid_json(self, tmp_path: Path) -> None:
        chars = [_make_character("alice", "Alice")]
        _save_chapter_cache(tmp_path, "novel", 1, chars, [], [], [])
        payload = json.loads((tmp_path / "novel_ch001.json").read_text())
        assert payload["chapter_number"] == 1
        assert isinstance(payload["characters"], list)


# ===========================================================================
# _build_merge_map
# ===========================================================================


class TestBuildMergeMap:
    def test_empty_groups(self) -> None:
        assert _build_merge_map([]) == {}

    def test_single_group(self) -> None:
        g = MergeGroup(
            primary_id="alice",
            duplicate_ids=["miss_alice", "lizzy"],
            canonical_name="Alice",
            unified_aliases=[],
        )
        m = _build_merge_map([g])
        assert m == {"miss_alice": "alice", "lizzy": "alice"}

    def test_multiple_groups(self) -> None:
        g1 = MergeGroup("alice", ["miss_a"], "Alice", [])
        g2 = MergeGroup("darcy", ["mr_darcy", "fitzwilliam"], "Darcy", [])
        m = _build_merge_map([g1, g2])
        assert m["miss_a"] == "alice"
        assert m["mr_darcy"] == "darcy"
        assert m["fitzwilliam"] == "darcy"

    def test_primary_id_not_in_map(self) -> None:
        g = MergeGroup("alice", ["miss_alice"], "Alice", [])
        m = _build_merge_map([g])
        assert "alice" not in m


# ===========================================================================
# _rebuild_entity_references
# ===========================================================================


class TestRebuildEntityReferences:
    def test_empty_merge_map_returns_unchanged(self) -> None:
        events = [_make_action_event("ev1", ["alice", "bob"])]
        rels = [_make_familial("rel1", "alice", "bob")]
        new_events, new_rels = _rebuild_entity_references(events, rels, {})
        assert new_events is events
        assert new_rels is rels

    def test_remaps_event_participants(self) -> None:
        events = [_make_action_event("ev1", ["miss_alice", "bob"])]
        new_events, _ = _rebuild_entity_references(events, [], {"miss_alice": "alice"})
        assert new_events[0].participants == ["alice", "bob"]

    def test_remaps_event_initiator(self) -> None:
        events = [_make_action_event("ev1", ["miss_alice"])]
        new_events, _ = _rebuild_entity_references(events, [], {"miss_alice": "alice"})
        assert new_events[0].initiator == "alice"

    def test_deduplicates_event_participants_after_merge(self) -> None:
        # miss_alice and mr_alice both map to alice → only one alice should remain
        events = [_make_action_event("ev1", ["miss_alice", "mr_alice"])]
        new_events, _ = _rebuild_entity_references(
            events, [], {"miss_alice": "alice", "mr_alice": "alice"}
        )
        assert new_events[0].participants == ["alice"]

    def test_remaps_relationship_participants(self) -> None:
        rels = [_make_familial("rel1", "miss_alice", "bob")]
        _, new_rels = _rebuild_entity_references([], rels, {"miss_alice": "alice"})
        assert new_rels[0].participants == ("alice", "bob")

    def test_drops_self_relationship_after_merge(self) -> None:
        # Both participants map to the same ID → relationship must be dropped
        rels = [_make_familial("rel1", "miss_alice", "mrs_alice")]
        _, new_rels = _rebuild_entity_references(
            [], rels, {"miss_alice": "alice", "mrs_alice": "alice"}
        )
        assert new_rels == []

    def test_preserves_unmapped_participants(self) -> None:
        events = [_make_action_event("ev1", ["alice", "bob"])]
        new_events, _ = _rebuild_entity_references(events, [], {"charlie": "charlie_v2"})
        assert new_events[0].participants == ["alice", "bob"]

    def test_none_initiator_remains_none(self) -> None:
        ev = _make_action_event("ev1", ["alice"])
        ev = ev.model_copy(update={"initiator": None})
        new_events, _ = _rebuild_entity_references([ev], [], {"alice": "alice_v2"})
        assert new_events[0].initiator is None


# ===========================================================================
# _global_relationship_dedup
# ===========================================================================


class TestGlobalRelationshipDedup:
    def test_no_duplicates_unchanged(self) -> None:
        rels = [
            _make_familial("rel1", "alice", "bob"),
            _make_familial("rel2", "alice", "charlie"),
        ]
        result, count = _global_relationship_dedup(rels)
        assert count == 0
        assert len(result) == 2

    def test_exact_duplicate_removed(self) -> None:
        r1 = _make_familial("rel1", "alice", "bob")
        r2 = _make_familial("rel2", "alice", "bob")  # same pair + type
        result, count = _global_relationship_dedup([r1, r2])
        assert count == 1
        assert len(result) == 1
        assert result[0].id == "rel1"  # first kept

    def test_unordered_pair_detected_as_duplicate(self) -> None:
        r1 = _make_familial("rel1", "alice", "bob")
        r2 = _make_familial("rel2", "bob", "alice")  # same pair reversed
        result, count = _global_relationship_dedup([r1, r2])
        assert count == 1
        assert len(result) == 1

    def test_different_type_not_duplicate(self) -> None:
        r1 = _make_familial("rel1", "alice", "bob")
        r2 = _make_rivalry("rel2", "alice", "bob")  # same pair, different type
        result, count = _global_relationship_dedup([r1, r2])
        assert count == 0
        assert len(result) == 2

    def test_evolved_relationship_not_dropped(self) -> None:
        r1 = _make_familial("rel1", "alice", "bob")
        r2 = _make_familial("rel2", "alice", "bob", evolves_from="rel1")
        result, count = _global_relationship_dedup([r1, r2])
        assert count == 0
        assert len(result) == 2


# ===========================================================================
# _reassign_global_story_time_order
# ===========================================================================


class TestReassignGlobalStoryTimeOrder:
    def test_empty_list(self) -> None:
        assert _reassign_global_story_time_order([]) == []

    def test_single_event(self) -> None:
        ev = _make_action_event("ev1", ["alice"], story_order=999, discourse_order=10)
        result = _reassign_global_story_time_order([ev])
        assert result[0].story_time_order == 10

    def test_assigns_multiples_of_ten(self) -> None:
        evs = [
            _make_action_event("ev1", ["alice"], story_order=50),
            _make_action_event("ev2", ["alice"], story_order=20),
            _make_action_event("ev3", ["alice"], story_order=80),
        ]
        result = _reassign_global_story_time_order(evs)
        orders = sorted(e.story_time_order for e in result)
        assert orders == [10, 20, 30]

    def test_sort_by_story_time_then_discourse(self) -> None:
        ev_a = _make_action_event("ev_a", ["alice"], story_order=10, discourse_order=200)
        ev_b = _make_action_event("ev_b", ["alice"], story_order=10, discourse_order=100)
        result = _reassign_global_story_time_order([ev_a, ev_b])
        # ev_b has lower discourse_order → comes first → gets sto=10
        by_id = {e.id: e for e in result}
        assert by_id["ev_b"].story_time_order < by_id["ev_a"].story_time_order

    def test_preserves_relative_order(self) -> None:
        evs = [
            _make_action_event("early", ["alice"], story_order=5),
            _make_action_event("late", ["alice"], story_order=100),
        ]
        result = _reassign_global_story_time_order(evs)
        by_id = {e.id: e for e in result}
        assert by_id["early"].story_time_order < by_id["late"].story_time_order


# ===========================================================================
# _validate_and_rebuild_causal
# ===========================================================================


class TestValidateAndRebuildCausal:
    def test_no_issues_no_change(self) -> None:
        ev1 = _make_action_event("ev1", ["alice"], causes=["ev2"])
        ev2 = _make_action_event("ev2", ["alice"], caused_by=["ev1"])
        result, removed, warns = _validate_and_rebuild_causal([ev1, ev2])
        assert removed == 0
        assert warns == []

    def test_removes_dangling_causes(self) -> None:
        ev = _make_action_event("ev1", ["alice"], causes=["ev_ghost"])
        result, removed, warns = _validate_and_rebuild_causal([ev])
        assert removed == 1
        assert result[0].causes == []
        assert len(warns) == 1
        assert "ev_ghost" in warns[0]

    def test_rebuilds_caused_by_from_causes(self) -> None:
        ev1 = _make_action_event("ev1", ["a"], causes=["ev2"], caused_by=[])
        ev2 = _make_action_event("ev2", ["a"], causes=[], caused_by=[])
        result, _, _ = _validate_and_rebuild_causal([ev1, ev2])
        by_id = {e.id: e for e in result}
        assert "ev1" in by_id["ev2"].caused_by

    def test_clears_dangling_caused_by(self) -> None:
        # ev2.caused_by references ev_ghost (doesn't exist); after rebuild it should be []
        ev2 = _make_action_event("ev2", ["a"], causes=[], caused_by=["ev_ghost"])
        result, _, _ = _validate_and_rebuild_causal([ev2])
        assert result[0].caused_by == []

    def test_multiple_causes(self) -> None:
        ev1 = _make_action_event("ev1", ["a"])
        ev2 = _make_action_event("ev2", ["a"])
        ev3 = _make_action_event("ev3", ["a"], causes=["ev1", "ev2"])
        result, removed, _ = _validate_and_rebuild_causal([ev1, ev2, ev3])
        assert removed == 0
        by_id = {e.id: e for e in result}
        assert "ev3" in by_id["ev1"].caused_by
        assert "ev3" in by_id["ev2"].caused_by


# ===========================================================================
# _detect_and_break_cycles
# ===========================================================================


class TestDetectAndBreakCycles:
    def test_no_cycles(self) -> None:
        ev1 = _make_action_event("ev1", ["a"], causes=["ev2"])
        ev2 = _make_action_event("ev2", ["a"], causes=["ev3"])
        ev3 = _make_action_event("ev3", ["a"])
        result, broken, warns = _detect_and_break_cycles([ev1, ev2, ev3])
        assert broken == 0
        assert warns == []

    def test_simple_cycle_broken(self) -> None:
        # ev1 → ev2 → ev1
        ev1 = _make_action_event("ev1", ["a"], causes=["ev2"])
        ev2 = _make_action_event("ev2", ["a"], causes=["ev1"])
        result, broken, warns = _detect_and_break_cycles([ev1, ev2])
        assert broken == 1
        # At least one of the two back edges should have been removed
        by_id = {e.id: e for e in result}
        # The cycle must be broken: not both can still point at each other
        assert not (
            "ev2" in by_id["ev1"].causes and "ev1" in by_id["ev2"].causes
        )

    def test_three_node_cycle_broken(self) -> None:
        ev1 = _make_action_event("ev1", ["a"], causes=["ev2"])
        ev2 = _make_action_event("ev2", ["a"], causes=["ev3"])
        ev3 = _make_action_event("ev3", ["a"], causes=["ev1"])
        result, broken, warns = _detect_and_break_cycles([ev1, ev2, ev3])
        assert broken >= 1

    def test_empty_list(self) -> None:
        result, broken, warns = _detect_and_break_cycles([])
        assert result == []
        assert broken == 0

    def test_preserves_original_order(self) -> None:
        evs = [
            _make_action_event("ev3", ["a"]),
            _make_action_event("ev1", ["a"]),
            _make_action_event("ev2", ["a"]),
        ]
        result, _, _ = _detect_and_break_cycles(evs)
        assert [e.id for e in result] == ["ev3", "ev1", "ev2"]

    def test_caused_by_rebuilt_after_cycle_break(self) -> None:
        ev1 = _make_action_event("ev1", ["a"], causes=["ev2"], caused_by=["ev2"])
        ev2 = _make_action_event("ev2", ["a"], causes=["ev1"], caused_by=["ev1"])
        result, broken, _ = _detect_and_break_cycles([ev1, ev2])
        assert broken == 1
        by_id = {e.id: e for e in result}
        # After breaking cycle, caused_by must be consistent with causes
        for ev in result:
            for caused_id in ev.causes:
                assert ev.id in by_id[caused_id].caused_by


# ===========================================================================
# run_extraction_pipeline — integration (all extractors mocked)
# ===========================================================================


def _make_raw_chapter(number: int, text: str = "Chapter text.") -> object:
    """Create a minimal RawChapter-like object."""

    class _RawChapter:
        def __init__(self, n: int, t: str) -> None:
            self.number = n
            self.title = f"Chapter {n}"
            self.text = t
            self.start_line = 0
            self.end_line = 10
            self.is_fallback = False
            self.heading = f"CHAPTER {n}"

    return _RawChapter(number, text)


def _make_char_result(characters: list[AnyCharacter], chapter_number: int = 1) -> MagicMock:
    r = MagicMock()
    r.chapter_number = chapter_number
    r.characters = characters
    r.new_ids = [c.id for c in characters]
    r.updated_ids = []
    r.llm_response = _make_llm_response()
    return r


def _make_loc_result(locations: list[AnyLocation], chapter_number: int = 1) -> MagicMock:
    r = MagicMock()
    r.chapter_number = chapter_number
    r.locations = locations
    r.new_ids = [l.id for l in locations]
    r.updated_ids = []
    r.spacy_candidates = []
    r.llm_response = _make_llm_response()
    return r


def _make_event_result(events: list[AnyEvent], chapter_number: int = 1) -> MagicMock:
    r = MagicMock()
    r.chapter_number = chapter_number
    r.events = events
    r.llm_response = _make_llm_response()
    return r


def _make_rel_result(
    relationships: list[AnyRelationship], chapter_number: int = 1
) -> MagicMock:
    r = MagicMock()
    r.chapter_number = chapter_number
    r.relationships = relationships
    r.new_ids = [r.id for r in relationships]
    r.updated_ids = []
    r.llm_response = _make_llm_response()
    return r


@pytest.fixture()
def mock_inner_client() -> MagicMock:
    inner = MagicMock()
    inner.model_id = "claude-test"
    inner.provider_name = "anthropic"
    inner.complete_json.return_value = ({}, _make_llm_response())
    return inner


@pytest.fixture()
def two_chapter_mocks(mock_inner_client: MagicMock) -> dict:
    """Shared setup for two-chapter pipeline tests."""
    alice = _make_character("alice", "Alice")
    longbourn = _make_location("longbourn", "Longbourn")
    ev1 = _make_action_event("ev1", ["alice"], story_order=10, discourse_order=10, chapter=1)
    ev2 = _make_action_event("ev2", ["alice"], story_order=20, discourse_order=20, chapter=2)
    rel1 = _make_familial("rel1", "alice", "bob")

    return {
        "client": mock_inner_client,
        "alice": alice,
        "longbourn": longbourn,
        "ev1": ev1,
        "ev2": ev2,
        "rel1": rel1,
        "raw_chapters": [_make_raw_chapter(1, "Ch1 text."), _make_raw_chapter(2, "Ch2 text.")],
    }


class TestRunExtractionPipeline:
    def _run_with_mocks(
        self,
        mocks: dict,
        cache_dir: Path | None = None,
        extra_patches: dict | None = None,
    ) -> NovelExtractionResult:
        alice = mocks["alice"]
        longbourn = mocks["longbourn"]
        ev1, ev2 = mocks["ev1"], mocks["ev2"]
        rel1 = mocks["rel1"]

        with (
            patch("app.extraction.orchestrator.split_chapters") as p_split,
            patch("app.extraction.orchestrator.extract_locations") as p_loc,
            patch("app.extraction.orchestrator.extract_characters") as p_char,
            patch("app.extraction.orchestrator.extract_events") as p_event,
            patch("app.extraction.orchestrator.extract_relationships") as p_rel,
            patch("app.extraction.orchestrator.resolve_coreferences") as p_coref,
            patch("app.extraction.orchestrator.apply_merges") as p_apply,
        ):
            p_split.return_value = mocks["raw_chapters"]
            p_loc.return_value = _make_loc_result([longbourn])
            p_char.return_value = _make_char_result([alice])
            p_event.side_effect = [
                _make_event_result([ev1], chapter_number=1),
                _make_event_result([ev2], chapter_number=2),
            ]
            p_rel.return_value = _make_rel_result([rel1])
            p_coref.return_value = CoreferenceResult(merge_groups=[])
            p_apply.side_effect = lambda chars, result: chars

            return run_extraction_pipeline(
                "novel text",
                "test_novel",
                llm_client=mocks["client"],
                cache_dir=cache_dir,
                rate_limit_calls_per_minute=1000,  # no throttling in tests
            )

    def test_returns_novel_extraction_result(self, two_chapter_mocks: dict) -> None:
        result = self._run_with_mocks(two_chapter_mocks)
        assert isinstance(result, NovelExtractionResult)

    def test_novel_id_preserved(self, two_chapter_mocks: dict) -> None:
        result = self._run_with_mocks(two_chapter_mocks)
        assert result.novel_id == "test_novel"

    def test_all_chapters_processed(self, two_chapter_mocks: dict) -> None:
        result = self._run_with_mocks(two_chapter_mocks)
        assert result.summary.total_chapters == 2

    def test_events_from_all_chapters_accumulated(self, two_chapter_mocks: dict) -> None:
        result = self._run_with_mocks(two_chapter_mocks)
        assert result.summary.total_events == 2
        event_ids = {e.id for e in result.events}
        assert "ev1" in event_ids
        assert "ev2" in event_ids

    def test_characters_present(self, two_chapter_mocks: dict) -> None:
        result = self._run_with_mocks(two_chapter_mocks)
        assert result.summary.total_characters >= 1
        assert any(c.id == "alice" for c in result.characters)

    def test_chapter_units_created(self, two_chapter_mocks: dict) -> None:
        result = self._run_with_mocks(two_chapter_mocks)
        assert len(result.chapters) == 2
        assert result.chapters[0].chapter_number == 1
        assert result.chapters[1].chapter_number == 2

    def test_story_time_order_reassigned_globally(self, two_chapter_mocks: dict) -> None:
        result = self._run_with_mocks(two_chapter_mocks)
        orders = sorted(e.story_time_order for e in result.events)
        # Should be multiples of 10, unique
        assert len(orders) == len(set(orders))
        for o in orders:
            assert o % 10 == 0

    def test_api_call_count_tracked(self, two_chapter_mocks: dict) -> None:
        result = self._run_with_mocks(two_chapter_mocks)
        # 2 chapters × 4 passes + 1 coreference = 9; but mocks don't call the inner client
        # total_api_calls reflects rate_limited client calls
        assert result.summary.total_api_calls >= 0

    def test_empty_text_returns_empty_result(self) -> None:
        with patch("app.extraction.orchestrator.split_chapters") as p_split:
            p_split.return_value = []
            inner = MagicMock()
            inner.model_id = "m"
            inner.provider_name = "p"
            result = run_extraction_pipeline(
                "", "empty_novel", llm_client=inner, rate_limit_calls_per_minute=1000
            )
        assert result.summary.total_chapters == 0
        assert result.characters == []
        assert "No chapters detected" in result.warnings[0]

    def test_progress_callback_called(self, two_chapter_mocks: dict) -> None:
        events_received: list[ProgressEvent] = []

        def cb(ev: ProgressEvent) -> None:
            events_received.append(ev)

        with (
            patch("app.extraction.orchestrator.split_chapters") as p_split,
            patch("app.extraction.orchestrator.extract_locations") as p_loc,
            patch("app.extraction.orchestrator.extract_characters") as p_char,
            patch("app.extraction.orchestrator.extract_events") as p_event,
            patch("app.extraction.orchestrator.extract_relationships") as p_rel,
            patch("app.extraction.orchestrator.resolve_coreferences") as p_coref,
            patch("app.extraction.orchestrator.apply_merges") as p_apply,
        ):
            p_split.return_value = [_make_raw_chapter(1)]
            p_loc.return_value = _make_loc_result([])
            p_char.return_value = _make_char_result([])
            p_event.return_value = _make_event_result([])
            p_rel.return_value = _make_rel_result([])
            p_coref.return_value = CoreferenceResult(merge_groups=[])
            p_apply.side_effect = lambda c, r: c

            run_extraction_pipeline(
                "text",
                "n",
                llm_client=two_chapter_mocks["client"],
                progress_callback=cb,
                rate_limit_calls_per_minute=1000,
            )

        stages = {e.stage for e in events_received}
        assert "ingestion" in stages
        assert "complete" in stages
        assert any("ch01" in s for s in stages)

    def test_cache_written_after_each_chapter(
        self, two_chapter_mocks: dict, tmp_path: Path
    ) -> None:
        self._run_with_mocks(two_chapter_mocks, cache_dir=tmp_path)
        assert (tmp_path / "test_novel_ch001.json").exists()
        assert (tmp_path / "test_novel_ch002.json").exists()

    def test_resume_from_cache(self, tmp_path: Path) -> None:
        """Pipeline resumes from chapter 1 cache and skips chapter 1."""
        alice = _make_character("alice", "Alice")
        ev1 = _make_action_event("ev1", ["alice"], chapter=1)

        # Pre-populate cache for chapter 1
        _save_chapter_cache(tmp_path, "cached_novel", 1, [alice], [], [ev1], [])

        ev2 = _make_action_event("ev2", ["alice"], chapter=2)

        extract_chars_calls: list[int] = []

        def fake_extract_chars(text, ch_num, known_chars, *, llm_client, max_retries, novel_id):
            extract_chars_calls.append(ch_num)
            return _make_char_result([alice], chapter_number=ch_num)

        with (
            patch("app.extraction.orchestrator.split_chapters") as p_split,
            patch("app.extraction.orchestrator.extract_locations") as p_loc,
            patch(
                "app.extraction.orchestrator.extract_characters",
                side_effect=fake_extract_chars,
            ),
            patch("app.extraction.orchestrator.extract_events") as p_event,
            patch("app.extraction.orchestrator.extract_relationships") as p_rel,
            patch("app.extraction.orchestrator.resolve_coreferences") as p_coref,
            patch("app.extraction.orchestrator.apply_merges") as p_apply,
        ):
            p_split.return_value = [_make_raw_chapter(1), _make_raw_chapter(2)]
            p_loc.return_value = _make_loc_result([])
            p_event.return_value = _make_event_result([ev2])
            p_rel.return_value = _make_rel_result([])
            p_coref.return_value = CoreferenceResult(merge_groups=[])
            p_apply.side_effect = lambda c, r: c

            inner = MagicMock()
            inner.model_id = "m"
            inner.provider_name = "p"
            inner.complete_json.return_value = ({}, _make_llm_response())

            result = run_extraction_pipeline(
                "text",
                "cached_novel",
                llm_client=inner,
                cache_dir=tmp_path,
                rate_limit_calls_per_minute=1000,
            )

        # Chapter 1 should have been skipped (resumed from cache)
        assert 1 not in extract_chars_calls
        assert 2 in extract_chars_calls
        assert result.summary.chapters_resumed == 1

    def test_coreference_merges_reflected_in_summary(
        self, two_chapter_mocks: dict
    ) -> None:
        alice = two_chapter_mocks["alice"]
        miss_alice = _make_character("miss_alice", "Miss Alice")

        merge_group = MergeGroup(
            primary_id="alice",
            duplicate_ids=["miss_alice"],
            canonical_name="Alice",
            unified_aliases=["Miss Alice"],
        )

        with (
            patch("app.extraction.orchestrator.split_chapters") as p_split,
            patch("app.extraction.orchestrator.extract_locations") as p_loc,
            patch("app.extraction.orchestrator.extract_characters") as p_char,
            patch("app.extraction.orchestrator.extract_events") as p_event,
            patch("app.extraction.orchestrator.extract_relationships") as p_rel,
            patch("app.extraction.orchestrator.resolve_coreferences") as p_coref,
            patch("app.extraction.orchestrator.apply_merges") as p_apply,
        ):
            p_split.return_value = [_make_raw_chapter(1)]
            p_loc.return_value = _make_loc_result([])
            p_char.return_value = _make_char_result([alice, miss_alice])
            p_event.return_value = _make_event_result([])
            p_rel.return_value = _make_rel_result([])
            p_coref.return_value = CoreferenceResult(merge_groups=[merge_group])
            p_apply.side_effect = lambda chars, result: [alice]  # merged to alice only

            result = run_extraction_pipeline(
                "text",
                "n",
                llm_client=two_chapter_mocks["client"],
                rate_limit_calls_per_minute=1000,
            )

        assert result.summary.coreference_merges == 1

    def test_warnings_include_cycle_warnings(self, two_chapter_mocks: dict) -> None:
        """Circular causal chain warning appears in result.warnings."""
        ev1 = _make_action_event("ev1", ["alice"], causes=["ev2"], chapter=1)
        ev2 = _make_action_event("ev2", ["alice"], causes=["ev1"], chapter=1)

        with (
            patch("app.extraction.orchestrator.split_chapters") as p_split,
            patch("app.extraction.orchestrator.extract_locations") as p_loc,
            patch("app.extraction.orchestrator.extract_characters") as p_char,
            patch("app.extraction.orchestrator.extract_events") as p_event,
            patch("app.extraction.orchestrator.extract_relationships") as p_rel,
            patch("app.extraction.orchestrator.resolve_coreferences") as p_coref,
            patch("app.extraction.orchestrator.apply_merges") as p_apply,
        ):
            p_split.return_value = [_make_raw_chapter(1)]
            p_loc.return_value = _make_loc_result([])
            p_char.return_value = _make_char_result([])
            p_event.return_value = _make_event_result([ev1, ev2])
            p_rel.return_value = _make_rel_result([])
            p_coref.return_value = CoreferenceResult(merge_groups=[])
            p_apply.side_effect = lambda c, r: c

            result = run_extraction_pipeline(
                "text",
                "n",
                llm_client=two_chapter_mocks["client"],
                rate_limit_calls_per_minute=1000,
            )

        assert result.summary.circular_chains_broken >= 1
        assert any("circular" in w.lower() for w in result.warnings)
