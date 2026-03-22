"""
Ontology-derived enumeration types.

Every StrEnum here maps 1-to-1 with an OWL class hierarchy or a constrained
datatype property in ``ontology/narrative.ttl`` (namespace
``http://narrativegraph.org/ontology#``).  The string values are the local
names of the OWL individuals or the ``xsd:pattern`` tokens defined in the
ontology, making round-tripping to/from RDF trivial.

Import convention: import directly from this module, not from the parent
package, so that enum types can be used without triggering circular imports
between sibling model modules.
"""

from enum import StrEnum


# ── NarrativeEntity subclass discriminators ───────────────────────────────────

class CharacterType(StrEnum):
    """Maps to the three narr:Character leaf subclasses."""
    PROTAGONIST        = "Protagonist"
    ANTAGONIST         = "Antagonist"
    SUPPORTING         = "SupportingCharacter"


class LocationType(StrEnum):
    """Maps to the three narr:Location leaf subclasses."""
    DWELLING_PLACE     = "DwellingPlace"
    PUBLIC_VENUE       = "PublicVenue"
    REGION             = "Region"


class PhysicalObjectType(StrEnum):
    """Maps to the three narr:PhysicalObject leaf subclasses."""
    LETTER             = "Letter"
    VEHICLE            = "Vehicle"
    PERSONAL_EFFECT    = "PersonalEffect"


class AbstractConceptType(StrEnum):
    """Maps to the three narr:AbstractConcept leaf subclasses."""
    THEME              = "Theme"
    EMOTION            = "Emotion"
    SOCIAL_NORM        = "SocialNorm"


# ── Event type discriminator ──────────────────────────────────────────────────

class EventType(StrEnum):
    """
    Maps to all concrete narr:Event subclasses.

    The four SocialEvent leaf classes (Ball, Dinner, Visit, Wedding) are
    included so that a single ``event_type`` field carries full specificity.
    ``SocialEvent`` is kept as a valid value for the intermediate class when
    the extractor cannot determine a more specific type.
    """
    DIALOGUE           = "DialogueEvent"
    ACTION             = "ActionEvent"
    INTERNAL           = "InternalEvent"
    SOCIAL             = "SocialEvent"
    BALL               = "Ball"
    DINNER             = "Dinner"
    VISIT              = "Visit"
    WEDDING            = "Wedding"
    TRAVEL             = "TravelEvent"
    CONFLICT           = "ConflictEvent"
    REVELATION         = "RevelationEvent"


# ── Relationship type discriminator ──────────────────────────────────────────

class RelationshipType(StrEnum):
    """Maps to the six narr:Relationship leaf subclasses."""
    FAMILIAL           = "FamilialRelationship"
    ROMANTIC           = "RomanticRelationship"
    FRIENDSHIP         = "FriendshipRelationship"
    RIVALRY            = "RivalryRelationship"
    EMPLOYMENT         = "EmploymentRelationship"
    SOCIAL_ACQUAINTANCE = "SocialAcquaintance"


# ── Constrained datatype values ───────────────────────────────────────────────

class SentimentValue(StrEnum):
    """
    Maps to the ``xsd:pattern`` restriction on ``narr:sentiment``.

    Applied to Event instances.  Four values only — see RelationshipSentiment
    for the five-value variant used on Relationship instances.
    """
    POSITIVE           = "positive"
    NEGATIVE           = "negative"
    NEUTRAL            = "neutral"
    MIXED              = "mixed"


class RelationshipSentiment(StrEnum):
    """
    Maps to the ``xsd:pattern`` restriction on ``narr:relationshipSentiment``.

    Extends SentimentValue with ``ambivalent`` to capture the characteristic
    complexity of literary bonds (e.g. the Darcy-Elizabeth dynamic at its
    midpoint).
    """
    POSITIVE           = "positive"
    NEGATIVE           = "negative"
    NEUTRAL            = "neutral"
    MIXED              = "mixed"
    AMBIVALENT         = "ambivalent"


class RomanticStatus(StrEnum):
    """
    Maps to the allowed values of ``narr:relationshipStatus`` on
    ``narr:RomanticRelationship``.
    """
    INTERESTED         = "interested"
    COURTING           = "courting"
    ENGAGED            = "engaged"
    MARRIED            = "married"
    SEPARATED          = "separated"
    WIDOWED            = "widowed"


class NarrativePhase(StrEnum):
    """
    Maps to the ``xsd:pattern`` restriction on ``narr:narrativePhase`` for
    ``narr:NarrativePosition`` temporal anchors.

    Follows the five stages of Freytag's pyramid.
    """
    EXPOSITION         = "exposition"
    RISING_ACTION      = "rising_action"
    CLIMAX             = "climax"
    FALLING_ACTION     = "falling_action"
    RESOLUTION         = "resolution"


class OntologyNodeGroup(StrEnum):
    """
    Top-level grouping used to colour nodes in the graph visualisation.

    Maps to the five root classes of the ontology that carry distinct visual
    meaning.  Subclasses are folded into their parent group for colouring;
    the precise OWL class is stored in ``GraphNode.type``.
    """
    CHARACTER          = "Character"
    LOCATION           = "Location"
    PHYSICAL_OBJECT    = "PhysicalObject"
    ABSTRACT_CONCEPT   = "AbstractConcept"
    EVENT              = "Event"
    RELATIONSHIP       = "Relationship"


# ── Object property names (used as GraphEdge.type) ───────────────────────────

class ObjectPropertyName(StrEnum):
    """
    Maps to the 29 ``owl:ObjectProperty`` declarations in the ontology.

    Used as the discriminating value for ``GraphEdge.type`` so that the
    frontend can look up human-readable labels and rendering hints without
    hard-coding strings.
    """
    # Event participation
    HAS_EVENT_PARTICIPANT  = "hasEventParticipant"
    PARTICIPATES_IN        = "participatesIn"
    INITIATES              = "initiates"

    # Spatial
    OCCURS_AT              = "occursAt"
    DEPARTURE_LOCATION     = "departureLocation"
    ARRIVAL_LOCATION       = "arrivalLocation"
    CONTAINED_IN           = "containedIn"
    RESIDES_AT             = "residesAt"

    # Temporal ordering
    PRECEDES               = "precedes"
    FOLLOWS                = "follows"
    NARRATED_BEFORE        = "narratedBefore"

    # Causal
    CAUSES                 = "causes"

    # Event structure
    SUB_EVENT_OF           = "subEventOf"
    HAS_TEMPORAL_ANCHOR    = "hasTemporalAnchor"

    # Relationship
    HAS_PARTICIPANT        = "hasParticipant"
    IS_PARTICIPANT_IN      = "isParticipantIn"
    START_EVENT            = "startEvent"
    END_EVENT              = "endEvent"
    EVOLVES_FROM           = "evolvesFrom"

    # Semantic / thematic
    EMBODIES               = "embodies"
    HAS_EMOTIONAL_VALENCE  = "hasEmotionalValence"
    EXPERIENCES_EMOTION    = "experiencesEmotion"
    PERCEIVES              = "perceives"
    GOVERNED_BY            = "governedBy"

    # Provenance
    MENTIONED_IN           = "mentionedIn"
    OCCURS_WITHIN          = "occursWithin"
    CONTAINS_UNIT          = "containsUnit"
    PART_OF_UNIT           = "partOfUnit"
    USES_VEHICLE           = "usesVehicle"
