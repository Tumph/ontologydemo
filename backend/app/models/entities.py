"""
NarrativeEntity Pydantic models.

Maps every concrete leaf class in the ``narr:NarrativeEntity`` branch of the
OWL ontology to a Pydantic v2 model.  The hierarchy:

  NarrativeEntityBase  (base.py — abstract)
    ├─ Character
    │    ├─ Protagonist
    │    ├─ Antagonist
    │    └─ SupportingCharacter
    ├─ Location
    │    ├─ DwellingPlace
    │    ├─ PublicVenue
    │    └─ Region
    ├─ PhysicalObject
    │    ├─ Letter
    │    ├─ Vehicle
    │    └─ PersonalEffect
    └─ AbstractConcept
         ├─ Theme
         ├─ Emotion
         └─ SocialNorm

Each leaf model is instantiable; intermediate classes (Character, Location,
PhysicalObject, AbstractConcept) exist for type-narrowed queries and are used
as union discriminants in API response schemas.

Discriminated unions are declared at the bottom of this module so that
the type-checker and OpenAPI generator can resolve the full set of variants.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import ConfigDict, Field
from pydantic import field_validator, model_validator

from app.models.base import NarrativeEntityBase
from app.models.enums import (
    AbstractConceptType,
    CharacterType,
    LocationType,
    PhysicalObjectType,
)


# ══════════════════════════════════════════════════════════════════════════════
# 1.1  Character hierarchy  (narr:Character)
# ══════════════════════════════════════════════════════════════════════════════

class Character(NarrativeEntityBase):
    """
    ``narr:Character`` — a named person or persona in the narrative.

    Carries all fields from ``narr:NarrativeEntity`` plus character-specific
    object and datatype properties.  The ``character_type`` field is the Pydantic
    discriminant that selects the concrete subclass; do not instantiate
    ``Character`` directly — use ``Protagonist``, ``Antagonist``, or
    ``SupportingCharacter``.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "elizabeth_bennet",
                "uri": "http://narrativegraph.org/novels/pride_and_prejudice/entities/elizabeth_bennet",
                "canonical_name": "Elizabeth Bennet",
                "aliases": ["Lizzy", "Miss Bennet", "Eliza"],
                "character_type": "Protagonist",
                "description": (
                    "The second Bennet daughter, celebrated for her wit, "
                    "intelligence, and independent judgement."
                ),
                "gender": "female",
                "social_class": "gentry",
                "resides_at": "longbourn",
                "participates_in_events": ["ev_netherfield_ball", "ev_darcy_proposal_1"],
                "is_participant_in_relationships": ["rel_darcy_elizabeth_1", "rel_jane_elizabeth_friendship"],
                "experiences_emotions": ["pride", "embarrassment", "joy"],
                "first_appearance_chapter": 1,
                "confidence": 0.99,
                "mentioned_in": ["ch_01", "ch_02", "ch_03"],
            }
        }
    )

    # Discriminant field — maps to the OWL subclass assertion
    character_type: CharacterType = Field(
        ...,
        description=(
            "The OWL subclass of narr:Character that best describes this "
            "character's narrative role. Maps to the rdf:type assertion. "
            "One of: 'Protagonist', 'Antagonist', 'SupportingCharacter'."
        ),
    )

    # Optional demographics — not in the ontology as formal properties but
    # stored as narr:attributes in the RDF store for flexibility
    gender: str | None = Field(
        default=None,
        description=(
            "The character's gender as expressed in the text: 'male', 'female', "
            "or a custom value. Not an OWL datatype property; stored as an "
            "attribute in the RDF graph. Optional — omit if not determinable."
        ),
    )

    social_class: str | None = Field(
        default=None,
        description=(
            "The character's social station as described or implied in the text, "
            "e.g. 'gentry', 'nobility', 'tradesman', 'servant'. Reflects the "
            "story world's class structure, not modern categories."
        ),
    )

    # narr:residesAt (→ Location id)
    resides_at: str | None = Field(
        default=None,
        description=(
            "ID (slug) of the Location where this character habitually resides. "
            "Maps to narr:residesAt. Updated when a TravelEvent causes a permanent "
            "change of residence. Example: 'longbourn'."
        ),
    )

    # narr:participatesIn (→ Event ids) — inverse of hasEventParticipant
    participates_in_events: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of all Event instances in which this character participates, "
            "in any role. Maps to narr:participatesIn (inverse of "
            "narr:hasEventParticipant). Populated by the graph builder; "
            "the extraction pipeline emits character references from the Event "
            "side and this list is derived. Example: ['ev_netherfield_ball']."
        ),
    )

    # narr:isParticipantIn (→ Relationship ids) — inverse of hasParticipant
    is_participant_in_relationships: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of all Relationship instances in which this character is one of "
            "the two participants. Maps to narr:isParticipantIn (inverse of "
            "narr:hasParticipant). Example: ['rel_darcy_elizabeth_1']."
        ),
    )

    # narr:experiencesEmotion (→ Emotion ids)
    experiences_emotions: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Emotion instances this character experiences, aggregated "
            "across all events. Maps to narr:experiencesEmotion. Enables "
            "per-character emotional arc queries. Example: ['pride', 'embarrassment']."
        ),
    )

    # narr:perceives — IDs of events this character is the focaliser of
    perceives_events: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Event instances where this character is the subjective "
            "focaliser (narrated from their POV via free indirect discourse or "
            "first-person narration). Maps to narr:perceives. Example: "
            "['ev_darcy_letter_read']."
        ),
    )


class Protagonist(Character):
    """
    ``narr:Protagonist`` — a central character who drives the main narrative arc.

    Leaf class; instantiate directly for protagonist characters.
    """

    character_type: Literal[CharacterType.PROTAGONIST] = Field(
        default=CharacterType.PROTAGONIST,
        description="Fixed discriminant value: 'Protagonist'.",
    )


class Antagonist(Character):
    """
    ``narr:Antagonist`` — a character in structural opposition to protagonist(s).

    The antagonist need not be villainous; social gatekeeping or romantic
    rivalry is sufficient.  A character may be Antagonist in one plot thread
    and SupportingCharacter in another — use multiple type assertions in the
    RDF graph; choose the most dominant role for this field.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "george_wickham",
                "canonical_name": "George Wickham",
                "aliases": ["Wickham", "Mr. Wickham"],
                "character_type": "Antagonist",
                "description": "A charming militia officer who deceives Elizabeth with false accounts of Darcy.",
                "gender": "male",
                "social_class": "officer",
                "confidence": 0.97,
                "first_appearance_chapter": 15,
                "mentioned_in": ["ch_15", "ch_16"],
            }
        }
    )

    character_type: Literal[CharacterType.ANTAGONIST] = Field(
        default=CharacterType.ANTAGONIST,
        description="Fixed discriminant value: 'Antagonist'.",
    )


class SupportingCharacter(Character):
    """
    ``narr:SupportingCharacter`` — a named character who shapes the story without
    driving the main arc.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "charlotte_lucas",
                "canonical_name": "Charlotte Lucas",
                "aliases": ["Charlotte", "Mrs. Collins"],
                "character_type": "SupportingCharacter",
                "description": "Elizabeth's pragmatic friend who accepts Mr. Collins's proposal.",
                "gender": "female",
                "social_class": "gentry",
                "confidence": 0.96,
                "first_appearance_chapter": 5,
                "mentioned_in": ["ch_05", "ch_22"],
            }
        }
    )

    character_type: Literal[CharacterType.SUPPORTING] = Field(
        default=CharacterType.SUPPORTING,
        description="Fixed discriminant value: 'SupportingCharacter'.",
    )


# ══════════════════════════════════════════════════════════════════════════════
# 1.2  Location hierarchy  (narr:Location)
# ══════════════════════════════════════════════════════════════════════════════

class Location(NarrativeEntityBase):
    """
    ``narr:Location`` — a named place in the story world.

    Do not instantiate directly; use DwellingPlace, PublicVenue, or Region.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "pemberley",
                "uri": "http://narrativegraph.org/novels/pride_and_prejudice/entities/pemberley",
                "canonical_name": "Pemberley",
                "aliases": ["Pemberley estate", "Mr. Darcy's estate"],
                "location_type": "DwellingPlace",
                "description": "The Derbyshire estate of Mr. Darcy, admired for its natural grounds.",
                "contained_in": "derbyshire",
                "residents": ["fitzwilliam_darcy", "georgiana_darcy"],
                "first_appearance_chapter": 43,
                "confidence": 0.99,
                "mentioned_in": ["ch_43", "ch_44"],
            }
        }
    )

    location_type: LocationType = Field(
        ...,
        description=(
            "The OWL subclass that classifies this location's functional role. "
            "Maps to the rdf:type assertion. One of: 'DwellingPlace', "
            "'PublicVenue', 'Region'."
        ),
    )

    # narr:containedIn (→ Location id, transitive)
    contained_in: str | None = Field(
        default=None,
        description=(
            "ID of the enclosing Location. Maps to narr:containedIn (transitive "
            "OWL property). Supports spatial hierarchy queries: room → estate → "
            "county → country. Example: 'derbyshire' for Pemberley."
        ),
    )

    # Inverse of narr:residesAt
    residents: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Character instances whose narr:residesAt points here. "
            "Populated by the graph builder as the inverse of narr:residesAt. "
            "Example: ['fitzwilliam_darcy', 'georgiana_darcy']."
        ),
    )


class DwellingPlace(Location):
    """``narr:DwellingPlace`` — a private residential location."""

    location_type: Literal[LocationType.DWELLING_PLACE] = Field(
        default=LocationType.DWELLING_PLACE,
        description="Fixed discriminant value: 'DwellingPlace'.",
    )


class PublicVenue(Location):
    """``narr:PublicVenue`` — a socially accessible location for gatherings."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "meryton_assembly_rooms",
                "canonical_name": "Meryton Assembly Rooms",
                "aliases": ["the assembly rooms", "Meryton assembly"],
                "location_type": "PublicVenue",
                "description": "The public assembly rooms in Meryton where the Bennets first encounter Bingley and Darcy.",
                "contained_in": "meryton",
                "confidence": 0.98,
                "first_appearance_chapter": 3,
                "mentioned_in": ["ch_03"],
            }
        }
    )

    location_type: Literal[LocationType.PUBLIC_VENUE] = Field(
        default=LocationType.PUBLIC_VENUE,
        description="Fixed discriminant value: 'PublicVenue'.",
    )


class Region(Location):
    """``narr:Region`` — a large-scale geographical area."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "derbyshire",
                "canonical_name": "Derbyshire",
                "aliases": ["the north", "Derbyshire county"],
                "location_type": "Region",
                "description": "The northern English county where Pemberley is situated.",
                "contained_in": None,
                "confidence": 0.99,
                "first_appearance_chapter": 42,
                "mentioned_in": ["ch_42", "ch_43"],
            }
        }
    )

    location_type: Literal[LocationType.REGION] = Field(
        default=LocationType.REGION,
        description="Fixed discriminant value: 'Region'.",
    )


# ══════════════════════════════════════════════════════════════════════════════
# 1.3  PhysicalObject hierarchy  (narr:PhysicalObject)
# ══════════════════════════════════════════════════════════════════════════════

class PhysicalObject(NarrativeEntityBase):
    """
    ``narr:PhysicalObject`` — a tangible, plot-significant object.

    Do not instantiate directly; use Letter, Vehicle, or PersonalEffect.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "darcy_letter",
                "canonical_name": "Darcy's Letter",
                "aliases": ["the letter", "his letter"],
                "object_type": "Letter",
                "description": "The letter written by Darcy to Elizabeth following his first proposal.",
                "owned_by": "fitzwilliam_darcy",
                "confidence": 0.95,
                "mentioned_in": ["ch_35", "ch_36"],
            }
        }
    )

    object_type: PhysicalObjectType = Field(
        ...,
        description=(
            "The OWL subclass classifying this object. Maps to rdf:type. "
            "One of: 'Letter', 'Vehicle', 'PersonalEffect'."
        ),
    )

    # narr:owns inverse — the character who possesses this object
    owned_by: str | None = Field(
        default=None,
        description=(
            "ID of the Character who owns or possesses this object. Maps to the "
            "inverse of narr:owns (Character→PhysicalObject). Example: "
            "'fitzwilliam_darcy' for Darcy's letter."
        ),
    )


class Letter(PhysicalObject):
    """
    ``narr:Letter`` — a written communication whose content or delivery is
    plot-relevant.
    """

    object_type: Literal[PhysicalObjectType.LETTER] = Field(
        default=PhysicalObjectType.LETTER,
        description="Fixed discriminant value: 'Letter'.",
    )

    sender: str | None = Field(
        default=None,
        description=(
            "ID of the Character who wrote and sent this letter. Not a formal "
            "OWL property; stored as a typed attribute. Example: "
            "'fitzwilliam_darcy'."
        ),
    )

    recipient: str | None = Field(
        default=None,
        description=(
            "ID of the Character who received this letter. Not a formal "
            "OWL property; stored as a typed attribute. Example: "
            "'elizabeth_bennet'."
        ),
    )

    is_read_in_event: str | None = Field(
        default=None,
        description=(
            "ID of the RevelationEvent in which this letter is read. This "
            "is the primary causal role of a Letter in the narrative graph. "
            "Example: 'ev_elizabeth_reads_darcy_letter'."
        ),
    )


class Vehicle(PhysicalObject):
    """
    ``narr:Vehicle`` — a means of transport that enables or constrains
    TravelEvents.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "lydia_elopement_carriage",
                "canonical_name": "Wickham's Carriage",
                "aliases": ["the carriage"],
                "object_type": "Vehicle",
                "description": "The carriage used by Wickham and Lydia to elope to London.",
                "owned_by": "george_wickham",
                "used_in_events": ["ev_lydia_elopement_travel"],
                "confidence": 0.8,
                "mentioned_in": ["ch_46"],
            }
        }
    )

    object_type: Literal[PhysicalObjectType.VEHICLE] = Field(
        default=PhysicalObjectType.VEHICLE,
        description="Fixed discriminant value: 'Vehicle'.",
    )

    used_in_events: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of TravelEvent instances in which this vehicle is used. "
            "Maps to the inverse of narr:usesVehicle. "
            "Example: ['ev_lydia_elopement_travel']."
        ),
    )


class PersonalEffect(PhysicalObject):
    """
    ``narr:PersonalEffect`` — a portable possession with narrative or symbolic
    significance.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "darcy_portrait_at_pemberley",
                "canonical_name": "Darcy's Portrait",
                "aliases": ["the portrait", "his picture"],
                "object_type": "PersonalEffect",
                "description": "The portrait of Darcy at Pemberley that Elizabeth studies, prompting her re-evaluation of him.",
                "owned_by": "fitzwilliam_darcy",
                "symbolic_meaning": "Triggers Elizabeth's re-evaluation of Darcy's character.",
                "confidence": 0.9,
                "mentioned_in": ["ch_43"],
            }
        }
    )

    object_type: Literal[PhysicalObjectType.PERSONAL_EFFECT] = Field(
        default=PhysicalObjectType.PERSONAL_EFFECT,
        description="Fixed discriminant value: 'PersonalEffect'.",
    )

    symbolic_meaning: str | None = Field(
        default=None,
        description=(
            "Brief description of the symbolic significance of this object in "
            "the narrative. Not a formal OWL property; stored as a typed "
            "attribute for the detail panel. Example: 'Darcy's portrait at "
            "Pemberley triggers Elizabeth's re-evaluation of his character.'."
        ),
    )


# ══════════════════════════════════════════════════════════════════════════════
# 1.4  AbstractConcept hierarchy  (narr:AbstractConcept)
# ══════════════════════════════════════════════════════════════════════════════

class AbstractConcept(NarrativeEntityBase):
    """
    ``narr:AbstractConcept`` — an intangible idea, value, or social force.

    Do not instantiate directly; use Theme, Emotion, or SocialNorm.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "pride",
                "canonical_name": "Pride",
                "concept_type": "Theme",
                "description": (
                    "The tendency to judge others by superficial standards and to "
                    "resist acknowledging one's own errors."
                ),
                "confidence": 0.98,
                "mentioned_in": [],
            }
        }
    )

    concept_type: AbstractConceptType = Field(
        ...,
        description=(
            "The OWL subclass classifying this abstract concept. Maps to "
            "rdf:type. One of: 'Theme', 'Emotion', 'SocialNorm'."
        ),
    )


class Theme(AbstractConcept):
    """
    ``narr:Theme`` — a recurrent thematic preoccupation of the work.

    Themes are the targets of ``narr:embodies`` triples on Event instances.
    """

    concept_type: Literal[AbstractConceptType.THEME] = Field(
        default=AbstractConceptType.THEME,
        description="Fixed discriminant value: 'Theme'.",
    )

    embodied_in_events: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Event instances that embody this theme (inverse of "
            "narr:embodies). Populated by the graph builder. Enables "
            "thematic clustering in graph visualisation. "
            "Example: ['ev_darcy_proposal_1', 'ev_caroline_bingley_snubs_jane']."
        ),
    )


class Emotion(AbstractConcept):
    """
    ``narr:Emotion`` — a named emotional state experienced by characters.

    Emotions are the targets of ``narr:hasEmotionalValence`` (Event→Emotion)
    and ``narr:experiencesEmotion`` (Character→Emotion).
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "embarrassment",
                "canonical_name": "Embarrassment",
                "concept_type": "Emotion",
                "description": "Acute social discomfort arising from exposure or improper behaviour.",
                "valence": "negative",
                "confidence": 0.92,
                "mentioned_in": [],
            }
        }
    )

    concept_type: Literal[AbstractConceptType.EMOTION] = Field(
        default=AbstractConceptType.EMOTION,
        description="Fixed discriminant value: 'Emotion'.",
    )

    valence: Literal["positive", "negative", "neutral"] = Field(
        default="neutral",
        description=(
            "The broad affective valence of this emotion: 'positive' (joy, love, "
            "relief), 'negative' (grief, jealousy, shame), or 'neutral' (surprise, "
            "anticipation). Used for aggregate sentiment colouring in the UI."
        ),
    )


class SocialNorm(AbstractConcept):
    """
    ``narr:SocialNorm`` — a deontic rule or convention of the story world's
    social order.

    Social norms constrain or motivate Events (via ``narr:governedBy``) and
    are distinct from Themes in being prescriptive rather than interpretive.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "entailment_tail_male",
                "canonical_name": "Entailment in Tail-Male",
                "concept_type": "SocialNorm",
                "description": "The legal convention by which the Bennet estate is entailed away from female heirs to Mr. Collins.",
                "governs_events": ["ev_collins_arrives_longbourn"],
                "confidence": 0.99,
                "mentioned_in": ["ch_07", "ch_13"],
            }
        }
    )

    concept_type: Literal[AbstractConceptType.SOCIAL_NORM] = Field(
        default=AbstractConceptType.SOCIAL_NORM,
        description="Fixed discriminant value: 'SocialNorm'.",
    )

    governs_events: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Event instances governed by this norm (inverse of "
            "narr:governedBy). A ConflictEvent may be triggered by violation "
            "of this norm; a SocialEvent may perform it. "
            "Example: ['ev_netherfield_ball', 'ev_lydia_elopement']."
        ),
    )


# ══════════════════════════════════════════════════════════════════════════════
# Discriminated unions — used in API response schemas
# ══════════════════════════════════════════════════════════════════════════════

AnyCharacter = Annotated[
    Protagonist | Antagonist | SupportingCharacter,
    Field(discriminator="character_type"),
]

AnyLocation = Annotated[
    DwellingPlace | PublicVenue | Region,
    Field(discriminator="location_type"),
]

AnyPhysicalObject = Annotated[
    Letter | Vehicle | PersonalEffect,
    Field(discriminator="object_type"),
]

AnyAbstractConcept = Annotated[
    Theme | Emotion | SocialNorm,
    Field(discriminator="concept_type"),
]
