"""
Full-novel extraction pipeline orchestrator.

Drives the complete pipeline:
  1. Ingest: split text into chapters (app.ingestion.splitter).
  2. Per-chapter extraction (sequential):
       locations → characters → events → relationships
     After each chapter, merge results into running cumulative state.
  3. Cache cumulative state to disk after every chapter so the run
     can be resumed after a crash.
  4. Global post-processing:
       - Coreference resolution across all characters
       - Rebuild event/relationship references with resolved IDs
       - Global relationship deduplication
       - Reassign globally unique story_time_order values
       - Validate causal references (remove dangling)
       - Rebuild caused_by from causes for consistency
       - Detect and break circular causal chains
  5. Return NovelExtractionResult with all entities, summary, and warnings.

Rate limiting
─────────────
All LLM calls are gated by a sliding-window rate limiter (default: 5 calls/min).
The limiter wraps the LLMClient so each extractor sees a normal client.

Resume / caching
────────────────
After each chapter, cumulative state is serialised to
  {cache_dir}/{novel_id}_ch{NNN}.json
On re-entry, the orchestrator finds the highest-numbered cache file, restores
state from it, and skips already-processed chapters.

Progress reporting
──────────────────
An optional ProgressCallback receives a ProgressEvent after every sub-step.
The stage string follows the pattern ``"ch{NN}_{pass}"`` for per-chapter steps
and ``"post_{step}"`` for global post-processing.
"""

from __future__ import annotations

import json
import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from app.extraction.character_extractor import extract_characters
from app.extraction.coreference import MergeGroup, apply_merges, resolve_coreferences
from app.extraction.event_extractor import extract_events
from app.extraction.llm_client import LLMClient, LLMResponse, get_llm_client
from app.extraction.location_extractor import extract_locations
from app.extraction.relationship_extractor import extract_relationships
from app.ingestion.splitter import RawChapter, split_chapters
from app.models.entities import AnyCharacter, AnyLocation, SupportingCharacter
from app.models.events import AnyEvent
from app.models.relationships import AnyRelationship
from app.models.textual import Chapter

# ---------------------------------------------------------------------------
# Long-chapter chunking constants
# ---------------------------------------------------------------------------

_CHUNK_WORD_LIMIT = 6_000    # chapters above this word count are split
_CHUNK_TARGET     = 3_000    # target words per chunk window
_CHUNK_OVERLAP    = 500      # overlapping words carried from the previous chunk

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Pydantic TypeAdapters for discriminated-union (de)serialisation
# ---------------------------------------------------------------------------

_char_ta: TypeAdapter[list[AnyCharacter]] = TypeAdapter(list[AnyCharacter])
_loc_ta: TypeAdapter[list[AnyLocation]] = TypeAdapter(list[AnyLocation])
_event_ta: TypeAdapter[list[AnyEvent]] = TypeAdapter(list[AnyEvent])
_rel_ta: TypeAdapter[list[AnyRelationship]] = TypeAdapter(list[AnyRelationship])


# ---------------------------------------------------------------------------
# Rate limiter
# ---------------------------------------------------------------------------


class _RateLimiter:
    """Sliding-window rate limiter that blocks until a call slot is available."""

    def __init__(self, max_calls: int, window_seconds: float = 60.0) -> None:
        self._max_calls = max_calls
        self._window = window_seconds
        self._timestamps: deque[float] = deque()

    def acquire(self) -> None:
        """Block until a call slot is available, then claim it."""
        while True:
            now = time.monotonic()
            # Expire timestamps outside the current window
            while self._timestamps and now - self._timestamps[0] >= self._window:
                self._timestamps.popleft()

            if len(self._timestamps) < self._max_calls:
                self._timestamps.append(now)
                return

            # Wait until the oldest call exits the window
            sleep_for = self._window - (now - self._timestamps[0]) + 0.05
            logger.debug(
                "Rate limit reached (%d/%d calls in %.0fs window). Sleeping %.2fs.",
                len(self._timestamps),
                self._max_calls,
                self._window,
                sleep_for,
            )
            time.sleep(sleep_for)


# ---------------------------------------------------------------------------
# Rate-limited LLM client wrapper
# ---------------------------------------------------------------------------


class _RateLimitedLLMClient:
    """
    LLMClient wrapper that gates every call through a ``_RateLimiter``.

    Tracks cumulative call count and token usage for the summary report.
    Implements the LLMClient protocol so it can be passed directly to
    any extractor.
    """

    def __init__(self, inner: LLMClient, rate_limiter: _RateLimiter) -> None:
        self._inner = inner
        self._rate_limiter = rate_limiter
        self.call_count: int = 0
        self.total_input_tokens: int = 0
        self.total_output_tokens: int = 0

    @property
    def model_id(self) -> str:
        return self._inner.model_id

    @property
    def provider_name(self) -> str:
        return self._inner.provider_name

    def complete(
        self,
        system: str,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 4096,
        temperature: float = 0.0,
    ) -> LLMResponse:
        self._rate_limiter.acquire()
        self.call_count += 1
        resp = self._inner.complete(system, messages, max_tokens=max_tokens, temperature=temperature)
        self.total_input_tokens += resp.input_tokens
        self.total_output_tokens += resp.output_tokens
        return resp

    def complete_json(
        self,
        system: str,
        messages: list[dict[str, str]],
        tool_name: str,
        tool_description: str,
        tool_schema: dict[str, Any],
        *,
        max_tokens: int = 4096,
    ) -> tuple[dict[str, Any], LLMResponse]:
        self._rate_limiter.acquire()
        self.call_count += 1
        result = self._inner.complete_json(
            system, messages, tool_name, tool_description, tool_schema, max_tokens=max_tokens
        )
        _, llm_resp = result
        self.total_input_tokens += llm_resp.input_tokens
        self.total_output_tokens += llm_resp.output_tokens
        return result


# ---------------------------------------------------------------------------
# Progress reporting
# ---------------------------------------------------------------------------


@dataclass
class ProgressEvent:
    """
    Progress snapshot fired via the ProgressCallback after each sub-step.

    Attributes
    ----------
    stage:
        Step identifier, e.g. ``"ingestion"``, ``"ch03_events"``,
        ``"post_coreference"``, ``"complete"``.
    chapter:
        1-based chapter number being processed, or None for global stages.
    chapters_done:
        Number of chapters whose four-pass extraction is complete.
    total_chapters:
        Total chapters in the novel.
    message:
        Human-readable status message for progress UI display.
    entity_counts:
        Cumulative entity counts at this point.
        Keys: ``"characters"``, ``"locations"``, ``"events"``, ``"relationships"``.
    elapsed_ms:
        Milliseconds elapsed since pipeline start.
    """

    stage: str
    chapter: int | None
    chapters_done: int
    total_chapters: int
    message: str
    entity_counts: dict[str, int]
    elapsed_ms: float


ProgressCallback = Callable[[ProgressEvent], None]


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


@dataclass
class ExtractionSummary:
    """Aggregate statistics for a completed extraction run."""

    novel_id: str
    total_chapters: int
    total_characters: int
    total_locations: int
    total_events: int
    total_relationships: int
    total_api_calls: int
    total_input_tokens: int
    total_output_tokens: int
    elapsed_ms: float
    chapters_resumed: int
    coreference_merges: int
    global_relationship_dedup_count: int
    invalid_causal_refs_removed: int
    circular_chains_broken: int


@dataclass
class NovelExtractionResult:
    """Complete extraction output for a novel."""

    novel_id: str
    characters: list[AnyCharacter]
    locations: list[AnyLocation]
    events: list[AnyEvent]
    relationships: list[AnyRelationship]
    chapters: list[Chapter]
    summary: ExtractionSummary
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Cache I/O
# ---------------------------------------------------------------------------

_CACHE_PREFIX_LEN = len("_ch")


def _chapter_cache_path(cache_dir: Path, novel_id: str, chapter_number: int) -> Path:
    return cache_dir / f"{novel_id}_ch{chapter_number:03d}.json"


def _save_chapter_cache(
    cache_dir: Path,
    novel_id: str,
    chapter_number: int,
    characters: list[AnyCharacter],
    locations: list[AnyLocation],
    events: list[AnyEvent],
    relationships: list[AnyRelationship],
) -> None:
    """Serialise cumulative state after *chapter_number* to disk."""
    path = _chapter_cache_path(cache_dir, novel_id, chapter_number)
    payload: dict[str, Any] = {
        "chapter_number": chapter_number,
        "characters": _char_ta.dump_python(characters, mode="json"),
        "locations": _loc_ta.dump_python(locations, mode="json"),
        "events": _event_ta.dump_python(events, mode="json"),
        "relationships": _rel_ta.dump_python(relationships, mode="json"),
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    logger.debug("Cached state after chapter %d → %s", chapter_number, path)


def _load_chapter_cache(
    cache_dir: Path,
    novel_id: str,
    chapter_number: int,
) -> tuple[list[AnyCharacter], list[AnyLocation], list[AnyEvent], list[AnyRelationship]] | None:
    """Load cumulative state from a chapter cache file. Returns None if not found."""
    path = _chapter_cache_path(cache_dir, novel_id, chapter_number)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        characters = _char_ta.validate_python(payload["characters"])
        locations = _loc_ta.validate_python(payload["locations"])
        events = _event_ta.validate_python(payload["events"])
        relationships = _rel_ta.validate_python(payload["relationships"])
        return characters, locations, events, relationships
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to load chapter cache %s: %s — ignoring cache.", path, exc)
        return None


def _find_latest_cached_chapter(cache_dir: Path, novel_id: str) -> int:
    """Return the highest completed chapter number found in cache, or 0 if none."""
    if not cache_dir.exists():
        return 0
    prefix = f"{novel_id}_ch"
    latest = 0
    for path in cache_dir.glob(f"{novel_id}_ch*.json"):
        stem = path.stem  # e.g. "my_novel_ch042"
        try:
            n = int(stem[len(prefix):])
            if n > latest:
                latest = n
        except (ValueError, IndexError):
            pass
    return latest


# ---------------------------------------------------------------------------
# Post-processing helpers
# ---------------------------------------------------------------------------


def _build_merge_map(merge_groups: list[MergeGroup]) -> dict[str, str]:
    """Map every duplicate character ID to its canonical primary ID."""
    merge_map: dict[str, str] = {}
    for group in merge_groups:
        for dup_id in group.duplicate_ids:
            merge_map[dup_id] = group.primary_id
    return merge_map


def _rebuild_entity_references(
    events: list[AnyEvent],
    relationships: list[AnyRelationship],
    merge_map: dict[str, str],
) -> tuple[list[AnyEvent], list[AnyRelationship]]:
    """
    Remap character IDs in events and relationships after coreference merges.

    Events: updates ``participants`` (deduped) and ``initiator``.
    Relationships: updates ``participants`` tuple.  Relationships where both
    participants collapse to the same ID are dropped (invalid self-links).
    """
    if not merge_map:
        return events, relationships

    new_events: list[AnyEvent] = []
    for event in events:
        new_participants = [merge_map.get(p, p) for p in event.participants]
        new_initiator = merge_map.get(event.initiator, event.initiator) if event.initiator else None

        # Deduplicate participants while preserving order
        seen: set[str] = set()
        deduped: list[str] = []
        for p in new_participants:
            if p not in seen:
                seen.add(p)
                deduped.append(p)

        if deduped != event.participants or new_initiator != event.initiator:
            new_events.append(
                event.model_copy(update={"participants": deduped, "initiator": new_initiator})
            )
        else:
            new_events.append(event)

    new_rels: list[AnyRelationship] = []
    for rel in relationships:
        p0 = merge_map.get(rel.participants[0], rel.participants[0])
        p1 = merge_map.get(rel.participants[1], rel.participants[1])
        if p0 == p1:
            logger.warning(
                "Dropping relationship %r: both participants collapsed to %r after coreference.",
                rel.id,
                p0,
            )
            continue
        if (p0, p1) != rel.participants:
            new_rels.append(rel.model_copy(update={"participants": (p0, p1)}))
        else:
            new_rels.append(rel)

    return new_events, new_rels


def _global_relationship_dedup(
    relationships: list[AnyRelationship],
) -> tuple[list[AnyRelationship], int]:
    """
    Remove relationship duplicates introduced by coreference merges.

    Two relationships are duplicates iff they share the same unordered
    participant pair, the same ``relationship_type``, and neither has an
    ``evolves_from`` link.  The first occurrence in the list is kept.

    Returns ``(deduplicated_relationships, count_removed)``.
    """
    seen: set[tuple[frozenset[str], str]] = set()
    kept: list[AnyRelationship] = []
    removed = 0
    for rel in relationships:
        key = (frozenset(rel.participants), rel.relationship_type)
        if key in seen and not rel.evolves_from:
            logger.warning(
                "Dropping duplicate relationship %r (%s %s↔%s) after coreference.",
                rel.id,
                rel.relationship_type,
                rel.participants[0],
                rel.participants[1],
            )
            removed += 1
        else:
            seen.add(key)
            kept.append(rel)
    return kept, removed


def _reassign_global_story_time_order(events: list[AnyEvent]) -> list[AnyEvent]:
    """
    Assign globally unique story_time_order values across all chapters.

    Events are sorted by their existing story_time_order (chapter-local),
    with discourse_order as a tiebreaker.  They then receive new values
    10, 20, 30 … (multiples of 10 to leave room for future insertions).
    """
    sorted_events = sorted(events, key=lambda e: (e.story_time_order, e.discourse_order))
    result: list[AnyEvent] = []
    for i, event in enumerate(sorted_events, start=1):
        new_sto = i * 10
        if new_sto != event.story_time_order:
            result.append(event.model_copy(update={"story_time_order": new_sto}))
        else:
            result.append(event)
    return result


def _validate_and_rebuild_causal(
    events: list[AnyEvent],
) -> tuple[list[AnyEvent], int, list[str]]:
    """
    Strip dangling causal references then rebuild ``caused_by`` from ``causes``.

    Pass 1 removes any ``causes`` entries that point to non-existent event IDs.
    Pass 2 rebuilds ``caused_by`` from the cleaned ``causes`` maps so the two
    fields are fully consistent.

    Returns ``(cleaned_events, removed_count, warnings)``.
    """
    event_ids = {e.id for e in events}
    removed = 0
    warnings: list[str] = []

    # Pass 1: strip dangling causes entries
    pass1: list[AnyEvent] = []
    for event in events:
        bad = [c for c in event.causes if c not in event_ids]
        if bad:
            removed += len(bad)
            for b in bad:
                warnings.append(
                    f"Removed dangling causal ref: {event.id!r} → {b!r} (target not found)."
                )
            pass1.append(
                event.model_copy(update={"causes": [c for c in event.causes if c in event_ids]})
            )
        else:
            pass1.append(event)

    # Pass 2: rebuild caused_by from causes
    caused_by_map: dict[str, list[str]] = {e.id: [] for e in pass1}
    for event in pass1:
        for caused_id in event.causes:
            caused_by_map[caused_id].append(event.id)

    pass2: list[AnyEvent] = []
    for event in pass1:
        cb = sorted(caused_by_map[event.id])
        if sorted(event.caused_by) != cb:
            pass2.append(event.model_copy(update={"caused_by": cb}))
        else:
            pass2.append(event)

    return pass2, removed, warnings


def _detect_and_break_cycles(
    events: list[AnyEvent],
) -> tuple[list[AnyEvent], int, list[str]]:
    """
    Detect cycles in the causal graph and remove back edges to break them.

    Uses DFS with tri-colour marking (white → grey → black).  When a back
    edge (u → v, v is grey) is found, it is removed from u.causes.
    After all removals, caused_by is rebuilt for consistency.

    Returns ``(cleaned_events, cycles_broken, warnings)``.
    """
    event_ids = {e.id for e in events}
    causes_map: dict[str, list[str]] = {
        e.id: [c for c in e.causes if c in event_ids] for e in events
    }

    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = {eid: WHITE for eid in event_ids}
    back_edges: list[tuple[str, str]] = []

    def _dfs(node: str) -> None:
        color[node] = GRAY
        for neighbor in causes_map[node]:
            if color[neighbor] == GRAY:
                back_edges.append((node, neighbor))
            elif color[neighbor] == WHITE:
                _dfs(neighbor)
        color[node] = BLACK

    for eid in list(event_ids):
        if color[eid] == WHITE:
            _dfs(eid)

    if not back_edges:
        return events, 0, []

    # Collect edges to remove per source node
    remove_set: dict[str, set[str]] = {}
    warnings: list[str] = []
    for src, tgt in back_edges:
        remove_set.setdefault(src, set()).add(tgt)
        warnings.append(f"Removed circular causal link: {src!r} → {tgt!r}.")

    # Apply removals and rebuild caused_by
    event_map: dict[str, AnyEvent] = {e.id: e for e in events}
    for src, targets in remove_set.items():
        event = event_map[src]
        event_map[src] = event.model_copy(
            update={"causes": [c for c in event.causes if c not in targets]}
        )

    events_list = list(event_map.values())
    cb_map: dict[str, list[str]] = {e.id: [] for e in events_list}
    for event in events_list:
        for caused_id in event.causes:
            if caused_id in cb_map:
                cb_map[caused_id].append(event.id)

    final_map: dict[str, AnyEvent] = {}
    for event in events_list:
        cb = sorted(cb_map[event.id])
        if sorted(event.caused_by) != cb:
            final_map[event.id] = event.model_copy(update={"caused_by": cb})
        else:
            final_map[event.id] = event

    # Preserve original list order
    return [final_map[e.id] for e in events], len(back_edges), warnings


# ---------------------------------------------------------------------------
# Long-chapter chunking helpers
# ---------------------------------------------------------------------------


def _split_long_chapter(rc: RawChapter) -> list[RawChapter]:
    """
    Split a chapter that exceeds ``_CHUNK_WORD_LIMIT`` words into overlapping
    windows of ~``_CHUNK_TARGET`` words each.

    The last ``_CHUNK_OVERLAP`` words of each chunk are prepended to the next
    chunk so that sentences/paragraphs that straddle a boundary are seen in
    context by both passes.  Each synthetic chunk is labelled as a fallback
    section with the same chapter number as the original.

    Returns the original ``RawChapter`` unchanged if it is within the limit.
    """
    words = rc.text.split()
    if len(words) <= _CHUNK_WORD_LIMIT:
        return [rc]

    logger.warning(
        "Chapter %d is %d words — splitting into overlapping chunks for extraction.",
        rc.number,
        len(words),
    )

    chunks: list[RawChapter] = []
    start = 0
    chunk_seq = 0
    while start < len(words):
        end = min(start + _CHUNK_TARGET, len(words))
        chunk_words = words[start:end]
        chunks.append(
            RawChapter(
                number=rc.number,
                heading=rc.heading,
                title=rc.title,
                text=" ".join(chunk_words),
                is_fallback=True,
            )
        )
        chunk_seq += 1
        if end >= len(words):
            break
        start = end - _CHUNK_OVERLAP  # overlap into next chunk

    logger.info(
        "Chapter %d split into %d chunk(s) of ~%d words each.",
        rc.number, len(chunks), _CHUNK_TARGET,
    )
    return chunks


# ---------------------------------------------------------------------------
# Stub character creation
# ---------------------------------------------------------------------------


def _create_stub_characters(
    events: list[AnyEvent],
    known_characters: list[AnyCharacter],
    chapter_number: int,
) -> tuple[list[AnyCharacter], list[str]]:
    """
    For every participant ID referenced in *events* that does not match a
    known character, create a minimal ``SupportingCharacter`` stub so the
    graph has no dangling references.

    Returns the extended character list and the IDs of any stubs created.
    """
    known_ids = {ch.id for ch in known_characters}
    stubs_created: list[str] = []
    augmented = list(known_characters)

    for event in events:
        for participant_id in event.participants:
            if participant_id not in known_ids:
                # Derive a readable name from the ID slug
                readable_name = participant_id.replace("_", " ").title()
                stub = SupportingCharacter(
                    id=participant_id,
                    canonical_name=readable_name,
                    aliases=[],
                    description=None,
                    confidence=0.5,
                    first_appearance_chapter=chapter_number,
                    mentioned_in=[f"ch_{chapter_number:02d}"],
                )
                augmented.append(stub)
                known_ids.add(participant_id)
                stubs_created.append(participant_id)
                logger.warning(
                    "Created stub character %r for unknown event participant in chapter %d.",
                    participant_id,
                    chapter_number,
                )

    return augmented, stubs_created


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------


def run_extraction_pipeline(
    text: str,
    novel_id: str,
    *,
    llm_client: LLMClient | None = None,
    progress_callback: ProgressCallback | None = None,
    cache_dir: Path | None = None,
    max_retries: int = 3,
    rate_limit_calls_per_minute: int = 5,
    spacy_model: str | None = "en_core_web_sm",
) -> NovelExtractionResult:
    """
    Run the full extraction pipeline for a novel text.

    Parameters
    ----------
    text:
        Raw plain-text content of the novel.
    novel_id:
        Unique slug for the novel (e.g. ``"pride_and_prejudice"``).
        Used for cache file naming and log records.
    llm_client:
        Pre-configured LLM client.  When None, ``get_llm_client()`` is called.
    progress_callback:
        Optional callable invoked after each sub-step.
    cache_dir:
        Directory for intermediate chapter cache files.  When None, caching
        is disabled.  Created automatically if it does not exist.
    max_retries:
        Per-call retry limit forwarded to every extractor.
    rate_limit_calls_per_minute:
        Maximum LLM API calls per 60-second sliding window.
    spacy_model:
        spaCy model name for location NER pre-pass.  Pass None to skip NER.

    Returns
    -------
    NovelExtractionResult
        All extracted entities, chapters, a summary, and a warning log.

    Raises
    ------
    RuntimeError
        If an extractor fails after all retries and no recoverable cache exists.
    """
    pipeline_start = time.monotonic()
    log = logging.LoggerAdapter(logger, {"novel_id": novel_id})
    warnings: list[str] = []

    def _elapsed_ms() -> float:
        return (time.monotonic() - pipeline_start) * 1000.0

    def _counts(
        chars: list[AnyCharacter],
        locs: list[AnyLocation],
        evs: list[AnyEvent],
        rels: list[AnyRelationship],
    ) -> dict[str, int]:
        return {
            "characters": len(chars),
            "locations": len(locs),
            "events": len(evs),
            "relationships": len(rels),
        }

    def _emit(
        stage: str,
        chapter: int | None,
        chapters_done: int,
        total_ch: int,
        message: str,
        chars: list[AnyCharacter],
        locs: list[AnyLocation],
        evs: list[AnyEvent],
        rels: list[AnyRelationship],
    ) -> None:
        if progress_callback is not None:
            progress_callback(
                ProgressEvent(
                    stage=stage,
                    chapter=chapter,
                    chapters_done=chapters_done,
                    total_chapters=total_ch,
                    message=message,
                    entity_counts=_counts(chars, locs, evs, rels),
                    elapsed_ms=_elapsed_ms(),
                )
            )

    # ── Set up rate-limited client ─────────────────────────────────────────
    inner_client = llm_client or get_llm_client()
    rate_limiter = _RateLimiter(
        max_calls=rate_limit_calls_per_minute,
        window_seconds=60.0,
    )
    rl_client = _RateLimitedLLMClient(inner_client, rate_limiter)

    # ── Ingestion ──────────────────────────────────────────────────────────
    log.info("Ingestion: splitting text into chapters.")
    raw_chapters = split_chapters(text)
    total_chapters = len(raw_chapters)
    log.info("Ingestion complete: %d chapter(s) detected.", total_chapters)

    if total_chapters == 0:
        warnings.append("No chapters detected. Check the novel text format.")
        return NovelExtractionResult(
            novel_id=novel_id,
            characters=[],
            locations=[],
            events=[],
            relationships=[],
            chapters=[],
            summary=ExtractionSummary(
                novel_id=novel_id,
                total_chapters=0,
                total_characters=0,
                total_locations=0,
                total_events=0,
                total_relationships=0,
                total_api_calls=0,
                total_input_tokens=0,
                total_output_tokens=0,
                elapsed_ms=_elapsed_ms(),
                chapters_resumed=0,
                coreference_merges=0,
                global_relationship_dedup_count=0,
                invalid_causal_refs_removed=0,
                circular_chains_broken=0,
            ),
            warnings=warnings,
        )

    # Build Chapter textual-unit objects from RawChapter data
    chapter_units: list[Chapter] = [
        Chapter(
            id=f"ch_{rc.number:02d}",
            novel_id=novel_id,
            chapter_number=rc.number,
            chapter_title=rc.title,
            text=rc.text,
            start_line=rc.start_line if rc.start_line >= 0 else None,
            end_line=rc.end_line if rc.end_line >= 0 else None,
        )
        for rc in raw_chapters
    ]

    _emit("ingestion", None, 0, total_chapters, f"Split into {total_chapters} chapter(s).",
          [], [], [], [])

    # ── Resume from cache ─────────────────────────────────────────────────
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)

    chapters_resumed = 0
    all_characters: list[AnyCharacter] = []
    all_locations: list[AnyLocation] = []
    all_events: list[AnyEvent] = []
    all_relationships: list[AnyRelationship] = []
    start_idx = 0  # index into raw_chapters

    if cache_dir is not None:
        latest = _find_latest_cached_chapter(cache_dir, novel_id)
        if latest > 0:
            cached = _load_chapter_cache(cache_dir, novel_id, latest)
            if cached is not None:
                all_characters, all_locations, all_events, all_relationships = cached
                chapters_resumed = latest
                start_idx = latest  # raw_chapters is 0-indexed; chapter N is at index N-1
                log.info(
                    "Resumed from chapter %d cache: %d chars, %d locs, %d events, %d rels.",
                    latest,
                    len(all_characters),
                    len(all_locations),
                    len(all_events),
                    len(all_relationships),
                )
                _emit(
                    f"resume_ch{latest:03d}",
                    latest,
                    latest,
                    total_chapters,
                    f"Resumed from chapter {latest} cache.",
                    all_characters,
                    all_locations,
                    all_events,
                    all_relationships,
                )

    # ── Per-chapter extraction ─────────────────────────────────────────────
    for rc in raw_chapters[start_idx:]:
        ch_num = rc.number
        ch_tag = f"ch{ch_num:02d}"
        word_count = len(rc.text.split())

        log.info(
            "Chapter %d/%d — starting extraction (~%d words).",
            ch_num, total_chapters, word_count,
        )

        # ── Chunk very long chapters ───────────────────────────────────
        sub_chapters = _split_long_chapter(rc)

        # Aggregate results across sub-chunks; use the full chapter text for
        # location/relationship passes (they're less sensitive to length).
        chapter_text = rc.text
        chapter_new_events: list[AnyEvent] = []
        chapter_loc_new = 0
        chapter_char_new = 0

        for sub_rc in sub_chapters:
            sub_text = sub_rc.text
            is_chunked = len(sub_chapters) > 1

            # ── Pass 1: Locations ──────────────────────────────────────
            if not is_chunked or sub_rc is sub_chapters[0]:
                # Run location extraction only once (on full text or first chunk)
                loc_text = chapter_text if not is_chunked else sub_text
                log.info("Chapter %d: extracting locations.", ch_num)
                loc_result = extract_locations(
                    loc_text,
                    ch_num,
                    all_characters,
                    all_locations,
                    spacy_model=spacy_model,
                    llm_client=rl_client,
                    max_retries=max_retries,
                    novel_id=novel_id,
                )
                all_locations = loc_result.locations
                chapter_loc_new += len(loc_result.new_ids)
                log.info(
                    "Chapter %d locations done: +%d new, %d updated. Total: %d.",
                    ch_num, len(loc_result.new_ids), len(loc_result.updated_ids), len(all_locations),
                )

            # ── Pass 2: Characters ────────────────────────────────────
            log.info("Chapter %d: extracting characters%s.", ch_num,
                     " (chunk)" if is_chunked else "")
            char_result = extract_characters(
                sub_text,
                ch_num,
                all_characters,
                llm_client=rl_client,
                max_retries=max_retries,
                novel_id=novel_id,
            )
            all_characters = char_result.characters
            chapter_char_new += len(char_result.new_ids)
            log.info(
                "Chapter %d characters done: +%d new, %d updated. Total: %d.",
                ch_num, len(char_result.new_ids), len(char_result.updated_ids), len(all_characters),
            )

            # ── Pass 3: Events ────────────────────────────────────────
            log.info("Chapter %d: extracting events%s.", ch_num,
                     " (chunk)" if is_chunked else "")
            event_result = extract_events(
                sub_text,
                ch_num,
                all_characters,
                all_locations,
                all_events + chapter_new_events,
                llm_client=rl_client,
                max_retries=max_retries,
                novel_id=novel_id,
            )
            chapter_new_events.extend(event_result.events)

        # Emit accumulated location + character counts after all sub-chunks
        _emit(
            f"{ch_tag}_locations",
            ch_num, ch_num - 1, total_chapters,
            f"Ch {ch_num}: {chapter_loc_new} new location(s). Total: {len(all_locations)}.",
            all_characters, all_locations, all_events, all_relationships,
        )
        _emit(
            f"{ch_tag}_characters",
            ch_num, ch_num - 1, total_chapters,
            f"Ch {ch_num}: {chapter_char_new} new character(s). Total: {len(all_characters)}.",
            all_characters, all_locations, all_events, all_relationships,
        )

        # Merge all sub-chunk events into the global list
        all_events.extend(chapter_new_events)
        log.info(
            "Chapter %d events done: +%d new. Total: %d.",
            ch_num, len(chapter_new_events), len(all_events),
        )
        _emit(
            f"{ch_tag}_events",
            ch_num,
            ch_num - 1,
            total_chapters,
            f"Ch {ch_num}: {len(chapter_new_events)} event(s). "
            f"Total: {len(all_events)}.",
            all_characters, all_locations, all_events, all_relationships,
        )

        # ── Stub-fill unknown event participants ──────────────────────
        all_characters, stub_ids = _create_stub_characters(
            chapter_new_events, all_characters, ch_num
        )
        if stub_ids:
            warnings.append(
                f"Ch {ch_num}: created {len(stub_ids)} stub character(s) for "
                f"unknown event participants: {stub_ids}"
            )

        # ── Pass 4: Relationships ─────────────────────────────────────
        log.info("Chapter %d: extracting relationships.", ch_num)
        rel_result = extract_relationships(
            chapter_text,
            ch_num,
            all_characters,
            all_relationships,
            all_events,  # includes current-chapter events for start_event references
            llm_client=rl_client,
            max_retries=max_retries,
            novel_id=novel_id,
        )
        all_relationships = rel_result.relationships
        log.info(
            "Chapter %d relationships done: +%d new, %d updated. Total: %d.",
            ch_num,
            len(rel_result.new_ids),
            len(rel_result.updated_ids),
            len(all_relationships),
        )
        _emit(
            f"{ch_tag}_relationships",
            ch_num,
            ch_num,  # chapter fully done after relationships pass
            total_chapters,
            f"Ch {ch_num} complete. {len(all_relationships)} relationship(s) total.",
            all_characters, all_locations, all_events, all_relationships,
        )

        log.info(
            "Chapter %d/%d complete — "
            "%d chars | %d locs | %d events | %d rels | "
            "%d API calls | %.1fs elapsed.",
            ch_num, total_chapters,
            len(all_characters), len(all_locations), len(all_events), len(all_relationships),
            rl_client.call_count, _elapsed_ms() / 1000.0,
        )

        # Persist cumulative state so we can resume after a crash
        if cache_dir is not None:
            try:
                _save_chapter_cache(
                    cache_dir, novel_id, ch_num,
                    all_characters, all_locations, all_events, all_relationships,
                )
            except Exception as exc:  # noqa: BLE001
                w = f"Cache write failed for chapter {ch_num}: {exc}"
                log.warning(w)
                warnings.append(w)

    log.info(
        "Per-chapter extraction complete: "
        "%d chars | %d locs | %d events | %d rels | %d API calls.",
        len(all_characters), len(all_locations), len(all_events), len(all_relationships),
        rl_client.call_count,
    )

    # ── Global post-processing ─────────────────────────────────────────────

    # Step 1: Coreference resolution
    _emit(
        "post_coreference", None, total_chapters, total_chapters,
        f"Coreference resolution over {len(all_characters)} characters...",
        all_characters, all_locations, all_events, all_relationships,
    )
    log.info("Post-processing: coreference resolution (%d characters).", len(all_characters))
    coref_result = resolve_coreferences(
        all_characters,
        llm_client=rl_client,
        max_retries=max_retries,
        novel_id=novel_id,
    )
    all_characters = apply_merges(all_characters, coref_result)
    coreference_merges = sum(len(g.duplicate_ids) for g in coref_result.merge_groups)
    log.info(
        "Coreference: %d group(s), %d duplicate(s) removed. Characters remaining: %d.",
        len(coref_result.merge_groups), coreference_merges, len(all_characters),
    )

    # Step 2: Rebuild entity references after ID merges
    _emit(
        "post_rebuild_refs", None, total_chapters, total_chapters,
        "Rebuilding entity references after coreference...",
        all_characters, all_locations, all_events, all_relationships,
    )
    merge_map = _build_merge_map(coref_result.merge_groups)
    all_events, all_relationships = _rebuild_entity_references(
        all_events, all_relationships, merge_map
    )

    # Step 3: Global relationship deduplication
    all_relationships, rel_dedup_count = _global_relationship_dedup(all_relationships)
    if rel_dedup_count > 0:
        w = (
            f"Global deduplication removed {rel_dedup_count} duplicate relationship(s) "
            "after coreference merge."
        )
        log.info(w)
        warnings.append(w)

    # Step 4: Reassign globally unique story_time_order
    _emit(
        "post_story_time", None, total_chapters, total_chapters,
        "Reassigning global story time order...",
        all_characters, all_locations, all_events, all_relationships,
    )
    all_events = _reassign_global_story_time_order(all_events)
    log.info("Reassigned story_time_order across %d events.", len(all_events))

    # Step 5: Validate causal references and rebuild caused_by
    _emit(
        "post_causal_validation", None, total_chapters, total_chapters,
        "Validating causal references...",
        all_characters, all_locations, all_events, all_relationships,
    )
    all_events, invalid_causal_removed, causal_warnings = _validate_and_rebuild_causal(all_events)
    warnings.extend(causal_warnings)
    if invalid_causal_removed > 0:
        log.info(
            "Removed %d dangling causal reference(s).", invalid_causal_removed
        )

    # Step 6: Detect and break circular causal chains
    all_events, cycles_broken, cycle_warnings = _detect_and_break_cycles(all_events)
    warnings.extend(cycle_warnings)
    if cycles_broken > 0:
        log.warning("Detected and broke %d circular causal chain(s).", cycles_broken)

    log.info(
        "Post-processing complete: %d chars | %d locs | %d events | %d rels.",
        len(all_characters), len(all_locations), len(all_events), len(all_relationships),
    )

    # ── Build final result ─────────────────────────────────────────────────
    summary = ExtractionSummary(
        novel_id=novel_id,
        total_chapters=total_chapters,
        total_characters=len(all_characters),
        total_locations=len(all_locations),
        total_events=len(all_events),
        total_relationships=len(all_relationships),
        total_api_calls=rl_client.call_count,
        total_input_tokens=rl_client.total_input_tokens,
        total_output_tokens=rl_client.total_output_tokens,
        elapsed_ms=_elapsed_ms(),
        chapters_resumed=chapters_resumed,
        coreference_merges=coreference_merges,
        global_relationship_dedup_count=rel_dedup_count,
        invalid_causal_refs_removed=invalid_causal_removed,
        circular_chains_broken=cycles_broken,
    )

    _emit(
        "complete", None, total_chapters, total_chapters,
        f"Extraction complete: {len(all_characters)} chars | {len(all_locations)} locs | "
        f"{len(all_events)} events | {len(all_relationships)} rels | "
        f"{rl_client.call_count} API calls.",
        all_characters, all_locations, all_events, all_relationships,
    )

    log.info(
        "Pipeline finished: novel_id=%r api_calls=%d "
        "input_tokens=%d output_tokens=%d elapsed_ms=%.0f",
        novel_id,
        rl_client.call_count,
        rl_client.total_input_tokens,
        rl_client.total_output_tokens,
        _elapsed_ms(),
    )

    return NovelExtractionResult(
        novel_id=novel_id,
        characters=all_characters,
        locations=all_locations,
        events=all_events,
        relationships=all_relationships,
        chapters=chapter_units,
        summary=summary,
        warnings=warnings,
    )
