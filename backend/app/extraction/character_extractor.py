"""
Character extraction from novel chapters via LLM.

``extract_characters()`` is the main entry point.  Given a chapter's text,
its ordinal number, and the list of characters already identified in prior
chapters, it calls the configured LLM and returns a validated list of
``AnyCharacter`` Pydantic models.

Design decisions
────────────────
Deduplication across chapters is handled here at the prompt level (known
character list) AND later by ``coreference.resolve_coreferences()`` (the
post-pass merge step).  The two layers complement each other:

  1. Prompt-level: the LLM receives the known character list and should
     match new references to existing IDs rather than inventing new ones.
  2. Post-pass: resolves cases the LLM missed — e.g. "Miss Bennet" in
     Ch. 1 vs. "Jane Bennet" first used by full name in Ch. 3.

Retry policy
────────────
Up to ``max_retries=3`` attempts with exponential back-off (1 s, 2 s, 4 s).
The following are retried:
  - Transient API errors (rate limit, server error, timeout)
  - JSON parse / Pydantic validation failures (with the error fed back to
    the model in the next attempt so it can self-correct)

Authentication errors are raised immediately without retry.

Logging
───────
Each LLM call logs at INFO:
  chapter_number, model, provider, input_tokens, output_tokens, elapsed_ms
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from app.extraction.llm_client import LLMClient, LLMResponse, get_llm_client
from app.models.entities import (
    AnyCharacter,
    Antagonist,
    Protagonist,
    SupportingCharacter,
)
from app.models.enums import CharacterType
from app.utils.text import slugify

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Retry configuration
# ---------------------------------------------------------------------------

_MAX_RETRIES = 3
_RETRY_BASE_DELAY = 1.0  # seconds
_RETRY_BACKOFF_FACTOR = 2.0


# ---------------------------------------------------------------------------
# Tool / schema definition (shared by Anthropic tool-use and Gemini schema)
# ---------------------------------------------------------------------------

EXTRACTION_TOOL_NAME = "extract_characters"

EXTRACTION_TOOL_DESCRIPTION = (
    "Extract all named characters from the provided novel chapter and return "
    "them as structured data matching the NarrativeGraph ontology schema."
)

# JSON Schema for the structured extraction output.
# The `matched_existing_id` field allows the LLM to signal that a character
# reference in this chapter is the same person as an already-known entity.
EXTRACTION_TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["characters"],
    "properties": {
        "characters": {
            "type": "array",
            "description": "All characters found in this chapter.",
            "items": {
                "type": "object",
                "required": ["canonical_name", "character_type", "confidence"],
                "properties": {
                    "canonical_name": {
                        "type": "string",
                        "description": (
                            "The most complete, unambiguous form of the character's "
                            "name, e.g. 'Elizabeth Bennet' not 'Lizzy' or 'Miss Bennet'."
                        ),
                    },
                    "aliases": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "ALL names, titles, nicknames, and honorifics by which this "
                            "character is referred to in this chapter or in the text so "
                            "far. Include every variant — omitting aliases causes "
                            "duplicate nodes in the knowledge graph."
                        ),
                    },
                    "character_type": {
                        "type": "string",
                        "enum": ["Protagonist", "Antagonist", "SupportingCharacter"],
                        "description": (
                            "Narrative role. Use 'Protagonist' for central characters "
                            "who drive the plot, 'Antagonist' for those in structural "
                            "opposition, 'SupportingCharacter' for all others."
                        ),
                    },
                    "description": {
                        "type": "string",
                        "description": (
                            "1–2 sentence neutral description of this character's role "
                            "and significance, based only on what the text reveals."
                        ),
                    },
                    "gender": {
                        "type": "string",
                        "description": "Gender as expressed in the text: 'male', 'female', or a custom value.",
                    },
                    "social_class": {
                        "type": "string",
                        "description": (
                            "Social station as described or implied: e.g. 'gentry', "
                            "'nobility', 'tradesman', 'servant'."
                        ),
                    },
                    "confidence": {
                        "type": "number",
                        "minimum": 0.0,
                        "maximum": 1.0,
                        "description": (
                            "Extraction certainty in [0.0, 1.0]. Use 0.95+ for named "
                            "characters with dialogue; 0.7–0.9 for characters only "
                            "mentioned; below 0.7 for ambiguous references."
                        ),
                    },
                    "matched_existing_id": {
                        "type": ["string", "null"],
                        "description": (
                            "If this character is the same person as a character in "
                            "the KNOWN CHARACTERS list, set this to their exact ID. "
                            "If this is a new character, set to null."
                        ),
                    },
                },
            },
        }
    },
}


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


@dataclass
class CharacterExtractionResult:
    """
    Output from a single chapter's character extraction pass.

    Attributes
    ----------
    chapter_number:
        The 1-based chapter ordinal that was processed.
    characters:
        Merged list of ALL known characters after processing this chapter:
        updated existing characters + newly extracted ones.
    new_ids:
        IDs of characters that did not exist before this extraction.
    updated_ids:
        IDs of existing characters whose alias list or description was
        enriched by this extraction.
    llm_response:
        Metadata for the LLM call (tokens, timing).
    """

    chapter_number: int
    characters: list[AnyCharacter]
    new_ids: list[str] = field(default_factory=list)
    updated_ids: list[str] = field(default_factory=list)
    llm_response: LLMResponse | None = None


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------


def _build_system_prompt() -> str:
    return """\
You are an expert literary analyst and knowledge graph engineer.
Your task is to extract named characters from a novel chapter and return
them as structured data matching the NarrativeGraph ontology schema.

ONTOLOGY CONTRACT — read carefully before extracting:

CHARACTER FIELDS:
  canonical_name  The single authoritative display name — the most complete,
                  unambiguous form. Choose "Elizabeth Bennet" over "Lizzy"
                  or "Miss Bennet"; "Mr. Fitzwilliam Darcy" over "Darcy".

  aliases         EVERY name variant used in this chapter AND in prior text.
                  Include honorifics, nicknames, epithets, and indirect
                  references. MISSING ALIASES CAUSE DUPLICATE GRAPH NODES.
                  Example: ["Lizzy", "Miss Bennet", "Eliza", "my dear Lizzy"]

  character_type  Narrative role classification:
                    Protagonist      — central; drives the main plot arc
                    Antagonist       — structural opposition to protagonist(s)
                    SupportingCharacter — all other named characters

  confidence      Your certainty that this entity is a distinct character:
                    0.95–1.00  Named character with direct dialogue
                    0.80–0.94  Named character, mentioned only
                    0.60–0.79  Ambiguous reference (could be another character)
                    0.00–0.59  Very uncertain (anonymous servants, "a man", etc.)

DISAMBIGUATION RULES:
  - "Miss Bennet" without a first name refers to JANE BENNET (the eldest
    daughter) in formal social contexts — this is the Regency-era convention.
    If context clearly indicates another Bennet daughter, use that character.
  - "Mr. Bennet" = the father; "Mrs. Bennet" = the mother. Do not conflate.
  - Track title changes: "Miss Bennet" may later become "Mrs. Bingley";
    both names must appear in the same character's aliases list.

OUTPUT: Return only the structured JSON from the extract_characters tool.
Do not include any prose, commentary, or markdown outside the tool call."""


def _build_user_prompt(
    chapter_text: str,
    chapter_number: int,
    known_characters: list[AnyCharacter],
    previous_error: str | None = None,
) -> str:
    """Build the user turn content for a character extraction call."""

    # ── Known characters section ────────────────────────────────────────────
    if known_characters:
        known_lines = [
            "## KNOWN CHARACTERS\n"
            "Match references to these existing characters by setting "
            "`matched_existing_id` to their ID. Do NOT create a new entry "
            "for a known character; instead, enrich their aliases if needed.\n"
        ]
        for ch in known_characters:
            aliases_str = ", ".join(ch.aliases) if ch.aliases else "(none recorded)"
            known_lines.append(
                f"  ID: {ch.id}  |  Name: {ch.canonical_name}  "
                f"|  Type: {ch.character_type}  |  Aliases: {aliases_str}"
            )
        known_section = "\n".join(known_lines)
    else:
        known_section = (
            "## KNOWN CHARACTERS\n"
            "No characters have been extracted yet. "
            "This is the first chapter — treat all characters as new."
        )

    # ── Retry error feedback ────────────────────────────────────────────────
    error_section = ""
    if previous_error:
        error_section = (
            f"\n## CORRECTION REQUIRED\n"
            f"Your previous response failed validation with this error:\n"
            f"  {previous_error}\n"
            f"Please fix the issue and return corrected JSON.\n"
        )

    return (
        f"{known_section}\n\n"
        f"## CHAPTER {chapter_number}\n\n"
        f"{chapter_text}\n"
        f"{error_section}"
    )


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------


def _slugify_for_id(name: str) -> str:
    """Generate a valid OntologyBase.id slug from a character name."""
    slug = slugify(name)
    if not slug:
        slug = "unknown_character"
    # OntologyBase.id pattern: ^[a-z0-9][a-z0-9_-]*$
    # slugify returns lowercase alphanumeric + underscores — already valid.
    return slug


def _build_character(
    raw: dict[str, Any],
    chapter_number: int,
    known_by_id: dict[str, AnyCharacter],
) -> tuple[AnyCharacter, bool]:
    """
    Construct an ``AnyCharacter`` instance from one raw LLM result entry.

    Returns
    -------
    tuple[AnyCharacter, bool]
        The character model and a boolean ``is_new`` flag (True = newly
        extracted, False = existing character that was updated).

    If ``matched_existing_id`` points to a known character, the existing
    instance is updated (aliases merged, description kept if better) and
    returned with ``is_new=False``.
    """
    canonical_name: str = raw["canonical_name"].strip()
    aliases: list[str] = raw.get("aliases") or []
    char_type: str = raw.get("character_type", "SupportingCharacter")
    description: str | None = raw.get("description") or None
    gender: str | None = raw.get("gender") or None
    social_class: str | None = raw.get("social_class") or None
    confidence: float = float(raw.get("confidence", 0.8))
    matched_id: str | None = raw.get("matched_existing_id") or None

    # ── Case 1: update an existing character ────────────────────────────────
    if matched_id and matched_id in known_by_id:
        existing = known_by_id[matched_id]
        # Merge aliases (preserve order, no duplicates)
        merged_aliases = list(existing.aliases)
        existing_set = set(existing.aliases) | {existing.canonical_name}
        for alias in aliases + [canonical_name]:
            if alias and alias not in existing_set:
                merged_aliases.append(alias)
                existing_set.add(alias)
        # Use a richer description if the new one is longer
        new_desc = description or existing.description
        if description and existing.description and len(description) > len(existing.description):
            new_desc = description

        updated = existing.model_copy(
            update={
                "aliases": merged_aliases,
                "description": new_desc,
            }
        )
        return updated, False

    # ── Case 2: new character ────────────────────────────────────────────────
    char_id = _slugify_for_id(canonical_name)
    # Deduplicate slug if collision (rare, handled by coreference pass)
    if char_id in known_by_id:
        # Suffix with chapter to avoid collision; coreference will clean up
        char_id = f"{char_id}_ch{chapter_number:02d}"

    common_fields: dict[str, Any] = {
        "id": char_id,
        "canonical_name": canonical_name,
        "aliases": aliases,
        "description": description,
        "gender": gender,
        "social_class": social_class,
        "confidence": max(0.0, min(1.0, confidence)),
        "first_appearance_chapter": chapter_number,
        "mentioned_in": [f"ch_{chapter_number:02d}"],
    }

    char_type_norm = char_type.strip()
    if char_type_norm == CharacterType.PROTAGONIST:
        return Protagonist(**common_fields), True
    elif char_type_norm == CharacterType.ANTAGONIST:
        return Antagonist(**common_fields), True
    else:
        return SupportingCharacter(**common_fields), True


def _parse_extraction_response(
    raw_data: dict[str, Any],
    chapter_number: int,
    known_characters: list[AnyCharacter],
) -> tuple[list[AnyCharacter], list[str], list[str]]:
    """
    Convert a raw LLM response dict into validated ``AnyCharacter`` instances.

    Returns
    -------
    tuple[list[AnyCharacter], list[str], list[str]]
        (characters, new_ids, updated_ids)
    """
    known_by_id: dict[str, AnyCharacter] = {ch.id: ch for ch in known_characters}
    # Working copy so we can update in-place as we process entries
    working: dict[str, AnyCharacter] = dict(known_by_id)

    new_ids: list[str] = []
    updated_ids: list[str] = []

    raw_characters: list[dict[str, Any]] = raw_data.get("characters", [])
    if not isinstance(raw_characters, list):
        raise ValueError(
            f"Expected 'characters' to be a list, got {type(raw_characters).__name__}"
        )

    for i, raw in enumerate(raw_characters):
        if not isinstance(raw, dict):
            logger.warning("Skipping non-dict character entry at index %d: %r", i, raw)
            continue
        if not raw.get("canonical_name"):
            logger.warning("Skipping character entry %d: missing canonical_name", i)
            continue

        try:
            character, is_new = _build_character(raw, chapter_number, working)
        except Exception as exc:
            raise ValueError(
                f"Failed to build character from entry {i} "
                f"({raw.get('canonical_name', '?')!r}): {exc}"
            ) from exc

        working[character.id] = character
        if is_new:
            new_ids.append(character.id)
        else:
            updated_ids.append(character.id)

    return list(working.values()), new_ids, updated_ids


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def extract_characters(
    chapter_text: str,
    chapter_number: int,
    known_characters: list[AnyCharacter],
    *,
    llm_client: LLMClient | None = None,
    max_retries: int = _MAX_RETRIES,
    novel_id: str = "unknown",
) -> CharacterExtractionResult:
    """
    Extract characters from *chapter_text* using the configured LLM.

    Parameters
    ----------
    chapter_text:
        Plain text of the chapter (already cleaned by the ingestion pipeline).
    chapter_number:
        1-based chapter ordinal.  Used in prompts and for ``first_appearance_chapter``.
    known_characters:
        All characters extracted from prior chapters.  The LLM is instructed
        to match references to these rather than creating duplicates.
    llm_client:
        Pre-configured client.  When None, ``get_llm_client()`` is called to
        obtain the provider set in ``settings.llm_provider``.
    max_retries:
        Maximum LLM call attempts before raising.  Default: 3.
    novel_id:
        Novel identifier added to log records for traceability.

    Returns
    -------
    CharacterExtractionResult
        Contains the merged character list (prior + new/updated from this
        chapter), IDs of new and updated characters, and LLM metadata.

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
        log.warning("extract_characters() called with empty chapter text — returning unchanged list")
        return CharacterExtractionResult(
            chapter_number=chapter_number,
            characters=list(known_characters),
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

            characters, new_ids, updated_ids = _parse_extraction_response(
                raw_data=raw_data,
                chapter_number=chapter_number,
                known_characters=known_characters,
            )
            log.info(
                "Extracted %d new characters, updated %d existing — total: %d",
                len(new_ids),
                len(updated_ids),
                len(characters),
            )
            return CharacterExtractionResult(
                chapter_number=chapter_number,
                characters=characters,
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
        f"Character extraction failed after {max_retries} attempts for "
        f"chapter {chapter_number}. Last error: {last_error}"
    ) from last_exc


def _is_fatal_error(exc: Exception) -> bool:
    """Return True for errors that should not be retried."""
    # Import lazily to avoid hard dep at module load time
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
