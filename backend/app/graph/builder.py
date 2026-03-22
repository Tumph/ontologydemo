"""
RDF graph builder for NarrativeGraph.

Translates extraction results into an OWL-compliant RDFLib graph by:
  - Loading narrative.ttl as the base graph
  - Minting stable URIs for every entity
  - Asserting rdf:type, datatype, and object property triples
  - Deferred cross-reference resolution (avoids dangling-reference issues)
  - Abstract concept node generation (Themes, Emotions, SocialNorms)
  - Graph validation and multi-format serialization
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS, XSD

from app.graph.ontology import NARRATIVE as NARR, load_ontology
from app.models.entities import AnyCharacter, AnyLocation
from app.models.events import AnyEvent
from app.models.relationships import AnyRelationship
from app.models.textual import Chapter
from app.models.enums import (
    AbstractConceptType,
    CharacterType,
    EventType,
    LocationType,
    RelationshipType,
)
from app.utils.text import slugify


# ── Novel entity base URI ─────────────────────────────────────────────────────

_NOVEL_BASE = "https://narrativegraph.ai/novels"


# ── OWL class maps ────────────────────────────────────────────────────────────

_CHAR_CLASS_MAP: dict[str, URIRef] = {
    CharacterType.PROTAGONIST: NARR.Protagonist,
    CharacterType.ANTAGONIST: NARR.Antagonist,
    CharacterType.SUPPORTING: NARR.SupportingCharacter,
}

_LOC_CLASS_MAP: dict[str, URIRef] = {
    LocationType.DWELLING_PLACE: NARR.DwellingPlace,
    LocationType.PUBLIC_VENUE: NARR.PublicVenue,
    LocationType.REGION: NARR.Region,
}

_EVENT_CLASS_MAP: dict[str, URIRef] = {
    EventType.DIALOGUE: NARR.DialogueEvent,
    EventType.ACTION: NARR.ActionEvent,
    EventType.INTERNAL: NARR.InternalEvent,
    EventType.SOCIAL: NARR.SocialEvent,
    EventType.BALL: NARR.Ball,
    EventType.DINNER: NARR.Dinner,
    EventType.VISIT: NARR.Visit,
    EventType.WEDDING: NARR.Wedding,
    EventType.TRAVEL: NARR.TravelEvent,
    EventType.CONFLICT: NARR.ConflictEvent,
    EventType.REVELATION: NARR.RevelationEvent,
}

_REL_CLASS_MAP: dict[str, URIRef] = {
    RelationshipType.FAMILIAL: NARR.FamilialRelationship,
    RelationshipType.ROMANTIC: NARR.RomanticRelationship,
    RelationshipType.FRIENDSHIP: NARR.FriendshipRelationship,
    RelationshipType.RIVALRY: NARR.RivalryRelationship,
    RelationshipType.EMPLOYMENT: NARR.EmploymentRelationship,
    RelationshipType.SOCIAL_ACQUAINTANCE: NARR.SocialAcquaintance,
}

_CONCEPT_CLASS_MAP: dict[str, URIRef] = {
    AbstractConceptType.THEME: NARR.Theme,
    AbstractConceptType.EMOTION: NARR.Emotion,
    AbstractConceptType.SOCIAL_NORM: NARR.SocialNorm,
}

_SERIALIZE_FORMAT_MAP: dict[str, str] = {
    "turtle": "turtle",
    "ttl": "turtle",
    "json-ld": "json-ld",
    "jsonld": "json-ld",
    "ntriples": "nt",
    "nt": "nt",
    "xml": "xml",
    "rdf/xml": "xml",
}


# ── Result dataclass ──────────────────────────────────────────────────────────

@dataclass
class GraphBuildResult:
    """Return value of :meth:`GraphBuilder.build`."""

    graph: Graph
    novel_graph_uri: str
    uri_map: dict[str, URIRef]
    total_triples: int
    warnings: list[str] = field(default_factory=list)


# ── URI minting ───────────────────────────────────────────────────────────────

def mint_uri(novel_id: str, segment: str, entity_id: str) -> URIRef:
    """
    Mint a stable URI for an entity within a novel.

    URI form: ``https://narrativegraph.ai/novels/{novel_id}/{segment}/{entity_id}``

    Parameters
    ----------
    novel_id:
        Novel slug (e.g. ``pride_and_prejudice``).
    segment:
        Path segment: ``characters``, ``locations``, ``events``,
        ``relationships``, ``chapters``, or ``concepts``.
    entity_id:
        Entity slug — must satisfy ``^[a-z0-9][a-z0-9_-]*$`` (validated
        by ``OntologyBase``).  A safety check via :func:`slugify` is applied
        and a URI is minted regardless (model validation is authoritative).
    """
    return URIRef(f"{_NOVEL_BASE}/{novel_id}/{segment}/{entity_id}")


# ── Graph builder ─────────────────────────────────────────────────────────────

class GraphBuilder:
    """
    Translates NarrativeGraph extraction results into an RDFLib graph.

    Usage::

        result = GraphBuilder(
            novel_id="pride_and_prejudice",
            characters=..., locations=..., events=...,
            relationships=..., chapters=...,
        ).build()

    The ontology (``narrative.ttl``) is loaded once (via the cached
    :func:`load_ontology`) and copied into the returned graph so every
    asserted triple is paired with the axioms that constrain it.
    """

    def __init__(
        self,
        novel_id: str,
        characters: list[AnyCharacter],
        locations: list[AnyLocation],
        events: list[AnyEvent],
        relationships: list[AnyRelationship],
        chapters: list[Chapter],
    ) -> None:
        self._novel_id = novel_id
        self._characters = characters
        self._locations = locations
        self._events = events
        self._relationships = relationships
        self._chapters = chapters

        # Lookup dicts by entity ID
        self._char_map: dict[str, Any] = {c.id: c for c in characters}
        self._loc_map: dict[str, Any] = {lc.id: lc for lc in locations}
        self._event_map: dict[str, Any] = {e.id: e for e in events}
        self._rel_map: dict[str, Any] = {r.id: r for r in relationships}
        self._chapter_map: dict[str, Chapter] = {ch.id: ch for ch in chapters}

        # URI registries — populated during build
        self._char_uris: dict[str, URIRef] = {}
        self._loc_uris: dict[str, URIRef] = {}
        self._event_uris: dict[str, URIRef] = {}
        self._rel_uris: dict[str, URIRef] = {}
        self._chapter_uris: dict[str, URIRef] = {}
        self._concept_uris: dict[str, URIRef] = {}

        # Dedup guard for abstract concept nodes
        self._asserted_concepts: set[str] = set()
        self._warnings: list[str] = []

    # ── Public entry point ────────────────────────────────────────────────────

    def build(self) -> GraphBuildResult:
        """
        Assert all entities into an RDFLib graph and return the result.

        Build order (each step registers URIs before deferred cross-references
        are resolved to avoid dangling-reference triples):

        1. Chapters      → register ``_chapter_uris``
        2. Locations     → register ``_loc_uris``, resolve ``containedIn``
        3. Characters    → register ``_char_uris``
        4. Events        → register ``_event_uris``, resolve all event links
        5. Relationships → register ``_rel_uris``, resolve all rel links
        6. Character provenance (``mentionedIn``, ``residesAt``)
        7. Location provenance (``mentionedIn``)
        """
        g = Graph()
        g += load_ontology()
        g.bind("narr", NARR)
        g.bind("xsd", XSD)
        g.bind("rdfs", RDFS)

        for chapter in self._chapters:
            self._assert_chapter(g, chapter)

        for location in self._locations:
            self._assert_location(g, location)
        self._resolve_containment(g)

        for character in self._characters:
            self._assert_character(g, character)

        for event in self._events:
            self._assert_event(g, event)
        self._resolve_event_links(g)

        for rel in self._relationships:
            self._assert_relationship(g, rel)
        self._resolve_rel_links(g)

        self._resolve_char_provenance(g)
        self._resolve_loc_mentions(g)

        uri_map: dict[str, URIRef] = {}
        uri_map.update(self._chapter_uris)
        uri_map.update(self._loc_uris)
        uri_map.update(self._char_uris)
        uri_map.update(self._event_uris)
        uri_map.update(self._rel_uris)
        uri_map.update(self._concept_uris)

        return GraphBuildResult(
            graph=g,
            novel_graph_uri=f"{_NOVEL_BASE}/{self._novel_id}",
            uri_map=uri_map,
            total_triples=len(g),
            warnings=list(self._warnings),
        )

    # ── Chapter ───────────────────────────────────────────────────────────────

    def _assert_chapter(self, g: Graph, chapter: Chapter) -> URIRef:
        uri = mint_uri(self._novel_id, "chapters", chapter.id)
        self._chapter_uris[chapter.id] = uri
        g.add((uri, RDF.type, NARR.Chapter))
        g.add((uri, RDFS.label, Literal(chapter.id, datatype=XSD.string)))
        g.add((uri, NARR.chapterNumber, Literal(chapter.chapter_number, datatype=XSD.integer)))
        if chapter.chapter_title:
            g.add((uri, NARR.chapterTitle, Literal(chapter.chapter_title, datatype=XSD.string)))
        return uri

    # ── Location ──────────────────────────────────────────────────────────────

    def _assert_location(self, g: Graph, location: Any) -> URIRef:
        uri = mint_uri(self._novel_id, "locations", location.id)
        self._loc_uris[location.id] = uri
        g.add((uri, RDF.type, NARR.Location))
        loc_class = _LOC_CLASS_MAP.get(location.location_type)
        if loc_class:
            g.add((uri, RDF.type, loc_class))
        g.add((uri, RDFS.label, Literal(location.canonical_name, datatype=XSD.string)))
        g.add((uri, NARR.canonicalName, Literal(location.canonical_name, datatype=XSD.string)))
        for alias in location.aliases:
            g.add((uri, NARR.alias, Literal(alias, datatype=XSD.string)))
        if location.description:
            g.add((uri, NARR.description, Literal(location.description, datatype=XSD.string)))
        g.add((uri, NARR.confidence, Literal(location.confidence, datatype=XSD.decimal)))
        if location.first_appearance_chapter is not None:
            g.add((uri, NARR.chapterFirstAppearance,
                   Literal(location.first_appearance_chapter, datatype=XSD.integer)))
        return uri

    def _resolve_containment(self, g: Graph) -> None:
        """Assert ``narr:containedIn`` after all location nodes are registered."""
        for location in self._locations:
            if not location.contained_in:
                continue
            subj = self._loc_uris.get(location.id)
            obj = self._loc_uris.get(location.contained_in)
            if subj and obj:
                g.add((subj, NARR.containedIn, obj))
            elif subj:
                self._warnings.append(
                    f"Location '{location.id}' containedIn unknown "
                    f"location '{location.contained_in}'"
                )

    # ── Character ─────────────────────────────────────────────────────────────

    def _assert_character(self, g: Graph, character: Any) -> URIRef:
        uri = mint_uri(self._novel_id, "characters", character.id)
        self._char_uris[character.id] = uri
        g.add((uri, RDF.type, NARR.Character))
        char_class = _CHAR_CLASS_MAP.get(character.character_type)
        if char_class:
            g.add((uri, RDF.type, char_class))
        g.add((uri, RDFS.label, Literal(character.canonical_name, datatype=XSD.string)))
        g.add((uri, NARR.canonicalName, Literal(character.canonical_name, datatype=XSD.string)))
        for alias in character.aliases:
            g.add((uri, NARR.alias, Literal(alias, datatype=XSD.string)))
        if character.description:
            g.add((uri, NARR.description, Literal(character.description, datatype=XSD.string)))
        g.add((uri, NARR.confidence, Literal(character.confidence, datatype=XSD.decimal)))
        if character.first_appearance_chapter is not None:
            g.add((uri, NARR.chapterFirstAppearance,
                   Literal(character.first_appearance_chapter, datatype=XSD.integer)))
        return uri

    # ── Event ─────────────────────────────────────────────────────────────────

    def _assert_event(self, g: Graph, event: Any) -> URIRef:
        uri = mint_uri(self._novel_id, "events", event.id)
        self._event_uris[event.id] = uri
        g.add((uri, RDF.type, NARR.Event))
        event_class = _EVENT_CLASS_MAP.get(event.event_type)
        if event_class:
            g.add((uri, RDF.type, event_class))
        g.add((uri, RDFS.label, Literal(event.id, datatype=XSD.string)))
        g.add((uri, NARR.description, Literal(event.description, datatype=XSD.string)))
        if event.excerpt_text:
            g.add((uri, NARR.excerptText, Literal(event.excerpt_text, datatype=XSD.string)))
        g.add((uri, NARR.storyTimeOrder, Literal(event.story_time_order, datatype=XSD.integer)))
        g.add((uri, NARR.discourseOrder, Literal(event.discourse_order, datatype=XSD.integer)))
        g.add((uri, NARR.sentiment, Literal(str(event.sentiment), datatype=XSD.string)))
        g.add((uri, NARR.importanceScore, Literal(event.importance_score, datatype=XSD.decimal)))
        g.add((uri, NARR.confidence, Literal(event.confidence, datatype=XSD.decimal)))
        # Abstract concept links asserted immediately (concept node minted on demand)
        for theme_id in event.themes:
            c_uri = self._ensure_concept(g, theme_id, AbstractConceptType.THEME)
            g.add((uri, NARR.embodies, c_uri))
        for emotion_id in event.emotions:
            c_uri = self._ensure_concept(g, emotion_id, AbstractConceptType.EMOTION)
            g.add((uri, NARR.hasEmotionalValence, c_uri))
        for norm_id in event.governed_by:
            c_uri = self._ensure_concept(g, norm_id, AbstractConceptType.SOCIAL_NORM)
            g.add((uri, NARR.governedBy, c_uri))
        return uri

    def _resolve_event_links(self, g: Graph) -> None:
        """Assert all cross-reference triples for events."""
        for event in self._events:
            ev_uri = self._event_uris.get(event.id)
            if ev_uri is None:
                continue

            # narr:hasEventParticipant + inverse narr:participatesIn
            for char_id in event.participants:
                c_uri = self._char_uris.get(char_id)
                if c_uri:
                    g.add((ev_uri, NARR.hasEventParticipant, c_uri))
                    g.add((c_uri, NARR.participatesIn, ev_uri))
                else:
                    self._warnings.append(
                        f"Event '{event.id}' has unknown participant '{char_id}'"
                    )

            # narr:initiates
            if event.initiator:
                c_uri = self._char_uris.get(event.initiator)
                if c_uri:
                    g.add((c_uri, NARR.initiates, ev_uri))
                else:
                    self._warnings.append(
                        f"Event '{event.id}' has unknown initiator '{event.initiator}'"
                    )

            # Spatial: TravelEvent uses departure/arrival; others use occursAt
            dep = getattr(event, "departure_location", None)
            arr = getattr(event, "arrival_location", None)
            if dep is not None or arr is not None:
                if dep:
                    l_uri = self._loc_uris.get(dep)
                    if l_uri:
                        g.add((ev_uri, NARR.departureLocation, l_uri))
                    else:
                        self._warnings.append(
                            f"TravelEvent '{event.id}' has unknown "
                            f"departure_location '{dep}'"
                        )
                if arr:
                    l_uri = self._loc_uris.get(arr)
                    if l_uri:
                        g.add((ev_uri, NARR.arrivalLocation, l_uri))
                    else:
                        self._warnings.append(
                            f"TravelEvent '{event.id}' has unknown "
                            f"arrival_location '{arr}'"
                        )
            elif event.location:
                l_uri = self._loc_uris.get(event.location)
                if l_uri:
                    g.add((ev_uri, NARR.occursAt, l_uri))
                else:
                    self._warnings.append(
                        f"Event '{event.id}' has unknown location '{event.location}'"
                    )

            # narr:perceives (InternalEvent.focaliser)
            focaliser = getattr(event, "focaliser", None)
            if focaliser:
                c_uri = self._char_uris.get(focaliser)
                if c_uri:
                    g.add((c_uri, NARR.perceives, ev_uri))
                else:
                    self._warnings.append(
                        f"Event '{event.id}' has unknown focaliser '{focaliser}'"
                    )

            # narr:causes
            for caused_id in event.causes:
                tgt = self._event_uris.get(caused_id)
                if tgt:
                    g.add((ev_uri, NARR.causes, tgt))
                else:
                    self._warnings.append(
                        f"Event '{event.id}' causes unknown event '{caused_id}'"
                    )

            # narr:precedes
            for prec_id in event.precedes_events:
                tgt = self._event_uris.get(prec_id)
                if tgt:
                    g.add((ev_uri, NARR.precedes, tgt))
                else:
                    self._warnings.append(
                        f"Event '{event.id}' precedes unknown event '{prec_id}'"
                    )

            # narr:subEventOf
            if event.sub_event_of:
                parent = self._event_uris.get(event.sub_event_of)
                if parent:
                    g.add((ev_uri, NARR.subEventOf, parent))
                else:
                    self._warnings.append(
                        f"Event '{event.id}' sub_event_of unknown event "
                        f"'{event.sub_event_of}'"
                    )

            # narr:occursWithin chapters (from occurs_within list)
            for unit_id in event.occurs_within:
                ch_uri = self._chapter_uris.get(unit_id)
                if ch_uri:
                    g.add((ev_uri, NARR.occursWithin, ch_uri))

            # Fallback: derive chapter URI from event.chapter int
            if event.chapter is not None:
                ch_id = f"ch_{event.chapter:02d}"
                ch_uri = self._chapter_uris.get(ch_id)
                if ch_uri and (ev_uri, NARR.occursWithin, ch_uri) not in g:
                    g.add((ev_uri, NARR.occursWithin, ch_uri))

    # ── Relationship ──────────────────────────────────────────────────────────

    def _assert_relationship(self, g: Graph, rel: Any) -> URIRef:
        uri = mint_uri(self._novel_id, "relationships", rel.id)
        self._rel_uris[rel.id] = uri
        g.add((uri, RDF.type, NARR.Relationship))
        rel_class = _REL_CLASS_MAP.get(rel.relationship_type)
        if rel_class:
            g.add((uri, RDF.type, rel_class))
        g.add((uri, RDFS.label, Literal(rel.id, datatype=XSD.string)))
        if rel.description:
            g.add((uri, NARR.description, Literal(rel.description, datatype=XSD.string)))
        g.add((uri, NARR.relationshipSentiment,
               Literal(str(rel.sentiment), datatype=XSD.string)))
        g.add((uri, NARR.confidence, Literal(rel.confidence, datatype=XSD.decimal)))
        g.add((uri, NARR.isSymmetric, Literal(rel.is_symmetric, datatype=XSD.boolean)))
        # Type-specific datatype properties
        familial_role = getattr(rel, "familial_role", None)
        if familial_role:
            g.add((uri, NARR.familialRole, Literal(familial_role, datatype=XSD.string)))
        status = getattr(rel, "status", None)
        if status is not None:
            g.add((uri, NARR.relationshipStatus, Literal(str(status), datatype=XSD.string)))
        intensity = getattr(rel, "intensity", None)
        if intensity is not None:
            g.add((uri, NARR.relationshipIntensity, Literal(intensity, datatype=XSD.integer)))
        return uri

    def _resolve_rel_links(self, g: Graph) -> None:
        """Assert all cross-reference triples for relationships."""
        for rel in self._relationships:
            rel_uri = self._rel_uris.get(rel.id)
            if rel_uri is None:
                continue

            # narr:hasParticipant ×2 + inverse narr:isParticipantIn
            for char_id in rel.participants:
                c_uri = self._char_uris.get(char_id)
                if c_uri:
                    g.add((rel_uri, NARR.hasParticipant, c_uri))
                    g.add((c_uri, NARR.isParticipantIn, rel_uri))
                else:
                    self._warnings.append(
                        f"Relationship '{rel.id}' has unknown participant '{char_id}'"
                    )

            # narr:startEvent
            if rel.start_event:
                ev_uri = self._event_uris.get(rel.start_event)
                if ev_uri:
                    g.add((rel_uri, NARR.startEvent, ev_uri))
                else:
                    self._warnings.append(
                        f"Relationship '{rel.id}' references unknown "
                        f"start_event '{rel.start_event}'"
                    )

            # narr:endEvent
            if rel.end_event:
                ev_uri = self._event_uris.get(rel.end_event)
                if ev_uri:
                    g.add((rel_uri, NARR.endEvent, ev_uri))
                else:
                    self._warnings.append(
                        f"Relationship '{rel.id}' references unknown "
                        f"end_event '{rel.end_event}'"
                    )

            # narr:evolvesFrom
            if rel.evolves_from:
                pred_uri = self._rel_uris.get(rel.evolves_from)
                if pred_uri:
                    g.add((rel_uri, NARR.evolvesFrom, pred_uri))
                else:
                    self._warnings.append(
                        f"Relationship '{rel.id}' references unknown "
                        f"evolves_from '{rel.evolves_from}'"
                    )

            # narr:mentionedIn
            for unit_id in rel.mentioned_in:
                ch_uri = self._chapter_uris.get(unit_id)
                if ch_uri:
                    g.add((rel_uri, NARR.mentionedIn, ch_uri))

    # ── Provenance ────────────────────────────────────────────────────────────

    def _resolve_char_provenance(self, g: Graph) -> None:
        """Assert ``narr:mentionedIn`` and ``narr:residesAt`` for characters."""
        for character in self._characters:
            c_uri = self._char_uris.get(character.id)
            if c_uri is None:
                continue
            for unit_id in character.mentioned_in:
                ch_uri = self._chapter_uris.get(unit_id)
                if ch_uri:
                    g.add((c_uri, NARR.mentionedIn, ch_uri))
            if character.resides_at:
                l_uri = self._loc_uris.get(character.resides_at)
                if l_uri:
                    g.add((c_uri, NARR.residesAt, l_uri))
                else:
                    self._warnings.append(
                        f"Character '{character.id}' resides_at unknown "
                        f"location '{character.resides_at}'"
                    )

    def _resolve_loc_mentions(self, g: Graph) -> None:
        """Assert ``narr:mentionedIn`` for locations."""
        for location in self._locations:
            l_uri = self._loc_uris.get(location.id)
            if l_uri is None:
                continue
            for unit_id in location.mentioned_in:
                ch_uri = self._chapter_uris.get(unit_id)
                if ch_uri:
                    g.add((l_uri, NARR.mentionedIn, ch_uri))

    # ── Abstract concept helper ───────────────────────────────────────────────

    def _ensure_concept(self, g: Graph, concept_id: str, concept_type: str) -> URIRef:
        """
        Mint and assert an abstract concept node (Theme, Emotion, SocialNorm).

        Deduplicates by *concept_id*: a concept used in multiple events is
        asserted only once.  The concept_id is slugified to guarantee URI safety.
        """
        safe_id = slugify(concept_id) or concept_id
        if safe_id not in self._asserted_concepts:
            uri = mint_uri(self._novel_id, "concepts", safe_id)
            self._concept_uris[safe_id] = uri
            g.add((uri, RDF.type, NARR.AbstractConcept))
            concept_class = _CONCEPT_CLASS_MAP.get(concept_type)
            if concept_class and concept_class != NARR.AbstractConcept:
                g.add((uri, RDF.type, concept_class))
            g.add((uri, RDFS.label, Literal(safe_id, datatype=XSD.string)))
            g.add((uri, NARR.canonicalName, Literal(safe_id, datatype=XSD.string)))
            self._asserted_concepts.add(safe_id)
        return self._concept_uris[safe_id]


# ── Validation ────────────────────────────────────────────────────────────────

def validate_graph(
    characters: list[AnyCharacter],
    locations: list[AnyLocation],
    events: list[AnyEvent],
    relationships: list[AnyRelationship],
    *,
    graph: Graph | None = None,
) -> list[str]:
    """
    Validate extraction results and optionally an already-built RDF graph.

    Checks performed on the Pydantic models:

    1. Every Event has ≥ 1 participant
    2. Every Relationship has exactly 2 participants
    3. All event participant IDs resolve to known characters
    4. All relationship participant IDs resolve to known characters
    5. All ``event.causes`` IDs resolve to known events
    6. Relationship ``start_event`` / ``end_event`` IDs resolve to known events
    7. Relationship ``evolves_from`` IDs resolve to known relationships
    8. Location ``contained_in`` IDs resolve to known locations
    9. Orphan characters (not referenced by any event or relationship)

    If *graph* is provided (check 10):

    10. Every ``narr:Event`` individual has ≥ 1 ``narr:hasEventParticipant``
        triple; every ``narr:Relationship`` individual has exactly 2
        ``narr:hasParticipant`` triples.

    Returns
    -------
    list[str]
        Validation warnings (empty if all checks pass).
    """
    warnings: list[str] = []

    char_ids = {c.id for c in characters}
    loc_ids = {lc.id for lc in locations}
    event_ids = {e.id for e in events}
    rel_ids = {r.id for r in relationships}

    chars_in_events: set[str] = set()
    chars_in_rels: set[str] = set()

    for event in events:
        # Check 1
        if not event.participants:
            warnings.append(f"Event '{event.id}' has no participants (OWL violation)")
        # Check 3
        for char_id in event.participants:
            if char_id not in char_ids:
                warnings.append(
                    f"Event '{event.id}' references unknown character '{char_id}'"
                )
            chars_in_events.add(char_id)
        # Check 5
        for caused_id in event.causes:
            if caused_id not in event_ids:
                warnings.append(
                    f"Event '{event.id}' causes unknown event '{caused_id}'"
                )

    for rel in relationships:
        # Check 2
        if len(rel.participants) != 2:
            warnings.append(
                f"Relationship '{rel.id}' does not have exactly 2 participants"
            )
        # Check 4
        for char_id in rel.participants:
            if char_id not in char_ids:
                warnings.append(
                    f"Relationship '{rel.id}' references unknown character '{char_id}'"
                )
            chars_in_rels.add(char_id)
        # Check 6
        if rel.start_event and rel.start_event not in event_ids:
            warnings.append(
                f"Relationship '{rel.id}' start_event '{rel.start_event}' not found"
            )
        if rel.end_event and rel.end_event not in event_ids:
            warnings.append(
                f"Relationship '{rel.id}' end_event '{rel.end_event}' not found"
            )
        # Check 7
        if rel.evolves_from and rel.evolves_from not in rel_ids:
            warnings.append(
                f"Relationship '{rel.id}' evolves_from '{rel.evolves_from}' not found"
            )

    # Check 8
    for location in locations:
        if location.contained_in and location.contained_in not in loc_ids:
            warnings.append(
                f"Location '{location.id}' containedIn unknown "
                f"location '{location.contained_in}'"
            )

    # Check 9
    active = chars_in_events | chars_in_rels
    for char in characters:
        if char.id not in active:
            warnings.append(
                f"Character '{char.id}' ({char.canonical_name}) is an orphan "
                "(not referenced in any event or relationship)"
            )

    # Check 10: RDF graph triples
    if graph is not None:
        _validate_graph_triples(graph, warnings)

    return warnings


def _validate_graph_triples(graph: Graph, warnings: list[str]) -> None:
    """Check participant cardinality for all event/relationship nodes in *graph*."""
    for ev_uri in graph.subjects(RDF.type, NARR.Event):
        pts = list(graph.objects(ev_uri, NARR.hasEventParticipant))
        if not pts:
            warnings.append(
                f"Event node <{ev_uri}> has no narr:hasEventParticipant triples"
            )
    for rel_uri in graph.subjects(RDF.type, NARR.Relationship):
        pts = list(graph.objects(rel_uri, NARR.hasParticipant))
        if len(pts) != 2:
            warnings.append(
                f"Relationship node <{rel_uri}> has {len(pts)} "
                f"narr:hasParticipant triples (expected 2)"
            )


# ── Serialization ─────────────────────────────────────────────────────────────

def serialize_graph(
    graph: Graph,
    format: str,
    *,
    extra_namespaces: dict[str, str] | None = None,
) -> str:
    """
    Serialize *graph* to a string in the requested format.

    Parameters
    ----------
    graph:
        The RDFLib graph to serialize.
    format:
        Output format. Accepted values (case-insensitive): ``'turtle'``,
        ``'ttl'``, ``'json-ld'``, ``'jsonld'``, ``'ntriples'``, ``'nt'``,
        ``'xml'``, ``'rdf/xml'``.
    extra_namespaces:
        Optional ``prefix → URI`` bindings added before serializing (affects
        Turtle and JSON-LD output).

    Returns
    -------
    str
        Serialized graph content.

    Raises
    ------
    ValueError
        If *format* is not recognised.
    """
    fmt = _SERIALIZE_FORMAT_MAP.get(format.lower())
    if fmt is None:
        raise ValueError(
            f"Unknown serialization format '{format}'. "
            f"Supported: {sorted(_SERIALIZE_FORMAT_MAP)}"
        )
    if extra_namespaces:
        for prefix, ns in extra_namespaces.items():
            graph.bind(prefix, ns)
    return graph.serialize(format=fmt)


# ── Convenience function ──────────────────────────────────────────────────────

def build_novel_graph(
    novel_id: str,
    characters: list[AnyCharacter],
    locations: list[AnyLocation],
    events: list[AnyEvent],
    relationships: list[AnyRelationship],
    chapters: list[Chapter],
) -> GraphBuildResult:
    """
    Build an RDF graph for a novel from extraction results.

    Convenience wrapper around :class:`GraphBuilder`.

    Returns
    -------
    GraphBuildResult
        The built graph, URI map, triple count, and any warnings.
    """
    return GraphBuilder(
        novel_id=novel_id,
        characters=characters,
        locations=locations,
        events=events,
        relationships=relationships,
        chapters=chapters,
    ).build()
