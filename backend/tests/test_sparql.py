"""
Tests for app/graph/sparql.py.

Covers:
  - SparqlProcessor: SELECT, ASK, write-guard, prologue injection
  - NamedQuery: fill(), parameter substitution, injection safety
  - NAMED_QUERIES: all 10 queries present, structurally sound
  - QueryLibrary: each method produces valid SPARQL executed against a
    realistic in-memory graph built with GraphBuilder
"""

from __future__ import annotations

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS, XSD

from app.graph.builder import build_novel_graph
from app.graph.ontology import NARRATIVE as NARR
from app.graph.sparql import (
    NAMED_QUERIES,
    NamedQuery,
    QueryLibrary,
    SparqlProcessor,
    _escape_sparql_string,
    _fill_template,
    _term_to_str,
)
from app.models.entities import (
    Antagonist,
    DwellingPlace,
    Protagonist,
    Region,
    SupportingCharacter,
)
from app.models.events import (
    ActionEvent,
    ConflictEvent,
    DialogueEvent,
    InternalEvent,
    RevelationEvent,
    TravelEvent,
)
from app.models.relationships import (
    FriendshipRelationship,
    RomanticRelationship,
    RivalryRelationship,
)
from app.models.requests import SparqlQueryResponse
from app.models.textual import Chapter


# ── Shared test graph fixture ─────────────────────────────────────────────────

def _make_graph() -> Graph:
    """
    Build a small but realistic novel graph for query testing.

    Story: Alice (protagonist) and Bob (antagonist) are rivals who later
    reconcile.  Alice loves the Manor; Bob comes from the County.  Three
    chapters, five events with causal links and themes.
    """
    alice = Protagonist(
        id="alice", canonical_name="Alice",
        aliases=["Allie"], confidence=0.99,
        first_appearance_chapter=1,
        mentioned_in=["ch_01", "ch_02"],
        resides_at="the_manor",
    )
    bob = Antagonist(
        id="bob", canonical_name="Bob",
        confidence=0.95,
        first_appearance_chapter=1,
        mentioned_in=["ch_01", "ch_03"],
    )
    charlie = SupportingCharacter(
        id="charlie", canonical_name="Charlie",
        confidence=0.80,
        first_appearance_chapter=2,
        mentioned_in=["ch_02"],
    )
    manor = DwellingPlace(
        id="the_manor", canonical_name="The Manor",
        contained_in="the_county",
        confidence=0.98,
        mentioned_in=["ch_01"],
    )
    county = Region(
        id="the_county", canonical_name="The County",
        confidence=0.95,
        mentioned_in=["ch_01"],
    )

    ev1 = ActionEvent(
        id="ev_arrival",
        description="Bob arrives at the Manor.",
        participants=["alice", "bob"],
        initiator="bob",
        location="the_manor",
        story_time_order=10, discourse_order=10, chapter=1,
        sentiment="neutral", importance_score=0.6,
    )
    ev2 = ConflictEvent(
        id="ev_argument",
        description="Alice and Bob argue.",
        participants=["alice", "bob"],
        initiator="alice",
        location="the_manor",
        story_time_order=20, discourse_order=20, chapter=1,
        causes=["ev_departure"],
        sentiment="negative", importance_score=0.8,
        themes=["pride", "conflict"],
        emotions=["anger"],
    )
    ev3 = TravelEvent(
        id="ev_departure",
        description="Bob departs from the Manor.",
        participants=["bob"],
        departure_location="the_manor",
        arrival_location="the_county",
        story_time_order=30, discourse_order=30, chapter=1,
        sentiment="negative", importance_score=0.5,
    )
    ev4 = RevelationEvent(
        id="ev_revelation",
        description="Alice learns the truth about Bob.",
        participants=["alice"],
        story_time_order=40, discourse_order=40, chapter=2,
        causes=["ev_reconciliation"],
        sentiment="positive", importance_score=0.9,
        themes=["pride"],
        emotions=["surprise"],
        excerpt_text="She finally understood.",
    )
    ev5 = DialogueEvent(
        id="ev_reconciliation",
        description="Alice and Bob reconcile.",
        participants=["alice", "bob", "charlie"],
        initiator="alice",
        location="the_manor",
        story_time_order=50, discourse_order=50, chapter=3,
        sentiment="positive", importance_score=0.85,
        themes=["redemption"],
    )

    rel_rivalry = RivalryRelationship(
        id="rel_rivalry_v1",
        participants=("alice", "bob"),
        start_event="ev_argument",
        end_event="ev_revelation",
        confidence=0.9, sentiment="negative",
        description="Alice and Bob as rivals.",
    )
    rel_friendship = FriendshipRelationship(
        id="rel_friendship_v2",
        participants=("alice", "bob"),
        start_event="ev_reconciliation",
        evolves_from="rel_rivalry_v1",
        confidence=0.85, sentiment="positive",
        description="Alice and Bob as friends.",
    )
    rel_charlie = FriendshipRelationship(
        id="rel_charlie_alice",
        participants=("alice", "charlie"),
        confidence=0.75, sentiment="positive",
    )

    ch1 = Chapter(id="ch_01", novel_id="test", chapter_number=1, chapter_title="Arrival")
    ch2 = Chapter(id="ch_02", novel_id="test", chapter_number=2, chapter_title="Discovery")
    ch3 = Chapter(id="ch_03", novel_id="test", chapter_number=3, chapter_title="Resolution")

    result = build_novel_graph(
        novel_id="test",
        characters=[alice, bob, charlie],
        locations=[manor, county],
        events=[ev1, ev2, ev3, ev4, ev5],
        relationships=[rel_rivalry, rel_friendship, rel_charlie],
        chapters=[ch1, ch2, ch3],
    )
    return result.graph


# Module-level shared graph (built once)
_GRAPH = _make_graph()


@pytest.fixture
def proc() -> SparqlProcessor:
    return SparqlProcessor(_GRAPH)


@pytest.fixture
def lib(proc: SparqlProcessor) -> QueryLibrary:
    return QueryLibrary(proc)


# ── _escape_sparql_string ─────────────────────────────────────────────────────

class TestEscapeSparqlString:
    def test_plain_string(self) -> None:
        assert _escape_sparql_string("Alice") == "Alice"

    def test_escapes_backslash(self) -> None:
        assert _escape_sparql_string("a\\b") == "a\\\\b"

    def test_escapes_double_quote(self) -> None:
        assert _escape_sparql_string('say "hi"') == 'say \\"hi\\"'

    def test_escapes_newline(self) -> None:
        assert _escape_sparql_string("line1\nline2") == "line1\\nline2"

    def test_combined(self) -> None:
        raw = 'He said "hello\nworld"'
        out = _escape_sparql_string(raw)
        assert '\\"' in out and "\\n" in out


# ── _term_to_str ──────────────────────────────────────────────────────────────

class TestTermToStr:
    def test_none(self) -> None:
        assert _term_to_str(None) is None

    def test_uriref(self) -> None:
        uri = URIRef("http://example.org/foo")
        assert _term_to_str(uri) == "http://example.org/foo"

    def test_literal(self) -> None:
        lit = Literal("hello", datatype=XSD.string)
        assert _term_to_str(lit) == "hello"

    def test_integer_literal(self) -> None:
        lit = Literal(42, datatype=XSD.integer)
        assert _term_to_str(lit) == "42"


# ── _fill_template ────────────────────────────────────────────────────────────

class TestFillTemplate:
    def test_basic_substitution(self) -> None:
        tmpl = 'FILTER (STR(?n) = "{name}")'
        assert _fill_template(tmpl, name="Alice") == 'FILTER (STR(?n) = "Alice")'

    def test_escapes_injected_quote(self) -> None:
        tmpl = 'FILTER (STR(?n) = "{name}")'
        out = _fill_template(tmpl, name='"; DROP GRAPH <x>')
        # The double-quote is backslash-escaped so SPARQL sees it as a literal,
        # not as a string terminator that would expose the DROP keyword.
        assert '\\"' in out
        # The surrounding string delimiters are preserved intact
        assert out.startswith('FILTER (STR(?n) = "')

    def test_multiple_params(self) -> None:
        tmpl = "{a} and {b}"
        assert _fill_template(tmpl, a="X", b="Y") == "X and Y"


# ── SparqlProcessor ───────────────────────────────────────────────────────────

class TestSparqlProcessor:
    def test_returns_sparql_query_response(self, proc: SparqlProcessor) -> None:
        resp = proc.query("SELECT ?s WHERE { ?s a narr:Character . }")
        assert isinstance(resp, SparqlQueryResponse)

    def test_columns_present(self, proc: SparqlProcessor) -> None:
        resp = proc.query("SELECT ?s WHERE { ?s a narr:Character . }")
        assert "s" in resp.columns

    def test_finds_characters(self, proc: SparqlProcessor) -> None:
        resp = proc.query("SELECT ?s WHERE { ?s a narr:Character . }")
        assert resp.row_count >= 3  # alice, bob, charlie

    def test_finds_events(self, proc: SparqlProcessor) -> None:
        resp = proc.query("SELECT ?e WHERE { ?e a narr:Event . }")
        assert resp.row_count >= 5

    def test_rows_are_dicts(self, proc: SparqlProcessor) -> None:
        resp = proc.query("SELECT ?s WHERE { ?s a narr:Character . }")
        assert all(isinstance(r, dict) for r in resp.rows)

    def test_none_for_unbound_optional(self, proc: SparqlProcessor) -> None:
        resp = proc.query(
            "SELECT ?e ?excerpt WHERE { "
            "  ?e a narr:Event . "
            "  OPTIONAL { ?e narr:excerptText ?excerpt . } "
            "}"
        )
        # ev_revelation has excerptText, others don't
        excerpts = [r["excerpt"] for r in resp.rows]
        assert None in excerpts
        assert any(e is not None for e in excerpts)

    def test_uriref_values_are_strings(self, proc: SparqlProcessor) -> None:
        resp = proc.query("SELECT ?s WHERE { ?s a narr:Character . }")
        for row in resp.rows:
            assert isinstance(row["s"], str)

    def test_row_count_matches_rows_length(self, proc: SparqlProcessor) -> None:
        resp = proc.query("SELECT ?e WHERE { ?e a narr:Event . }")
        assert resp.row_count == len(resp.rows)

    def test_ask_true(self, proc: SparqlProcessor) -> None:
        result = proc.ask(
            "ASK { ?e a narr:Event ; narr:description ?d . "
            'FILTER (CONTAINS(?d, "Bob")) }'
        )
        assert result is True

    def test_ask_false(self, proc: SparqlProcessor) -> None:
        result = proc.ask(
            "ASK { ?e narr:canonicalName \"NonExistentCharacterXYZ\"^^xsd:string . }"
        )
        assert result is False

    def test_write_guard_insert(self, proc: SparqlProcessor) -> None:
        with pytest.raises(ValueError, match="not allowed"):
            proc.query("INSERT DATA { <x> <y> <z> . }")

    def test_write_guard_delete(self, proc: SparqlProcessor) -> None:
        with pytest.raises(ValueError, match="not allowed"):
            proc.query("DELETE { <x> <y> <z> } WHERE {}")

    def test_write_guard_drop(self, proc: SparqlProcessor) -> None:
        with pytest.raises(ValueError, match="not allowed"):
            proc.ask("ASK { DROP GRAPH <x> }")

    def test_prologue_prepended(self, proc: SparqlProcessor) -> None:
        # narr: is resolved via prologue; this must not raise
        resp = proc.query("SELECT ?c WHERE { ?c a narr:Protagonist . }")
        assert resp.row_count >= 1

    def test_caller_prologue_not_doubled(self, proc: SparqlProcessor) -> None:
        # Explicit prefix should not cause parse error
        resp = proc.query(
            "PREFIX narr: <http://narrativegraph.org/ontology#>\n"
            "SELECT ?c WHERE { ?c a narr:Protagonist . }"
        )
        assert resp.row_count >= 1

    def test_filter_with_lcase(self, proc: SparqlProcessor) -> None:
        resp = proc.query(
            'SELECT ?c WHERE { ?c narr:canonicalName ?n . '
            'FILTER (LCASE(STR(?n)) = "alice") }'
        )
        assert resp.row_count == 1

    def test_property_path_causes_plus(self, proc: SparqlProcessor) -> None:
        # ev_argument -> causes -> ev_departure -> (nothing)
        # ev_revelation -> causes -> ev_reconciliation
        # so ev_argument transitively causes ev_departure
        resp = proc.query(
            "SELECT ?src ?tgt WHERE { ?src narr:causes+ ?tgt . }"
        )
        assert resp.row_count >= 2

    def test_order_by(self, proc: SparqlProcessor) -> None:
        resp = proc.query(
            "SELECT ?e ?o WHERE { ?e a narr:Event ; narr:storyTimeOrder ?o . } "
            "ORDER BY ?o"
        )
        orders = [int(r["o"]) for r in resp.rows if r["o"] is not None]
        assert orders == sorted(orders)


# ── NamedQuery ────────────────────────────────────────────────────────────────

class TestNamedQuery:
    def test_fill_substitutes(self) -> None:
        nq = NamedQuery(
            name="Test", slug="test", description="",
            template='FILTER (STR(?n) = "{character_name}")',
            parameters=["character_name"],
        )
        out = nq.fill(character_name="Alice")
        assert '"Alice"' in out

    def test_fill_escapes(self) -> None:
        nq = NamedQuery(
            name="Test", slug="test", description="",
            template='FILTER (STR(?n) = "{character_name}")',
            parameters=["character_name"],
        )
        out = nq.fill(character_name='"injected"')
        assert '\\\"injected\\\"' in out or '\\"injected\\"' in out

    def test_fill_preserves_double_braces(self) -> None:
        # SPARQL uses {{ }} for literal braces in templates
        nq = NamedQuery(
            name="T", slug="t", description="",
            template="WHERE {{ ?s a {type} . }}",
            parameters=["type"],
        )
        out = nq.fill(type="narr:Event")
        assert "WHERE {" in out
        assert "narr:Event" in out


# ── NAMED_QUERIES registry ────────────────────────────────────────────────────

class TestNamedQueriesRegistry:
    _EXPECTED = {
        "character_timeline",
        "causal_chain",
        "relationship_evolution",
        "chapter_summary",
        "location_events",
        "pivotal_events",
        "character_relationships",
        "thematic_events",
        "full_chronology",
        "narrative_arc",
    }

    def test_all_ten_present(self) -> None:
        assert set(NAMED_QUERIES.keys()) == self._EXPECTED

    def test_each_is_named_query(self) -> None:
        for q in NAMED_QUERIES.values():
            assert isinstance(q, NamedQuery)

    def test_all_have_nonempty_name(self) -> None:
        for q in NAMED_QUERIES.values():
            assert q.name.strip()

    def test_all_have_nonempty_description(self) -> None:
        for q in NAMED_QUERIES.values():
            assert q.description.strip()

    def test_all_have_nonempty_template(self) -> None:
        for q in NAMED_QUERIES.values():
            assert "SELECT" in q.template.upper() or "ASK" in q.template.upper()

    def test_parametrized_queries_declare_params(self) -> None:
        for slug, nq in NAMED_QUERIES.items():
            for param in nq.parameters:
                assert "{" + param + "}" in nq.template, (
                    f"Query '{slug}' declares parameter '{param}' "
                    f"but template has no {{param}} placeholder"
                )

    def test_non_parametrized_has_no_placeholders(self) -> None:
        nq = NAMED_QUERIES["full_chronology"]
        assert nq.parameters == []
        # No format-style placeholders that would cause KeyError
        assert "{" not in nq.template or "{{" in nq.template  # only double-brace escapes

    def test_slug_consistent(self) -> None:
        for key, nq in NAMED_QUERIES.items():
            assert key == nq.slug


# ── QueryLibrary — execution against real graph ───────────────────────────────

class TestCharacterTimeline:
    def test_returns_response(self, lib: QueryLibrary) -> None:
        resp = lib.character_timeline("Alice")
        assert isinstance(resp, SparqlQueryResponse)

    def test_finds_alice_events(self, lib: QueryLibrary) -> None:
        resp = lib.character_timeline("Alice")
        # Alice participates in ev_arrival, ev_argument, ev_revelation, ev_reconciliation
        assert resp.row_count >= 4

    def test_ordered_by_story_time(self, lib: QueryLibrary) -> None:
        resp = lib.character_timeline("Alice")
        orders = [int(r["story_order"]) for r in resp.rows if r["story_order"]]
        assert orders == sorted(orders)

    def test_case_insensitive(self, lib: QueryLibrary) -> None:
        r1 = lib.character_timeline("Alice")
        r2 = lib.character_timeline("alice")
        assert r1.row_count == r2.row_count

    def test_no_results_for_unknown(self, lib: QueryLibrary) -> None:
        resp = lib.character_timeline("NonExistentCharacter")
        assert resp.row_count == 0

    def test_has_required_columns(self, lib: QueryLibrary) -> None:
        resp = lib.character_timeline("Alice")
        for col in ("event", "description", "story_order", "sentiment", "importance"):
            assert col in resp.columns

    def test_location_optional(self, lib: QueryLibrary) -> None:
        resp = lib.character_timeline("Alice")
        locations = [r.get("location") for r in resp.rows]
        # ev_revelation has no location, so None appears
        assert any(loc is None for loc in locations)


class TestCausalChain:
    def test_returns_response(self, lib: QueryLibrary) -> None:
        resp = lib.causal_chain("ev_argument")
        assert isinstance(resp, SparqlQueryResponse)

    def test_includes_focal_event(self, lib: QueryLibrary) -> None:
        resp = lib.causal_chain("ev_argument")
        roles = {r["role"] for r in resp.rows}
        assert "focal" in roles

    def test_includes_descendant(self, lib: QueryLibrary) -> None:
        # ev_argument causes ev_departure
        resp = lib.causal_chain("ev_argument")
        roles = {r["role"] for r in resp.rows}
        assert "descendant" in roles

    def test_transitive_causes(self, lib: QueryLibrary) -> None:
        # ev_revelation -> causes -> ev_reconciliation
        resp = lib.causal_chain("ev_revelation")
        roles = {r["role"] for r in resp.rows}
        assert "descendant" in roles

    def test_ancestor_from_departure(self, lib: QueryLibrary) -> None:
        # ev_argument causes ev_departure, so ev_argument is an ancestor of ev_departure
        resp = lib.causal_chain("ev_departure")
        roles = {r["role"] for r in resp.rows}
        assert "ancestor" in roles

    def test_has_required_columns(self, lib: QueryLibrary) -> None:
        resp = lib.causal_chain("ev_argument")
        for col in ("role", "event", "description", "story_order"):
            assert col in resp.columns

    def test_unknown_event_returns_empty(self, lib: QueryLibrary) -> None:
        resp = lib.causal_chain("ev_nonexistent")
        assert resp.row_count == 0


class TestRelationshipEvolution:
    def test_returns_response(self, lib: QueryLibrary) -> None:
        resp = lib.relationship_evolution("Alice", "Bob")
        assert isinstance(resp, SparqlQueryResponse)

    def test_finds_both_phases(self, lib: QueryLibrary) -> None:
        resp = lib.relationship_evolution("Alice", "Bob")
        assert resp.row_count >= 2  # rivalry + friendship

    def test_order_independent(self, lib: QueryLibrary) -> None:
        r1 = lib.relationship_evolution("Alice", "Bob")
        r2 = lib.relationship_evolution("Bob", "Alice")
        assert r1.row_count == r2.row_count

    def test_different_rel_types(self, lib: QueryLibrary) -> None:
        resp = lib.relationship_evolution("Alice", "Bob")
        types = {r.get("rel_type") for r in resp.rows if r.get("rel_type")}
        assert len(types) >= 2  # at least two different relationship classes

    def test_no_results_for_unrelated_chars(self, lib: QueryLibrary) -> None:
        resp = lib.relationship_evolution("Bob", "Charlie")
        # Bob and Charlie have no relationship in the fixture
        assert resp.row_count == 0

    def test_has_required_columns(self, lib: QueryLibrary) -> None:
        resp = lib.relationship_evolution("Alice", "Bob")
        for col in ("rel", "rel_type", "sentiment"):
            assert col in resp.columns


class TestChapterSummary:
    def test_returns_response(self, lib: QueryLibrary) -> None:
        resp = lib.chapter_summary(1)
        assert isinstance(resp, SparqlQueryResponse)

    def test_finds_events(self, lib: QueryLibrary) -> None:
        resp = lib.chapter_summary(1)
        entity_types = {r["entity_type"] for r in resp.rows}
        assert "event" in entity_types

    def test_finds_characters(self, lib: QueryLibrary) -> None:
        resp = lib.chapter_summary(1)
        entity_types = {r["entity_type"] for r in resp.rows}
        assert "character" in entity_types

    def test_finds_locations(self, lib: QueryLibrary) -> None:
        resp = lib.chapter_summary(1)
        entity_types = {r["entity_type"] for r in resp.rows}
        assert "location" in entity_types

    def test_empty_for_nonexistent_chapter(self, lib: QueryLibrary) -> None:
        resp = lib.chapter_summary(99)
        assert resp.row_count == 0

    def test_has_required_columns(self, lib: QueryLibrary) -> None:
        resp = lib.chapter_summary(1)
        for col in ("entity_type", "entity", "name"):
            assert col in resp.columns


class TestLocationEvents:
    def test_returns_response(self, lib: QueryLibrary) -> None:
        resp = lib.location_events("The Manor")
        assert isinstance(resp, SparqlQueryResponse)

    def test_finds_events_at_manor(self, lib: QueryLibrary) -> None:
        resp = lib.location_events("The Manor")
        assert resp.row_count >= 1

    def test_departure_role(self, lib: QueryLibrary) -> None:
        resp = lib.location_events("The Manor")
        roles = {r.get("location_role") for r in resp.rows}
        assert "departure" in roles  # ev_departure departs from manor

    def test_arrival_role(self, lib: QueryLibrary) -> None:
        resp = lib.location_events("The County")
        roles = {r.get("location_role") for r in resp.rows}
        assert "arrival" in roles  # ev_departure arrives at county

    def test_no_results_for_unknown_location(self, lib: QueryLibrary) -> None:
        resp = lib.location_events("Nowhere Place")
        assert resp.row_count == 0

    def test_has_required_columns(self, lib: QueryLibrary) -> None:
        resp = lib.location_events("The Manor")
        for col in ("event", "description", "story_order", "location_role"):
            assert col in resp.columns


class TestPivotalEvents:
    def test_returns_response(self, lib: QueryLibrary) -> None:
        resp = lib.pivotal_events(0.7)
        assert isinstance(resp, SparqlQueryResponse)

    def test_all_above_threshold(self, lib: QueryLibrary) -> None:
        threshold = 0.7
        resp = lib.pivotal_events(threshold)
        for row in resp.rows:
            assert float(row["importance"]) >= threshold

    def test_higher_threshold_fewer_results(self, lib: QueryLibrary) -> None:
        r_low = lib.pivotal_events(0.0)
        r_high = lib.pivotal_events(0.9)
        assert r_low.row_count >= r_high.row_count

    def test_ordered_by_importance_desc(self, lib: QueryLibrary) -> None:
        resp = lib.pivotal_events(0.0)
        scores = [float(r["importance"]) for r in resp.rows]
        assert scores == sorted(scores, reverse=True)

    def test_has_required_columns(self, lib: QueryLibrary) -> None:
        resp = lib.pivotal_events(0.5)
        for col in ("event", "description", "importance", "sentiment"):
            assert col in resp.columns


class TestCharacterRelationships:
    def test_returns_response(self, lib: QueryLibrary) -> None:
        resp = lib.character_relationships("Alice")
        assert isinstance(resp, SparqlQueryResponse)

    def test_finds_alice_relationships(self, lib: QueryLibrary) -> None:
        resp = lib.character_relationships("Alice")
        # Alice has rivalry+friendship with Bob, friendship with Charlie
        assert resp.row_count >= 3

    def test_excludes_self(self, lib: QueryLibrary) -> None:
        resp = lib.character_relationships("Alice")
        # The ?other should never be Alice
        names = {r["other_name"] for r in resp.rows}
        assert "Alice" not in names

    def test_co_participants_present(self, lib: QueryLibrary) -> None:
        resp = lib.character_relationships("Alice")
        names = {r["other_name"] for r in resp.rows}
        assert "Bob" in names
        assert "Charlie" in names

    def test_has_required_columns(self, lib: QueryLibrary) -> None:
        resp = lib.character_relationships("Alice")
        for col in ("rel", "rel_type_name", "other_name", "sentiment"):
            assert col in resp.columns


class TestThematicEvents:
    def test_returns_response(self, lib: QueryLibrary) -> None:
        resp = lib.thematic_events("pride")
        assert isinstance(resp, SparqlQueryResponse)

    def test_finds_pride_events(self, lib: QueryLibrary) -> None:
        # ev_argument and ev_revelation both have theme "pride"
        resp = lib.thematic_events("pride")
        assert resp.row_count >= 2

    def test_no_results_for_unknown_theme(self, lib: QueryLibrary) -> None:
        resp = lib.thematic_events("nonexistent_theme_xyz")
        assert resp.row_count == 0

    def test_ordered_by_story_order(self, lib: QueryLibrary) -> None:
        resp = lib.thematic_events("pride")
        orders = [int(r["story_order"]) for r in resp.rows]
        assert orders == sorted(orders)

    def test_has_required_columns(self, lib: QueryLibrary) -> None:
        resp = lib.thematic_events("pride")
        for col in ("event", "description", "story_order", "sentiment", "importance"):
            assert col in resp.columns


class TestFullChronology:
    def test_returns_response(self, lib: QueryLibrary) -> None:
        resp = lib.full_chronology()
        assert isinstance(resp, SparqlQueryResponse)

    def test_returns_all_events(self, lib: QueryLibrary) -> None:
        resp = lib.full_chronology()
        assert resp.row_count >= 5

    def test_ordered_by_story_time(self, lib: QueryLibrary) -> None:
        resp = lib.full_chronology()
        orders = [int(r["story_order"]) for r in resp.rows]
        assert orders == sorted(orders)

    def test_has_required_columns(self, lib: QueryLibrary) -> None:
        resp = lib.full_chronology()
        for col in ("event", "description", "story_order", "discourse_order",
                    "sentiment", "importance"):
            assert col in resp.columns

    def test_no_parameters_needed(self) -> None:
        nq = NAMED_QUERIES["full_chronology"]
        assert nq.parameters == []
        # Template should be valid SPARQL (no unfilled placeholders)
        from app.graph.sparql import _PROLOGUE
        # Should not raise on a simple format call
        assert "{" not in nq.template.replace("{{", "").replace("}}", "")


class TestNarrativeArc:
    def test_returns_response(self, lib: QueryLibrary) -> None:
        resp = lib.narrative_arc("Alice")
        assert isinstance(resp, SparqlQueryResponse)

    def test_has_event_rows(self, lib: QueryLibrary) -> None:
        resp = lib.narrative_arc("Alice")
        aspects = {r["aspect"] for r in resp.rows if r.get("aspect")}
        assert "event" in aspects

    def test_has_relationship_rows(self, lib: QueryLibrary) -> None:
        resp = lib.narrative_arc("Alice")
        aspects = {r["aspect"] for r in resp.rows if r.get("aspect")}
        assert "relationship" in aspects

    def test_has_emotion_rows(self, lib: QueryLibrary) -> None:
        resp = lib.narrative_arc("Alice")
        aspects = {r["aspect"] for r in resp.rows if r.get("aspect")}
        assert "emotion" in aspects

    def test_three_aspects_only(self, lib: QueryLibrary) -> None:
        resp = lib.narrative_arc("Alice")
        aspects = {r["aspect"] for r in resp.rows if r.get("aspect")}
        assert aspects <= {"event", "relationship", "emotion"}

    def test_no_results_for_unknown(self, lib: QueryLibrary) -> None:
        resp = lib.narrative_arc("UnknownCharacter")
        assert resp.row_count == 0

    def test_has_required_columns(self, lib: QueryLibrary) -> None:
        resp = lib.narrative_arc("Alice")
        for col in ("aspect", "story_order", "description", "sentiment"):
            assert col in resp.columns

    def test_event_rows_have_descriptions(self, lib: QueryLibrary) -> None:
        resp = lib.narrative_arc("Alice")
        event_rows = [r for r in resp.rows if r.get("aspect") == "event"]
        assert all(r["description"] for r in event_rows)

    def test_relationship_rows_have_other_name(self, lib: QueryLibrary) -> None:
        resp = lib.narrative_arc("Alice")
        rel_rows = [r for r in resp.rows if r.get("aspect") == "relationship"]
        assert all(r.get("other_name") for r in rel_rows)

    def test_emotion_rows_have_emotion_name(self, lib: QueryLibrary) -> None:
        resp = lib.narrative_arc("Alice")
        emo_rows = [r for r in resp.rows if r.get("aspect") == "emotion"]
        assert all(r.get("emotion_name") for r in emo_rows)


# ── QueryLibrary.QUERIES class attribute ──────────────────────────────────────

class TestQueryLibraryQueriesAttribute:
    def test_queries_attribute_is_named_queries(self, lib: QueryLibrary) -> None:
        assert lib.QUERIES is NAMED_QUERIES

    def test_accessible_without_instance(self) -> None:
        assert "character_timeline" in QueryLibrary.QUERIES

    def test_template_retrievable(self) -> None:
        tmpl = QueryLibrary.QUERIES["full_chronology"].template
        assert "SELECT" in tmpl.upper()
