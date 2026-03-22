"""
NovelMetadata and NovelData models.

``NovelMetadata`` is the top-level record for an ingested novel — its
bibliographic information, processing provenance, and aggregate statistics.

``NovelData`` is the complete in-memory representation of a processed novel:
it is the root object returned by GET /api/v1/novels/{id}/data and consumed
by the graph builder.  It composes all entity, event, relationship, textual,
and temporal models into a single coherent package.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import ConfigDict, Field, model_validator

from app.models.base import OntologyBase
from app.models.entities import (
    AnyAbstractConcept,
    AnyCharacter,
    AnyLocation,
    AnyPhysicalObject,
)
from app.models.events import AnyEvent
from app.models.relationships import AnyRelationship
from app.models.requests import ProcessingStatus
from app.models.temporal import AnyTemporalAnchor
from app.models.textual import Chapter, Paragraph, Passage


class NovelMetadata(OntologyBase):
    """
    Bibliographic and processing metadata for a single ingested novel.

    Stored in the RDF graph as a named individual in the novel's named graph.
    Returned by GET /api/v1/novels and GET /api/v1/novels/{id}/status.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "pride_and_prejudice",
                "uri": "http://narrativegraph.org/novels/pride_and_prejudice",
                "title": "Pride and Prejudice",
                "author": "Jane Austen",
                "publication_year": 1813,
                "source_text_hash": "sha256:a3f1c9d2e8b04715...",
                "ontology_version": "0.2.0",
                "extraction_model": "claude-sonnet-4-20250514",
                "extracted_at": "2026-03-20T14:32:11Z",
                "processing_status": "complete",
                "total_chapters": 61,
                "total_characters": 24,
                "total_events": 118,
                "total_relationships": 47,
                "total_triples": 4821,
            }
        }
    )

    title: str = Field(
        ...,
        min_length=1,
        description=(
            "The canonical title of the novel. Displayed as the graph heading "
            "and in the novel selector dropdown. "
            "Example: 'Pride and Prejudice'."
        ),
    )

    author: str | None = Field(
        default=None,
        description=(
            "The name of the author. Used for display and attribution. "
            "Example: 'Jane Austen'."
        ),
    )

    publication_year: int | None = Field(
        default=None,
        ge=1,
        le=2100,
        description=(
            "Year of first publication. Used to provide bibliographic context. "
            "Example: 1813."
        ),
    )

    source_text_hash: str | None = Field(
        default=None,
        description=(
            "SHA-256 hash (hex, prefixed 'sha256:') of the plain-text source "
            "file as uploaded. Used to detect re-uploads of identical content "
            "and avoid redundant processing. "
            "Example: 'sha256:a3f1c9d2e8b04715…'."
        ),
    )

    ontology_version: str = Field(
        default="0.2.0",
        description=(
            "Version of the NarrativeGraph ontology (narrative.ttl) in use "
            "when this novel was processed. Stored for schema compatibility "
            "checking on re-ingestion. Example: '0.2.0'."
        ),
    )

    extraction_model: str = Field(
        default="claude-sonnet-4-20250514",
        description=(
            "Anthropic model ID used for entity and relationship extraction. "
            "Stored for provenance and reproducibility. "
            "Example: 'claude-sonnet-4-20250514'."
        ),
    )

    extracted_at: datetime | None = Field(
        default=None,
        description=(
            "UTC datetime when extraction completed. ISO 8601 format. "
            "Example: '2026-03-20T14:32:11Z'."
        ),
    )

    processing_status: ProcessingStatus = Field(
        default=ProcessingStatus.PENDING,
        description=(
            "Current state of the extraction pipeline for this novel. "
            "Mirrors the ProcessingStatus enum from requests.py. "
            "Example: 'complete'."
        ),
    )

    # Aggregate counts — computed by the graph builder and cached here
    total_chapters: int = Field(
        default=0,
        ge=0,
        description="Number of Chapter instances extracted. Example: 61.",
    )

    total_characters: int = Field(
        default=0,
        ge=0,
        description="Number of Character instances (all subtypes). Example: 24.",
    )

    total_events: int = Field(
        default=0,
        ge=0,
        description="Number of Event instances (all subtypes). Example: 118.",
    )

    total_relationships: int = Field(
        default=0,
        ge=0,
        description="Number of Relationship instances (all subtypes). Example: 47.",
    )

    total_triples: int = Field(
        default=0,
        ge=0,
        description=(
            "Total RDF triple count in this novel's named graph, including "
            "ontology axioms asserted per entity. Example: 4821."
        ),
    )


class NovelData(OntologyBase):
    """
    Complete structured representation of a fully processed novel.

    This is the root object that the extraction pipeline produces and the
    graph builder consumes.  It is also returned (potentially paginated) by
    the export endpoint GET /api/v1/novels/{id}/data.

    All entity, event, relationship, textual, and temporal collections are
    stored as typed lists using the discriminated union aliases defined in
    their respective modules, so Pydantic validates and deserialises each
    element to its correct leaf model.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "pride_and_prejudice",
                "metadata": {
                    "id": "pride_and_prejudice",
                    "title": "Pride and Prejudice",
                    "author": "Jane Austen",
                    "publication_year": 1813,
                    "processing_status": "complete",
                },
                "characters": [
                    {
                        "id": "elizabeth_bennet",
                        "canonical_name": "Elizabeth Bennet",
                        "character_type": "Protagonist",
                        "confidence": 0.99,
                    }
                ],
                "locations": [],
                "physical_objects": [],
                "abstract_concepts": [],
                "events": [],
                "relationships": [],
                "chapters": [],
                "paragraphs": [],
                "passages": [],
                "temporal_anchors": [],
            }
        }
    )

    metadata: NovelMetadata = Field(
        ...,
        description=(
            "Bibliographic and processing metadata for this novel. "
            "Validated against NovelMetadata."
        ),
    )

    # ── NarrativeEntity collections ──────────────────────────────────────────

    characters: list[AnyCharacter] = Field(
        default_factory=list,
        description=(
            "All Character instances (Protagonist, Antagonist, SupportingCharacter) "
            "extracted from this novel. Discriminated union — each element is "
            "deserialised to its correct leaf type via the character_type field."
        ),
    )

    locations: list[AnyLocation] = Field(
        default_factory=list,
        description=(
            "All Location instances (DwellingPlace, PublicVenue, Region). "
            "Discriminated union keyed on location_type."
        ),
    )

    physical_objects: list[AnyPhysicalObject] = Field(
        default_factory=list,
        description=(
            "All PhysicalObject instances (Letter, Vehicle, PersonalEffect). "
            "Discriminated union keyed on object_type."
        ),
    )

    abstract_concepts: list[AnyAbstractConcept] = Field(
        default_factory=list,
        description=(
            "All AbstractConcept instances (Theme, Emotion, SocialNorm). "
            "Discriminated union keyed on concept_type."
        ),
    )

    # ── Events ───────────────────────────────────────────────────────────────

    events: list[AnyEvent] = Field(
        default_factory=list,
        description=(
            "All Event instances across all subtypes (DialogueEvent, ActionEvent, "
            "InternalEvent, Ball, Dinner, Visit, Wedding, TravelEvent, "
            "ConflictEvent, RevelationEvent). Discriminated union keyed on "
            "event_type. Sorted by discourse_order for deterministic serialisation."
        ),
    )

    # ── Relationships ────────────────────────────────────────────────────────

    relationships: list[AnyRelationship] = Field(
        default_factory=list,
        description=(
            "All Relationship instances across all subtypes. Discriminated union "
            "keyed on relationship_type. Includes all phases of evolving bonds "
            "(each phase is a separate instance linked by evolves_from)."
        ),
    )

    # ── TextualUnit hierarchy ─────────────────────────────────────────────────

    chapters: list[Chapter] = Field(
        default_factory=list,
        description=(
            "Chapter instances, sorted by chapter_number. Primary axis for "
            "the Timeline visualisation."
        ),
    )

    paragraphs: list[Paragraph] = Field(
        default_factory=list,
        description=(
            "Paragraph instances, sorted by (chapter_number, paragraph_index). "
            "Intermediate provenance layer between Chapter and Passage."
        ),
    )

    passages: list[Passage] = Field(
        default_factory=list,
        description=(
            "Passage instances, sorted by char_offset_start. Finest-grained "
            "provenance anchors; carry the verbatim excerpt text."
        ),
    )

    # ── Temporal anchors ──────────────────────────────────────────────────────

    temporal_anchors: list[AnyTemporalAnchor] = Field(
        default_factory=list,
        description=(
            "All TemporalAnchor instances (AbsoluteTime, RelativeTime, "
            "NarrativePosition). Discriminated union keyed on anchor_type."
        ),
    )

    @model_validator(mode="after")
    def id_matches_metadata(self) -> "NovelData":
        """The root id must match metadata.id for consistency."""
        if self.id != self.metadata.id:
            raise ValueError(
                f"NovelData.id ('{self.id}') must match "
                f"NovelData.metadata.id ('{self.metadata.id}')."
            )
        return self

    @model_validator(mode="after")
    def validate_unique_entity_ids(self) -> "NovelData":
        """
        All entity/event/relationship IDs must be unique within their collection.

        Cross-collection uniqueness is not enforced here (a character and a
        location may share an ID slug in theory) but same-collection duplicates
        indicate a normalisation error in the extraction pipeline.
        """
        for collection_name, collection in [
            ("characters", self.characters),
            ("locations", self.locations),
            ("physical_objects", self.physical_objects),
            ("abstract_concepts", self.abstract_concepts),
            ("events", self.events),
            ("relationships", self.relationships),
            ("chapters", self.chapters),
        ]:
            ids = [item.id for item in collection]
            if len(ids) != len(set(ids)):
                duplicates = {x for x in ids if ids.count(x) > 1}
                raise ValueError(
                    f"Duplicate IDs in {collection_name}: {duplicates}. "
                    "Each instance must have a unique id within its collection."
                )
        return self
