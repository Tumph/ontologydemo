"""
Event extraction from novel chapters via LLM.

``extract_events()`` is the main entry point.  Given a chapter's text, its
ordinal number, the list of known characters and locations from prior
extractions, and the last few events from the previous chapter (for causal
continuity), it calls the configured LLM and returns a validated list of
``AnyEvent`` Pydantic models.

Design decisions
────────────────
All 11 event types from the narr:Event hierarchy are handled by a single flat
JSON Schema.  Type-specific optional fields (focaliser, host,
departure_location, arrival_location, vehicle, revealed_content_summary) are
declared optional and silently ignored for events that don't use them.

Participant and location references are returned by the LLM as canonical names
(or existing IDs), then resolved to stable ID slugs via ``_build_name_to_id``
and ``_build_loc_name_to_id``.  If a name cannot be resolved, a warning is
logged and a best-effort slug is generated so the event is not lost.

``sub_events`` (the inverse of ``sub_event_of``) is computed post-parse from
the LLM output, because the LLM declares ``sub_event_of`` on children without
knowing the full sibling list.

Retry policy
────────────
Up to ``max_retries=3`` attempts with exponential back-off (1 s, 2 s, 4 s).
The error message is fed back to the model on retry for self-correction.

Granularity warnings
─────────────────────
  > 20 events returned  → WARNING: too granular
  < 3 events returned   → WARNING: key beats may be missing

Logging
───────
Each LLM call logs at INFO:
  chapter_number, model, provider, input_tokens, output_tokens, elapsed_ms
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from app.extraction.llm_client import LLMClient, LLMResponse, get_llm_client
from app.models.entities import AnyCharacter, AnyLocation
from app.models.events import (
    ActionEvent,
    AnyEvent,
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
from app.models.enums import EventType, SentimentValue
from app.utils.text import slugify

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Retry configuration
# ---------------------------------------------------------------------------

_MAX_RETRIES = 3
_RETRY_BASE_DELAY = 1.0  # seconds
_RETRY_BACKOFF_FACTOR = 2.0
_MAX_PRIOR_EVENTS = 5  # How many prior-chapter events to include in context


# ---------------------------------------------------------------------------
# Tool / schema definition (shared by Anthropic tool-use and Gemini schema)
# ---------------------------------------------------------------------------

EXTRACTION_TOOL_NAME = "extract_events"

EXTRACTION_TOOL_DESCRIPTION = (
    "Extract all significant narrative events from the provided novel chapter "
    "and return them as structured data matching the NarrativeGraph ontology schema."
)

EXTRACTION_TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["events"],
    "properties": {
        "events": {
            "type": "array",
            "description": (
                "All significant narrative events in this chapter, ordered by "
                "discourse_order (position in text). Aim for 5-15 events."
            ),
            "items": {
                "type": "object",
                "required": [
                    "id",
                    "event_type",
                    "description",
                    "participants",
                    "story_time_order",
                    "discourse_order",
                ],
                "properties": {
                    "id": {
                        "type": "string",
                        "description": (
                            "Unique slug identifier for this event. Use lowercase with "
                            "underscores, prefixed with 'ev_'. Must be unique within "
                            "the novel. Example: 'ev_darcy_insults_elizabeth'."
                        ),
                    },
                    "event_type": {
                        "type": "string",
                        "enum": [
                            "DialogueEvent",
                            "ActionEvent",
                            "InternalEvent",
                            "SocialEvent",
                            "Ball",
                            "Dinner",
                            "Visit",
                            "Wedding",
                            "TravelEvent",
                            "ConflictEvent",
                            "RevelationEvent",
                        ],
                        "description": (
                            "The event class from the narr:Event hierarchy. "
                            "DialogueEvent: conversation between ≥2 characters. "
                            "ActionEvent: physical action changing story state. "
                            "InternalEvent: thought/realisation (1 participant, focaliser). "
                            "Ball/Dinner/Visit/Wedding: specific social gatherings. "
                            "SocialEvent: generic gathering when subtype is unclear. "
                            "TravelEvent: movement between locations (use departure/arrival). "
                            "ConflictEvent: opposition, disagreement, or rejection. "
                            "RevelationEvent: concealed information becomes known."
                        ),
                    },
                    "description": {
                        "type": "string",
                        "description": (
                            "1-3 sentence neutral description of what happens. "
                            "Use canonical character names."
                        ),
                    },
                    "excerpt_text": {
                        "type": "string",
                        "description": (
                            "A verbatim quote from the chapter text (≤30 words) that "
                            "most directly evidences this event. ONLY include if you "
                            "can find an exact match — do NOT paraphrase or fabricate."
                        ),
                    },
                    "participants": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                        "description": (
                            "Canonical names (or IDs) of every character involved. "
                            "Must match entries from the KNOWN CHARACTERS section. "
                            "DialogueEvent requires ≥2 participants."
                        ),
                    },
                    "initiator": {
                        "type": ["string", "null"],
                        "description": (
                            "Canonical name (or ID) of the character who initiates or "
                            "is primarily responsible. Must be in participants."
                        ),
                    },
                    "location": {
                        "type": ["string", "null"],
                        "description": (
                            "Canonical name or ID of the location. Use IDs from "
                            "KNOWN LOCATIONS. Omit for InternalEvents and TravelEvents."
                        ),
                    },
                    "story_time_order": {
                        "type": "integer",
                        "minimum": 0,
                        "description": (
                            "Position in the story's internal chronology (fabula). "
                            "Equals discourse_order unless there is a temporal anomaly. "
                            "ANALEPSIS (flashback): story_time_order < discourse_order. "
                            "PROLEPSIS (flash-forward): story_time_order > discourse_order."
                        ),
                    },
                    "discourse_order": {
                        "type": "integer",
                        "minimum": 0,
                        "description": (
                            "Position as narrated in the text (sjuzhet). Use "
                            "chapter_number × 100 + (event_index × 10). "
                            "Example: chapter 3, first event → 300; next → 310."
                        ),
                    },
                    "causes": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "IDs of events this event DIRECTLY causes (not transitive). "
                            "May reference events in this chapter or in prior_events."
                        ),
                    },
                    "precedes_events": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "IDs of events that immediately follow in story time "
                            "(direct succession, 1-2 events only)."
                        ),
                    },
                    "sub_event_of": {
                        "type": ["string", "null"],
                        "description": (
                            "ID of the parent compound event this belongs to "
                            "(e.g. a Ball that contains this DialogueEvent). "
                            "Null for top-level events. The pipeline computes "
                            "sub_events (inverse) automatically from this field."
                        ),
                    },
                    "themes": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Slugified theme IDs this event embodies. "
                            "Example: ['pride', 'class', 'marriage_market']."
                        ),
                    },
                    "emotions": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Slugified emotion IDs characterising the affective tone. "
                            "Example: ['embarrassment', 'contempt']."
                        ),
                    },
                    "sentiment": {
                        "type": "string",
                        "enum": ["positive", "negative", "neutral", "mixed"],
                        "description": "Overall sentiment polarity of this event.",
                    },
                    "importance_score": {
                        "type": "number",
                        "minimum": 0.0,
                        "maximum": 1.0,
                        "description": (
                            "How pivotal this event is to the plot. "
                            "0.8-1.0: climactic/turning point. 0.5-0.8: significant. "
                            "0.2-0.5: routine scene. 0.0-0.2: minor background detail."
                        ),
                    },
                    "confidence": {
                        "type": "number",
                        "minimum": 0.0,
                        "maximum": 1.0,
                        "description": (
                            "Extraction certainty. 0.95+ for explicit events; "
                            "0.7-0.9 for implied events."
                        ),
                    },
                    # ── Type-specific optional fields ──────────────────────
                    "focaliser": {
                        "type": ["string", "null"],
                        "description": (
                            "[InternalEvent only] Canonical name of the character "
                            "through whose POV this event is rendered. Defaults to "
                            "the single participant if omitted."
                        ),
                    },
                    "host": {
                        "type": ["string", "null"],
                        "description": (
                            "[SocialEvent / Ball / Dinner / Visit / Wedding only] "
                            "Canonical name of the host or organiser. For Visit, this "
                            "is the character being visited, not the caller."
                        ),
                    },
                    "departure_location": {
                        "type": ["string", "null"],
                        "description": (
                            "[TravelEvent only] Canonical name or ID of the departure "
                            "location. At least one of departure_location / "
                            "arrival_location must be set."
                        ),
                    },
                    "arrival_location": {
                        "type": ["string", "null"],
                        "description": (
                            "[TravelEvent only] Canonical name or ID of the arrival "
                            "location. At least one of departure_location / "
                            "arrival_location must be set."
                        ),
                    },
                    "vehicle": {
                        "type": ["string", "null"],
                        "description": (
                            "[TravelEvent only] ID of the vehicle used, if narratively "
                            "significant (elopements, forced proximity)."
                        ),
                    },
                    "revealed_content_summary": {
                        "type": ["string", "null"],
                        "description": (
                            "[RevelationEvent only] Brief summary of what was revealed. "
                            "Example: 'Wickham's attempted elopement with Georgiana Darcy.'"
                        ),
                    },
                },
            },
        }
    },
}


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------


@dataclass
class EventExtractionResult:
    """
    Output from a single chapter's event extraction pass.

    Attributes
    ----------
    chapter_number:
        The 1-based chapter ordinal that was processed.
    events:
        Validated list of ``AnyEvent`` instances extracted from this chapter.
    llm_response:
        Metadata for the LLM call (tokens, timing, model).
    """

    chapter_number: int
    events: list[AnyEvent] = field(default_factory=list)
    llm_response: LLMResponse | None = None


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------


def _build_system_prompt() -> str:
    return """\
You are an expert literary analyst and knowledge graph engineer.
Your task is to extract narrative events from a novel chapter and return
them as structured data matching the NarrativeGraph ontology schema.

═══════════════════════════════════════════════════════════════
EVENT TAXONOMY — 11 types
═══════════════════════════════════════════════════════════════

Type                 Required extra fields
─────────────────────────────────────────────────────────────
DialogueEvent        participants ≥ 2 (conversation between characters)
ActionEvent          (base fields only — physical state change)
InternalEvent        focaliser  (character whose POV renders the event)
                     participants = [focaliser]  (typically 1)
SocialEvent          host  (fallback when Ball/Dinner/Visit/Wedding unclear)
Ball                 host
Dinner               host
Visit                host  (the character BEING VISITED, not the caller)
Wedding              host  (optional)
TravelEvent          departure_location AND/OR arrival_location (at least 1)
                     location = null  (use departure/arrival fields instead)
ConflictEvent        (base fields only — opposition / rejection / fight)
RevelationEvent      revealed_content_summary  (what was disclosed)

Use the MOST SPECIFIC type. Use SocialEvent only when the particular
subtype (Ball/Dinner/Visit/Wedding) cannot be determined.

═══════════════════════════════════════════════════════════════
GRANULARITY
═══════════════════════════════════════════════════════════════

  Typical chapter:      5–15 events
  Too granular (warn):  > 20 events → consolidate; a scene ≠ every line
  Too sparse (warn):    < 3 events  → re-read; key beats may be missing

Count compound events as ONE event (with sub_events). Consolidate a
multi-exchange conversation into one DialogueEvent, not ten.

═══════════════════════════════════════════════════════════════
TEMPORAL ORDERING
═══════════════════════════════════════════════════════════════

discourse_order   = order events are NARRATED in the text.
                    Formula: chapter_number × 100 + (event_index × 10)
                    Example: chapter 3, events → 300, 310, 320, …

story_time_order  = chronological position in the STORY WORLD (fabula).
                    Set equal to discourse_order unless there is an anomaly.

ANALEPSIS  (flashback):   story_time_order  <  discourse_order
  The narrator refers to something that happened EARLIER in story time.
  Example: a character in Ch. 1 mentions viewing a house last week —
  that viewing has story_time_order below the Ch. 1 discourse range.

PROLEPSIS  (flash-forward):  story_time_order  >  discourse_order
  The narrator anticipates a future event. Rare in realist fiction.

═══════════════════════════════════════════════════════════════
COMPOUND EVENTS
═══════════════════════════════════════════════════════════════

A Ball (or Dinner, Visit) containing distinct sub-scenes:
  1. Model the gathering as one top-level event (e.g. Ball).
  2. Model each sub-scene as a child event with sub_event_of = parent ID.
  3. You do NOT need to populate sub_events — the pipeline derives it
     automatically from the sub_event_of fields you provide.

═══════════════════════════════════════════════════════════════
ANTI-HALLUCINATION RULES
═══════════════════════════════════════════════════════════════

excerpt_text   Must be ≤ 30 words and VERBATIM from the chapter text.
               If you cannot find a direct quote, OMIT this field.
               Never paraphrase, summarise, or fabricate a quotation.

participants   Use ONLY canonical names from KNOWN CHARACTERS (or IDs).
               If a character is not listed, use the fullest name from text.

causes         Lists only DIRECT causal links — this property is NOT
               transitive. Every causal hop must be an explicit entry.

OUTPUT: Return only the structured JSON from the extract_events tool.
Do not include any prose, commentary, or markdown outside the tool call."""


def _build_user_prompt(
    chapter_text: str,
    chapter_number: int,
    known_characters: list[AnyCharacter],
    known_locations: list[AnyLocation],
    prior_events: list[AnyEvent],
    previous_error: str | None = None,
) -> str:
    """Build the user turn content for an event extraction call."""

    # ── Known characters ────────────────────────────────────────────────────
    if known_characters:
        char_lines = [
            "## KNOWN CHARACTERS\n"
            "Use these canonical names (or IDs) in participants / initiator / "
            "focaliser / host fields.\n"
        ]
        for ch in known_characters:
            aliases_preview = ", ".join(ch.aliases[:5]) if ch.aliases else "(none)"
            char_lines.append(
                f"  ID: {ch.id}  |  Name: {ch.canonical_name}  |  Aliases: {aliases_preview}"
            )
        known_chars_section = "\n".join(char_lines)
    else:
        known_chars_section = (
            "## KNOWN CHARACTERS\n"
            "No characters extracted yet. Use character names as they appear in the text."
        )

    # ── Known locations ──────────────────────────────────────────────────────
    if known_locations:
        loc_lines = [
            "\n## KNOWN LOCATIONS\n"
            "Use these IDs in location / departure_location / arrival_location fields.\n"
        ]
        for loc in known_locations:
            loc_lines.append(
                f"  ID: {loc.id}  |  Name: {loc.canonical_name}  |  Type: {loc.location_type}"
            )
        known_locs_section = "\n".join(loc_lines)
    else:
        known_locs_section = (
            "\n## KNOWN LOCATIONS\n"
            "No locations extracted yet. Use location names as they appear in the text."
        )

    # ── Prior events ─────────────────────────────────────────────────────────
    tail_events = prior_events[-_MAX_PRIOR_EVENTS:] if prior_events else []
    if tail_events:
        prior_lines = [
            "\n## PRIOR EVENTS (last events from previous chapter)\n"
            "You may reference these IDs in causes / precedes_events fields.\n"
        ]
        for ev in tail_events:
            preview = ev.description[:100] + "…" if len(ev.description) > 100 else ev.description
            prior_lines.append(
                f"  ID: {ev.id}  |  Type: {ev.event_type}  |  {preview}"
            )
        prior_section = "\n".join(prior_lines)
    else:
        prior_section = ""

    # ── Retry error feedback ──────────────────────────────────────────────────
    error_section = ""
    if previous_error:
        error_section = (
            f"\n## CORRECTION REQUIRED\n"
            f"Your previous response failed validation with this error:\n"
            f"  {previous_error}\n"
            f"Please fix the issue and return corrected JSON.\n"
        )

    return (
        f"{known_chars_section}\n"
        f"{known_locs_section}\n"
        f"{prior_section}\n\n"
        f"## CHAPTER {chapter_number}\n\n"
        f"{chapter_text}\n"
        f"{error_section}"
    )


# ---------------------------------------------------------------------------
# Name / ID resolution helpers
# ---------------------------------------------------------------------------


def _build_name_to_id(characters: list[AnyCharacter]) -> dict[str, str]:
    """
    Build a case-insensitive canonical-name/alias/ID → character-ID lookup.

    Canonical name takes highest priority; aliases may only fill gaps.
    """
    mapping: dict[str, str] = {}
    for ch in characters:
        mapping[ch.id.lower()] = ch.id
        # Canonical name last wins among alias-level entries but fills gaps
        for alias in ch.aliases:
            if alias and alias.lower() not in mapping:
                mapping[alias.lower()] = ch.id
        # Canonical name always wins
        mapping[ch.canonical_name.lower()] = ch.id
    return mapping


def _build_loc_name_to_id(locations: list[AnyLocation]) -> dict[str, str]:
    """Build a case-insensitive name/alias/ID → location-ID lookup."""
    mapping: dict[str, str] = {}
    for loc in locations:
        mapping[loc.id.lower()] = loc.id
        for alias in loc.aliases:
            if alias and alias.lower() not in mapping:
                mapping[alias.lower()] = loc.id
        mapping[loc.canonical_name.lower()] = loc.id
    return mapping


def _resolve_name(
    name: str | None,
    name_to_id: dict[str, str],
    entity_type: str,
    event_id: str,
) -> str | None:
    """
    Resolve a canonical name (or ID) to a known ID.

    Falls back to a slugified version with a warning when the name is not in
    the known list.  Returns None for empty/None input.
    """
    if not name or not name.strip():
        return None
    key = name.strip().lower()
    resolved = name_to_id.get(key)
    if resolved:
        return resolved
    # Not in known list — best-effort slugify and warn
    slug = slugify(name.strip())
    if slug:
        logger.warning(
            "Event %r: %s %r not in known list; using slug %r",
            event_id,
            entity_type,
            name,
            slug,
        )
        return slug
    logger.warning(
        "Event %r: could not resolve %s %r; skipping reference",
        event_id,
        entity_type,
        name,
    )
    return None


# ---------------------------------------------------------------------------
# Event ID sanitisation
# ---------------------------------------------------------------------------


def _sanitize_event_id(raw_id: str, used_ids: set[str]) -> str:
    """
    Ensure an event ID is a valid slug, prefixed with ``ev_``, and unique.

    The uniqueness check uses *used_ids* (mutated in place).
    """
    raw_id = (raw_id or "").strip()

    # Strip leading 'ev_' before slugifying so we don't get 'ev_ev_...'
    body = raw_id[3:] if raw_id.startswith("ev_") else raw_id
    body_slug = slugify(body)

    slug = f"ev_{body_slug}" if body_slug else "ev_event"

    candidate = slug
    suffix = 0
    while candidate in used_ids:
        suffix += 1
        candidate = f"{slug}_{suffix}"

    used_ids.add(candidate)
    return candidate


# ---------------------------------------------------------------------------
# Event construction
# ---------------------------------------------------------------------------

# Maps EventType enum value → concrete Pydantic class
_EVENT_TYPE_MAP: dict[EventType, type] = {
    EventType.DIALOGUE: DialogueEvent,
    EventType.ACTION: ActionEvent,
    EventType.INTERNAL: InternalEvent,
    EventType.SOCIAL: SocialEvent,
    EventType.BALL: Ball,
    EventType.DINNER: Dinner,
    EventType.VISIT: Visit,
    EventType.WEDDING: Wedding,
    EventType.TRAVEL: TravelEvent,
    EventType.CONFLICT: ConflictEvent,
    EventType.REVELATION: RevelationEvent,
}

_SOCIAL_TYPES = frozenset(
    {EventType.SOCIAL, EventType.BALL, EventType.DINNER, EventType.VISIT, EventType.WEDDING}
)


def _build_event(
    raw: dict[str, Any],
    chapter_number: int,
    name_to_id: dict[str, str],
    loc_name_to_id: dict[str, str],
    used_ids: set[str],
) -> AnyEvent:
    """
    Build a validated ``AnyEvent`` from one raw LLM result entry.

    Resolves participant/location names to IDs, sanitises the event ID,
    clamps numeric fields, and routes to the correct Pydantic leaf class.

    Raises
    ------
    ValueError
        If the event has no resolvable participants or Pydantic validation fails.
    """
    raw_id = str(raw.get("id") or "")
    event_id = _sanitize_event_id(raw_id, used_ids)

    # ── Resolve event type ────────────────────────────────────────────────────
    event_type_str = str(raw.get("event_type") or "ActionEvent").strip()
    try:
        event_type = EventType(event_type_str)
    except ValueError:
        logger.warning(
            "Event %r: unknown event_type %r; falling back to ActionEvent",
            event_id,
            event_type_str,
        )
        event_type = EventType.ACTION

    # ── Resolve participants ───────────────────────────────────────────────────
    raw_participants: list[Any] = raw.get("participants") or []
    resolved_participants: list[str] = []
    seen_pids: set[str] = set()
    for p in raw_participants:
        pid = _resolve_name(str(p) if p else None, name_to_id, "participant", event_id)
        if pid and pid not in seen_pids:
            resolved_participants.append(pid)
            seen_pids.add(pid)

    # ── Resolve initiator ─────────────────────────────────────────────────────
    raw_initiator = raw.get("initiator") or None
    resolved_initiator: str | None = None
    if raw_initiator:
        resolved_initiator = _resolve_name(
            str(raw_initiator), name_to_id, "initiator", event_id
        )
        # Initiator must be in participants (Pydantic validator requirement)
        if resolved_initiator and resolved_initiator not in seen_pids:
            resolved_participants.append(resolved_initiator)
            seen_pids.add(resolved_initiator)

    if not resolved_participants:
        raise ValueError(f"Event {event_id!r} has no resolvable participants")

    # ── Resolve location ──────────────────────────────────────────────────────
    resolved_location: str | None = None
    if event_type != EventType.TRAVEL:
        resolved_location = _resolve_name(
            raw.get("location"), loc_name_to_id, "location", event_id
        )

    # ── Sentiment ─────────────────────────────────────────────────────────────
    sentiment_raw = str(raw.get("sentiment") or "neutral").strip()
    try:
        sentiment = SentimentValue(sentiment_raw)
    except ValueError:
        sentiment = SentimentValue.NEUTRAL

    # ── Numeric fields (clamped) ──────────────────────────────────────────────
    importance_score = max(0.0, min(1.0, float(raw.get("importance_score") or 0.5)))
    confidence = max(0.0, min(1.0, float(raw.get("confidence") or 0.9)))
    story_time_order = max(0, int(raw.get("story_time_order") or chapter_number * 100))
    discourse_order = max(0, int(raw.get("discourse_order") or chapter_number * 100))

    # ── Common fields ─────────────────────────────────────────────────────────
    common_fields: dict[str, Any] = {
        "id": event_id,
        "description": str(raw.get("description") or "").strip(),
        "excerpt_text": raw.get("excerpt_text") or None,
        "participants": resolved_participants,
        "initiator": resolved_initiator,
        "location": resolved_location,
        "story_time_order": story_time_order,
        "discourse_order": discourse_order,
        "chapter": chapter_number,
        "causes": list(raw.get("causes") or []),
        "precedes_events": list(raw.get("precedes_events") or []),
        "sub_event_of": raw.get("sub_event_of") or None,
        "themes": list(raw.get("themes") or []),
        "emotions": list(raw.get("emotions") or []),
        "sentiment": sentiment,
        "importance_score": importance_score,
        "confidence": confidence,
        "occurs_within": [f"ch_{chapter_number:02d}"],
    }

    # ── Type-specific fields ───────────────────────────────────────────────────
    type_specific: dict[str, Any] = {}

    if event_type == EventType.INTERNAL:
        raw_focaliser = raw.get("focaliser") or None
        focaliser_id = (
            _resolve_name(str(raw_focaliser), name_to_id, "focaliser", event_id)
            if raw_focaliser
            else resolved_participants[0]
        )
        type_specific["focaliser"] = focaliser_id

    elif event_type in _SOCIAL_TYPES:
        raw_host = raw.get("host") or None
        if raw_host:
            type_specific["host"] = _resolve_name(
                str(raw_host), name_to_id, "host", event_id
            )

    elif event_type == EventType.TRAVEL:
        dep = _resolve_name(
            raw.get("departure_location"), loc_name_to_id, "departure_location", event_id
        )
        arr = _resolve_name(
            raw.get("arrival_location"), loc_name_to_id, "arrival_location", event_id
        )
        type_specific["departure_location"] = dep
        type_specific["arrival_location"] = arr
        type_specific["vehicle"] = raw.get("vehicle") or None

    elif event_type == EventType.REVELATION:
        type_specific["revealed_content_summary"] = raw.get("revealed_content_summary") or None

    event_cls = _EVENT_TYPE_MAP[event_type]
    return event_cls(**common_fields, **type_specific)  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# sub_events inverse computation
# ---------------------------------------------------------------------------


def _build_sub_events_inverse(events: list[AnyEvent]) -> list[AnyEvent]:
    """
    Compute ``sub_events`` on parent events from children's ``sub_event_of``.

    The LLM is only asked to set ``sub_event_of`` on child events.  This
    post-processing pass derives the inverse relationship and updates the
    parent event via ``model_copy``.
    """
    id_to_idx: dict[str, int] = {ev.id: i for i, ev in enumerate(events)}

    # Collect children per parent
    parent_children: dict[str, list[str]] = {}
    for ev in events:
        if ev.sub_event_of:
            parent_children.setdefault(ev.sub_event_of, []).append(ev.id)

    result = list(events)
    for parent_id, children in parent_children.items():
        idx = id_to_idx.get(parent_id)
        if idx is None:
            # Parent is from a previous chapter — cannot update it here
            continue
        parent = result[idx]
        existing_sub = set(parent.sub_events)
        new_children = [c for c in children if c not in existing_sub]
        if new_children:
            result[idx] = parent.model_copy(
                update={"sub_events": parent.sub_events + new_children}
            )

    return result


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------


def _parse_extraction_response(
    raw_data: dict[str, Any],
    chapter_number: int,
    known_characters: list[AnyCharacter],
    known_locations: list[AnyLocation],
) -> list[AnyEvent]:
    """
    Convert a raw LLM response dict into validated ``AnyEvent`` instances.

    Per-event validation failures are logged as warnings and the offending
    event is skipped — a partial result is better than no result.

    Returns
    -------
    list[AnyEvent]
        Validated events, with ``sub_events`` populated from ``sub_event_of``.
    """
    name_to_id = _build_name_to_id(known_characters)
    loc_name_to_id = _build_loc_name_to_id(known_locations)

    raw_events: list[Any] = raw_data.get("events", [])
    if not isinstance(raw_events, list):
        raise ValueError(
            f"Expected 'events' to be a list, got {type(raw_events).__name__}"
        )

    n = len(raw_events)
    if n > 20:
        logger.warning(
            "Chapter %d: LLM returned %d events (>20 threshold); "
            "granularity may be too fine — consider consolidating scenes",
            chapter_number,
            n,
        )
    elif 0 < n < 3:
        logger.warning(
            "Chapter %d: LLM returned only %d event(s) (<3 threshold); "
            "key narrative beats may be missing",
            chapter_number,
            n,
        )

    events: list[AnyEvent] = []
    used_ids: set[str] = set()

    for i, raw in enumerate(raw_events):
        if not isinstance(raw, dict):
            logger.warning(
                "Chapter %d: skipping non-dict event at index %d: %r",
                chapter_number,
                i,
                raw,
            )
            continue

        try:
            event = _build_event(raw, chapter_number, name_to_id, loc_name_to_id, used_ids)
            events.append(event)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Chapter %d: skipping event %d (id=%r): %s",
                chapter_number,
                i,
                raw.get("id", "?"),
                exc,
            )

    events = _build_sub_events_inverse(events)
    return events


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def extract_events(
    chapter_text: str,
    chapter_number: int,
    known_characters: list[AnyCharacter],
    known_locations: list[AnyLocation],
    prior_events: list[AnyEvent],
    *,
    llm_client: LLMClient | None = None,
    max_retries: int = _MAX_RETRIES,
    novel_id: str = "unknown",
) -> EventExtractionResult:
    """
    Extract narrative events from *chapter_text* using the configured LLM.

    Parameters
    ----------
    chapter_text:
        Plain text of the chapter (already cleaned by the ingestion pipeline).
    chapter_number:
        1-based chapter ordinal.
    known_characters:
        All characters extracted from prior and current chapters (used for
        participant name resolution and prompt context).
    known_locations:
        All locations extracted so far (used for location ID resolution).
    prior_events:
        Events from the previous chapter (last ``_MAX_PRIOR_EVENTS`` are sent
        to the LLM as causal-continuity context).
    llm_client:
        Pre-configured client.  When None, ``get_llm_client()`` is called.
    max_retries:
        Maximum LLM call attempts before raising.  Default: 3.
    novel_id:
        Novel identifier added to log records for traceability.

    Returns
    -------
    EventExtractionResult
        Contains the extracted events and LLM metadata.

    Raises
    ------
    RuntimeError
        After all retries are exhausted.
    """
    log = logging.LoggerAdapter(
        logger,
        {"chapter": chapter_number, "novel_id": novel_id},
    )

    if not chapter_text or not chapter_text.strip():
        log.warning(
            "extract_events() called with empty chapter text — returning empty list"
        )
        return EventExtractionResult(chapter_number=chapter_number, events=[])

    client = llm_client or get_llm_client()
    system = _build_system_prompt()

    last_error: str | None = None
    last_exc: Exception | None = None

    for attempt in range(max_retries):
        if attempt > 0:
            delay = _RETRY_BASE_DELAY * (_RETRY_BACKOFF_FACTOR ** (attempt - 1))
            log.info(
                "Retry %d/%d after error: %s (waiting %.1fs)",
                attempt,
                max_retries - 1,
                last_error,
                delay,
            )
            time.sleep(delay)

        user_content = _build_user_prompt(
            chapter_text=chapter_text,
            chapter_number=chapter_number,
            known_characters=known_characters,
            known_locations=known_locations,
            prior_events=prior_events,
            previous_error=last_error if attempt > 0 else None,
        )
        messages = [{"role": "user", "content": user_content}]

        try:
            raw_data, llm_resp = client.complete_json(
                system=system,
                messages=messages,
                tool_name=EXTRACTION_TOOL_NAME,
                tool_description=EXTRACTION_TOOL_DESCRIPTION,
                tool_schema=EXTRACTION_TOOL_SCHEMA,
                max_tokens=8192,
            )
            log.info(
                "LLM extraction: chapter=%d attempt=%d provider=%s model=%s "
                "input_tokens=%d output_tokens=%d elapsed_ms=%.1f",
                chapter_number,
                attempt + 1,
                llm_resp.provider,
                llm_resp.model,
                llm_resp.input_tokens,
                llm_resp.output_tokens,
                llm_resp.elapsed_ms,
            )

            events = _parse_extraction_response(
                raw_data=raw_data,
                chapter_number=chapter_number,
                known_characters=known_characters,
                known_locations=known_locations,
            )
            log.info(
                "Extracted %d valid events from chapter %d",
                len(events),
                chapter_number,
            )
            return EventExtractionResult(
                chapter_number=chapter_number,
                events=events,
                llm_response=llm_resp,
            )

        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
            last_exc = exc
            if _is_fatal_error(exc):
                log.error("Fatal LLM error (no retry): %s", exc)
                raise

            log.warning(
                "Extraction attempt %d/%d failed: %s",
                attempt + 1,
                max_retries,
                exc,
            )

    raise RuntimeError(
        f"Event extraction failed after {max_retries} attempts for "
        f"chapter {chapter_number}. Last error: {last_error}"
    ) from last_exc


def _is_fatal_error(exc: Exception) -> bool:
    """Return True for errors that should not be retried (auth / permission)."""
    try:
        import anthropic as _anthropic

        if isinstance(
            exc,
            (_anthropic.AuthenticationError, _anthropic.PermissionDeniedError),
        ):
            return True
    except ImportError:
        pass
    return False
