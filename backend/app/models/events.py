"""
Event Pydantic models.

Maps every concrete leaf class in the ``narr:Event`` branch of the OWL
ontology to a Pydantic v2 model.  The hierarchy:

  EventBase  (abstract intermediate, defined here)
    ├─ DialogueEvent
    ├─ ActionEvent
    ├─ InternalEvent
    ├─ SocialEvent  (intermediate for Ball/Dinner/Visit/Wedding)
    │    ├─ Ball
    │    ├─ Dinner
    │    ├─ Visit
    │    └─ Wedding
    ├─ TravelEvent
    ├─ ConflictEvent
    └─ RevelationEvent

OWL restriction enforced here: ``participants`` must contain at least one
entry (maps to ``narr:Event ⊑ ≥1 narr:hasEventParticipant``).

Discriminated union ``AnyEvent`` at the bottom is used in ``NovelData`` and
API response schemas.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, field_validator, model_validator

from app.models.base import OntologyBase
from app.models.enums import EventType, NarrativePhase, SentimentValue


# ══════════════════════════════════════════════════════════════════════════════
# Abstract EventBase — mirrors narr:Event datatype / object properties
# ══════════════════════════════════════════════════════════════════════════════

class EventBase(OntologyBase):
    """
    Abstract base for all ``narr:Event`` subclasses.

    Carries every field declared on ``narr:Event`` in the ontology.  The
    ``event_type`` field is the Pydantic discriminant; leaf subclasses fix it
    to a ``Literal`` value.

    OWL restriction enforced:
      ``participants`` must have at least one entry
      (maps to ``narr:Event ⊑ ≥1 narr:hasEventParticipant``).
    """

    # --- core identity / typing ---

    event_type: EventType = Field(
        ...,
        description=(
            "The OWL subclass of narr:Event that classifies this event. Maps to "
            "the rdf:type assertion in the RDF graph. Determines which subclass-"
            "specific fields are valid and how the event is rendered in the UI. "
            "Example: 'RevelationEvent'."
        ),
    )

    # narr:description
    description: str = Field(
        ...,
        min_length=1,
        description=(
            "One-to-three sentence neutral description of what happens in this "
            "event. Synthesised by the LLM extractor. Displayed in the node "
            "detail panel. Maps to narr:description. "
            "Example: 'Darcy proposes to Elizabeth at Hunsford, and is firmly rejected.'."
        ),
    )

    # narr:excerptText
    excerpt_text: str | None = Field(
        default=None,
        description=(
            "A short verbatim quotation from the novel that most directly "
            "evidences this event. Maps to narr:excerptText. Displayed as a "
            "blockquote in the detail panel. "
            "Example: '\"In vain have I struggled. It will not do.\"'."
        ),
    )

    # --- participation: narr:hasEventParticipant (min 1) ---

    participants: list[str] = Field(
        ...,
        min_length=1,
        description=(
            "IDs (slugs) of every Character who takes part in this event, in "
            "any role. Maps to narr:hasEventParticipant. The OWL restriction "
            "requires at least one entry. Order is not significant; the "
            "initiator is identified separately in 'initiator'. "
            "Example: ['fitzwilliam_darcy', 'elizabeth_bennet']."
        ),
    )

    # narr:initiates — the agent Character (subproperty of hasEventParticipant)
    initiator: str | None = Field(
        default=None,
        description=(
            "ID of the Character who performs, triggers, or is primarily "
            "responsible for this event. Maps to narr:initiates (subproperty "
            "of narr:hasEventParticipant). Must appear in participants. "
            "Example: 'fitzwilliam_darcy' for the proposal event."
        ),
    )

    # --- spatial grounding: narr:occursAt ---

    location: str | None = Field(
        default=None,
        description=(
            "ID of the Location where this event takes place. Maps to "
            "narr:occursAt. May be None for InternalEvents (mental events "
            "with no spatial anchor). TravelEvents use departure_location and "
            "arrival_location instead. Example: 'hunsford_parsonage'."
        ),
    )

    # --- dual-axis temporal ordering ---

    story_time_order: int = Field(
        ...,
        ge=0,
        description=(
            "Integer position in the fictional world's chronological sequence "
            "(fabula order). Lower values are earlier in story time. Gaps are "
            "intentional — they leave room for later insertions. Maps to "
            "narr:storyTimeOrder (owl:FunctionalProperty). "
            "Example: 42 for the Netherfield Ball."
        ),
    )

    discourse_order: int = Field(
        ...,
        ge=0,
        description=(
            "Integer position in the text as narrated (sjuzhet order). "
            "Determined by the event's first mention offset in the source text. "
            "Comparing story_time_order and discourse_order reveals analepsis "
            "and prolepsis. Maps to narr:discourseOrder (owl:FunctionalProperty). "
            "Example: 55 if the Netherfield Ball is narrated after some "
            "post-ball reflection."
        ),
    )

    # narr:chapterFirstAppearance used as convenience field
    chapter: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Chapter number in which this event occurs (or is first narrated). "
            "Derived from the narr:occursWithin → narr:Chapter provenance chain. "
            "Used as the primary grouping axis in the Timeline visualisation. "
            "Example: 18 for the Netherfield Ball."
        ),
    )

    # --- causal / temporal structure ---

    # narr:causes (→ Event IDs) — intentionally NOT transitive in the ontology
    causes: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Event instances that this event directly causes. Maps to "
            "narr:causes (NOT transitive — every link must be explicit). "
            "Example: ['ev_bingley_leaves_netherfield'] caused by the Netherfield Ball."
        ),
    )

    caused_by: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Event instances that directly caused this event. Represents "
            "the inverse direction of narr:causes; populated by the graph builder "
            "from the outgoing causes lists of other events. "
            "Example: ['ev_wickham_introduction'] caused the ConflictEvent with Darcy."
        ),
    )

    # narr:precedes (→ Event IDs, transitive)
    precedes_events: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Event instances that follow this one in story time. Maps to "
            "narr:precedes (transitive, irreflexive, asymmetric). The graph "
            "builder infers the full transitive closure; this list holds only "
            "direct (single-hop) successors to avoid data explosion. "
            "Example: ['ev_jane_bennet_ill_at_netherfield']."
        ),
    )

    # narr:subEventOf (→ parent Event ID)
    sub_event_of: str | None = Field(
        default=None,
        description=(
            "ID of the parent compound Event of which this is a constituent part. "
            "Maps to narr:subEventOf (transitive). Example: a DialogueEvent "
            "that is sub_event_of a Ball instance. Used for hierarchical event "
            "browsing and storyTimeOrder bucketing."
        ),
    )

    sub_events: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Event instances that are direct sub-events of this one "
            "(inverse of narr:subEventOf, direct hops only). Example: a Ball "
            "instance might list its constituent dance events and dialogue scenes."
        ),
    )

    # --- semantic / thematic ---

    # narr:embodies (→ Theme IDs)
    themes: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Theme instances that this event embodies. Maps to "
            "narr:embodies. An event may embody multiple themes. Used for "
            "thematic clustering in graph visualisation. "
            "Example: ['pride', 'class', 'marriage_as_social_contract']."
        ),
    )

    # narr:hasEmotionalValence (→ Emotion IDs)
    emotions: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Emotion instances that characterise the affective tone of "
            "this event. Maps to narr:hasEmotionalValence. Multiple values "
            "allowed for emotionally complex scenes. "
            "Example: ['humiliation', 'anger'] for a rejection ConflictEvent."
        ),
    )

    # narr:sentiment (xsd:pattern constrained)
    sentiment: SentimentValue = Field(
        default=SentimentValue.NEUTRAL,
        description=(
            "Overall sentiment polarity of this event. Maps to narr:sentiment "
            "(xsd:pattern 'positive|negative|neutral|mixed'). Used for "
            "aggregate arc colouring: warm tones for positive, cool for negative. "
            "Example: 'negative' for a proposal rejection."
        ),
    )

    # narr:importanceScore ([0.0, 1.0])
    importance_score: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description=(
            "Decimal in [0.0, 1.0] encoding how pivotal this event is to the "
            "overall plot. Scored by the LLM based on causal centrality, "
            "participant count, and thematic salience. Maps to "
            "narr:importanceScore. Used to scale node size in visualisation. "
            "1.0 = the climax or most critical event. "
            "Example: 0.9 for a first proposal scene."
        ),
    )

    # narr:confidence ([0.0, 1.0])
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description=(
            "Extraction certainty in [0.0, 1.0]. Maps to narr:confidence. "
            "A property of the pipeline, not the story world. Values below 0.5 "
            "render the node semi-transparent in the UI. "
            "Example: 0.88 for an event inferred from contextual clues."
        ),
    )

    # narr:governedBy (→ SocialNorm IDs)
    governed_by: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of SocialNorm instances that constrain or motivate this event. "
            "Maps to narr:governedBy. Enables queries about norm violations. "
            "Example: ['propriety_of_unchaperoned_visit'] governing a Visit event."
        ),
    )

    # narr:occursWithin (→ TextualUnit IDs)
    occurs_within: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of TextualUnit instances (Chapter, Paragraph, Passage) in "
            "which this event is narrated. Maps to narr:occursWithin. Used "
            "to link graph nodes back to source text. "
            "Example: ['ch_18', 'passage_0201']."
        ),
    )

    # narr:hasTemporalAnchor (→ TemporalAnchor ID)
    temporal_anchor_id: str | None = Field(
        default=None,
        description=(
            "ID of the TemporalAnchor (AbsoluteTime, RelativeTime, or "
            "NarrativePosition) that provides a time reference for this event. "
            "Maps to narr:hasTemporalAnchor. Example: 'ta_netherfield_ball_evening'."
        ),
    )

    @field_validator("initiator")
    @classmethod
    def initiator_must_be_participant(cls, v: str | None, info: object) -> str | None:
        """The initiator, if given, must appear in the participants list."""
        if v is None:
            return v
        # Access already-validated data via info.data (Pydantic v2 pattern)
        data = getattr(info, "data", {})
        participants = data.get("participants", [])
        if participants and v not in participants:
            raise ValueError(
                f"initiator '{v}' must be listed in participants {participants}"
            )
        return v


# ══════════════════════════════════════════════════════════════════════════════
# 2.1  DialogueEvent
# ══════════════════════════════════════════════════════════════════════════════

class DialogueEvent(EventBase):
    """
    ``narr:DialogueEvent`` — a conversation or exchange of speech between two
    or more characters.

    Requires at least two participants (a monologue addressed to nobody is
    not a DialogueEvent; use InternalEvent for that).
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ev_darcy_insults_elizabeth_at_ball",
                "event_type": "DialogueEvent",
                "description": (
                    "Darcy dismisses Elizabeth as 'tolerable, but not handsome enough',"
                    " overheard by Elizabeth herself."
                ),
                "excerpt_text": (
                    "'She is tolerable; but not handsome enough to tempt me.'"
                ),
                "participants": ["fitzwilliam_darcy", "charles_bingley"],
                "initiator": "fitzwilliam_darcy",
                "location": "meryton_assembly_rooms",
                "story_time_order": 10,
                "discourse_order": 10,
                "chapter": 3,
                "causes": ["ev_elizabeth_forms_prejudice_against_darcy"],
                "caused_by": [],
                "themes": ["pride", "class"],
                "emotions": ["contempt", "embarrassment"],
                "sentiment": "negative",
                "importance_score": 0.75,
                "confidence": 0.97,
            }
        }
    )

    event_type: Literal[EventType.DIALOGUE] = Field(
        default=EventType.DIALOGUE,
        description="Fixed discriminant value: 'DialogueEvent'.",
    )

    @field_validator("participants")
    @classmethod
    def requires_two_or_more_speakers(cls, v: list[str]) -> list[str]:
        """A conversation requires at least two parties."""
        if len(v) < 2:
            raise ValueError(
                "DialogueEvent requires at least 2 participants (a conversation "
                "is between two or more characters). "
                "Use InternalEvent for a character's solitary thoughts."
            )
        return v


# ══════════════════════════════════════════════════════════════════════════════
# 2.2  ActionEvent
# ══════════════════════════════════════════════════════════════════════════════

class ActionEvent(EventBase):
    """
    ``narr:ActionEvent`` — a physical action that changes the state of the
    story world.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ev_jane_bennet_letter_delivered",
                "event_type": "ActionEvent",
                "description": "A servant delivers Jane's letter from Netherfield to Longbourn.",
                "participants": ["jane_bennet"],
                "initiator": "jane_bennet",
                "location": "longbourn",
                "story_time_order": 55,
                "discourse_order": 55,
                "chapter": 7,
                "causes": ["ev_elizabeth_walks_to_netherfield"],
                "caused_by": ["ev_jane_falls_ill_at_netherfield"],
                "themes": ["friendship", "sisterhood"],
                "emotions": [],
                "sentiment": "neutral",
                "importance_score": 0.4,
                "confidence": 0.9,
            }
        }
    )

    event_type: Literal[EventType.ACTION] = Field(
        default=EventType.ACTION,
        description="Fixed discriminant value: 'ActionEvent'.",
    )


# ══════════════════════════════════════════════════════════════════════════════
# 2.3  InternalEvent
# ══════════════════════════════════════════════════════════════════════════════

class InternalEvent(EventBase):
    """
    ``narr:InternalEvent`` — a thought, realisation, or emotional shift
    rendered through narration or free indirect discourse.

    May have no ``location`` (mental events are not spatially anchored).
    Exactly one participant: the character whose mind is being rendered.
    The focaliser (the character through whose POV the event is narrated)
    is stored in ``focaliser``; for InternalEvents this is almost always
    the same as the single participant.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ev_elizabeth_re_evaluates_darcy_after_letter",
                "event_type": "InternalEvent",
                "description": (
                    "After reading Darcy's letter, Elizabeth realises her own "
                    "prejudice and the injustice of her earlier judgements."
                ),
                "excerpt_text": (
                    "'How despicably have I acted!' she cried."
                ),
                "participants": ["elizabeth_bennet"],
                "initiator": "elizabeth_bennet",
                "location": None,
                "story_time_order": 320,
                "discourse_order": 320,
                "chapter": 36,
                "causes": ["ev_elizabeth_begins_to_admire_darcy"],
                "caused_by": ["ev_elizabeth_reads_darcy_letter"],
                "themes": ["pride", "self_knowledge"],
                "emotions": ["shame", "astonishment"],
                "sentiment": "mixed",
                "importance_score": 0.95,
                "confidence": 0.92,
                "focaliser": "elizabeth_bennet",
            }
        }
    )

    event_type: Literal[EventType.INTERNAL] = Field(
        default=EventType.INTERNAL,
        description="Fixed discriminant value: 'InternalEvent'.",
    )

    # narr:perceives — the character whose POV renders this event
    focaliser: str | None = Field(
        default=None,
        description=(
            "ID of the Character whose subjective perspective renders this "
            "internal event (free indirect discourse, first-person, close "
            "third-person). Maps to narr:perceives (Character→Event). "
            "Usually identical to the single participant for InternalEvents. "
            "Example: 'elizabeth_bennet'."
        ),
    )


# ══════════════════════════════════════════════════════════════════════════════
# 2.4  SocialEvent (and its four leaf subclasses)
# ══════════════════════════════════════════════════════════════════════════════

class SocialEvent(EventBase):
    """
    ``narr:SocialEvent`` — a formally or socially structured gathering.

    Intermediate class; use Ball, Dinner, Visit, or Wedding when possible.
    ``event_type = 'SocialEvent'`` is valid when the specific subtype cannot
    be determined.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ev_netherfield_ball",
                "event_type": "Ball",
                "description": "The ball at Netherfield hosted by Mr. Bingley.",
                "participants": [
                    "charles_bingley", "jane_bennet", "fitzwilliam_darcy",
                    "elizabeth_bennet", "caroline_bingley", "mr_bennet",
                    "mrs_bennet", "lydia_bennet", "george_wickham",
                ],
                "initiator": "charles_bingley",
                "host": "charles_bingley",
                "location": "netherfield_park",
                "story_time_order": 80,
                "discourse_order": 80,
                "chapter": 18,
                "sub_events": [
                    "ev_darcy_elizabeth_dance",
                    "ev_collins_embarrasses_bennets",
                    "ev_wickham_not_present",
                ],
                "causes": ["ev_bingley_departs_netherfield"],
                "themes": ["class", "marriage_market", "social_performance"],
                "emotions": ["anticipation", "embarrassment", "disappointment"],
                "sentiment": "mixed",
                "importance_score": 0.8,
                "confidence": 0.99,
            }
        }
    )

    event_type: Literal[EventType.SOCIAL] = Field(
        default=EventType.SOCIAL,
        description=(
            "Discriminant for the generic SocialEvent (fallback when the specific "
            "subtype cannot be determined). Leaf subclasses (Ball, Dinner, Visit, "
            "Wedding) override this with their own Literal values."
        ),
    )

    # The character who hosts/organises the gathering
    host: str | None = Field(
        default=None,
        description=(
            "ID of the Character who hosts or organises this social gathering. "
            "Typically the same as initiator. For Visits, this is the Character "
            "being visited (the recipient), not the caller. "
            "Example: 'charles_bingley' for the Netherfield Ball."
        ),
    )


class Ball(SocialEvent):
    """``narr:Ball`` — a formal dance gathering."""

    event_type: Literal[EventType.BALL] = Field(
        default=EventType.BALL,
        description="Fixed discriminant value: 'Ball'.",
    )


class Dinner(SocialEvent):
    """``narr:Dinner`` — a shared meal or formal dinner party."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ev_dinner_at_rosings",
                "event_type": "Dinner",
                "description": "Formal dinner at Rosings Park, hosted by Lady Catherine de Bourgh.",
                "participants": ["lady_catherine_de_bourgh", "william_collins", "elizabeth_bennet", "fitzwilliam_darcy"],
                "initiator": "lady_catherine_de_bourgh",
                "host": "lady_catherine_de_bourgh",
                "location": "rosings_park",
                "story_time_order": 260,
                "discourse_order": 260,
                "chapter": 29,
                "themes": ["class", "social_performance"],
                "emotions": ["intimidation", "amusement"],
                "sentiment": "neutral",
                "importance_score": 0.4,
                "confidence": 0.95,
            }
        }
    )

    event_type: Literal[EventType.DINNER] = Field(
        default=EventType.DINNER,
        description="Fixed discriminant value: 'Dinner'.",
    )


class Visit(SocialEvent):
    """``narr:Visit`` — a social call to another character's dwelling."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ev_bingley_visits_longbourn",
                "event_type": "Visit",
                "description": "Mr. Bingley and Darcy pay a formal visit to the Bennet family at Longbourn.",
                "participants": ["charles_bingley", "fitzwilliam_darcy", "jane_bennet", "elizabeth_bennet"],
                "initiator": "charles_bingley",
                "host": "mr_bennet",
                "location": "longbourn",
                "story_time_order": 70,
                "discourse_order": 70,
                "chapter": 12,
                "themes": ["social_performance", "marriage_market"],
                "emotions": ["anticipation"],
                "sentiment": "positive",
                "importance_score": 0.5,
                "confidence": 0.9,
            }
        }
    )

    event_type: Literal[EventType.VISIT] = Field(
        default=EventType.VISIT,
        description="Fixed discriminant value: 'Visit'.",
    )


class Wedding(SocialEvent):
    """
    ``narr:Wedding`` — a marriage ceremony.

    The startEvent for the resulting RomanticRelationship (status='married')
    should reference this event's ID.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ev_darcy_elizabeth_wedding",
                "event_type": "Wedding",
                "description": "The marriage ceremony of Fitzwilliam Darcy and Elizabeth Bennet.",
                "participants": ["fitzwilliam_darcy", "elizabeth_bennet"],
                "initiator": "fitzwilliam_darcy",
                "host": None,
                "location": "longbourn_church",
                "story_time_order": 580,
                "discourse_order": 580,
                "chapter": 61,
                "causes": [],
                "themes": ["marriage", "love", "class"],
                "emotions": ["joy"],
                "sentiment": "positive",
                "importance_score": 0.9,
                "confidence": 0.99,
            }
        }
    )

    event_type: Literal[EventType.WEDDING] = Field(
        default=EventType.WEDDING,
        description="Fixed discriminant value: 'Wedding'.",
    )


# ══════════════════════════════════════════════════════════════════════════════
# 2.5  TravelEvent
# ══════════════════════════════════════════════════════════════════════════════

class TravelEvent(EventBase):
    """
    ``narr:TravelEvent`` — movement of characters between locations.

    Uses ``departure_location`` and ``arrival_location`` (subproperties of
    ``narr:occursAt``) instead of the generic ``location`` field, which is
    inherited but should remain None for TravelEvents.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ev_elizabeth_travels_to_hunsford",
                "event_type": "TravelEvent",
                "description": "Elizabeth travels with Sir William and Maria Lucas to Hunsford.",
                "participants": ["elizabeth_bennet", "sir_william_lucas", "maria_lucas"],
                "initiator": "elizabeth_bennet",
                "location": None,
                "departure_location": "longbourn",
                "arrival_location": "hunsford_parsonage",
                "vehicle": "lucas_carriage",
                "story_time_order": 250,
                "discourse_order": 250,
                "chapter": 27,
                "causes": ["ev_elizabeth_visits_collins_at_hunsford"],
                "caused_by": [],
                "themes": [],
                "emotions": ["anticipation"],
                "sentiment": "neutral",
                "importance_score": 0.3,
                "confidence": 0.95,
            }
        }
    )

    event_type: Literal[EventType.TRAVEL] = Field(
        default=EventType.TRAVEL,
        description="Fixed discriminant value: 'TravelEvent'.",
    )

    # narr:departureLocation (subproperty of narr:occursAt)
    departure_location: str | None = Field(
        default=None,
        description=(
            "ID of the Location from which characters depart. Maps to "
            "narr:departureLocation (subproperty of narr:occursAt). "
            "Example: 'longbourn'."
        ),
    )

    # narr:arrivalLocation (subproperty of narr:occursAt)
    arrival_location: str | None = Field(
        default=None,
        description=(
            "ID of the Location at which characters arrive. Maps to "
            "narr:arrivalLocation (subproperty of narr:occursAt). "
            "Example: 'hunsford_parsonage'."
        ),
    )

    # narr:usesVehicle (→ Vehicle ID)
    vehicle: str | None = Field(
        default=None,
        description=(
            "ID of the Vehicle used for travel. Maps to narr:usesVehicle. "
            "Significant when the vehicle's presence or absence shapes the "
            "narrative (elopements, forced proximity). "
            "Example: 'lucas_carriage'."
        ),
    )

    @model_validator(mode="after")
    def at_least_one_location_end(self) -> "TravelEvent":
        """A TravelEvent must have at least a departure or arrival location."""
        if self.departure_location is None and self.arrival_location is None:
            raise ValueError(
                "TravelEvent must have at least one of departure_location or "
                "arrival_location. Both are None."
            )
        return self


# ══════════════════════════════════════════════════════════════════════════════
# 2.6  ConflictEvent
# ══════════════════════════════════════════════════════════════════════════════

class ConflictEvent(EventBase):
    """
    ``narr:ConflictEvent`` — an event structured around opposition, disagreement,
    or rejection between characters.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ev_darcy_proposal_1",
                "event_type": "ConflictEvent",
                "description": (
                    "Darcy proposes to Elizabeth at Hunsford, citing his superior "
                    "social position. Elizabeth firmly rejects him, citing Bingley "
                    "and Wickham."
                ),
                "excerpt_text": (
                    "'In vain have I struggled. It will not do. My feelings will "
                    "not be repressed.'"
                ),
                "participants": ["fitzwilliam_darcy", "elizabeth_bennet"],
                "initiator": "fitzwilliam_darcy",
                "location": "hunsford_parsonage",
                "story_time_order": 290,
                "discourse_order": 290,
                "chapter": 34,
                "causes": ["ev_darcy_writes_letter", "ev_darcy_elizabeth_conflict_aftermath"],
                "caused_by": ["ev_darcy_visits_hunsford_repeatedly"],
                "themes": ["pride", "class", "marriage_as_social_contract"],
                "emotions": ["humiliation", "anger", "astonishment"],
                "sentiment": "negative",
                "importance_score": 0.95,
                "confidence": 0.99,
            }
        }
    )

    event_type: Literal[EventType.CONFLICT] = Field(
        default=EventType.CONFLICT,
        description="Fixed discriminant value: 'ConflictEvent'.",
    )


# ══════════════════════════════════════════════════════════════════════════════
# 2.7  RevelationEvent
# ══════════════════════════════════════════════════════════════════════════════

class RevelationEvent(EventBase):
    """
    ``narr:RevelationEvent`` — an event in which concealed information becomes
    known to one or more characters.

    The highest-priority event type for extraction.  Almost always triggers
    an InternalEvent (the realisation that follows) and a Relationship
    evolution (evolvesFrom chain on the successor Relationship instance).
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ev_elizabeth_reads_darcy_letter",
                "event_type": "RevelationEvent",
                "description": (
                    "Elizabeth reads Darcy's letter at Hunsford, learning the "
                    "truth about Wickham and the Bingley-Jane separation."
                ),
                "excerpt_text": (
                    "She read, with an eagerness which hardly left her power of "
                    "comprehension, and from impatience of knowing what the next "
                    "sentence might bring, was incapable of attending to the sense "
                    "of the one before her eyes."
                ),
                "participants": ["elizabeth_bennet"],
                "initiator": "elizabeth_bennet",
                "location": None,
                "story_time_order": 310,
                "discourse_order": 310,
                "chapter": 35,
                "causes": ["ev_elizabeth_re_evaluates_darcy_after_letter"],
                "caused_by": ["ev_darcy_proposal_1"],
                "themes": ["pride", "self_knowledge", "deception"],
                "emotions": ["astonishment", "shame", "distress"],
                "sentiment": "negative",
                "importance_score": 0.98,
                "confidence": 0.99,
                "revealed_content_summary": (
                    "Wickham's true character and his attempt on Georgiana; "
                    "Darcy's role in separating Bingley from Jane."
                ),
            }
        }
    )

    event_type: Literal[EventType.REVELATION] = Field(
        default=EventType.REVELATION,
        description="Fixed discriminant value: 'RevelationEvent'.",
    )

    # Not an OWL property — stored as a structured attribute for the detail panel
    revealed_content_summary: str | None = Field(
        default=None,
        description=(
            "Brief summary of the information revealed. Not a formal OWL "
            "property; stored as an attribute. Displayed in the detail panel "
            "under 'What was revealed'. "
            "Example: 'Wickham's prior attempt to elope with Georgiana Darcy.'."
        ),
    )


# ══════════════════════════════════════════════════════════════════════════════
# Discriminated union — used in NovelData and API schemas
# ══════════════════════════════════════════════════════════════════════════════

AnyEvent = Annotated[
    DialogueEvent
    | ActionEvent
    | InternalEvent
    | Ball
    | Dinner
    | Visit
    | Wedding
    | SocialEvent
    | TravelEvent
    | ConflictEvent
    | RevelationEvent,
    Field(discriminator="event_type"),
]
