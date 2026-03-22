"""
Location extraction from novel chapters via spaCy NER + LLM classification.

Pipeline
────────
1. **spaCy first pass** (optional, fast): ``en_core_web_sm`` NER tags GPE,
   LOC, and FAC entities from the raw text.  The candidate strings are
   injected into the LLM prompt so the model has an explicit checklist to
   work through, reducing missed locations.  If spaCy is not installed or
   the requested model is unavailable the first pass is silently skipped and
   the LLM works from the text alone.

2. **LLM second pass** (always runs): classifies each candidate (and any
   additional locations the model notices), resolves aliases, identifies the
   containment hierarchy, and merges with the known-location list.

Design decisions
────────────────
- **Alias handling**: perspective-relative colloquials ("home", "the park",
  "the great house") are captured as aliases when the referent is
  unambiguous.  The system prompt gives explicit examples.

- **Containment**: ``contained_in`` stores the *immediate* parent only (not
  transitive).  The LLM provides the parent's canonical name; resolution to
  a slug ID is done post-parse across both existing and newly extracted
  locations so within-chapter chains (assembly-room → Meryton) resolve
  correctly.

- **Merging**: ``matched_existing_id`` lets the LLM signal "this is the same
  place as X from a previous chapter."  The module merges aliases, takes the
  longer description, and updates ``mentioned_in``.

- **spaCy dependency**: optional — add ``[spacy]`` extra to enable.
  Set ``spacy_model=None`` to skip entirely.

Retry policy
────────────
Up to ``max_retries=3`` with exponential back-off (1 s, 2 s, 4 s).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from app.extraction.llm_client import LLMClient, LLMResponse, get_llm_client
from app.models.entities import (
    AnyCharacter,
    AnyLocation,
    DwellingPlace,
    PublicVenue,
    Region,
)
from app.models.enums import LocationType
from app.utils.text import slugify

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Retry configuration
# ---------------------------------------------------------------------------

_MAX_RETRIES = 3
_RETRY_BASE_DELAY = 1.0
_RETRY_BACKOFF_FACTOR = 2.0

# ---------------------------------------------------------------------------
# spaCy configuration
# ---------------------------------------------------------------------------

_SPACY_ENT_TYPES = frozenset({"GPE", "LOC", "FAC"})
_SPACY_MAX_CHARS = 50_000          # cap text fed to spaCy for memory safety
_DEFAULT_SPACY_MODEL = "en_core_web_sm"

# Module-level cache: model_name → loaded nlp object (or None on failure)
_spacy_cache: dict[str, Any] = {}


def _load_spacy_model(model_name: str) -> Any | None:
    """
    Lazily load and cache a spaCy model.

    Returns None (with a one-time WARNING) if spaCy is not installed or the
    requested model has not been downloaded.
    """
    if model_name in _spacy_cache:
        return _spacy_cache[model_name]

    try:
        import spacy  # type: ignore[import]

        nlp = spacy.load(model_name, disable=["parser", "senter", "lemmatizer"])
        _spacy_cache[model_name] = nlp
        logger.debug("spaCy model %r loaded for location NER", model_name)
        return nlp
    except ImportError:
        logger.warning(
            "spaCy is not installed — location NER first pass skipped. "
            "Install with: pip install 'narrativegraph-backend[spacy]'"
        )
    except OSError:
        logger.warning(
            "spaCy model %r not found — location NER first pass skipped. "
            "Download with: python -m spacy download %s",
            model_name,
            model_name,
        )
    _spacy_cache[model_name] = None  # cache the failure to avoid repeated attempts
    return None


def _extract_spacy_candidates(text: str, model_name: str) -> list[str]:
    """
    Run spaCy NER on *text* and return unique location-like entity strings.

    Entities are deduplicated (case-insensitive).  Returns an empty list when
    spaCy is unavailable or fails.
    """
    nlp = _load_spacy_model(model_name)
    if nlp is None:
        return []

    try:
        doc = nlp(text[:_SPACY_MAX_CHARS])
    except Exception as exc:  # noqa: BLE001
        logger.warning("spaCy NER failed: %s — skipping first pass", exc)
        return []

    seen: set[str] = set()
    candidates: list[str] = []
    for ent in doc.ents:
        if ent.label_ in _SPACY_ENT_TYPES:
            name = ent.text.strip()
            key = name.lower()
            if name and key not in seen:
                seen.add(key)
                candidates.append(name)
    return candidates


# ---------------------------------------------------------------------------
# Tool / schema definition
# ---------------------------------------------------------------------------

EXTRACTION_TOOL_NAME = "extract_locations"

EXTRACTION_TOOL_DESCRIPTION = (
    "Extract all named locations from the provided novel chapter and return "
    "them as structured data matching the NarrativeGraph ontology schema."
)

EXTRACTION_TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["locations"],
    "properties": {
        "locations": {
            "type": "array",
            "description": "All named locations evidenced in this chapter.",
            "items": {
                "type": "object",
                "required": ["canonical_name", "location_type", "confidence"],
                "properties": {
                    "canonical_name": {
                        "type": "string",
                        "description": (
                            "The most complete, unambiguous form of the location's "
                            "name. Prefer the proper noun over a colloquial reference "
                            "('Longbourn' over 'home'; 'Meryton Assembly Rooms' over "
                            "'the rooms'). Include the generic type only when it is "
                            "part of the proper name ('Netherfield Park', not "
                            "'Netherfield estate')."
                        ),
                    },
                    "location_type": {
                        "type": "string",
                        "enum": ["DwellingPlace", "PublicVenue", "Region"],
                        "description": (
                            "Classification of this location's functional role. "
                            "DwellingPlace: private residential (estate, house, manor, "
                            "parsonage, cottage). "
                            "PublicVenue: socially accessible gathering place (assembly "
                            "rooms, church, inn, park open to visitors, militia camp). "
                            "Region: large-scale geographic area (county, city, country, "
                            "parish, neighbourhood)."
                        ),
                    },
                    "aliases": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "ALL names and colloquial references by which this location "
                            "is called in this chapter or in the text so far. Include "
                            "perspective-relative terms when the referent is unambiguous: "
                            "'home', 'the park', 'the great house', 'the neighbourhood'. "
                            "Missing aliases cause duplicate nodes in the knowledge graph."
                        ),
                    },
                    "description": {
                        "type": "string",
                        "description": (
                            "One sentence neutral description of this location's "
                            "narrative function. Example: 'The Bennet family estate "
                            "near Meryton in Hertfordshire.'"
                        ),
                    },
                    "contained_in_name": {
                        "type": ["string", "null"],
                        "description": (
                            "Canonical name of the IMMEDIATE parent location in the "
                            "spatial hierarchy. One hop only — Longbourn is contained "
                            "in Hertfordshire, not in England. Null if no clear parent "
                            "is mentioned in the text. Examples: 'Meryton' for the "
                            "Assembly Rooms; 'Derbyshire' for Pemberley."
                        ),
                    },
                    "confidence": {
                        "type": "number",
                        "minimum": 0.0,
                        "maximum": 1.0,
                        "description": (
                            "Extraction certainty. 0.95+ for explicitly named locations; "
                            "0.7-0.94 for clearly implied; below 0.7 for ambiguous "
                            "references that might be different places."
                        ),
                    },
                    "matched_existing_id": {
                        "type": ["string", "null"],
                        "description": (
                            "If this location was previously extracted (from an earlier "
                            "chapter), set this to its exact ID from KNOWN LOCATIONS. "
                            "This triggers alias merging instead of creating a duplicate "
                            "node. Set to null for genuinely new locations."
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
class LocationExtractionResult:
    """
    Output from a single chapter's location extraction pass.

    Attributes
    ----------
    chapter_number:
        The 1-based chapter ordinal processed.
    locations:
        Merged list of ALL known locations: updated existing + newly found.
    new_ids:
        IDs of locations that did not exist before this extraction.
    updated_ids:
        IDs of existing locations enriched (aliases or description updated).
    spacy_candidates:
        Raw candidate strings returned by spaCy NER (empty if spaCy skipped).
    llm_response:
        LLM call metadata.
    """

    chapter_number: int
    locations: list[AnyLocation] = field(default_factory=list)
    new_ids: list[str] = field(default_factory=list)
    updated_ids: list[str] = field(default_factory=list)
    spacy_candidates: list[str] = field(default_factory=list)
    llm_response: LLMResponse | None = None


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------


def _build_system_prompt() -> str:
    return """\
You are an expert literary geographer and knowledge graph engineer.
Your task is to extract named locations from a novel chapter and return
them as structured data matching the NarrativeGraph ontology schema.

═══════════════════════════════════════════════════════════════
LOCATION TAXONOMY — 3 types
═══════════════════════════════════════════════════════════════

DwellingPlace  Private residence: estate, manor, parsonage, cottage,
               townhouse, lodgings, inn room. Includes named gardens
               attached to private estates.

PublicVenue    Socially accessible place: assembly rooms, church, inn (the
               public building), park open to visitors, market town square,
               militia camp, court. The defining criterion: members of
               the public or social circle can gather here.

Region         Large-scale geography: county, city, town (as a settlement
               not a venue), parish, country, neighbourhood. "London" is a
               Region; "the London townhouse" is a DwellingPlace.

When ambiguous, use the type that best matches the narrative function.

═══════════════════════════════════════════════════════════════
CANONICAL NAME
═══════════════════════════════════════════════════════════════

Choose the most complete proper-noun form used in the text:
  ✓ "Netherfield Park"      ✗ "Netherfield" (if "Park" appears)
  ✓ "Longbourn"             ✗ "the Bennet estate"
  ✓ "Meryton Assembly Rooms" ✗ "the rooms"

Exceptions: if only an informal name appears ("the parsonage", "the inn"),
use that as canonical and record alternatives as aliases.

═══════════════════════════════════════════════════════════════
ALIASES — perspective-relative colloquials
═══════════════════════════════════════════════════════════════

Characters refer to locations differently depending on who they are:
  - A Bennet character may say "home" meaning Longbourn.
  - "the great house" may mean the local manor.
  - "the park" in a given passage may mean the estate grounds.

Include these perspective-relative terms as aliases ONLY when the referent
is unambiguous from context. MISSING ALIASES CAUSE DUPLICATE GRAPH NODES.

═══════════════════════════════════════════════════════════════
CONTAINMENT — immediate parent only
═══════════════════════════════════════════════════════════════

Set contained_in_name to the DIRECT parent location:
  Meryton Assembly Rooms → Meryton (not Hertfordshire)
  Pemberley              → Derbyshire
  Rosings Park           → Kent

Do NOT chain containment more than one hop. Omit if the parent is not
mentioned in this chapter or clearly implied.

═══════════════════════════════════════════════════════════════
SCOPE — evidence requirement
═══════════════════════════════════════════════════════════════

Only extract locations MENTIONED in this chapter. Do not add locations
you know from the full novel that are not referenced here.

═══════════════════════════════════════════════════════════════
MERGING — matched_existing_id
═══════════════════════════════════════════════════════════════

If a location is the same place as an entry in KNOWN LOCATIONS, set
matched_existing_id to that entry's ID. Do NOT create a duplicate node.
Instead, add any new aliases to the existing entry.

OUTPUT: Return only the structured JSON from the extract_locations tool.
Do not include prose, commentary, or markdown outside the tool call."""


def _build_user_prompt(
    chapter_text: str,
    chapter_number: int,
    known_characters: list[AnyCharacter],
    existing_locations: list[AnyLocation],
    spacy_candidates: list[str],
    previous_error: str | None = None,
) -> str:
    """Build the user turn content for a location extraction call."""

    # ── spaCy candidates section ──────────────────────────────────────────────
    if spacy_candidates:
        cand_lines = [
            "## NER CANDIDATES (first-pass location mentions)\n"
            "These strings were flagged as location-like by NLP. Classify each "
            "genuine named place below. Ignore false positives (vague pronouns, "
            "generic words like 'room' without a proper name attached).\n"
        ]
        for c in spacy_candidates:
            cand_lines.append(f"  - {c}")
        candidates_section = "\n".join(cand_lines)
    else:
        candidates_section = ""

    # ── Known locations section ───────────────────────────────────────────────
    if existing_locations:
        loc_lines = [
            "\n## KNOWN LOCATIONS\n"
            "Match re-occurring locations by setting matched_existing_id to their ID. "
            "Add new aliases; do NOT create duplicate entries.\n"
        ]
        for loc in existing_locations:
            aliases_str = ", ".join(loc.aliases[:5]) if loc.aliases else "(none)"
            contained = f"  contained_in: {loc.contained_in}" if loc.contained_in else ""
            loc_lines.append(
                f"  ID: {loc.id}  |  Name: {loc.canonical_name}"
                f"  |  Type: {loc.location_type}  |  Aliases: {aliases_str}{contained}"
            )
        known_section = "\n".join(loc_lines)
    else:
        known_section = (
            "\n## KNOWN LOCATIONS\n"
            "No locations extracted yet — this is the first chapter."
        )

    # ── Character POV context (brief — for alias resolution only) ────────────
    if known_characters:
        # Only the names are needed for alias disambiguation
        char_names = ", ".join(
            f"{ch.canonical_name} ({ch.id})" for ch in known_characters[:15]
        )
        char_section = f"\n## CHARACTER POV CONTEXT\nKnown characters (for alias resolution): {char_names}\n"
    else:
        char_section = ""

    # ── Retry error feedback ──────────────────────────────────────────────────
    error_section = ""
    if previous_error:
        error_section = (
            f"\n## CORRECTION REQUIRED\n"
            f"Your previous response failed validation with this error:\n"
            f"  {previous_error}\n"
            f"Please fix the issue and return corrected JSON.\n"
        )

    parts = [candidates_section, known_section, char_section]
    header = "\n".join(p for p in parts if p)

    return (
        f"{header}\n\n"
        f"## CHAPTER {chapter_number}\n\n"
        f"{chapter_text}\n"
        f"{error_section}"
    )


# ---------------------------------------------------------------------------
# ID helpers
# ---------------------------------------------------------------------------


def _sanitize_loc_id(raw_name: str, used_ids: set[str]) -> str:
    """
    Derive a unique slug ID from a location canonical name.

    Unlike event/relationship IDs, location IDs have no prefix (e.g.
    ``longbourn``, ``netherfield_park``).
    """
    slug = slugify(raw_name) or "unknown_location"

    candidate = slug
    suffix = 0
    while candidate in used_ids:
        suffix += 1
        candidate = f"{slug}_{suffix}"

    used_ids.add(candidate)
    return candidate


def _build_loc_name_to_id(locations: list[AnyLocation]) -> dict[str, str]:
    """Case-insensitive canonical-name/alias/ID → location-ID lookup."""
    mapping: dict[str, str] = {}
    for loc in locations:
        mapping[loc.id.lower()] = loc.id
        for alias in loc.aliases:
            if alias and alias.lower() not in mapping:
                mapping[alias.lower()] = loc.id
        mapping[loc.canonical_name.lower()] = loc.id  # canonical wins
    return mapping


# ---------------------------------------------------------------------------
# Location construction
# ---------------------------------------------------------------------------

_LOC_TYPE_MAP: dict[LocationType, type] = {
    LocationType.DWELLING_PLACE: DwellingPlace,
    LocationType.PUBLIC_VENUE: PublicVenue,
    LocationType.REGION: Region,
}


def _build_location(
    raw: dict[str, Any],
    chapter_number: int,
    existing_by_id: dict[str, AnyLocation],
    used_ids: set[str],
) -> tuple[AnyLocation, bool, str | None]:
    """
    Build an ``AnyLocation`` from one raw LLM entry.

    Returns
    -------
    tuple[AnyLocation, bool, str | None]
        (location, is_new, deferred_contained_in_name)
        ``deferred_contained_in_name`` is the raw parent name string that
        must be resolved to an ID in the post-parse step.
    """
    canonical_name = str(raw.get("canonical_name") or "").strip()
    if not canonical_name:
        raise ValueError("missing canonical_name")

    loc_type_str = str(raw.get("location_type") or "DwellingPlace").strip()
    try:
        loc_type = LocationType(loc_type_str)
    except ValueError:
        logger.warning(
            "Location %r: unknown location_type %r; using DwellingPlace",
            canonical_name,
            loc_type_str,
        )
        loc_type = LocationType.DWELLING_PLACE

    aliases: list[str] = [a for a in (raw.get("aliases") or []) if a]
    description: str | None = str(raw.get("description") or "").strip() or None
    confidence = max(0.0, min(1.0, float(raw.get("confidence") or 0.9)))
    matched_id: str | None = raw.get("matched_existing_id") or None
    contained_in_name: str | None = str(raw.get("contained_in_name") or "").strip() or None
    chapter_tag = f"ch_{chapter_number:02d}"

    # ── Update existing ──────────────────────────────────────────────────────
    if matched_id and matched_id in existing_by_id:
        existing = existing_by_id[matched_id]
        # Merge aliases
        merged = list(existing.aliases)
        existing_set = set(existing.aliases) | {existing.canonical_name}
        for alias in aliases + [canonical_name]:
            if alias and alias not in existing_set:
                merged.append(alias)
                existing_set.add(alias)
        # Better description: prefer longer
        new_desc = existing.description
        if description and (not existing.description or len(description) > len(existing.description)):
            new_desc = description
        # Extend mentioned_in
        new_mentioned = list(existing.mentioned_in)
        if chapter_tag not in new_mentioned:
            new_mentioned.append(chapter_tag)
        updated = existing.model_copy(
            update={
                "aliases": merged,
                "description": new_desc,
                "mentioned_in": new_mentioned,
                "confidence": max(existing.confidence, confidence),
            }
        )
        return updated, False, None  # contained_in already set on existing

    # ── New location ─────────────────────────────────────────────────────────
    loc_id = _sanitize_loc_id(canonical_name, used_ids)
    loc_cls = _LOC_TYPE_MAP[loc_type]

    new_loc = loc_cls(  # type: ignore[call-arg]
        id=loc_id,
        canonical_name=canonical_name,
        aliases=aliases,
        description=description,
        confidence=confidence,
        first_appearance_chapter=chapter_number,
        mentioned_in=[chapter_tag],
    )
    return new_loc, True, contained_in_name


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------


def _parse_extraction_response(
    raw_data: dict[str, Any],
    chapter_number: int,
    existing_locations: list[AnyLocation],
) -> tuple[list[AnyLocation], list[str], list[str]]:
    """
    Convert a raw LLM response dict into validated ``AnyLocation`` instances.

    Handles deduplication against *existing_locations* and resolves
    ``contained_in_name`` references across the full combined set (existing +
    newly extracted) so within-chapter containment chains work correctly.

    Returns
    -------
    tuple[list[AnyLocation], list[str], list[str]]
        (all_locations, new_ids, updated_ids)
    """
    existing_by_id: dict[str, AnyLocation] = {loc.id: loc for loc in existing_locations}
    working: dict[str, AnyLocation] = dict(existing_by_id)

    new_ids: list[str] = []
    updated_ids: list[str] = []
    # Deferred resolution: new_loc.id → contained_in canonical name
    deferred_containment: dict[str, str] = {}

    used_ids: set[str] = set(existing_by_id.keys())

    raw_locs: list[Any] = raw_data.get("locations", [])
    if not isinstance(raw_locs, list):
        raise ValueError(
            f"Expected 'locations' to be a list, got {type(raw_locs).__name__}"
        )

    for i, raw in enumerate(raw_locs):
        if not isinstance(raw, dict):
            logger.warning(
                "Chapter %d: skipping non-dict location at index %d",
                chapter_number,
                i,
            )
            continue

        try:
            loc, is_new, contained_in_name = _build_location(
                raw, chapter_number, existing_by_id, used_ids
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Chapter %d: skipping location %d (%r): %s",
                chapter_number,
                i,
                raw.get("canonical_name", "?"),
                exc,
            )
            continue

        working[loc.id] = loc
        if is_new:
            new_ids.append(loc.id)
            if contained_in_name:
                deferred_containment[loc.id] = contained_in_name
        else:
            if loc.id not in updated_ids:
                updated_ids.append(loc.id)

    # ── Resolve contained_in names → IDs ─────────────────────────────────────
    if deferred_containment:
        name_to_id = _build_loc_name_to_id(list(working.values()))
        for loc_id, parent_name in deferred_containment.items():
            parent_id = name_to_id.get(parent_name.lower())
            if not parent_id:
                # Parent not in known or new set — slug it
                parent_id = slugify(parent_name)
                if not parent_id:
                    logger.warning(
                        "Chapter %d: could not resolve contained_in %r for %r",
                        chapter_number,
                        parent_name,
                        loc_id,
                    )
                    continue
                logger.debug(
                    "Chapter %d: contained_in %r for %r not found; using slug %r",
                    chapter_number,
                    parent_name,
                    loc_id,
                    parent_id,
                )
            if loc_id in working:
                working[loc_id] = working[loc_id].model_copy(
                    update={"contained_in": parent_id}
                )

    return list(working.values()), new_ids, updated_ids


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def extract_locations(
    chapter_text: str,
    chapter_number: int,
    known_characters: list[AnyCharacter],
    existing_locations: list[AnyLocation],
    *,
    spacy_model: str | None = _DEFAULT_SPACY_MODEL,
    llm_client: LLMClient | None = None,
    max_retries: int = _MAX_RETRIES,
    novel_id: str = "unknown",
) -> LocationExtractionResult:
    """
    Extract named locations from *chapter_text*.

    Parameters
    ----------
    chapter_text:
        Plain text of the chapter (already cleaned by the ingestion pipeline).
    chapter_number:
        1-based chapter ordinal.
    known_characters:
        All characters extracted so far — used only for alias disambiguation
        context in the prompt (perspective-relative colloquials).
    existing_locations:
        All locations extracted from previous chapters.  The LLM uses this
        list to recognise existing places and merge aliases rather than
        creating duplicates.
    spacy_model:
        spaCy model name for the NER first pass.  Set to ``None`` to skip
        the spaCy pass entirely.  Default: ``"en_core_web_sm"``.
    llm_client:
        Pre-configured LLM client.  When None, ``get_llm_client()`` is used.
    max_retries:
        Maximum LLM call attempts before raising.  Default: 3.
    novel_id:
        Novel identifier for log records.

    Returns
    -------
    LocationExtractionResult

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
            "extract_locations() called with empty chapter text — "
            "returning existing locations unchanged"
        )
        return LocationExtractionResult(
            chapter_number=chapter_number,
            locations=list(existing_locations),
        )

    # ── spaCy first pass ──────────────────────────────────────────────────────
    candidates: list[str] = []
    if spacy_model:
        candidates = _extract_spacy_candidates(chapter_text, spacy_model)
        log.debug("spaCy NER yielded %d location candidates", len(candidates))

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
            existing_locations=existing_locations,
            spacy_candidates=candidates,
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

            locations, new_ids, updated_ids = _parse_extraction_response(
                raw_data=raw_data,
                chapter_number=chapter_number,
                existing_locations=existing_locations,
            )
            log.info(
                "Chapter %d: %d new locations, %d updated — total: %d",
                chapter_number,
                len(new_ids),
                len(updated_ids),
                len(locations),
            )
            return LocationExtractionResult(
                chapter_number=chapter_number,
                locations=locations,
                new_ids=new_ids,
                updated_ids=updated_ids,
                spacy_candidates=candidates,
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
        f"Location extraction failed after {max_retries} attempts for "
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
