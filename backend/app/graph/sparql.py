"""
SPARQL query interface for NarrativeGraph.

Provides:
  - ``SparqlProcessor``  — executes SELECT and ASK queries against any RDFLib
    ``Graph``, auto-prepending the standard prefix prologue so callers never
    need to write PREFIX declarations.
  - ``NamedQuery``       — dataclass pairing a query name and description with
    its raw SPARQL template (``{param}`` placeholders) and parameter list.
  - ``NAMED_QUERIES``    — library of 10 pre-built named queries, each useful
    standalone and as a template for the SPARQL explorer.
  - ``QueryLibrary``     — typed methods that call each named query through a
    ``SparqlProcessor``.

Namespace
---------
All queries receive these prefixes automatically::

    PREFIX rdf:   <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
    PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
    PREFIX owl:   <http://www.w3.org/2002/07/owl#>
    PREFIX xsd:   <http://www.w3.org/2001/XMLSchema#>
    PREFIX narr:  <http://narrativegraph.org/ontology#>
    PREFIX novel: <https://narrativegraph.ai/novels/>
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from rdflib import Graph
from rdflib.query import Result
from rdflib.term import Literal, URIRef

from app.models.requests import SparqlQueryResponse


# ── Prologue ──────────────────────────────────────────────────────────────────

_PROLOGUE = """\
PREFIX rdf:   <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
PREFIX owl:   <http://www.w3.org/2002/07/owl#>
PREFIX xsd:   <http://www.w3.org/2001/XMLSchema#>
PREFIX narr:  <http://narrativegraph.org/ontology#>
PREFIX novel: <https://narrativegraph.ai/novels/>
"""

# Write-operation guard
_FORBIDDEN = re.compile(
    r"\b(INSERT|DELETE|DROP|CLEAR|LOAD|CREATE|COPY|MOVE|ADD)\b",
    re.IGNORECASE,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _escape_sparql_string(value: str) -> str:
    """Escape a Python string for safe embedding inside a SPARQL string literal."""
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _term_to_str(term: Any) -> str | None:
    """Convert an RDFLib term (URIRef / Literal / None) to a plain string."""
    if term is None:
        return None
    if isinstance(term, URIRef):
        return str(term)
    if isinstance(term, Literal):
        return str(term)
    return str(term)


def _fill_template(template: str, **params: str) -> str:
    """
    Substitute ``{param}`` placeholders in *template* with SPARQL-escaped values.

    Each value is escaped for embedding inside a SPARQL double-quoted literal.
    Numeric parameters (used raw in FILTER comparisons) should be formatted
    before calling this function — they are also substituted but not quoted.
    """
    escaped = {k: _escape_sparql_string(v) for k, v in params.items()}
    return template.format(**escaped)


# ── Core processor ────────────────────────────────────────────────────────────

class SparqlProcessor:
    """
    Executes SPARQL SELECT and ASK queries against an RDFLib ``Graph``.

    The standard namespace prologue is prepended automatically, so callers
    may write ``narr:canonicalName`` without a PREFIX declaration.

    Parameters
    ----------
    graph:
        The RDFLib graph to query. May be a plain ``Graph`` or a
        ``ConjunctiveGraph`` / ``Dataset``.
    """

    def __init__(self, graph: Graph) -> None:
        self._graph = graph

    # ── Public API ────────────────────────────────────────────────────────────

    def query(self, sparql: str) -> SparqlQueryResponse:
        """
        Execute a SPARQL SELECT query.

        Parameters
        ----------
        sparql:
            SPARQL SELECT query.  PREFIX declarations are optional.

        Returns
        -------
        SparqlQueryResponse
            Columns (variable names) and rows (one ``dict[str, str|None]``
            per solution).

        Raises
        ------
        ValueError
            If the query contains forbidden write-operation keywords.
        RuntimeError
            If the query is not a SELECT query.
        """
        self._guard(sparql)
        result: Result = self._graph.query(self._full(sparql))
        columns, rows = self._select_rows(result)
        return SparqlQueryResponse(
            columns=columns,
            rows=rows,
            row_count=len(rows),
        )

    def ask(self, sparql: str) -> bool:
        """
        Execute a SPARQL ASK query and return the boolean result.

        Raises
        ------
        ValueError
            If the query contains forbidden write-operation keywords.
        RuntimeError
            If the query is not an ASK query.
        """
        self._guard(sparql)
        result: Result = self._graph.query(self._full(sparql))
        if result.type != "ASK":  # type: ignore[attr-defined]
            raise RuntimeError("ask() requires a SPARQL ASK query.")
        return bool(result.askAnswer)  # type: ignore[attr-defined]

    def query_raw(self, sparql: str) -> Result:
        """Return the raw RDFLib ``Result`` without conversion."""
        self._guard(sparql)
        return self._graph.query(self._full(sparql))

    # ── Private helpers ───────────────────────────────────────────────────────

    def _full(self, sparql: str) -> str:
        """Prepend the prologue if the query doesn't already declare it."""
        if sparql.lstrip().upper().startswith("PREFIX"):
            return sparql  # caller supplied their own prologue
        return _PROLOGUE + sparql

    def _guard(self, sparql: str) -> None:
        if _FORBIDDEN.search(sparql):
            raise ValueError(
                "Only SELECT, ASK, and CONSTRUCT queries are permitted. "
                "Write operations (INSERT, DELETE, DROP, …) are not allowed."
            )

    @staticmethod
    def _select_rows(
        result: Result,
    ) -> tuple[list[str], list[dict[str, str | None]]]:
        if result.type != "SELECT":  # type: ignore[attr-defined]
            raise RuntimeError("query() requires a SPARQL SELECT query.")
        columns: list[str] = [str(v) for v in result.vars]  # type: ignore[union-attr]
        rows: list[dict[str, str | None]] = []
        for row in result:
            rows.append({col: _term_to_str(row[col]) for col in columns})
        return columns, rows


# ── NamedQuery dataclass ──────────────────────────────────────────────────────

@dataclass
class NamedQuery:
    """
    A pre-built SPARQL query paired with metadata.

    Attributes
    ----------
    name:
        Human-readable name (e.g. ``"Character Timeline"``).
    slug:
        Machine-readable key used in ``NAMED_QUERIES`` dict.
    description:
        One-sentence description of what the query returns.
    template:
        Raw SPARQL template.  ``{param}`` placeholders are filled by
        :func:`_fill_template` before execution.
    parameters:
        Ordered list of placeholder names (matches ``{param}`` in template).
    """

    name: str
    slug: str
    description: str
    template: str
    parameters: list[str] = field(default_factory=list)

    def fill(self, **kwargs: str) -> str:
        """Return the template with all parameters substituted."""
        return _fill_template(self.template, **kwargs)


# ── Named query templates ─────────────────────────────────────────────────────

_CHARACTER_TIMELINE = """\
# Character Timeline
# Returns every event a character participates in, ordered by story time.
SELECT ?event ?description ?story_order ?discourse_order ?sentiment ?importance
       ?location ?excerpt ?chapter_num
WHERE {{
  ?char narr:canonicalName ?cn .
  FILTER (LCASE(STR(?cn)) = LCASE("{character_name}"))
  ?event narr:hasEventParticipant ?char ;
         narr:description ?description ;
         narr:storyTimeOrder ?story_order ;
         narr:discourseOrder ?discourse_order ;
         narr:sentiment ?sentiment ;
         narr:importanceScore ?importance .
  OPTIONAL {{
    ?event narr:occursAt ?loc .
    ?loc narr:canonicalName ?location .
  }}
  OPTIONAL {{ ?event narr:excerptText ?excerpt . }}
  OPTIONAL {{
    ?event narr:occursWithin ?ch .
    ?ch narr:chapterNumber ?chapter_num .
  }}
}}
ORDER BY ?story_order"""

_CAUSAL_CHAIN = """\
# Causal Chain
# Given an event (by rdfs:label slug), returns all ancestors and descendants
# connected via narr:causes, plus the focal event itself.
SELECT ?role ?event ?description ?story_order ?sentiment ?importance
WHERE {{
  # Focal event
  ?focal rdfs:label "{event_id}"^^xsd:string .
  {{
    # The focal event itself
    BIND(?focal AS ?event)
    BIND("focal" AS ?role)
    ?event narr:description ?description ;
           narr:storyTimeOrder ?story_order ;
           narr:sentiment ?sentiment ;
           narr:importanceScore ?importance .
  }} UNION {{
    # Ancestors — events that (transitively) cause the focal event
    ?event narr:causes+ ?focal .
    BIND("ancestor" AS ?role)
    ?event narr:description ?description ;
           narr:storyTimeOrder ?story_order ;
           narr:sentiment ?sentiment ;
           narr:importanceScore ?importance .
  }} UNION {{
    # Descendants — events the focal event (transitively) causes
    ?focal narr:causes+ ?event .
    BIND("descendant" AS ?role)
    ?event narr:description ?description ;
           narr:storyTimeOrder ?story_order ;
           narr:sentiment ?sentiment ;
           narr:importanceScore ?importance .
  }}
}}
ORDER BY ?story_order"""

_RELATIONSHIP_EVOLUTION = """\
# Relationship Evolution
# All relationship phases between two characters, from earliest to latest.
SELECT ?rel ?rel_type ?sentiment ?description ?start_order ?start_desc
       ?end_desc ?status ?intensity ?evolves_from
WHERE {{
  ?char1 narr:canonicalName ?cn1 .
  FILTER (LCASE(STR(?cn1)) = LCASE("{char1_name}"))
  ?char2 narr:canonicalName ?cn2 .
  FILTER (LCASE(STR(?cn2)) = LCASE("{char2_name}"))
  ?rel narr:hasParticipant ?char1 ;
       narr:hasParticipant ?char2 ;
       rdf:type ?rel_type ;
       narr:relationshipSentiment ?sentiment .
  # Restrict to narr: subclasses, exclude the abstract Relationship class itself
  FILTER (STRSTARTS(STR(?rel_type), "http://narrativegraph.org/ontology#"))
  FILTER (?rel_type != narr:Relationship)
  OPTIONAL {{ ?rel narr:description ?description . }}
  OPTIONAL {{ ?rel narr:relationshipStatus ?status . }}
  OPTIONAL {{ ?rel narr:relationshipIntensity ?intensity . }}
  OPTIONAL {{ ?rel narr:evolvesFrom ?evolves_from . }}
  OPTIONAL {{
    ?rel narr:startEvent ?sev .
    ?sev narr:storyTimeOrder ?start_order ;
         narr:description ?start_desc .
  }}
  OPTIONAL {{
    ?rel narr:endEvent ?eev .
    ?eev narr:description ?end_desc .
  }}
}}
ORDER BY ?start_order"""

_CHAPTER_SUMMARY = """\
# Chapter Summary
# All events, participating characters, and locations appearing in a chapter.
SELECT DISTINCT ?entity_type ?entity ?name ?story_order ?sentiment ?importance
WHERE {{
  ?chapter rdf:type narr:Chapter ;
           narr:chapterNumber {chapter_number} .
  {{
    # Events
    ?entity narr:occursWithin ?chapter ;
            narr:description ?name ;
            narr:storyTimeOrder ?story_order ;
            narr:sentiment ?sentiment ;
            narr:importanceScore ?importance .
    BIND("event" AS ?entity_type)
  }} UNION {{
    # Characters
    ?event narr:occursWithin ?chapter ;
           narr:hasEventParticipant ?entity .
    ?entity narr:canonicalName ?name .
    BIND("character" AS ?entity_type)
    BIND(0 AS ?story_order)
    BIND("" AS ?sentiment)
    BIND(0.0 AS ?importance)
  }} UNION {{
    # Locations
    ?event narr:occursWithin ?chapter ;
           narr:occursAt ?entity .
    ?entity narr:canonicalName ?name .
    BIND("location" AS ?entity_type)
    BIND(0 AS ?story_order)
    BIND("" AS ?sentiment)
    BIND(0.0 AS ?importance)
  }}
}}
ORDER BY ?entity_type ?story_order ?name"""

_LOCATION_EVENTS = """\
# Location Events
# All events that occur at, depart from, or arrive at a specific location.
SELECT ?event ?description ?story_order ?discourse_order ?sentiment ?importance
       ?location_role ?excerpt ?chapter_num
WHERE {{
  ?loc narr:canonicalName ?ln .
  FILTER (LCASE(STR(?ln)) = LCASE("{location_name}"))
  {{
    ?event narr:occursAt ?loc .
    BIND("occurs_at" AS ?location_role)
  }} UNION {{
    ?event narr:departureLocation ?loc .
    BIND("departure" AS ?location_role)
  }} UNION {{
    ?event narr:arrivalLocation ?loc .
    BIND("arrival" AS ?location_role)
  }}
  ?event narr:description ?description ;
         narr:storyTimeOrder ?story_order ;
         narr:discourseOrder ?discourse_order ;
         narr:sentiment ?sentiment ;
         narr:importanceScore ?importance .
  OPTIONAL {{ ?event narr:excerptText ?excerpt . }}
  OPTIONAL {{
    ?event narr:occursWithin ?ch .
    ?ch narr:chapterNumber ?chapter_num .
  }}
}}
ORDER BY ?story_order"""

_PIVOTAL_EVENTS = """\
# Pivotal Events
# Events above an importance threshold, ordered by importance descending.
SELECT ?event ?description ?story_order ?sentiment ?importance ?excerpt ?chapter_num
WHERE {{
  ?event a narr:Event ;
         narr:description ?description ;
         narr:storyTimeOrder ?story_order ;
         narr:sentiment ?sentiment ;
         narr:importanceScore ?importance .
  FILTER (?importance >= {threshold})
  OPTIONAL {{ ?event narr:excerptText ?excerpt . }}
  OPTIONAL {{
    ?event narr:occursWithin ?ch .
    ?ch narr:chapterNumber ?chapter_num .
  }}
}}
ORDER BY DESC(?importance) ?story_order"""

_CHARACTER_RELATIONSHIPS = """\
# Character Relationships
# All relationship phases involving a character, with co-participant and evolution.
SELECT ?rel ?rel_type_name ?other_name ?sentiment ?description
       ?start_order ?status ?intensity ?evolves_from
WHERE {{
  ?char narr:canonicalName ?cn .
  FILTER (LCASE(STR(?cn)) = LCASE("{character_name}"))
  ?rel narr:hasParticipant ?char ;
       narr:hasParticipant ?other ;
       rdf:type ?rel_type ;
       narr:relationshipSentiment ?sentiment .
  FILTER (?other != ?char)
  FILTER (STRSTARTS(STR(?rel_type), "http://narrativegraph.org/ontology#"))
  FILTER (?rel_type != narr:Relationship)
  BIND(STRAFTER(STR(?rel_type), "#") AS ?rel_type_name)
  ?other narr:canonicalName ?other_name .
  OPTIONAL {{ ?rel narr:description ?description . }}
  OPTIONAL {{ ?rel narr:relationshipStatus ?status . }}
  OPTIONAL {{ ?rel narr:relationshipIntensity ?intensity . }}
  OPTIONAL {{ ?rel narr:evolvesFrom ?evolves_from . }}
  OPTIONAL {{
    ?rel narr:startEvent ?sev .
    ?sev narr:storyTimeOrder ?start_order .
  }}
}}
ORDER BY ?other_name ?start_order"""

_THEMATIC_EVENTS = """\
# Thematic Events
# All events embodying a specific theme, tracing how it threads the narrative.
SELECT ?event ?description ?story_order ?sentiment ?importance ?excerpt ?chapter_num
WHERE {{
  ?theme narr:canonicalName ?tn .
  FILTER (LCASE(STR(?tn)) = LCASE("{theme_id}"))
  ?event narr:embodies ?theme ;
         narr:description ?description ;
         narr:storyTimeOrder ?story_order ;
         narr:sentiment ?sentiment ;
         narr:importanceScore ?importance .
  OPTIONAL {{ ?event narr:excerptText ?excerpt . }}
  OPTIONAL {{
    ?event narr:occursWithin ?ch .
    ?ch narr:chapterNumber ?chapter_num .
  }}
}}
ORDER BY ?story_order"""

_FULL_CHRONOLOGY = """\
# Full Chronology
# Every event in story-time order — the complete timeline of the fictional world.
SELECT ?event ?description ?story_order ?discourse_order ?sentiment ?importance
       ?location ?chapter_num ?excerpt
WHERE {{
  ?event a narr:Event ;
         narr:description ?description ;
         narr:storyTimeOrder ?story_order ;
         narr:discourseOrder ?discourse_order ;
         narr:sentiment ?sentiment ;
         narr:importanceScore ?importance .
  OPTIONAL {{
    ?event narr:occursAt ?loc .
    ?loc narr:canonicalName ?location .
  }}
  OPTIONAL {{
    ?event narr:occursWithin ?ch .
    ?ch narr:chapterNumber ?chapter_num .
  }}
  OPTIONAL {{ ?event narr:excerptText ?excerpt . }}
}}
ORDER BY ?story_order"""

_NARRATIVE_ARC = """\
# Narrative Arc
# A character's complete arc: events, relationship phases, and emotional trajectory.
# Rows are tagged with ?aspect = "event" | "relationship" | "emotion".
SELECT ?aspect ?story_order ?description ?sentiment
       ?rel_type ?other_name ?emotion_name ?importance
WHERE {{
  ?char narr:canonicalName ?cn .
  FILTER (LCASE(STR(?cn)) = LCASE("{character_name}"))
  {{
    # ── Events the character participates in ──────────────────────────────
    ?event narr:hasEventParticipant ?char ;
           narr:description ?description ;
           narr:storyTimeOrder ?story_order ;
           narr:sentiment ?sentiment ;
           narr:importanceScore ?importance .
    BIND("event" AS ?aspect)
  }} UNION {{
    # ── Relationship phases (with story-time anchor via startEvent) ───────
    ?rel narr:hasParticipant ?char ;
         narr:hasParticipant ?other ;
         rdf:type ?rtype ;
         narr:relationshipSentiment ?sentiment .
    FILTER (?other != ?char)
    FILTER (STRSTARTS(STR(?rtype), "http://narrativegraph.org/ontology#"))
    FILTER (?rtype != narr:Relationship)
    BIND(STRAFTER(STR(?rtype), "#") AS ?rel_type)
    ?other narr:canonicalName ?other_name .
    BIND("relationship" AS ?aspect)
    BIND(0.0 AS ?importance)
    OPTIONAL {{
      ?rel narr:startEvent ?sev .
      ?sev narr:storyTimeOrder ?story_order ;
           narr:description ?description .
    }}
  }} UNION {{
    # ── Emotional valences through events ─────────────────────────────────
    ?event narr:hasEventParticipant ?char ;
           narr:hasEmotionalValence ?emo ;
           narr:storyTimeOrder ?story_order ;
           narr:sentiment ?sentiment ;
           narr:description ?description ;
           narr:importanceScore ?importance .
    ?emo narr:canonicalName ?emotion_name .
    BIND("emotion" AS ?aspect)
  }}
}}
ORDER BY ?story_order"""


# ── Named query registry ──────────────────────────────────────────────────────

NAMED_QUERIES: dict[str, NamedQuery] = {
    "character_timeline": NamedQuery(
        name="Character Timeline",
        slug="character_timeline",
        description=(
            "All events a character participates in, ordered by story time. "
            "Traces one character's path through the narrative."
        ),
        template=_CHARACTER_TIMELINE,
        parameters=["character_name"],
    ),
    "causal_chain": NamedQuery(
        name="Causal Chain",
        slug="causal_chain",
        description=(
            "Given an event ID, follows narr:causes in both directions to "
            "find all ancestors (what led to this?) and descendants (what did "
            "this cause?), plus the focal event itself."
        ),
        template=_CAUSAL_CHAIN,
        parameters=["event_id"],
    ),
    "relationship_evolution": NamedQuery(
        name="Relationship Evolution",
        slug="relationship_evolution",
        description=(
            "All relationship phases between two characters, ordered by "
            "start event. Shows how a relationship transforms over the story."
        ),
        template=_RELATIONSHIP_EVOLUTION,
        parameters=["char1_name", "char2_name"],
    ),
    "chapter_summary": NamedQuery(
        name="Chapter Summary",
        slug="chapter_summary",
        description=(
            "All events, characters, and locations appearing in a given chapter."
        ),
        template=_CHAPTER_SUMMARY,
        parameters=["chapter_number"],
    ),
    "location_events": NamedQuery(
        name="Location Events",
        slug="location_events",
        description=(
            "Everything that happens at (or departs from / arrives at) a "
            "specific location, ordered by story time."
        ),
        template=_LOCATION_EVENTS,
        parameters=["location_name"],
    ),
    "pivotal_events": NamedQuery(
        name="Pivotal Events",
        slug="pivotal_events",
        description=(
            "Events above an importance threshold, ordered by importance "
            "descending. Reveals the major plot points."
        ),
        template=_PIVOTAL_EVENTS,
        parameters=["threshold"],
    ),
    "character_relationships": NamedQuery(
        name="Character Relationships",
        slug="character_relationships",
        description=(
            "All relationship phases involving a character, with their "
            "co-participants, types, sentiments, and evolution chain."
        ),
        template=_CHARACTER_RELATIONSHIPS,
        parameters=["character_name"],
    ),
    "thematic_events": NamedQuery(
        name="Thematic Events",
        slug="thematic_events",
        description=(
            "All events tagged with a specific theme, showing how that theme "
            "threads through the narrative."
        ),
        template=_THEMATIC_EVENTS,
        parameters=["theme_id"],
    ),
    "full_chronology": NamedQuery(
        name="Full Chronology",
        slug="full_chronology",
        description=(
            "Every event in story-time order — the complete timeline of the "
            "fictional world."
        ),
        template=_FULL_CHRONOLOGY,
        parameters=[],
    ),
    "narrative_arc": NamedQuery(
        name="Narrative Arc",
        slug="narrative_arc",
        description=(
            "A character's complete arc: their events, how their relationships "
            "evolve, and their emotional trajectory. Rows are tagged with "
            "aspect = 'event' | 'relationship' | 'emotion'."
        ),
        template=_NARRATIVE_ARC,
        parameters=["character_name"],
    ),
}


# ── Query library ─────────────────────────────────────────────────────────────

class QueryLibrary:
    """
    Typed methods for each pre-built named query.

    Each method:
    1. Fills the SPARQL template with the supplied parameters.
    2. Executes it through the bound ``SparqlProcessor``.
    3. Returns a ``SparqlQueryResponse``.

    The raw SPARQL string for any query is always available via::

        QueryLibrary.QUERIES["character_timeline"].template

    Parameters
    ----------
    processor:
        A ``SparqlProcessor`` bound to the target graph.
    """

    QUERIES: dict[str, NamedQuery] = NAMED_QUERIES

    def __init__(self, processor: SparqlProcessor) -> None:
        self._proc = processor

    # ── 1. Character Timeline ─────────────────────────────────────────────────

    def character_timeline(self, character_name: str) -> SparqlQueryResponse:
        """
        All events a character participates in, ordered by story time.

        Parameters
        ----------
        character_name:
            Canonical name of the character (case-insensitive match).
        """
        q = NAMED_QUERIES["character_timeline"].fill(character_name=character_name)
        return self._proc.query(q)

    # ── 2. Causal Chain ───────────────────────────────────────────────────────

    def causal_chain(self, event_id: str) -> SparqlQueryResponse:
        """
        Full causal ancestry and all downstream consequences of an event.

        Parameters
        ----------
        event_id:
            The event's slug ID (matches ``rdfs:label`` on the event node,
            e.g. ``"ev_proposal"``).
        """
        q = NAMED_QUERIES["causal_chain"].fill(event_id=event_id)
        return self._proc.query(q)

    # ── 3. Relationship Evolution ─────────────────────────────────────────────

    def relationship_evolution(
        self, char1_name: str, char2_name: str
    ) -> SparqlQueryResponse:
        """
        All relationship phases between two characters, ordered by start event.

        Parameters
        ----------
        char1_name / char2_name:
            Canonical names of the two characters (order does not matter).
        """
        q = NAMED_QUERIES["relationship_evolution"].fill(
            char1_name=char1_name, char2_name=char2_name
        )
        return self._proc.query(q)

    # ── 4. Chapter Summary ────────────────────────────────────────────────────

    def chapter_summary(self, chapter_number: int) -> SparqlQueryResponse:
        """
        All events, characters, and locations appearing in a given chapter.

        Parameters
        ----------
        chapter_number:
            Integer chapter number.
        """
        q = NAMED_QUERIES["chapter_summary"].fill(
            chapter_number=str(chapter_number)
        )
        return self._proc.query(q)

    # ── 5. Location Events ────────────────────────────────────────────────────

    def location_events(self, location_name: str) -> SparqlQueryResponse:
        """
        All events that occur at, depart from, or arrive at a location.

        Parameters
        ----------
        location_name:
            Canonical name of the location (case-insensitive match).
        """
        q = NAMED_QUERIES["location_events"].fill(location_name=location_name)
        return self._proc.query(q)

    # ── 6. Pivotal Events ─────────────────────────────────────────────────────

    def pivotal_events(self, threshold: float = 0.7) -> SparqlQueryResponse:
        """
        Events above an importance threshold, ordered by importance descending.

        Parameters
        ----------
        threshold:
            Minimum ``narr:importanceScore`` value (0–1).  Default ``0.7``.
        """
        q = NAMED_QUERIES["pivotal_events"].fill(threshold=str(threshold))
        return self._proc.query(q)

    # ── 7. Character Relationships ────────────────────────────────────────────

    def character_relationships(self, character_name: str) -> SparqlQueryResponse:
        """
        All relationship phases involving a character.

        Parameters
        ----------
        character_name:
            Canonical name of the character (case-insensitive match).
        """
        q = NAMED_QUERIES["character_relationships"].fill(
            character_name=character_name
        )
        return self._proc.query(q)

    # ── 8. Thematic Events ────────────────────────────────────────────────────

    def thematic_events(self, theme_id: str) -> SparqlQueryResponse:
        """
        All events embodying a specific theme.

        Parameters
        ----------
        theme_id:
            The theme's canonical name / slug (case-insensitive match against
            ``narr:canonicalName`` on the Theme concept node).
        """
        q = NAMED_QUERIES["thematic_events"].fill(theme_id=theme_id)
        return self._proc.query(q)

    # ── 9. Full Chronology ────────────────────────────────────────────────────

    def full_chronology(self) -> SparqlQueryResponse:
        """
        Every event in story-time order — the complete timeline of the
        fictional world.
        """
        return self._proc.query(NAMED_QUERIES["full_chronology"].template)

    # ── 10. Narrative Arc ─────────────────────────────────────────────────────

    def narrative_arc(self, character_name: str) -> SparqlQueryResponse:
        """
        A character's complete arc: events, relationship evolution, and
        emotional trajectory.

        Rows are tagged with ``aspect = 'event' | 'relationship' | 'emotion'``
        so callers can group them by narrative dimension.

        Parameters
        ----------
        character_name:
            Canonical name of the character (case-insensitive match).
        """
        q = NAMED_QUERIES["narrative_arc"].fill(character_name=character_name)
        return self._proc.query(q)
