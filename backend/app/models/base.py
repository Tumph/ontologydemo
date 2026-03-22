"""
Abstract base models.

Defines the two abstract superclasses — ``NarrativeEntityBase`` and
``OntologyBase`` — whose fields are shared across all domain models.

``NarrativeEntityBase`` mirrors ``narr:NarrativeEntity`` from the ontology:
every field declared on that OWL class as a datatype or object property
appears here, so concrete subclasses (Character, Location, …) inherit them
without repetition.

``OntologyBase`` adds the ``uri`` field and the ``id`` slug that are
not ontology axioms per se but are required by every layer of the system
(RDF store, API, graph renderer).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field
from pydantic import field_validator


class OntologyBase(BaseModel):
    """
    Root base for all models that correspond to an RDF individual.

    Provides ``id`` (the URI local-name slug used throughout the system as a
    stable, human-readable identifier) and ``uri`` (the fully qualified RDF URI
    minted by the graph builder).
    """

    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
        validate_assignment=True,
    )

    id: str = Field(
        ...,
        pattern=r"^[a-z0-9][a-z0-9_-]*$",
        description=(
            "Stable, URL-safe slug for this individual. Derived by the graph "
            "builder from canonical_name using slugify(). Used as the node id "
            "in GraphData and as the local name component of the RDF URI. "
            "Pattern: lowercase alphanumeric + hyphens/underscores, no leading "
            "punctuation. Example: 'elizabeth_bennet'."
        ),
    )

    uri: str | None = Field(
        default=None,
        description=(
            "Fully qualified RDF URI for this individual in the knowledge graph, "
            "e.g. 'http://narrativegraph.org/novels/pride_and_prejudice/entities/"
            "elizabeth_bennet'. Populated by the graph builder after the individual "
            "has been asserted into the RDF store. None during extraction before "
            "graph construction."
        ),
    )


class NarrativeEntityBase(OntologyBase):
    """
    Abstract base for all ``narr:NarrativeEntity`` subclasses.

    Every field here maps 1-to-1 with a property declared on or inherited by
    ``narr:NarrativeEntity`` in the ontology.  Concrete subclasses (Character,
    Location, PhysicalObject, AbstractConcept) inherit these fields and add
    their own subclass-specific ones.
    """

    # narr:canonicalName  (owl:FunctionalProperty — exactly one per individual)
    canonical_name: str = Field(
        ...,
        min_length=1,
        description=(
            "The single authoritative display name for this entity, chosen by "
            "the extraction normaliser as the most complete, unambiguous form. "
            "Maps to narr:canonicalName (owl:FunctionalProperty). "
            "Example: 'Elizabeth Bennet' rather than 'Lizzy' or 'Miss Bennet'."
        ),
    )

    # narr:alias  (multiple allowed — one triple per alias)
    aliases: list[str] = Field(
        default_factory=list,
        description=(
            "Alternative names, honorifics, or epithets by which this entity is "
            "referred to in the text. Maps to narr:alias (multiple triples). "
            "Used by the extraction normaliser for entity deduplication and "
            "displayed as chips in the detail panel. "
            "Example: ['Lizzy', 'Miss Bennet', 'my dear Lizzy']."
        ),
    )

    # narr:description  (xsd:string)
    description: str | None = Field(
        default=None,
        description=(
            "One-to-two sentence neutral description synthesised by the LLM "
            "extractor. Displayed in the node detail panel. Maps to "
            "narr:description. Should summarise the entity's role without "
            "interpretation. Example: 'The second Bennet daughter, known for "
            "her wit and powers of observation.'."
        ),
    )

    # narr:confidence  (xsd:decimal [0.0, 1.0])
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description=(
            "Extraction certainty score in [0.0, 1.0]. A property of the "
            "extraction pipeline, not the fictional world. Values below 0.5 "
            "are tentative; the UI renders low-confidence nodes with reduced "
            "opacity. Maps to narr:confidence. "
            "Example: 0.97 for a named character with dialogue."
        ),
    )

    # narr:mentionedIn  (→ TextualUnit IDs)
    mentioned_in: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of TextualUnit instances (Chapter, Paragraph, or Passage) "
            "where this entity is named or described. Maps to narr:mentionedIn "
            "(multiple triples). Used by the frontend 'show passage' feature "
            "to jump from a graph node to the source text. "
            "Example: ['ch_01', 'ch_03', 'passage_0042']."
        ),
    )

    # narr:chapterFirstAppearance  (xsd:integer on narr:NarrativeEntity)
    first_appearance_chapter: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Chapter number in which this entity is first mentioned. Derived "
            "from narr:chapterFirstAppearance (xsd:integer). Used to sort "
            "entities in the timeline and to bucket them by introduction order. "
            "Example: 1 for Elizabeth Bennet."
        ),
    )

    @field_validator("aliases")
    @classmethod
    def aliases_no_duplicates(cls, v: list[str]) -> list[str]:
        """Deduplicate aliases while preserving insertion order."""
        seen: set[str] = set()
        result: list[str] = []
        for alias in v:
            if alias not in seen:
                seen.add(alias)
                result.append(alias)
        return result
