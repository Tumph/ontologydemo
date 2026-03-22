"""
NarrativeGraph domain model package.

All Pydantic v2 models are organised by concern and re-exported here.
Import from ``app.models`` rather than from individual submodules.

Module map
──────────
enums.py         — StrEnum types derived 1:1 from the OWL ontology
base.py          — OntologyBase, NarrativeEntityBase (abstract superclasses)
entities.py      — Character, Location, PhysicalObject, AbstractConcept hierarchies
events.py        — Event hierarchy (all 11 concrete event types)
relationships.py — Relationship hierarchy (all 6 types, reified)
textual.py       — TextualUnit hierarchy (Chapter, Paragraph, Passage)
temporal.py      — TemporalAnchor hierarchy (AbsoluteTime, RelativeTime, NarrativePosition)
novel.py         — NovelMetadata, NovelData (root extraction output)
visualization.py — GraphNode, GraphEdge, GraphData, GraphStats (wire format)
requests.py      — API request/response envelopes (upload, status, SPARQL)
"""

# ── Enums ────────────────────────────────────────────────────────────────────
from app.models.enums import (
    AbstractConceptType,
    CharacterType,
    EventType,
    LocationType,
    NarrativePhase,
    ObjectPropertyName,
    OntologyNodeGroup,
    PhysicalObjectType,
    RelationshipSentiment,
    RelationshipType,
    RomanticStatus,
    SentimentValue,
)

# ── Base classes ──────────────────────────────────────────────────────────────
from app.models.base import NarrativeEntityBase, OntologyBase

# ── NarrativeEntity hierarchy ─────────────────────────────────────────────────
from app.models.entities import (
    AbstractConcept,
    Antagonist,
    AnyAbstractConcept,
    AnyCharacter,
    AnyLocation,
    AnyPhysicalObject,
    Character,
    DwellingPlace,
    Emotion,
    Letter,
    Location,
    PersonalEffect,
    PhysicalObject,
    Protagonist,
    PublicVenue,
    Region,
    SocialNorm,
    SupportingCharacter,
    Theme,
    Vehicle,
)

# ── Event hierarchy ───────────────────────────────────────────────────────────
from app.models.events import (
    ActionEvent,
    AnyEvent,
    Ball,
    ConflictEvent,
    DialogueEvent,
    Dinner,
    EventBase,
    InternalEvent,
    RevelationEvent,
    SocialEvent,
    TravelEvent,
    Visit,
    Wedding,
)

# ── Relationship hierarchy ────────────────────────────────────────────────────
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

# ── TextualUnit hierarchy ─────────────────────────────────────────────────────
from app.models.textual import Chapter, Paragraph, Passage

# ── TemporalAnchor hierarchy ──────────────────────────────────────────────────
from app.models.temporal import (
    AbsoluteTime,
    AnyTemporalAnchor,
    NarrativePosition,
    RelativeTime,
)

# ── Novel root models ─────────────────────────────────────────────────────────
from app.models.novel import NovelData, NovelMetadata

# ── Visualisation wire format ─────────────────────────────────────────────────
from app.models.visualization import GraphData, GraphEdge, GraphNode, GraphStats

# ── API request / response envelopes ─────────────────────────────────────────
from app.models.requests import (
    ErrorDetail,
    NovelSummary,
    NovelUploadResponse,
    ProcessingStatus,
    ProcessingStatusResponse,
    SparqlQueryRequest,
    SparqlQueryResponse,
)

__all__ = [
    # Enums
    "AbstractConceptType",
    "CharacterType",
    "EventType",
    "LocationType",
    "NarrativePhase",
    "ObjectPropertyName",
    "OntologyNodeGroup",
    "PhysicalObjectType",
    "RelationshipSentiment",
    "RelationshipType",
    "RomanticStatus",
    "SentimentValue",
    # Base
    "NarrativeEntityBase",
    "OntologyBase",
    # Entities
    "AbstractConcept",
    "Antagonist",
    "AnyAbstractConcept",
    "AnyCharacter",
    "AnyLocation",
    "AnyPhysicalObject",
    "Character",
    "DwellingPlace",
    "Emotion",
    "Letter",
    "Location",
    "PersonalEffect",
    "PhysicalObject",
    "Protagonist",
    "PublicVenue",
    "Region",
    "SocialNorm",
    "SupportingCharacter",
    "Theme",
    "Vehicle",
    # Events
    "ActionEvent",
    "AnyEvent",
    "Ball",
    "ConflictEvent",
    "DialogueEvent",
    "Dinner",
    "EventBase",
    "InternalEvent",
    "RevelationEvent",
    "SocialEvent",
    "TravelEvent",
    "Visit",
    "Wedding",
    # Relationships
    "AnyRelationship",
    "EmploymentRelationship",
    "FamilialRelationship",
    "FriendshipRelationship",
    "RelationshipBase",
    "RivalryRelationship",
    "RomanticRelationship",
    "SocialAcquaintance",
    # Textual
    "Chapter",
    "Paragraph",
    "Passage",
    # Temporal
    "AbsoluteTime",
    "AnyTemporalAnchor",
    "NarrativePosition",
    "RelativeTime",
    # Novel
    "NovelData",
    "NovelMetadata",
    # Visualisation
    "GraphData",
    "GraphEdge",
    "GraphNode",
    "GraphStats",
    # API
    "ErrorDetail",
    "NovelSummary",
    "NovelUploadResponse",
    "ProcessingStatus",
    "ProcessingStatusResponse",
    "SparqlQueryRequest",
    "SparqlQueryResponse",
]
