"""
TemporalAnchor Pydantic models.

Maps the ``narr:TemporalAnchor`` class hierarchy to Pydantic v2 models.
TemporalAnchors provide time references for Event instances without forcing
conversion of vague narrative time expressions to calendar dates.

Hierarchy:

  TemporalAnchorBase  (abstract)
    ├─ AbsoluteTime      — a specific calendar date  (narr:dateValue / xsd:date)
    ├─ RelativeTime      — expressed relative to another event
    └─ NarrativePosition — Freytag's pyramid phase

Events are linked to TemporalAnchors via
``EventBase.temporal_anchor_id → TemporalAnchor.id``.

Selection rule: AbsoluteTime > RelativeTime > NarrativePosition
(use the most specific anchor type the text supports).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, model_validator

from app.models.base import OntologyBase
from app.models.enums import NarrativePhase


class TemporalAnchorBase(OntologyBase):
    """
    Abstract base for all ``narr:TemporalAnchor`` subclasses.

    The ``anchor_type`` field is the Pydantic discriminant.
    """

    anchor_type: str = Field(
        ...,
        description=(
            "The OWL subclass of narr:TemporalAnchor. Discriminant for the "
            "union type. One of: 'AbsoluteTime', 'RelativeTime', "
            "'NarrativePosition'."
        ),
    )

    novel_id: str = Field(
        ...,
        description=(
            "ID of the novel this anchor belongs to, for store scoping. "
            "Example: 'pride_and_prejudice'."
        ),
    )


class AbsoluteTime(TemporalAnchorBase):
    """
    ``narr:AbsoluteTime`` — a temporal anchor expressed as a specific calendar
    date.

    Use only when the novel provides a concrete date reference ('26th October',
    '1813').  Partial dates (year-only, month+year) are acceptable; store in
    the most specific field available.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ta_tuesday_26_october",
                "novel_id": "pride_and_prejudice",
                "anchor_type": "AbsoluteTime",
                "date_value": "1813-10-26",
                "date_time_value": None,
                "year_value": None,
                "year_month_value": None,
                "label": "Tuesday, 26 October 1813",
            }
        }
    )

    anchor_type: Literal["AbsoluteTime"] = Field(
        default="AbsoluteTime",
        description="Fixed discriminant value: 'AbsoluteTime'.",
    )

    # narr:dateValue (xsd:date)
    date_value: date | None = Field(
        default=None,
        description=(
            "A specific calendar date. Maps to narr:dateValue (xsd:date). "
            "Use when the novel names day, month, and year. "
            "Example: date(1813, 10, 26)."
        ),
    )

    # narr:dateTimeValue (xsd:dateTime) — for time-of-day precision
    date_time_value: datetime | None = Field(
        default=None,
        description=(
            "A specific date-time when time of day is known. Maps to "
            "narr:dateTimeValue (xsd:dateTime). Rarely available in prose "
            "fiction; use date_value in most cases."
        ),
    )

    # Partial date variants (stored as strings to avoid xsd:gYear complexity)
    year_value: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Year only, when that is all the text provides. Corresponds to "
            "xsd:gYear in the RDF store. Example: 1813."
        ),
    )

    year_month_value: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}$",
        description=(
            "Year and month in YYYY-MM format, when day is unknown. "
            "Corresponds to xsd:gYearMonth. Example: '1813-10'."
        ),
    )

    # Human-readable label for UI display
    label: str | None = Field(
        default=None,
        description=(
            "Human-readable label derived from the verbatim text reference. "
            "Displayed in the temporal anchor tooltip. "
            "Example: 'Tuesday, 26 October 1813'."
        ),
    )

    @model_validator(mode="after")
    def at_least_one_date_field(self) -> "AbsoluteTime":
        """At least one date field must be populated."""
        if all(
            v is None
            for v in (
                self.date_value,
                self.date_time_value,
                self.year_value,
                self.year_month_value,
            )
        ):
            raise ValueError(
                "AbsoluteTime requires at least one of: date_value, "
                "date_time_value, year_value, year_month_value."
            )
        return self


class RelativeTime(TemporalAnchorBase):
    """
    ``narr:RelativeTime`` — a temporal anchor expressed relative to another
    event or narrative baseline.

    Preserves the verbatim expression from the text so that human reviewers
    can verify the extraction.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ta_morning_after_ball",
                "novel_id": "pride_and_prejudice",
                "anchor_type": "RelativeTime",
                "relative_expression": "the morning after the ball",
                "relative_to_event_id": "ev_netherfield_ball",
                "approximate_offset_days": 1,
            }
        }
    )

    anchor_type: Literal["RelativeTime"] = Field(
        default="RelativeTime",
        description="Fixed discriminant value: 'RelativeTime'.",
    )

    # narr:relativeExpression (owl:FunctionalProperty)
    relative_expression: str = Field(
        ...,
        min_length=1,
        description=(
            "The verbatim temporal expression from the text. Maps to "
            "narr:relativeExpression (owl:FunctionalProperty, xsd:string). "
            "Preserving the original phrasing enables human review. "
            "Example: 'the morning after the ball'."
        ),
    )

    # narr:relativeToEvent (→ Event ID)
    relative_to_event_id: str | None = Field(
        default=None,
        description=(
            "ID of the reference Event to which this expression is relative. "
            "Maps to narr:relativeToEvent. Omit if relative to the narrative "
            "baseline (e.g. 'three years before the story begins'). "
            "Example: 'ev_netherfield_ball'."
        ),
    )

    # Approximate offset in days (not in ontology; stored as attribute)
    approximate_offset_days: int | None = Field(
        default=None,
        description=(
            "LLM-estimated offset in days from the reference event or baseline. "
            "Not a formal OWL property; stored as a typed attribute for temporal "
            "ordering heuristics. Positive = after, negative = before. "
            "Example: 1 for 'the morning after the ball'."
        ),
    )


class NarrativePosition(TemporalAnchorBase):
    """
    ``narr:NarrativePosition`` — a temporal anchor defined by macro-structural
    narrative phase (Freytag's pyramid).

    Used when neither absolute nor relative clock time can be extracted but
    the event's position in the arc is meaningful.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ta_climax_darcy_proposal_1",
                "novel_id": "pride_and_prejudice",
                "anchor_type": "NarrativePosition",
                "narrative_phase": "rising_action",
                "phase_description": (
                    "The midpoint crisis: the first proposal and rejection. "
                    "Marks the peak of misunderstanding between the protagonists."
                ),
            }
        }
    )

    anchor_type: Literal["NarrativePosition"] = Field(
        default="NarrativePosition",
        description="Fixed discriminant value: 'NarrativePosition'.",
    )

    # narr:narrativePhase (owl:FunctionalProperty, xsd:pattern constrained)
    narrative_phase: NarrativePhase = Field(
        ...,
        description=(
            "The Freytag's pyramid stage for this event. Maps to "
            "narr:narrativePhase (owl:FunctionalProperty). One of: "
            "'exposition', 'rising_action', 'climax', 'falling_action', "
            "'resolution'. Example: 'rising_action'."
        ),
    )

    # Free-text justification for the phase assignment
    phase_description: str | None = Field(
        default=None,
        description=(
            "Optional prose note explaining why this event was assigned to "
            "this narrative phase. Not a formal OWL property; stored as an "
            "attribute for curator review. "
            "Example: 'The midpoint crisis: the first proposal and rejection.'."
        ),
    )


# ── Discriminated union ───────────────────────────────────────────────────────

AnyTemporalAnchor = Annotated[
    AbsoluteTime | RelativeTime | NarrativePosition,
    Field(discriminator="anchor_type"),
]
