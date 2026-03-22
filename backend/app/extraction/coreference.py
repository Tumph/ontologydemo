"""
Coreference resolution — post-pass deduplication of the full character list.

After all chapters have been processed, the character list may contain
phantom duplicate nodes: the same person represented by multiple entities
because the chapter-level extractor missed an alias or the name changed
(e.g. "Miss Bennet" → "Mrs. Bingley" after marriage).

``resolve_coreferences()`` sends the complete character list to the LLM in a
single call and asks it to identify groups of entities that refer to the same
person.  ``apply_merges()`` then collapses each group into one canonical
entity, unioning the alias sets and preserving the richest field values.

This two-step design (extract per chapter → merge globally) keeps the
per-chapter prompts small and fast while still achieving whole-novel
deduplication.

Merge strategy
──────────────
For each merge group:
  - ``canonical_name``: the longest / most complete name in the group.
  - ``aliases``: union of all alias lists + all canonical names in the group.
  - ``description``: longest description wins.
  - ``character_type``: most "prominent" type wins
    (Protagonist > Antagonist > SupportingCharacter).
  - ``first_appearance_chapter``: minimum across the group.
  - ``confidence``: maximum across the group.
  - ``mentioned_in``: union of all chapter reference lists.

Logging
───────
The single coreference LLM call is logged at INFO with total character count,
input/output tokens, and elapsed time.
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

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3
_RETRY_BASE_DELAY = 1.0
_RETRY_BACKOFF_FACTOR = 2.0

# ---------------------------------------------------------------------------
# Tool definition
# ---------------------------------------------------------------------------

COREFERENCE_TOOL_NAME = "resolve_coreferences"

COREFERENCE_TOOL_DESCRIPTION = (
    "Identify groups of character entities that refer to the same person "
    "and return a merge plan that collapses them into canonical nodes."
)

COREFERENCE_TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["merge_groups"],
    "properties": {
        "merge_groups": {
            "type": "array",
            "description": (
                "Each entry describes one group of entities to merge. "
                "Only include groups with 2+ members — omit singletons."
            ),
            "items": {
                "type": "object",
                "required": ["primary_id", "duplicate_ids", "canonical_name", "unified_aliases"],
                "properties": {
                    "primary_id": {
                        "type": "string",
                        "description": (
                            "The ID of the entity to keep as the canonical node. "
                            "Choose the entry with the most complete information."
                        ),
                    },
                    "duplicate_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "IDs of entities to merge INTO primary_id and remove. "
                            "Must not include primary_id itself."
                        ),
                    },
                    "canonical_name": {
                        "type": "string",
                        "description": (
                            "The best canonical name for the merged entity, "
                            "e.g. 'Jane Bennet' (not 'Miss Bennet' or 'Mrs. Bingley')."
                        ),
                    },
                    "unified_aliases": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Complete unified alias list for the merged entity: union "
                            "of all alias lists from all members of the group plus "
                            "all their canonical names."
                        ),
                    },
                    "confidence": {
                        "type": "number",
                        "minimum": 0.0,
                        "maximum": 1.0,
                        "description": (
                            "Your confidence that these entities are the same person, "
                            "in [0.0, 1.0]. Use 0.95+ when the evidence is unambiguous "
                            "(same name, clear alias); 0.80–0.94 when likely but not "
                            "certain; below 0.80 for speculative merges. "
                            "Groups with confidence < 0.80 will be discarded."
                        ),
                    },
                    "title_change_notes": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Human-readable notes about title or name changes, e.g. "
                            "'Miss Bennet became Mrs. Bingley after marriage in Ch. 22'. "
                            "Optional — include when a title change is the reason for "
                            "the duplicate."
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


_CONFIDENCE_THRESHOLD = 0.8  # merge groups below this confidence are discarded


@dataclass
class MergeGroup:
    """
    A set of character entities that should be collapsed into one node.

    Attributes
    ----------
    primary_id:
        ID of the entity to keep (the "winner" of the merge).
    duplicate_ids:
        IDs of entities to remove after merging into the primary.
    canonical_name:
        The agreed canonical name for the merged entity.
    unified_aliases:
        Full union of all aliases across the group.
    confidence:
        LLM-reported confidence that the entities are the same person [0–1].
        Groups below ``_CONFIDENCE_THRESHOLD`` are filtered before applying.
    title_change_notes:
        Optional human-readable notes about title/name evolution.
    """

    primary_id: str
    duplicate_ids: list[str]
    canonical_name: str
    unified_aliases: list[str]
    confidence: float = 1.0
    title_change_notes: list[str] = field(default_factory=list)


@dataclass
class CoreferenceResult:
    """
    Output of the coreference resolution LLM call.

    Attributes
    ----------
    merge_groups:
        Groups of entities to collapse (may be empty if no duplicates found).
    llm_response:
        LLM call metadata.
    """

    merge_groups: list[MergeGroup]
    llm_response: LLMResponse | None = None


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are a literary knowledge graph engineer performing coreference resolution.

You will receive a list of character entities extracted from a novel.
Your task is to identify groups of entities that refer to the SAME person
and return a merge plan.

COMMON DUPLICATION PATTERNS TO CHECK:
  1. Title changes across chapters: "Miss Bennet" → "Mrs. Bingley" after marriage
  2. First-name vs full-name references: "Lizzy" and "Elizabeth Bennet"
  3. Partial name matches: "Darcy" and "Mr. Darcy" and "Mr. Fitzwilliam Darcy"
  4. Honorific variants: "Lady Russell" and "Anne's godmother" (if contextually clear)
  5. Narrator vs character names for the same referent

IMPORTANT CONSTRAINTS:
  - Do NOT merge characters who are actually different people.
  - "Miss Bennet" (Jane) ≠ "Miss Elizabeth Bennet" (Elizabeth) — they are sisters.
  - If you are uncertain whether two entities are the same person, do NOT merge them.
  - Characters mentioned only briefly with no corroborating evidence should
    NOT be merged unless the evidence is clear.
  - Set ``confidence`` honestly — merges below 0.80 are automatically
    discarded, so do not inflate scores for uncertain matches.
  - Return only groups with 2 or more members; ignore singletons.
  - If no duplicates exist, return an empty merge_groups array.

OUTPUT: Return only the structured JSON from the resolve_coreferences tool."""


def _build_character_manifest(characters: list[AnyCharacter]) -> str:
    """Render the character list as a concise manifest for the LLM prompt."""
    lines = ["## CHARACTER MANIFEST\n"]
    for ch in characters:
        aliases_str = ", ".join(f'"{a}"' for a in ch.aliases) if ch.aliases else "(none)"
        desc_preview = ""
        if ch.description:
            desc_preview = f"\n     desc: {ch.description[:120]}{'...' if len(ch.description) > 120 else ''}"
        lines.append(
            f"  ID: {ch.id}\n"
            f"     name: {ch.canonical_name}\n"
            f"     type: {ch.character_type}\n"
            f"     aliases: [{aliases_str}]\n"
            f"     first_chapter: {ch.first_appearance_chapter}{desc_preview}"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Merge application
# ---------------------------------------------------------------------------

_TYPE_RANK = {
    CharacterType.PROTAGONIST: 3,
    CharacterType.ANTAGONIST: 2,
    CharacterType.SUPPORTING: 1,
}


def _most_prominent_type(types: list[str]) -> str:
    """Return the most narratively significant character type from a list."""
    best = CharacterType.SUPPORTING
    best_rank = 0
    for t in types:
        rank = _TYPE_RANK.get(t, 0)  # type: ignore[arg-type]
        if rank > best_rank:
            best_rank = rank
            best = t  # type: ignore[assignment]
    return best


def _build_merged_character(
    primary: AnyCharacter,
    duplicates: list[AnyCharacter],
    group: MergeGroup,
) -> AnyCharacter:
    """Construct the merged canonical character from a group."""
    all_members = [primary] + duplicates

    # Canonical name: use the group's suggested name if valid, else longest
    canonical_name = group.canonical_name.strip() or max(
        (ch.canonical_name for ch in all_members), key=len
    )

    # Aliases: start from the group's unified list, deduplicate
    seen: set[str] = set()
    unified_aliases: list[str] = []
    for alias in group.unified_aliases:
        a = alias.strip()
        if a and a not in seen and a != canonical_name:
            seen.add(a)
            unified_aliases.append(a)
    # Also add any aliases from members not in the group's list
    for ch in all_members:
        for alias in ch.aliases + [ch.canonical_name]:
            a = alias.strip()
            if a and a not in seen and a != canonical_name:
                seen.add(a)
                unified_aliases.append(a)

    # Description: longest wins
    description = max(
        (ch.description for ch in all_members if ch.description),
        key=len,
        default=None,
    )

    # Character type: most prominent
    char_type = _most_prominent_type([ch.character_type for ch in all_members])

    # Scalar fields: best / earliest
    confidence = max(ch.confidence for ch in all_members)
    first_chapter = min(
        (ch.first_appearance_chapter for ch in all_members if ch.first_appearance_chapter is not None),
        default=primary.first_appearance_chapter,
    )

    # mentioned_in: union
    mentioned_union: list[str] = []
    seen_mentions: set[str] = set()
    for ch in all_members:
        for m in ch.mentioned_in:
            if m not in seen_mentions:
                seen_mentions.add(m)
                mentioned_union.append(m)
    mentioned_union.sort()

    # Scalar optional fields from primary, fallback to first non-None
    def _first_set(attr: str) -> Any:
        for ch in all_members:
            v = getattr(ch, attr, None)
            if v is not None:
                return v
        return None

    common: dict[str, Any] = {
        "id": primary.id,
        "uri": primary.uri,
        "canonical_name": canonical_name,
        "aliases": unified_aliases,
        "description": description,
        "confidence": confidence,
        "first_appearance_chapter": first_chapter,
        "mentioned_in": mentioned_union,
        "gender": _first_set("gender"),
        "social_class": _first_set("social_class"),
        "resides_at": _first_set("resides_at"),
        "participates_in_events": list({
            e for ch in all_members for e in ch.participates_in_events
        }),
        "is_participant_in_relationships": list({
            r for ch in all_members for r in ch.is_participant_in_relationships
        }),
        "experiences_emotions": list({
            e for ch in all_members for e in ch.experiences_emotions
        }),
    }

    if char_type == CharacterType.PROTAGONIST:
        return Protagonist(**common)
    elif char_type == CharacterType.ANTAGONIST:
        return Antagonist(**common)
    else:
        return SupportingCharacter(**common)


def apply_merges(
    characters: list[AnyCharacter],
    result: CoreferenceResult,
) -> list[AnyCharacter]:
    """
    Apply the coreference merge plan to *characters*.

    For each ``MergeGroup`` in *result*:
      1. Locate the primary and duplicate entities in *characters*.
      2. Build a merged entity (union of aliases, richest fields).
      3. Remove the duplicates and replace the primary with the merged entity.

    Characters not referenced in any merge group are returned unchanged.

    Parameters
    ----------
    characters:
        The full character list to merge.
    result:
        Coreference plan from ``resolve_coreferences()``.

    Returns
    -------
    list[AnyCharacter]
        Deduplicated character list, ordered: merged entities first (in their
        original position), followed by any unaffected characters.
    """
    if not result.merge_groups:
        return characters

    by_id: dict[str, AnyCharacter] = {ch.id: ch for ch in characters}
    # IDs to remove after merging
    remove_ids: set[str] = set()

    for group in result.merge_groups:
        if group.primary_id not in by_id:
            logger.warning(
                "Merge group primary_id %r not found in character list — skipping.",
                group.primary_id,
            )
            continue

        primary = by_id[group.primary_id]
        duplicates: list[AnyCharacter] = []
        missing: list[str] = []

        for dup_id in group.duplicate_ids:
            if dup_id in by_id:
                duplicates.append(by_id[dup_id])
            else:
                missing.append(dup_id)

        if missing:
            logger.warning(
                "Merge group for %r: duplicate IDs not found: %s",
                group.primary_id,
                missing,
            )

        if not duplicates:
            logger.debug("Merge group for %r has no resolvable duplicates.", group.primary_id)
            continue

        merged = _build_merged_character(primary, duplicates, group)
        by_id[group.primary_id] = merged
        for dup in duplicates:
            remove_ids.add(dup.id)
        logger.info(
            "Merged %d duplicate(s) into %r (%s). Title notes: %s",
            len(duplicates),
            merged.canonical_name,
            merged.id,
            group.title_change_notes or "(none)",
        )

    return [ch for ch in by_id.values() if ch.id not in remove_ids]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def resolve_coreferences(
    characters: list[AnyCharacter],
    *,
    llm_client: LLMClient | None = None,
    max_retries: int = _MAX_RETRIES,
    novel_id: str = "unknown",
) -> CoreferenceResult:
    """
    Run coreference resolution over the complete *characters* list.

    Sends a single LLM call with all extracted characters, asking the model
    to identify duplicates caused by alias variation or title changes.
    Returns a ``CoreferenceResult`` with the merge plan; apply it by calling
    ``apply_merges(characters, result)``.

    Parameters
    ----------
    characters:
        All characters extracted across all chapters of the novel.
    llm_client:
        Pre-configured client.  When None, ``get_llm_client()`` is called.
    max_retries:
        Maximum attempts before raising.  Default: 3.
    novel_id:
        Novel identifier added to log records.

    Returns
    -------
    CoreferenceResult
        ``merge_groups`` may be empty if no duplicates were found.

    Raises
    ------
    RuntimeError
        After all retries are exhausted.
    """
    log = logging.LoggerAdapter(
        logger,
        {"novel_id": novel_id, "phase": "coreference"},
    )

    if len(characters) < 2:
        log.info("Skipping coreference: fewer than 2 characters.")
        return CoreferenceResult(merge_groups=[])

    client = llm_client or get_llm_client()
    manifest = _build_character_manifest(characters)
    messages = [{"role": "user", "content": manifest}]

    last_error: str | None = None
    last_exc: Exception | None = None

    for attempt in range(max_retries):
        if attempt > 0:
            delay = _RETRY_BASE_DELAY * (_RETRY_BACKOFF_FACTOR ** (attempt - 1))
            log.info("Retry %d/%d (waiting %.1fs): %s", attempt, max_retries - 1, delay, last_error)
            time.sleep(delay)

        try:
            raw_data, llm_resp = client.complete_json(
                system=_SYSTEM_PROMPT,
                messages=messages,
                tool_name=COREFERENCE_TOOL_NAME,
                tool_description=COREFERENCE_TOOL_DESCRIPTION,
                tool_schema=COREFERENCE_TOOL_SCHEMA,
                max_tokens=4096,
            )
            log.info(
                "Coreference LLM call: %d characters, provider=%s model=%s "
                "input_tokens=%d output_tokens=%d elapsed_ms=%.1f",
                len(characters),
                llm_resp.provider,
                llm_resp.model,
                llm_resp.input_tokens,
                llm_resp.output_tokens,
                llm_resp.elapsed_ms,
            )

            merge_groups = _parse_coreference_response(raw_data, characters)
            log.info(
                "Coreference resolved: %d merge group(s) identified over %d characters.",
                len(merge_groups),
                len(characters),
            )
            return CoreferenceResult(merge_groups=merge_groups, llm_response=llm_resp)

        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
            last_exc = exc
            try:
                import anthropic as _anthropic

                if isinstance(
                    exc,
                    (_anthropic.AuthenticationError, _anthropic.PermissionDeniedError),
                ):
                    raise
            except ImportError:
                pass

            log.warning("Coreference attempt %d/%d failed: %s", attempt + 1, max_retries, exc)

    raise RuntimeError(
        f"Coreference resolution failed after {max_retries} attempts. "
        f"Last error: {last_error}"
    ) from last_exc


def _parse_coreference_response(
    raw_data: dict[str, Any],
    characters: list[AnyCharacter],
) -> list[MergeGroup]:
    """Parse and validate the raw LLM merge plan."""
    known_ids = {ch.id for ch in characters}
    raw_groups: list[dict[str, Any]] = raw_data.get("merge_groups", [])

    if not isinstance(raw_groups, list):
        raise ValueError(
            f"Expected 'merge_groups' to be a list, got {type(raw_groups).__name__}"
        )

    groups: list[MergeGroup] = []
    for i, raw in enumerate(raw_groups):
        if not isinstance(raw, dict):
            logger.warning("Skipping non-dict merge group at index %d", i)
            continue

        primary_id = raw.get("primary_id", "").strip()
        if not primary_id:
            logger.warning("Merge group %d missing primary_id — skipping", i)
            continue
        if primary_id not in known_ids:
            logger.warning(
                "Merge group %d: primary_id %r not in character list — skipping", i, primary_id
            )
            continue

        duplicate_ids = [
            d.strip()
            for d in (raw.get("duplicate_ids") or [])
            if d.strip() and d.strip() != primary_id
        ]
        # Silently drop references to unknown IDs
        valid_dup_ids = [d for d in duplicate_ids if d in known_ids]
        if len(valid_dup_ids) < len(duplicate_ids):
            unknown = set(duplicate_ids) - known_ids
            logger.warning(
                "Merge group for %r: ignoring unknown duplicate IDs: %s",
                primary_id,
                unknown,
            )

        if not valid_dup_ids:
            logger.debug("Merge group for %r has no valid duplicates — skipping", primary_id)
            continue

        raw_confidence = raw.get("confidence")
        try:
            confidence = float(raw_confidence) if raw_confidence is not None else 1.0
        except (TypeError, ValueError):
            confidence = 1.0
        confidence = max(0.0, min(1.0, confidence))

        if confidence < _CONFIDENCE_THRESHOLD:
            logger.info(
                "Skipping low-confidence merge group for %r (confidence=%.2f < %.2f). "
                "Duplicates retained: %s",
                primary_id, confidence, _CONFIDENCE_THRESHOLD, valid_dup_ids,
            )
            continue

        groups.append(
            MergeGroup(
                primary_id=primary_id,
                duplicate_ids=valid_dup_ids,
                canonical_name=raw.get("canonical_name", "").strip(),
                unified_aliases=[
                    a.strip()
                    for a in (raw.get("unified_aliases") or [])
                    if a.strip()
                ],
                confidence=confidence,
                title_change_notes=[
                    n.strip()
                    for n in (raw.get("title_change_notes") or [])
                    if n.strip()
                ],
            )
        )

    return groups
