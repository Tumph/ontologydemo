"""
Relationship Pydantic models.

Maps every concrete leaf class in the ``narr:Relationship`` branch of the OWL
ontology to a Pydantic v2 model.  Relationships are REIFIED — they are first-
class nodes in the knowledge graph, not merely edges.

Hierarchy:

  RelationshipBase  (abstract, defined here)
    ├─ FamilialRelationship
    ├─ RomanticRelationship
    ├─ FriendshipRelationship
    ├─ RivalryRelationship
    ├─ EmploymentRelationship
    └─ SocialAcquaintance

OWL restriction enforced: ``participants`` must contain exactly two entries
(``narr:Relationship ⊑ =2 narr:hasParticipant``).  Validated by a
``model_validator`` that also rejects self-relationships.

Discriminated union ``AnyRelationship`` at the bottom is used in ``NovelData``
and API response schemas.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, model_validator

from app.models.base import OntologyBase
from app.models.enums import RelationshipSentiment, RelationshipType, RomanticStatus


# ══════════════════════════════════════════════════════════════════════════════
# Abstract RelationshipBase — mirrors narr:Relationship properties
# ══════════════════════════════════════════════════════════════════════════════

class RelationshipBase(OntologyBase):
    """
    Abstract base for all ``narr:Relationship`` subclasses.

    OWL restriction enforced:
      ``participants`` must have exactly two entries, and they must be distinct
      (maps to ``narr:Relationship ⊑ =2 narr:hasParticipant``).

    Evolution pattern:
      Each phase of a bond is a separate instance linked by ``evolves_from``.
      Do not update existing instances to reflect changed states — create a
      new instance with ``evolves_from`` pointing to the predecessor.
    """

    # Discriminant
    relationship_type: RelationshipType = Field(
        ...,
        description=(
            "The OWL subclass classifying this relationship. Maps to the "
            "rdf:type assertion. One of: 'FamilialRelationship', "
            "'RomanticRelationship', 'FriendshipRelationship', "
            "'RivalryRelationship', 'EmploymentRelationship', "
            "'SocialAcquaintance'."
        ),
    )

    # narr:hasParticipant — exactly 2 (enforced by validator below)
    participants: tuple[str, str] = Field(
        ...,
        description=(
            "The two Character IDs (slugs) that are the endpoints of this "
            "relationship. Maps to narr:hasParticipant (exactly 2 triples). "
            "Order is not semantically significant unless a subclass assigns "
            "role semantics (e.g. FamilialRelationship.familial_role). "
            "Both values must be distinct — a character cannot have a "
            "relationship with themselves. "
            "Example: ('fitzwilliam_darcy', 'elizabeth_bennet')."
        ),
    )

    # narr:startEvent (→ Event ID)
    start_event: str | None = Field(
        default=None,
        description=(
            "ID of the Event that initiated or formalised this relationship "
            "phase. Maps to narr:startEvent. For RomanticRelationship at "
            "status='married', this should be the Wedding event ID. "
            "Omit if the relationship predates the extracted narrative. "
            "Example: 'ev_darcy_elizabeth_introduced_at_meryton'."
        ),
    )

    # narr:endEvent (→ Event ID)
    end_event: str | None = Field(
        default=None,
        description=(
            "ID of the Event that dissolved or fundamentally transformed this "
            "relationship phase. Maps to narr:endEvent. Most relationships "
            "do not have an end event. Its presence indicates this phase has "
            "concluded and a successor instance should exist via evolves_from. "
            "Example: 'ev_darcy_proposal_1' as the end of the mutual-dislike phase."
        ),
    )

    # narr:evolvesFrom (→ Relationship ID)
    evolves_from: str | None = Field(
        default=None,
        description=(
            "ID of the preceding Relationship instance for the same pair of "
            "characters. Maps to narr:evolvesFrom (irreflexive, asymmetric). "
            "This field is the backbone of relationship arc modelling. "
            "Example: 'rel_darcy_elizabeth_2' evolves from 'rel_darcy_elizabeth_1'."
        ),
    )

    # narr:relationshipSentiment
    sentiment: RelationshipSentiment = Field(
        default=RelationshipSentiment.NEUTRAL,
        description=(
            "The prevailing emotional tone of this relationship phase. Maps to "
            "narr:relationshipSentiment (xsd:pattern). 'ambivalent' is available "
            "beyond the four standard sentiment values to capture literary "
            "complexity. Used to colour-code relationship edges in the graph. "
            "Example: 'negative' for the early Darcy-Elizabeth dynamic."
        ),
    )

    # narr:description
    description: str | None = Field(
        default=None,
        description=(
            "One-to-two sentence description of this relationship phase. "
            "Maps to narr:description. Should capture what is distinctive about "
            "this particular phase (vs. other phases in the evolvesFrom chain). "
            "Example: 'Mutual dislike and social avoidance following the "
            "Meryton Assembly.'."
        ),
    )

    # Human-readable label for this phase of the relationship
    phase_label: str | None = Field(
        default=None,
        description=(
            "A short human-readable label for this phase of the bond, used as "
            "the edge label in graph visualisation and as the heading in the "
            "relationship detail panel. Not a formal OWL property; stored as "
            "a typed attribute. "
            "Example: 'mutual dislike' or 'courtship' or 'betrothed'."
        ),
    )

    # narr:confidence
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description=(
            "Extraction certainty in [0.0, 1.0]. Maps to narr:confidence. "
            "Reflects how strongly the text evidences this relationship phase. "
            "Example: 0.85 for a relationship inferred from contextual clues "
            "rather than explicit statement."
        ),
    )

    # narr:isSymmetric
    is_symmetric: bool = Field(
        default=True,
        description=(
            "Whether both participants are aware of and reciprocate the nature "
            "of this relationship. Maps to narr:isSymmetric (xsd:boolean). "
            "False for unrequited romantic attachment or one-sided rivalry. "
            "Defaults to True for FamilialRelationship and SocialAcquaintance."
        ),
    )

    # narr:occursWithin provenance chain
    mentioned_in: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of TextualUnit instances where this relationship is explicitly "
            "stated or clearly implied. Analogous to narr:mentionedIn. Used by "
            "the frontend to link relationship nodes to source passages. "
            "Example: ['ch_03', 'ch_18']."
        ),
    )

    @model_validator(mode="after")
    def validate_participants(self) -> "RelationshipBase":
        """Enforce the OWL exact-cardinality-2 restriction and no self-bonds."""
        p1, p2 = self.participants
        if p1 == p2:
            raise ValueError(
                f"participants must be two distinct characters; got '{p1}' twice. "
                "A character cannot have a Relationship with themselves."
            )
        return self


# ══════════════════════════════════════════════════════════════════════════════
# Subclasses
# ══════════════════════════════════════════════════════════════════════════════

class FamilialRelationship(RelationshipBase):
    """
    ``narr:FamilialRelationship`` — a blood or legal family bond.

    Typically permanent (no ``end_event``) unless severed by formal estrangement.
    ``familial_role`` encodes both participants' roles as a semicolon-separated
    pair ordered to match the ``participants`` tuple.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "rel_mr_bennet_elizabeth",
                "uri": "http://narrativegraph.org/novels/pride_and_prejudice/relationships/rel_mr_bennet_elizabeth",
                "relationship_type": "FamilialRelationship",
                "participants": ["mr_bennet", "elizabeth_bennet"],
                "familial_role": "father;daughter",
                "sentiment": "positive",
                "description": "A warm, intellectually close father-daughter bond distinct from his relationships with his other children.",
                "phase_label": "father and daughter",
                "confidence": 1.0,
                "is_symmetric": True,
            }
        }
    )

    relationship_type: Literal[RelationshipType.FAMILIAL] = Field(
        default=RelationshipType.FAMILIAL,
        description="Fixed discriminant value: 'FamilialRelationship'.",
    )

    # narr:familialRole — semicolon-separated pair aligned to participants order
    familial_role: str | None = Field(
        default=None,
        description=(
            "Semicolon-separated pair of role labels corresponding to the two "
            "participants in order. Maps to narr:familialRole (xsd:string). "
            "Roles: 'father', 'mother', 'son', 'daughter', 'brother', 'sister', "
            "'cousin', 'uncle', 'aunt', 'niece', 'nephew', 'husband', 'wife'. "
            "Example: 'father;daughter' for (mr_bennet, elizabeth_bennet)."
        ),
    )


class RomanticRelationship(RelationshipBase):
    """
    ``narr:RomanticRelationship`` — romantic attachment, courtship, engagement,
    or marriage.

    The ``status`` field encodes the formal state of this phase.  Create a new
    instance (linked via ``evolves_from``) whenever the status changes.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "rel_darcy_elizabeth_4",
                "relationship_type": "RomanticRelationship",
                "participants": ["fitzwilliam_darcy", "elizabeth_bennet"],
                "status": "engaged",
                "sentiment": "positive",
                "description": "Darcy and Elizabeth become engaged following his second proposal at Longbourn.",
                "phase_label": "betrothed",
                "start_event": "ev_darcy_second_proposal",
                "evolves_from": "rel_darcy_elizabeth_3",
                "confidence": 1.0,
                "is_symmetric": True,
            }
        }
    )

    relationship_type: Literal[RelationshipType.ROMANTIC] = Field(
        default=RelationshipType.ROMANTIC,
        description="Fixed discriminant value: 'RomanticRelationship'.",
    )

    # narr:relationshipStatus
    status: RomanticStatus = Field(
        default=RomanticStatus.INTERESTED,
        description=(
            "Formal state of this romantic relationship phase. Maps to "
            "narr:relationshipStatus. Do not mutate — create a new instance "
            "via evolves_from for each status transition. One of: 'interested', "
            "'courting', 'engaged', 'married', 'separated', 'widowed'."
        ),
    )


class FriendshipRelationship(RelationshipBase):
    """
    ``narr:FriendshipRelationship`` — mutual goodwill without familial or
    romantic dimension.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "rel_jane_elizabeth_friendship",
                "relationship_type": "FriendshipRelationship",
                "participants": ["jane_bennet", "elizabeth_bennet"],
                "intensity": 5,
                "sentiment": "positive",
                "description": "An intimate sisterly friendship; Jane and Elizabeth are each other's primary confidants.",
                "phase_label": "intimate confidants",
                "confidence": 1.0,
                "is_symmetric": True,
            }
        }
    )

    relationship_type: Literal[RelationshipType.FRIENDSHIP] = Field(
        default=RelationshipType.FRIENDSHIP,
        description="Fixed discriminant value: 'FriendshipRelationship'.",
    )

    # narr:relationshipIntensity [1–5]
    intensity: int = Field(
        default=3,
        ge=1,
        le=5,
        description=(
            "Closeness of this friendship on a 1–5 ordinal scale. Maps to "
            "narr:relationshipIntensity. 1 = distant acquaintance, 3 = solid "
            "friend, 5 = intimate confidant. Used to weight friendship edges "
            "in force-directed layout (higher intensity → shorter spring). "
            "Example: 5 for Jane and Elizabeth Bennet."
        ),
    )


class RivalryRelationship(RelationshipBase):
    """
    ``narr:RivalryRelationship`` — active opposition, competition, or enmity.

    May be asymmetric: one party may not reciprocate (``is_symmetric=False``).
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "rel_darcy_wickham_rivalry",
                "relationship_type": "RivalryRelationship",
                "participants": ["fitzwilliam_darcy", "george_wickham"],
                "sentiment": "negative",
                "description": "A deep-seated mutual antagonism rooted in Wickham's resentment over his inheritance.",
                "phase_label": "enmity",
                "start_event": "ev_wickham_inheritance_denied",
                "confidence": 0.97,
                "is_symmetric": False,
            }
        }
    )

    relationship_type: Literal[RelationshipType.RIVALRY] = Field(
        default=RelationshipType.RIVALRY,
        description="Fixed discriminant value: 'RivalryRelationship'.",
    )

    is_symmetric: bool = Field(
        default=False,
        description=(
            "Whether both parties are aware of and reciprocate the rivalry. "
            "Defaults to False for rivalries — one party may be oblivious to "
            "the other's hostility. Maps to narr:isSymmetric."
        ),
    )


class EmploymentRelationship(RelationshipBase):
    """
    ``narr:EmploymentRelationship`` — one character employs or exercises
    authority over another.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "rel_lady_catherine_collins_employment",
                "relationship_type": "EmploymentRelationship",
                "participants": ["lady_catherine_de_bourgh", "william_collins"],
                "employer_role": "patron",
                "employee_role": "clergyman",
                "sentiment": "positive",
                "description": "Lady Catherine is Collins's patroness; he owes his living at Hunsford to her.",
                "phase_label": "patron and clergyman",
                "confidence": 0.99,
                "is_symmetric": False,
            }
        }
    )

    relationship_type: Literal[RelationshipType.EMPLOYMENT] = Field(
        default=RelationshipType.EMPLOYMENT,
        description="Fixed discriminant value: 'EmploymentRelationship'.",
    )

    # narr:employerRole and narr:employeeRole
    employer_role: str | None = Field(
        default=None,
        description=(
            "The role of the first participant (participants[0]) as the employer "
            "or authority figure. Maps to narr:employerRole (xsd:string). "
            "Examples: 'patron', 'master', 'landowner', 'colonel'."
        ),
    )

    employee_role: str | None = Field(
        default=None,
        description=(
            "The role of the second participant (participants[1]) as the employee "
            "or subordinate. Maps to narr:employeeRole (xsd:string). "
            "Examples: 'clergyman', 'servant', 'tenant', 'officer'."
        ),
    )


class SocialAcquaintance(RelationshipBase):
    """
    ``narr:SocialAcquaintance`` — mutual awareness and social recognition without
    significant emotional valence.

    The default relationship type when a stronger classification cannot be made.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "rel_elizabeth_caroline_bingley_acquaintance",
                "relationship_type": "SocialAcquaintance",
                "participants": ["elizabeth_bennet", "caroline_bingley"],
                "sentiment": "negative",
                "description": "A surface-level social acquaintance marked by Caroline's condescension.",
                "phase_label": "social acquaintance",
                "confidence": 0.9,
                "is_symmetric": True,
            }
        }
    )

    relationship_type: Literal[RelationshipType.SOCIAL_ACQUAINTANCE] = Field(
        default=RelationshipType.SOCIAL_ACQUAINTANCE,
        description="Fixed discriminant value: 'SocialAcquaintance'.",
    )


# ══════════════════════════════════════════════════════════════════════════════
# Discriminated union — used in NovelData and API schemas
# ══════════════════════════════════════════════════════════════════════════════

AnyRelationship = Annotated[
    FamilialRelationship
    | RomanticRelationship
    | FriendshipRelationship
    | RivalryRelationship
    | EmploymentRelationship
    | SocialAcquaintance,
    Field(discriminator="relationship_type"),
]
