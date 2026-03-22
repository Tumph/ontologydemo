"""
Relationship extraction from novel chapters via LLM.

``extract_relationships()`` is the main entry point.  Given a chapter's text,
its ordinal number, the already-known characters and events, and the full set
of relationships extracted from previous chapters, it calls the configured LLM
and returns an updated list of ``AnyRelationship`` Pydantic models.

Design: reified evolution
─────────────────────────
Relationships are first-class nodes in the knowledge graph (reified, not mere
edges).  A bond's *phase* changes over time — acquaintance → rivalry →
grudging respect — and each phase is a **separate instance** linked by
``evolves_from``.  Existing relationship instances are NEVER mutated; only
``mentioned_in`` is extended when a chapter re-evidences an unchanged phase.

The LLM receives:
  1. All EXISTING relationships so it can recognise them.
  2. Clear instructions: create a NEW relationship entity for any evolution;
     leave existing instances untouched.

Deduplication logic (performed by this module, not the LLM):
  - If the LLM returns an ID that already exists → update ``mentioned_in``.
  - If the LLM returns a new pair/type not in the existing set → add as new.
  - A relationship with ``evolves_from`` set is always treated as new.

Retry policy
────────────
Up to ``max_retries=3`` attempts with exponential back-off (1 s, 2 s, 4 s).
Error text is fed back to the model for self-correction.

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
from app.models.entities import AnyCharacter
from app.models.events import AnyEvent
from app.models.relationships import (
    AnyRelationship,
    EmploymentRelationship,
    FamilialRelationship,
    FriendshipRelationship,
    RelationshipBase,
    RivalryRelationship,
    RomanticRelationship,
    SocialAcquaintance,
)
from app.models.enums import RelationshipSentiment, RelationshipType, RomanticStatus
from app.utils.text import slugify

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Retry configuration
# ---------------------------------------------------------------------------

_MAX_RETRIES = 3
_RETRY_BASE_DELAY = 1.0
_RETRY_BACKOFF_FACTOR = 2.0
_MAX_PRIOR_EVENTS = 10  # Events from this chapter shown to LLM for start/end refs


# ---------------------------------------------------------------------------
# Tool / schema definition
# ---------------------------------------------------------------------------

EXTRACTION_TOOL_NAME = "extract_relationships"

EXTRACTION_TOOL_DESCRIPTION = (
    "Extract all character relationships evidenced in the provided novel chapter "
    "and return them as structured data matching the NarrativeGraph ontology schema."
)

EXTRACTION_TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["relationships"],
    "properties": {
        "relationships": {
            "type": "array",
            "description": (
                "All relationships newly evidenced or evolved in this chapter. "
                "Do NOT include existing relationships that are unchanged."
            ),
            "items": {
                "type": "object",
                "required": [
                    "id",
                    "relationship_type",
                    "participant_1",
                    "participant_2",
                    "description",
                    "phase_label",
                    "sentiment",
                    "confidence",
                ],
                "properties": {
                    "id": {
                        "type": "string",
                        "description": (
                            "Unique slug ID for this relationship phase. Prefix with "
                            "'rel_'. For evolutions, append a counter suffix: "
                            "'rel_darcy_elizabeth_1', 'rel_darcy_elizabeth_2', …"
                        ),
                    },
                    "relationship_type": {
                        "type": "string",
                        "enum": [
                            "FamilialRelationship",
                            "RomanticRelationship",
                            "FriendshipRelationship",
                            "RivalryRelationship",
                            "EmploymentRelationship",
                            "SocialAcquaintance",
                        ],
                        "description": (
                            "The OWL subclass classifying this bond. "
                            "FamilialRelationship: blood or legal family. "
                            "RomanticRelationship: romantic attachment or marriage. "
                            "FriendshipRelationship: mutual goodwill, no romance. "
                            "RivalryRelationship: active opposition or enmity. "
                            "EmploymentRelationship: employer/authority over employee. "
                            "SocialAcquaintance: surface-level mutual recognition "
                            "(default when no stronger type can be determined)."
                        ),
                    },
                    "participant_1": {
                        "type": "string",
                        "description": (
                            "Canonical name (or ID) of the first participant. "
                            "Must match an entry in KNOWN CHARACTERS."
                        ),
                    },
                    "participant_2": {
                        "type": "string",
                        "description": (
                            "Canonical name (or ID) of the second participant. "
                            "Must be different from participant_1."
                        ),
                    },
                    "description": {
                        "type": "string",
                        "description": (
                            "1-2 sentence description of this specific phase of the bond. "
                            "Describe what makes THIS phase distinct from others."
                        ),
                    },
                    "phase_label": {
                        "type": "string",
                        "description": (
                            "Short human-readable edge label for this phase. "
                            "Examples: 'mutual dislike', 'courtship', 'betrothed', "
                            "'estrangement', 'father and daughter', 'patron and clergyman'."
                        ),
                    },
                    "sentiment": {
                        "type": "string",
                        "enum": ["positive", "negative", "neutral", "mixed", "ambivalent"],
                        "description": (
                            "Prevailing emotional tone. Use 'ambivalent' for "
                            "bonds with genuine competing emotions (e.g. Darcy-Elizabeth "
                            "midpoint: she dislikes him, he is drawn to her)."
                        ),
                    },
                    "confidence": {
                        "type": "number",
                        "minimum": 0.0,
                        "maximum": 1.0,
                        "description": (
                            "Extraction certainty. 0.95+ for explicitly stated bonds; "
                            "0.7-0.94 for clearly implied; below 0.7 for inferred/implicit. "
                            "Use lower values for relationships implied by behaviour rather "
                            "than stated directly — do NOT omit them."
                        ),
                    },
                    "is_symmetric": {
                        "type": "boolean",
                        "description": (
                            "Whether both participants reciprocate the nature of this bond. "
                            "False for unrequited attachment or one-sided rivalry. "
                            "Defaults to True for Familial/Friendship/SocialAcquaintance."
                        ),
                    },
                    "start_event": {
                        "type": ["string", "null"],
                        "description": (
                            "ID of the event that initiated this phase. "
                            "Use IDs from KNOWN EVENTS. Omit if the bond predates "
                            "the extracted narrative."
                        ),
                    },
                    "end_event": {
                        "type": ["string", "null"],
                        "description": (
                            "ID of the event that concluded this phase. "
                            "Set this on the OLD relationship when creating an evolution. "
                            "Omit for ongoing phases."
                        ),
                    },
                    "evolves_from": {
                        "type": ["string", "null"],
                        "description": (
                            "ID of the preceding relationship instance this phase "
                            "evolves from. Use IDs from EXISTING RELATIONSHIPS. "
                            "This is the key field for relationship arc modelling — "
                            "always set it when creating an evolution."
                        ),
                    },
                    # ── Type-specific optional fields ──────────────────────────
                    "familial_role": {
                        "type": ["string", "null"],
                        "description": (
                            "[FamilialRelationship only] Semicolon-separated role pair "
                            "aligned to participant_1;participant_2 order. "
                            "Example: 'father;daughter', 'husband;wife', 'brother;sister'."
                        ),
                    },
                    "status": {
                        "type": ["string", "null"],
                        "enum": [
                            "interested", "courting", "engaged",
                            "married", "separated", "widowed", None,
                        ],
                        "description": (
                            "[RomanticRelationship only] Formal state of this phase. "
                            "Create a new instance via evolves_from for each status change."
                        ),
                    },
                    "intensity": {
                        "type": ["integer", "null"],
                        "minimum": 1,
                        "maximum": 5,
                        "description": (
                            "[FriendshipRelationship only] Closeness on a 1-5 scale. "
                            "1 = distant, 3 = solid friend, 5 = intimate confidant."
                        ),
                    },
                    "employer_role": {
                        "type": ["string", "null"],
                        "description": (
                            "[EmploymentRelationship only] Role of participant_1 as the "
                            "employer/authority. Examples: 'patron', 'master', 'colonel'."
                        ),
                    },
                    "employee_role": {
                        "type": ["string", "null"],
                        "description": (
                            "[EmploymentRelationship only] Role of participant_2 as the "
                            "employee/subordinate. Examples: 'clergyman', 'servant'."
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
class RelationshipExtractionResult:
    """
    Output from a single chapter's relationship extraction pass.

    Attributes
    ----------
    chapter_number:
        The 1-based chapter ordinal that was processed.
    relationships:
        Complete updated list of ALL relationships after this chapter:
        existing (with updated ``mentioned_in``) + newly extracted.
    new_ids:
        IDs of relationship instances that did not exist before this chapter.
    updated_ids:
        IDs of existing relationships whose ``mentioned_in`` was extended.
    llm_response:
        LLM call metadata (tokens, timing, model).
    """

    chapter_number: int
    relationships: list[AnyRelationship] = field(default_factory=list)
    new_ids: list[str] = field(default_factory=list)
    updated_ids: list[str] = field(default_factory=list)
    llm_response: LLMResponse | None = None


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------


def _build_system_prompt() -> str:
    return """\
You are an expert literary analyst and knowledge graph engineer.
Your task is to extract character relationships from a novel chapter and return
them as structured data matching the NarrativeGraph ontology schema.

═══════════════════════════════════════════════════════════════
RELATIONSHIP TAXONOMY — 6 types
═══════════════════════════════════════════════════════════════

Type                    Extra fields          Notes
──────────────────────────────────────────────────────────────────────────
FamilialRelationship    familial_role         Blood or legal family bond.
                                              Usually permanent.
RomanticRelationship    status                Romantic attachment → marriage.
                                              status: interested / courting /
                                              engaged / married / separated /
                                              widowed
FriendshipRelationship  intensity (1–5)       Mutual goodwill, no romance.
RivalryRelationship     (none extra)          Active opposition or enmity.
                                              is_symmetric defaults False.
EmploymentRelationship  employer_role,        Authority/subordinate bond.
                        employee_role
SocialAcquaintance      (none extra)          Surface-level recognition.
                                              Default when no stronger type
                                              can be determined.

═══════════════════════════════════════════════════════════════
RELATIONSHIP EVOLUTION — the most important rule
═══════════════════════════════════════════════════════════════

Each PHASE of a bond is a SEPARATE relationship instance. When a bond
changes in this chapter (rivalry softens, acquaintance becomes courtship,
engagement is formalised as marriage):

  1. Create a NEW relationship entity with a new ID.
  2. Set evolves_from on the NEW entity to the predecessor's ID.
  3. Set end_event on the predecessor's entry (in the EXISTING RELATIONSHIPS
     list) by including it in your output with the same ID and end_event set.
  4. Do NOT change any other field on the predecessor instance.

The evolves_from chain is what makes the graph semantically rich — it lets
the visualiser animate relationship arcs across the full novel.

═══════════════════════════════════════════════════════════════
SCOPE CONSTRAINT — evidence requirement
═══════════════════════════════════════════════════════════════

Only extract relationships DIRECTLY EVIDENCED in this chapter.
Do not use your knowledge of the full novel to infer relationships that
are not shown here. Concretely:
  - If two characters do not interact or refer to each other: do NOT extract.
  - If a relationship is mentioned but unchanged from a known phase: do NOT
    re-extract it; it is already in EXISTING RELATIONSHIPS.
  - If a relationship is implicit (implied by behaviour, not stated): extract
    it WITH confidence < 0.7 to flag it as inferred.

For each new relationship, ask: "What specific moment in this chapter shows
this bond?" If you cannot point to a specific passage, do not include it.

═══════════════════════════════════════════════════════════════
PARTICIPANT RULE
═══════════════════════════════════════════════════════════════

Exactly 2 participants per relationship. Both must be distinct characters
from KNOWN CHARACTERS. A character cannot have a relationship with themselves.

═══════════════════════════════════════════════════════════════
CONFIDENCE SCORING
═══════════════════════════════════════════════════════════════

  0.95–1.00  Explicitly stated in dialogue or narration
  0.80–0.94  Clearly implied by direct interaction
  0.60–0.79  Inferred from behavioural cues
  0.00–0.59  Very uncertain — only include if clearly significant

OUTPUT: Return only the structured JSON from the extract_relationships tool.
Do not include any prose, commentary, or markdown outside the tool call."""


def _build_user_prompt(
    chapter_text: str,
    chapter_number: int,
    known_characters: list[AnyCharacter],
    known_events: list[AnyEvent],
    existing_relationships: list[AnyRelationship],
    previous_error: str | None = None,
) -> str:
    """Build the user turn content for a relationship extraction call."""

    # ── Known characters ─────────────────────────────────────────────────────
    if known_characters:
        char_lines = [
            "## KNOWN CHARACTERS\n"
            "Use these canonical names (or IDs) in participant_1 / participant_2.\n"
        ]
        for ch in known_characters:
            aliases_preview = ", ".join(ch.aliases[:4]) if ch.aliases else "(none)"
            char_lines.append(
                f"  ID: {ch.id}  |  Name: {ch.canonical_name}  |  Aliases: {aliases_preview}"
            )
        known_chars_section = "\n".join(char_lines)
    else:
        known_chars_section = (
            "## KNOWN CHARACTERS\n"
            "No characters extracted yet. Use names as they appear in the text."
        )

    # ── Known events (this chapter) ───────────────────────────────────────────
    chapter_events = [e for e in known_events if e.chapter == chapter_number]
    tail_events = chapter_events[-_MAX_PRIOR_EVENTS:]
    if tail_events:
        ev_lines = [
            "\n## KNOWN EVENTS (this chapter)\n"
            "Use these IDs in start_event / end_event fields.\n"
        ]
        for ev in tail_events:
            preview = ev.description[:80] + "…" if len(ev.description) > 80 else ev.description
            ev_lines.append(
                f"  ID: {ev.id}  |  Type: {ev.event_type}  |  {preview}"
            )
        known_events_section = "\n".join(ev_lines)
    else:
        known_events_section = (
            "\n## KNOWN EVENTS (this chapter)\n"
            "No events extracted yet for this chapter."
        )

    # ── Existing relationships ────────────────────────────────────────────────
    if existing_relationships:
        rel_lines = [
            "\n## EXISTING RELATIONSHIPS\n"
            "These phases already exist. Do NOT re-extract them unchanged.\n"
            "ONLY return an entry here if:\n"
            "  (a) You are adding an end_event to close a phase that evolved.\n"
            "  (b) This exact relationship ID is not present (it is new).\n"
        ]
        for rel in existing_relationships:
            p1, p2 = rel.participants
            evolves = f"  evolves_from: {rel.evolves_from}" if rel.evolves_from else ""
            end = f"  end_event: {rel.end_event}" if rel.end_event else ""
            rel_lines.append(
                f"  ID: {rel.id}  |  Type: {rel.relationship_type}"
                f"  |  {p1} ↔ {p2}  |  Phase: {rel.phase_label or '—'}"
                f"  |  Sentiment: {rel.sentiment}{evolves}{end}"
            )
        existing_section = "\n".join(rel_lines)
    else:
        existing_section = (
            "\n## EXISTING RELATIONSHIPS\n"
            "No relationships extracted yet. All relationships you find will be new."
        )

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
        f"{known_events_section}\n"
        f"{existing_section}\n\n"
        f"## CHAPTER {chapter_number}\n\n"
        f"{chapter_text}\n"
        f"{error_section}"
    )


# ---------------------------------------------------------------------------
# Name / ID resolution
# ---------------------------------------------------------------------------


def _build_name_to_id(characters: list[AnyCharacter]) -> dict[str, str]:
    """Case-insensitive canonical-name/alias/ID → character-ID lookup."""
    mapping: dict[str, str] = {}
    for ch in characters:
        mapping[ch.id.lower()] = ch.id
        for alias in ch.aliases:
            if alias and alias.lower() not in mapping:
                mapping[alias.lower()] = ch.id
        mapping[ch.canonical_name.lower()] = ch.id  # canonical wins
    return mapping


def _resolve_participant(
    name: str | None,
    name_to_id: dict[str, str],
    field_label: str,
    rel_id: str,
) -> str:
    """
    Resolve a participant name to an ID.

    Falls back to a slugified form with a warning.  Raises ValueError if the
    name is empty (a relationship with no participant is invalid).
    """
    if not name or not name.strip():
        raise ValueError(
            f"Relationship {rel_id!r}: {field_label} is empty or None"
        )
    key = name.strip().lower()
    resolved = name_to_id.get(key)
    if resolved:
        return resolved
    slug = slugify(name.strip())
    if not slug:
        raise ValueError(
            f"Relationship {rel_id!r}: could not resolve {field_label} {name!r}"
        )
    logger.warning(
        "Relationship %r: %s %r not in known characters; using slug %r",
        rel_id,
        field_label,
        name,
        slug,
    )
    return slug


# ---------------------------------------------------------------------------
# Relationship ID sanitisation
# ---------------------------------------------------------------------------


def _sanitize_rel_id(raw_id: str, used_ids: set[str]) -> str:
    """
    Ensure the relationship ID is a valid ``rel_``-prefixed slug and is unique.
    """
    raw_id = (raw_id or "").strip()
    body = raw_id[4:] if raw_id.startswith("rel_") else raw_id
    body_slug = slugify(body)
    slug = f"rel_{body_slug}" if body_slug else "rel_relationship"

    candidate = slug
    suffix = 0
    while candidate in used_ids:
        suffix += 1
        candidate = f"{slug}_{suffix}"

    used_ids.add(candidate)
    return candidate


# ---------------------------------------------------------------------------
# Relationship construction
# ---------------------------------------------------------------------------

_REL_TYPE_MAP: dict[RelationshipType, type] = {
    RelationshipType.FAMILIAL: FamilialRelationship,
    RelationshipType.ROMANTIC: RomanticRelationship,
    RelationshipType.FRIENDSHIP: FriendshipRelationship,
    RelationshipType.RIVALRY: RivalryRelationship,
    RelationshipType.EMPLOYMENT: EmploymentRelationship,
    RelationshipType.SOCIAL_ACQUAINTANCE: SocialAcquaintance,
}


def _build_relationship(
    raw: dict[str, Any],
    chapter_number: int,
    name_to_id: dict[str, str],
    used_ids: set[str],
) -> AnyRelationship:
    """
    Build a validated ``AnyRelationship`` from one raw LLM result entry.

    Resolves participant names to IDs, sanitises the ID, clamps confidence,
    and routes to the correct Pydantic leaf class.

    Raises
    ------
    ValueError
        If participants cannot be resolved, are identical, or Pydantic
        validation fails.
    """
    raw_id = str(raw.get("id") or "").strip()
    rel_id = _sanitize_rel_id(raw_id, used_ids)

    # ── Relationship type ─────────────────────────────────────────────────────
    rel_type_str = str(raw.get("relationship_type") or "SocialAcquaintance").strip()
    try:
        rel_type = RelationshipType(rel_type_str)
    except ValueError:
        logger.warning(
            "Relationship %r: unknown relationship_type %r; using SocialAcquaintance",
            rel_id,
            rel_type_str,
        )
        rel_type = RelationshipType.SOCIAL_ACQUAINTANCE

    # ── Participants ──────────────────────────────────────────────────────────
    p1 = _resolve_participant(raw.get("participant_1"), name_to_id, "participant_1", rel_id)
    p2 = _resolve_participant(raw.get("participant_2"), name_to_id, "participant_2", rel_id)

    if p1 == p2:
        raise ValueError(
            f"Relationship {rel_id!r}: participant_1 and participant_2 resolve "
            f"to the same ID {p1!r}. A character cannot have a relationship with themselves."
        )

    # ── Sentiment ─────────────────────────────────────────────────────────────
    sentiment_raw = str(raw.get("sentiment") or "neutral").strip()
    try:
        sentiment = RelationshipSentiment(sentiment_raw)
    except ValueError:
        sentiment = RelationshipSentiment.NEUTRAL

    # ── Numeric / bool fields ─────────────────────────────────────────────────
    confidence = max(0.0, min(1.0, float(raw.get("confidence") or 1.0)))
    is_symmetric_raw = raw.get("is_symmetric")
    # Default is_symmetric: False for rivalry, True for everything else
    default_symmetric = rel_type != RelationshipType.RIVALRY
    is_symmetric = bool(is_symmetric_raw) if is_symmetric_raw is not None else default_symmetric

    # ── Common fields ─────────────────────────────────────────────────────────
    common_fields: dict[str, Any] = {
        "id": rel_id,
        "participants": (p1, p2),
        "description": str(raw.get("description") or "").strip() or None,
        "phase_label": str(raw.get("phase_label") or "").strip() or None,
        "sentiment": sentiment,
        "confidence": confidence,
        "is_symmetric": is_symmetric,
        "start_event": raw.get("start_event") or None,
        "end_event": raw.get("end_event") or None,
        "evolves_from": raw.get("evolves_from") or None,
        "mentioned_in": [f"ch_{chapter_number:02d}"],
    }

    # ── Type-specific fields ──────────────────────────────────────────────────
    type_specific: dict[str, Any] = {}

    if rel_type == RelationshipType.FAMILIAL:
        type_specific["familial_role"] = raw.get("familial_role") or None

    elif rel_type == RelationshipType.ROMANTIC:
        status_raw = str(raw.get("status") or "interested").strip()
        try:
            type_specific["status"] = RomanticStatus(status_raw)
        except ValueError:
            logger.warning(
                "Relationship %r: unknown romantic status %r; using 'interested'",
                rel_id,
                status_raw,
            )
            type_specific["status"] = RomanticStatus.INTERESTED

    elif rel_type == RelationshipType.FRIENDSHIP:
        raw_intensity = raw.get("intensity")
        intensity = int(raw_intensity) if raw_intensity is not None else 3
        type_specific["intensity"] = max(1, min(5, intensity))

    elif rel_type == RelationshipType.EMPLOYMENT:
        type_specific["employer_role"] = raw.get("employer_role") or None
        type_specific["employee_role"] = raw.get("employee_role") or None

    rel_cls = _REL_TYPE_MAP[rel_type]
    return rel_cls(**common_fields, **type_specific)  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------


def _parse_extraction_response(
    raw_data: dict[str, Any],
    chapter_number: int,
    known_characters: list[AnyCharacter],
    existing_relationships: list[AnyRelationship],
) -> tuple[list[AnyRelationship], list[str], list[str]]:
    """
    Convert a raw LLM response dict into validated ``AnyRelationship`` instances.

    Applies deduplication against *existing_relationships*:
      - If the LLM returns an ID matching an existing relationship, only
        ``mentioned_in`` and ``end_event`` are updated (no full replacement).
      - If the LLM returns a new ID (or ``evolves_from`` is set), the
        relationship is added as new.

    Per-relationship validation failures are logged as warnings and skipped.

    Returns
    -------
    tuple[list[AnyRelationship], list[str], list[str]]
        (all_relationships, new_ids, updated_ids)
    """
    name_to_id = _build_name_to_id(known_characters)
    existing_by_id: dict[str, AnyRelationship] = {r.id: r for r in existing_relationships}
    working: dict[str, AnyRelationship] = dict(existing_by_id)

    new_ids: list[str] = []
    updated_ids: list[str] = []
    chapter_tag = f"ch_{chapter_number:02d}"

    raw_rels: list[Any] = raw_data.get("relationships", [])
    if not isinstance(raw_rels, list):
        raise ValueError(
            f"Expected 'relationships' to be a list, got {type(raw_rels).__name__}"
        )

    used_ids: set[str] = set(existing_by_id.keys())

    for i, raw in enumerate(raw_rels):
        if not isinstance(raw, dict):
            logger.warning(
                "Chapter %d: skipping non-dict relationship at index %d",
                chapter_number,
                i,
            )
            continue

        raw_id = str(raw.get("id") or "").strip()

        # ── Update path: LLM returned an existing ID ──────────────────────────
        # This only happens when the LLM is closing a phase (setting end_event).
        existing_match = existing_by_id.get(raw_id)
        if existing_match and not raw.get("evolves_from"):
            updated = _apply_chapter_update(existing_match, raw, chapter_tag)
            if updated is not existing_match:
                working[raw_id] = updated
                if raw_id not in updated_ids:
                    updated_ids.append(raw_id)
            continue

        # ── New relationship path ─────────────────────────────────────────────
        try:
            rel = _build_relationship(raw, chapter_number, name_to_id, used_ids)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Chapter %d: skipping relationship %d (id=%r): %s",
                chapter_number,
                i,
                raw.get("id", "?"),
                exc,
            )
            continue

        # Check for same-pair / same-type duplicate (LLM re-extracted unchanged)
        if not raw.get("evolves_from") and _is_duplicate(rel, existing_by_id):
            existing = _find_existing_match(rel, existing_by_id)
            if existing:
                updated = _add_chapter_mention(existing, chapter_tag)
                working[existing.id] = updated
                if existing.id not in updated_ids:
                    updated_ids.append(existing.id)
            continue

        working[rel.id] = rel
        new_ids.append(rel.id)

    return list(working.values()), new_ids, updated_ids


def _apply_chapter_update(
    existing: AnyRelationship,
    raw: dict[str, Any],
    chapter_tag: str,
) -> AnyRelationship:
    """
    Apply minimal updates to an existing relationship:
    extend ``mentioned_in`` and optionally set ``end_event``.
    """
    updates: dict[str, Any] = {}

    # Extend mentioned_in
    if chapter_tag not in existing.mentioned_in:
        updates["mentioned_in"] = existing.mentioned_in + [chapter_tag]

    # Accept a newly-set end_event from the LLM
    new_end = raw.get("end_event") or None
    if new_end and existing.end_event != new_end:
        updates["end_event"] = new_end

    if not updates:
        return existing
    return existing.model_copy(update=updates)


def _add_chapter_mention(existing: AnyRelationship, chapter_tag: str) -> AnyRelationship:
    """Extend ``mentioned_in`` with *chapter_tag* if not already present."""
    if chapter_tag in existing.mentioned_in:
        return existing
    return existing.model_copy(
        update={"mentioned_in": existing.mentioned_in + [chapter_tag]}
    )


def _pair_key(rel: RelationshipBase) -> frozenset[str]:
    """Canonical (unordered) participant pair for deduplication."""
    return frozenset(rel.participants)


def _is_duplicate(
    new_rel: AnyRelationship,
    existing_by_id: dict[str, AnyRelationship],
) -> bool:
    """
    Return True if *new_rel* has the same participant pair AND relationship type
    as an existing relationship in *existing_by_id* (same-phase re-extraction).
    """
    new_pair = _pair_key(new_rel)
    new_type = new_rel.relationship_type
    for existing in existing_by_id.values():
        if _pair_key(existing) == new_pair and existing.relationship_type == new_type:
            return True
    return False


def _find_existing_match(
    new_rel: AnyRelationship,
    existing_by_id: dict[str, AnyRelationship],
) -> AnyRelationship | None:
    """Find the existing relationship matching *new_rel*'s pair and type."""
    new_pair = _pair_key(new_rel)
    new_type = new_rel.relationship_type
    for existing in existing_by_id.values():
        if _pair_key(existing) == new_pair and existing.relationship_type == new_type:
            return existing
    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def extract_relationships(
    chapter_text: str,
    chapter_number: int,
    known_characters: list[AnyCharacter],
    known_events: list[AnyEvent],
    existing_relationships: list[AnyRelationship],
    *,
    llm_client: LLMClient | None = None,
    max_retries: int = _MAX_RETRIES,
    novel_id: str = "unknown",
) -> RelationshipExtractionResult:
    """
    Extract character relationships from *chapter_text* using the configured LLM.

    Parameters
    ----------
    chapter_text:
        Plain text of the chapter (already cleaned).
    chapter_number:
        1-based chapter ordinal.
    known_characters:
        All characters extracted so far (used for participant name resolution).
    known_events:
        All events extracted from this and prior chapters (used for
        start_event / end_event ID references in prompts).
    existing_relationships:
        All relationships extracted from previous chapters.  The LLM uses this
        list to recognise existing phases and model evolutions correctly.
    llm_client:
        Pre-configured client.  When None, ``get_llm_client()`` is called.
    max_retries:
        Maximum LLM call attempts before raising.  Default: 3.
    novel_id:
        Novel identifier added to log records.

    Returns
    -------
    RelationshipExtractionResult
        Contains the complete updated relationship list, new IDs, updated IDs,
        and LLM metadata.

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
            "extract_relationships() called with empty chapter text — "
            "returning existing relationships unchanged"
        )
        return RelationshipExtractionResult(
            chapter_number=chapter_number,
            relationships=list(existing_relationships),
        )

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
            known_events=known_events,
            existing_relationships=existing_relationships,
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
                max_tokens=4096,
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

            relationships, new_ids, updated_ids = _parse_extraction_response(
                raw_data=raw_data,
                chapter_number=chapter_number,
                known_characters=known_characters,
                existing_relationships=existing_relationships,
            )
            log.info(
                "Chapter %d: %d new relationships, %d updated — total: %d",
                chapter_number,
                len(new_ids),
                len(updated_ids),
                len(relationships),
            )
            return RelationshipExtractionResult(
                chapter_number=chapter_number,
                relationships=relationships,
                new_ids=new_ids,
                updated_ids=updated_ids,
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
        f"Relationship extraction failed after {max_retries} attempts for "
        f"chapter {chapter_number}. Last error: {last_error}"
    ) from last_exc


def _is_fatal_error(exc: Exception) -> bool:
    """Return True for errors that should not be retried."""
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
