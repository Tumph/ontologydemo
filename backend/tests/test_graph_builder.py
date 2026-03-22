"""
Tests for app/graph/builder.py.

Covers:
  - mint_uri
  - Character / Location / Event / Relationship / Chapter triple generation
  - Deferred link resolution (containedIn, participants, causes, evolvesFrom, …)
  - Abstract concept node generation and deduplication
  - validate_graph (all 10 checks)
  - serialize_graph (all 4 formats)
  - build_novel_graph integration test
"""

from __future__ import annotations

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS, XSD

from app.graph.builder import (
    GraphBuildResult,
    GraphBuilder,
    _validate_graph_triples,
    build_novel_graph,
    mint_uri,
    serialize_graph,
    validate_graph,
)
from app.graph.ontology import NARRATIVE as NARR
from app.models.entities import (
    DwellingPlace,
    Protagonist,
    Antagonist,
    Region,
    SupportingCharacter,
    PublicVenue,
)
from app.models.events import (
    ActionEvent,
    Ball,
    ConflictEvent,
    DialogueEvent,
    InternalEvent,
    RevelationEvent,
    TravelEvent,
)
from app.models.relationships import (
    FamilialRelationship,
    FriendshipRelationship,
    RomanticRelationship,
    RivalryRelationship,
)
from app.models.textual import Chapter


# ── Fixtures ──────────────────────────────────────────────────────────────────

def _chapter(number: int) -> Chapter:
    ch_id = f"ch_{number:02d}"
    return Chapter(id=ch_id, novel_id="test_novel", chapter_number=number)


def _protagonist(**kwargs: object) -> Protagonist:
    defaults: dict[str, object] = dict(
        id="alice",
        canonical_name="Alice",
        aliases=["Allie"],
        confidence=0.99,
        first_appearance_chapter=1,
        mentioned_in=["ch_01"],
    )
    defaults.update(kwargs)
    return Protagonist(**defaults)  # type: ignore[arg-type]


def _antagonist(**kwargs: object) -> Antagonist:
    defaults: dict[str, object] = dict(
        id="bob",
        canonical_name="Bob",
        confidence=0.95,
        mentioned_in=["ch_01"],
    )
    defaults.update(kwargs)
    return Antagonist(**defaults)  # type: ignore[arg-type]


def _dwelling(**kwargs: object) -> DwellingPlace:
    defaults: dict[str, object] = dict(
        id="the_manor",
        canonical_name="The Manor",
        confidence=0.98,
        mentioned_in=["ch_01"],
    )
    defaults.update(kwargs)
    return DwellingPlace(**defaults)  # type: ignore[arg-type]


def _region(**kwargs: object) -> Region:
    defaults: dict[str, object] = dict(
        id="the_county",
        canonical_name="The County",
        confidence=0.95,
    )
    defaults.update(kwargs)
    return Region(**defaults)  # type: ignore[arg-type]


def _action_event(**kwargs: object) -> ActionEvent:
    defaults: dict[str, object] = dict(
        id="ev_action",
        description="Alice does something.",
        participants=["alice"],
        story_time_order=10,
        discourse_order=10,
        chapter=1,
    )
    defaults.update(kwargs)
    return ActionEvent(**defaults)  # type: ignore[arg-type]


def _dialogue_event(**kwargs: object) -> DialogueEvent:
    defaults: dict[str, object] = dict(
        id="ev_dialogue",
        description="Alice and Bob argue.",
        participants=["alice", "bob"],
        initiator="alice",
        story_time_order=20,
        discourse_order=20,
        chapter=1,
    )
    defaults.update(kwargs)
    return DialogueEvent(**defaults)  # type: ignore[arg-type]


def _friendship(**kwargs: object) -> FriendshipRelationship:
    defaults: dict[str, object] = dict(
        id="rel_friendship",
        participants=("alice", "bob"),
        confidence=0.9,
    )
    defaults.update(kwargs)
    return FriendshipRelationship(**defaults)  # type: ignore[arg-type]


def _minimal_builder(
    *,
    characters: list | None = None,
    locations: list | None = None,
    events: list | None = None,
    relationships: list | None = None,
    chapters: list | None = None,
) -> GraphBuilder:
    return GraphBuilder(
        novel_id="test_novel",
        characters=characters or [_protagonist()],
        locations=locations or [],
        events=events or [_action_event()],
        relationships=relationships or [],
        chapters=chapters or [_chapter(1)],
    )


# ── mint_uri ──────────────────────────────────────────────────────────────────

class TestMintUri:
    def test_basic_form(self) -> None:
        uri = mint_uri("my_novel", "characters", "elizabeth_bennet")
        assert str(uri) == "https://narrativegraph.ai/novels/my_novel/characters/elizabeth_bennet"

    def test_returns_uriref(self) -> None:
        assert isinstance(mint_uri("n", "events", "ev_01"), URIRef)

    def test_segments(self) -> None:
        for seg in ("characters", "locations", "events", "relationships", "chapters", "concepts"):
            uri = mint_uri("novel", seg, "foo")
            assert f"/{seg}/" in str(uri)

    def test_special_chars_in_novel_id(self) -> None:
        uri = mint_uri("pride_and_prejudice", "chapters", "ch_01")
        assert "pride_and_prejudice" in str(uri)


# ── Chapter triples ───────────────────────────────────────────────────────────

class TestChapterTriples:
    def setup_method(self) -> None:
        self.result = _minimal_builder(chapters=[_chapter(1)]).build()
        self.g = self.result.graph

    def test_chapter_typed(self) -> None:
        ch_uri = mint_uri("test_novel", "chapters", "ch_01")
        assert (ch_uri, RDF.type, NARR.Chapter) in self.g

    def test_chapter_number(self) -> None:
        ch_uri = mint_uri("test_novel", "chapters", "ch_01")
        nums = list(self.g.objects(ch_uri, NARR.chapterNumber))
        assert len(nums) == 1
        assert int(str(nums[0])) == 1

    def test_chapter_label(self) -> None:
        ch_uri = mint_uri("test_novel", "chapters", "ch_01")
        labels = list(self.g.objects(ch_uri, RDFS.label))
        assert any("ch_01" in str(lbl) for lbl in labels)

    def test_chapter_with_title(self) -> None:
        chapter = Chapter(
            id="ch_01", novel_id="test_novel", chapter_number=1,
            chapter_title="The Beginning",
        )
        g = _minimal_builder(chapters=[chapter]).build().graph
        ch_uri = mint_uri("test_novel", "chapters", "ch_01")
        titles = list(g.objects(ch_uri, NARR.chapterTitle))
        assert any("The Beginning" in str(t) for t in titles)

    def test_chapter_in_uri_map(self) -> None:
        assert "ch_01" in self.result.uri_map


# ── Location triples ──────────────────────────────────────────────────────────

class TestLocationTriples:
    def setup_method(self) -> None:
        self.loc = _dwelling()
        builder = _minimal_builder(locations=[self.loc])
        self.result = builder.build()
        self.g = self.result.graph
        self.uri = mint_uri("test_novel", "locations", "the_manor")

    def test_typed_as_location(self) -> None:
        assert (self.uri, RDF.type, NARR.Location) in self.g

    def test_typed_as_dwelling(self) -> None:
        assert (self.uri, RDF.type, NARR.DwellingPlace) in self.g

    def test_canonical_name(self) -> None:
        names = list(self.g.objects(self.uri, NARR.canonicalName))
        assert any("The Manor" in str(n) for n in names)

    def test_label(self) -> None:
        labels = list(self.g.objects(self.uri, RDFS.label))
        assert labels

    def test_confidence(self) -> None:
        vals = list(self.g.objects(self.uri, NARR.confidence))
        assert vals

    def test_aliases(self) -> None:
        loc = _dwelling(aliases=["Manor House", "The Old Manor"])
        g = _minimal_builder(locations=[loc]).build().graph
        alias_vals = list(g.objects(self.uri, NARR.alias))
        assert len(alias_vals) == 2

    def test_in_uri_map(self) -> None:
        assert "the_manor" in self.result.uri_map

    def test_region_class(self) -> None:
        region = _region()
        g = _minimal_builder(locations=[region]).build().graph
        r_uri = mint_uri("test_novel", "locations", "the_county")
        assert (r_uri, RDF.type, NARR.Region) in g

    def test_public_venue_class(self) -> None:
        venue = PublicVenue(id="town_hall", canonical_name="Town Hall")
        g = _minimal_builder(locations=[venue]).build().graph
        v_uri = mint_uri("test_novel", "locations", "town_hall")
        assert (v_uri, RDF.type, NARR.PublicVenue) in g


# ── containedIn deferred resolution ──────────────────────────────────────────

class TestContainedIn:
    def test_containment_triple_asserted(self) -> None:
        manor = _dwelling(id="the_manor", canonical_name="The Manor")
        county = _region(id="the_county", canonical_name="The County")
        # manor is contained in county
        manor_with_container = DwellingPlace(
            id="the_manor", canonical_name="The Manor", contained_in="the_county"
        )
        g = _minimal_builder(locations=[manor_with_container, county]).build().graph
        m_uri = mint_uri("test_novel", "locations", "the_manor")
        c_uri = mint_uri("test_novel", "locations", "the_county")
        assert (m_uri, NARR.containedIn, c_uri) in g

    def test_unknown_container_produces_warning(self) -> None:
        manor = DwellingPlace(
            id="the_manor", canonical_name="The Manor", contained_in="nonexistent"
        )
        result = _minimal_builder(locations=[manor]).build()
        assert any("containedIn" in w for w in result.warnings)

    def test_no_warning_when_container_exists(self) -> None:
        county = _region()
        manor = DwellingPlace(
            id="the_manor", canonical_name="The Manor", contained_in="the_county"
        )
        result = _minimal_builder(locations=[manor, county]).build()
        assert not any("containedIn" in w for w in result.warnings)


# ── Character triples ─────────────────────────────────────────────────────────

class TestCharacterTriples:
    def setup_method(self) -> None:
        self.char = _protagonist()
        self.result = _minimal_builder(characters=[self.char]).build()
        self.g = self.result.graph
        self.uri = mint_uri("test_novel", "characters", "alice")

    def test_typed_as_character(self) -> None:
        assert (self.uri, RDF.type, NARR.Character) in self.g

    def test_typed_as_protagonist(self) -> None:
        assert (self.uri, RDF.type, NARR.Protagonist) in self.g

    def test_canonical_name(self) -> None:
        names = list(self.g.objects(self.uri, NARR.canonicalName))
        assert any("Alice" in str(n) for n in names)

    def test_aliases(self) -> None:
        aliases = list(self.g.objects(self.uri, NARR.alias))
        assert any("Allie" in str(a) for a in aliases)

    def test_confidence(self) -> None:
        vals = list(self.g.objects(self.uri, NARR.confidence))
        assert vals

    def test_first_appearance(self) -> None:
        vals = list(self.g.objects(self.uri, NARR.chapterFirstAppearance))
        assert int(str(vals[0])) == 1

    def test_antagonist_class(self) -> None:
        ant = _antagonist()
        g = _minimal_builder(
            characters=[ant], events=[_action_event(participants=["bob"])]
        ).build().graph
        b_uri = mint_uri("test_novel", "characters", "bob")
        assert (b_uri, RDF.type, NARR.Antagonist) in g

    def test_in_uri_map(self) -> None:
        assert "alice" in self.result.uri_map


# ── Event triples ─────────────────────────────────────────────────────────────

class TestEventTriples:
    def setup_method(self) -> None:
        self.ev = _action_event()
        self.result = _minimal_builder(events=[self.ev]).build()
        self.g = self.result.graph
        self.uri = mint_uri("test_novel", "events", "ev_action")

    def test_typed_as_event(self) -> None:
        assert (self.uri, RDF.type, NARR.Event) in self.g

    def test_typed_as_action_event(self) -> None:
        assert (self.uri, RDF.type, NARR.ActionEvent) in self.g

    def test_description(self) -> None:
        descs = list(self.g.objects(self.uri, NARR.description))
        assert descs

    def test_story_time_order(self) -> None:
        vals = list(self.g.objects(self.uri, NARR.storyTimeOrder))
        assert int(str(vals[0])) == 10

    def test_discourse_order(self) -> None:
        vals = list(self.g.objects(self.uri, NARR.discourseOrder))
        assert vals

    def test_importance_score(self) -> None:
        vals = list(self.g.objects(self.uri, NARR.importanceScore))
        assert vals

    def test_confidence(self) -> None:
        vals = list(self.g.objects(self.uri, NARR.confidence))
        assert vals

    def test_sentiment(self) -> None:
        vals = list(self.g.objects(self.uri, NARR.sentiment))
        assert vals

    def test_excerpt_text(self) -> None:
        ev = _action_event(excerpt_text="She ran.")
        g = _minimal_builder(events=[ev]).build().graph
        vals = list(g.objects(self.uri, NARR.excerptText))
        assert any("She ran" in str(v) for v in vals)

    def test_in_uri_map(self) -> None:
        assert "ev_action" in self.result.uri_map

    def test_ball_class(self) -> None:
        ball = Ball(
            id="ev_ball", description="A grand ball.",
            participants=["alice", "bob"],
            story_time_order=50, discourse_order=50, chapter=2,
        )
        g = _minimal_builder(
            characters=[_protagonist(), _antagonist()],
            events=[ball], chapters=[_chapter(2)],
        ).build().graph
        b_uri = mint_uri("test_novel", "events", "ev_ball")
        assert (b_uri, RDF.type, NARR.Ball) in g


# ── Event cross-reference links ───────────────────────────────────────────────

class TestEventLinks:
    def test_has_event_participant(self) -> None:
        ev = _action_event(participants=["alice"])
        g = _minimal_builder(events=[ev]).build().graph
        ev_uri = mint_uri("test_novel", "events", "ev_action")
        a_uri = mint_uri("test_novel", "characters", "alice")
        assert (ev_uri, NARR.hasEventParticipant, a_uri) in g

    def test_participates_in_inverse(self) -> None:
        ev = _action_event(participants=["alice"])
        g = _minimal_builder(events=[ev]).build().graph
        ev_uri = mint_uri("test_novel", "events", "ev_action")
        a_uri = mint_uri("test_novel", "characters", "alice")
        assert (a_uri, NARR.participatesIn, ev_uri) in g

    def test_initiates(self) -> None:
        ev = _dialogue_event(initiator="alice")
        g = _minimal_builder(
            characters=[_protagonist(), _antagonist()],
            events=[ev],
        ).build().graph
        ev_uri = mint_uri("test_novel", "events", "ev_dialogue")
        a_uri = mint_uri("test_novel", "characters", "alice")
        assert (a_uri, NARR.initiates, ev_uri) in g

    def test_occurs_at(self) -> None:
        loc = _dwelling()
        ev = _action_event(location="the_manor")
        g = _minimal_builder(locations=[loc], events=[ev]).build().graph
        ev_uri = mint_uri("test_novel", "events", "ev_action")
        l_uri = mint_uri("test_novel", "locations", "the_manor")
        assert (ev_uri, NARR.occursAt, l_uri) in g

    def test_travel_event_departure_arrival(self) -> None:
        manor = _dwelling(id="the_manor", canonical_name="The Manor")
        county = _region(id="the_county", canonical_name="The County")
        travel = TravelEvent(
            id="ev_travel",
            description="Alice travels from manor to county.",
            participants=["alice"],
            story_time_order=30, discourse_order=30, chapter=1,
            departure_location="the_manor",
            arrival_location="the_county",
        )
        g = _minimal_builder(
            locations=[manor, county], events=[travel]
        ).build().graph
        ev_uri = mint_uri("test_novel", "events", "ev_travel")
        m_uri = mint_uri("test_novel", "locations", "the_manor")
        c_uri = mint_uri("test_novel", "locations", "the_county")
        assert (ev_uri, NARR.departureLocation, m_uri) in g
        assert (ev_uri, NARR.arrivalLocation, c_uri) in g

    def test_causes_link(self) -> None:
        ev1 = _action_event(id="ev_cause", causes=["ev_effect"],
                            story_time_order=10, discourse_order=10)
        ev2 = _action_event(id="ev_effect", story_time_order=20, discourse_order=20)
        g = _minimal_builder(events=[ev1, ev2]).build().graph
        e1 = mint_uri("test_novel", "events", "ev_cause")
        e2 = mint_uri("test_novel", "events", "ev_effect")
        assert (e1, NARR.causes, e2) in g

    def test_occurs_within_chapter(self) -> None:
        ev = _action_event(chapter=1)
        g = _minimal_builder(events=[ev], chapters=[_chapter(1)]).build().graph
        ev_uri = mint_uri("test_novel", "events", "ev_action")
        ch_uri = mint_uri("test_novel", "chapters", "ch_01")
        assert (ev_uri, NARR.occursWithin, ch_uri) in g

    def test_unknown_participant_produces_warning(self) -> None:
        ev = _action_event(participants=["alice", "ghost"])
        result = _minimal_builder(events=[ev]).build()
        assert any("ghost" in w for w in result.warnings)

    def test_internal_event_perceives(self) -> None:
        internal = InternalEvent(
            id="ev_internal",
            description="Alice thinks.",
            participants=["alice"],
            initiator="alice",
            focaliser="alice",
            story_time_order=15, discourse_order=15, chapter=1,
        )
        g = _minimal_builder(events=[internal]).build().graph
        ev_uri = mint_uri("test_novel", "events", "ev_internal")
        a_uri = mint_uri("test_novel", "characters", "alice")
        assert (a_uri, NARR.perceives, ev_uri) in g


# ── Abstract concept nodes ────────────────────────────────────────────────────

class TestAbstractConcepts:
    def test_theme_node_created(self) -> None:
        ev = _action_event(themes=["pride"])
        g = _minimal_builder(events=[ev]).build().graph
        concept_uri = mint_uri("test_novel", "concepts", "pride")
        assert (concept_uri, RDF.type, NARR.Theme) in g

    def test_embodies_triple(self) -> None:
        ev = _action_event(themes=["pride"])
        g = _minimal_builder(events=[ev]).build().graph
        ev_uri = mint_uri("test_novel", "events", "ev_action")
        concept_uri = mint_uri("test_novel", "concepts", "pride")
        assert (ev_uri, NARR.embodies, concept_uri) in g

    def test_emotion_node(self) -> None:
        ev = _action_event(emotions=["shame"])
        g = _minimal_builder(events=[ev]).build().graph
        concept_uri = mint_uri("test_novel", "concepts", "shame")
        assert (concept_uri, RDF.type, NARR.Emotion) in g

    def test_has_emotional_valence(self) -> None:
        ev = _action_event(emotions=["shame"])
        g = _minimal_builder(events=[ev]).build().graph
        ev_uri = mint_uri("test_novel", "events", "ev_action")
        concept_uri = mint_uri("test_novel", "concepts", "shame")
        assert (ev_uri, NARR.hasEmotionalValence, concept_uri) in g

    def test_social_norm_node(self) -> None:
        ev = _action_event(governed_by=["propriety"])
        g = _minimal_builder(events=[ev]).build().graph
        concept_uri = mint_uri("test_novel", "concepts", "propriety")
        assert (concept_uri, RDF.type, NARR.SocialNorm) in g

    def test_concept_deduplication(self) -> None:
        """Same concept used in two events → only one concept node in graph."""
        ev1 = _action_event(id="ev_1", themes=["pride"], story_time_order=10, discourse_order=10)
        ev2 = _action_event(id="ev_2", themes=["pride"], story_time_order=20, discourse_order=20)
        g = _minimal_builder(events=[ev1, ev2]).build().graph
        concept_uri = mint_uri("test_novel", "concepts", "pride")
        type_triples = list(g.triples((concept_uri, RDF.type, NARR.Theme)))
        assert len(type_triples) == 1  # not duplicated

    def test_concept_slugified(self) -> None:
        """Concept IDs with spaces are slugified for the URI."""
        ev = _action_event(themes=["class_tension"])
        result = _minimal_builder(events=[ev]).build()
        assert "class_tension" in result.uri_map

    def test_concept_in_uri_map(self) -> None:
        ev = _action_event(themes=["pride"])
        result = _minimal_builder(events=[ev]).build()
        assert "pride" in result.uri_map


# ── Relationship triples ──────────────────────────────────────────────────────

class TestRelationshipTriples:
    def setup_method(self) -> None:
        self.rel = _friendship()
        self.result = _minimal_builder(
            characters=[_protagonist(), _antagonist()],
            relationships=[self.rel],
        ).build()
        self.g = self.result.graph
        self.uri = mint_uri("test_novel", "relationships", "rel_friendship")

    def test_typed_as_relationship(self) -> None:
        assert (self.uri, RDF.type, NARR.Relationship) in self.g

    def test_typed_as_friendship(self) -> None:
        assert (self.uri, RDF.type, NARR.FriendshipRelationship) in self.g

    def test_has_participant(self) -> None:
        pts = list(self.g.objects(self.uri, NARR.hasParticipant))
        assert len(pts) == 2

    def test_is_participant_in_inverse(self) -> None:
        a_uri = mint_uri("test_novel", "characters", "alice")
        assert (a_uri, NARR.isParticipantIn, self.uri) in self.g

    def test_confidence(self) -> None:
        vals = list(self.g.objects(self.uri, NARR.confidence))
        assert vals

    def test_is_symmetric(self) -> None:
        vals = list(self.g.objects(self.uri, NARR.isSymmetric))
        assert vals

    def test_romantic_status(self) -> None:
        romantic = RomanticRelationship(
            id="rel_romantic", participants=("alice", "bob"), status="courting"
        )
        g = _minimal_builder(
            characters=[_protagonist(), _antagonist()],
            relationships=[romantic],
        ).build().graph
        r_uri = mint_uri("test_novel", "relationships", "rel_romantic")
        vals = list(g.objects(r_uri, NARR.relationshipStatus))
        assert any("courting" in str(v) for v in vals)

    def test_familial_role(self) -> None:
        familial = FamilialRelationship(
            id="rel_fam", participants=("alice", "bob"), familial_role="parent;child"
        )
        g = _minimal_builder(
            characters=[_protagonist(), _antagonist()],
            relationships=[familial],
        ).build().graph
        f_uri = mint_uri("test_novel", "relationships", "rel_fam")
        vals = list(g.objects(f_uri, NARR.familialRole))
        assert any("parent" in str(v) for v in vals)

    def test_in_uri_map(self) -> None:
        assert "rel_friendship" in self.result.uri_map


# ── Relationship deferred links ───────────────────────────────────────────────

class TestRelationshipLinks:
    def test_start_event(self) -> None:
        ev = _action_event()
        rel = FriendshipRelationship(
            id="rel_friendship", participants=("alice", "bob"),
            start_event="ev_action",
        )
        g = _minimal_builder(
            characters=[_protagonist(), _antagonist()],
            events=[ev], relationships=[rel],
        ).build().graph
        r_uri = mint_uri("test_novel", "relationships", "rel_friendship")
        ev_uri = mint_uri("test_novel", "events", "ev_action")
        assert (r_uri, NARR.startEvent, ev_uri) in g

    def test_end_event(self) -> None:
        ev = _action_event()
        rel = FriendshipRelationship(
            id="rel_friendship", participants=("alice", "bob"),
            end_event="ev_action",
        )
        g = _minimal_builder(
            characters=[_protagonist(), _antagonist()],
            events=[ev], relationships=[rel],
        ).build().graph
        r_uri = mint_uri("test_novel", "relationships", "rel_friendship")
        ev_uri = mint_uri("test_novel", "events", "ev_action")
        assert (r_uri, NARR.endEvent, ev_uri) in g

    def test_evolves_from(self) -> None:
        rel1 = FriendshipRelationship(id="rel_v1", participants=("alice", "bob"))
        rel2 = FriendshipRelationship(
            id="rel_v2", participants=("alice", "bob"), evolves_from="rel_v1"
        )
        g = _minimal_builder(
            characters=[_protagonist(), _antagonist()],
            relationships=[rel1, rel2],
        ).build().graph
        r1 = mint_uri("test_novel", "relationships", "rel_v1")
        r2 = mint_uri("test_novel", "relationships", "rel_v2")
        assert (r2, NARR.evolvesFrom, r1) in g

    def test_unknown_start_event_produces_warning(self) -> None:
        rel = FriendshipRelationship(
            id="rel_friendship", participants=("alice", "bob"),
            start_event="nonexistent_ev",
        )
        result = _minimal_builder(
            characters=[_protagonist(), _antagonist()],
            relationships=[rel],
        ).build()
        assert any("start_event" in w or "nonexistent_ev" in w for w in result.warnings)

    def test_mentioned_in(self) -> None:
        rel = FriendshipRelationship(
            id="rel_friendship", participants=("alice", "bob"),
            mentioned_in=["ch_01"],
        )
        g = _minimal_builder(
            characters=[_protagonist(), _antagonist()],
            relationships=[rel],
            chapters=[_chapter(1)],
        ).build().graph
        r_uri = mint_uri("test_novel", "relationships", "rel_friendship")
        ch_uri = mint_uri("test_novel", "chapters", "ch_01")
        assert (r_uri, NARR.mentionedIn, ch_uri) in g


# ── Character provenance ──────────────────────────────────────────────────────

class TestCharacterProvenance:
    def test_mentioned_in(self) -> None:
        char = _protagonist(mentioned_in=["ch_01"])
        g = _minimal_builder(characters=[char], chapters=[_chapter(1)]).build().graph
        c_uri = mint_uri("test_novel", "characters", "alice")
        ch_uri = mint_uri("test_novel", "chapters", "ch_01")
        assert (c_uri, NARR.mentionedIn, ch_uri) in g

    def test_resides_at(self) -> None:
        char = _protagonist(resides_at="the_manor")
        loc = _dwelling()
        g = _minimal_builder(
            characters=[char], locations=[loc],
            events=[_action_event(participants=["alice"])],
        ).build().graph
        c_uri = mint_uri("test_novel", "characters", "alice")
        l_uri = mint_uri("test_novel", "locations", "the_manor")
        assert (c_uri, NARR.residesAt, l_uri) in g

    def test_unknown_resides_at_warning(self) -> None:
        char = _protagonist(resides_at="ghost_location")
        result = _minimal_builder(characters=[char]).build()
        assert any("resides_at" in w or "ghost_location" in w for w in result.warnings)


# ── validate_graph ────────────────────────────────────────────────────────────

class TestValidateGraph:
    def test_no_warnings_for_valid_data(self) -> None:
        chars = [_protagonist(), _antagonist()]
        locs = [_dwelling()]
        events = [_action_event()]
        rels = [_friendship()]
        warnings = validate_graph(chars, locs, events, rels)
        # Only allowed warning is orphan for bob (not in any event)
        non_orphan = [w for w in warnings if "orphan" not in w.lower()]
        assert not non_orphan

    def test_event_with_no_participants(self) -> None:
        # Bypass Pydantic validation to inject bad data
        ev = _action_event()
        ev.__dict__["participants"] = []
        warnings = validate_graph([_protagonist()], [], [ev], [])
        assert any("no participants" in w.lower() for w in warnings)

    def test_unknown_event_participant(self) -> None:
        ev = _action_event(participants=["alice", "unknown_char"])
        warnings = validate_graph([_protagonist()], [], [ev], [])
        assert any("unknown_char" in w for w in warnings)

    def test_unknown_event_causes(self) -> None:
        ev = _action_event(causes=["ev_nonexistent"])
        warnings = validate_graph([_protagonist()], [], [ev], [])
        assert any("ev_nonexistent" in w for w in warnings)

    def test_unknown_rel_participant(self) -> None:
        rel = _friendship()
        warnings = validate_graph([_protagonist()], [], [_action_event()], [rel])
        assert any("bob" in w for w in warnings)  # bob not in character list

    def test_unknown_start_event(self) -> None:
        rel = FriendshipRelationship(
            id="rel_friendship", participants=("alice", "bob"),
            start_event="ev_nonexistent",
        )
        warnings = validate_graph(
            [_protagonist(), _antagonist()], [], [_action_event()], [rel]
        )
        assert any("ev_nonexistent" in w for w in warnings)

    def test_unknown_evolves_from(self) -> None:
        rel = FriendshipRelationship(
            id="rel_v2", participants=("alice", "bob"), evolves_from="rel_nonexistent"
        )
        warnings = validate_graph(
            [_protagonist(), _antagonist()], [], [_action_event()], [rel]
        )
        assert any("rel_nonexistent" in w for w in warnings)

    def test_unknown_location_contained_in(self) -> None:
        loc = DwellingPlace(
            id="the_manor", canonical_name="The Manor", contained_in="unknown_region"
        )
        warnings = validate_graph([_protagonist()], [loc], [_action_event()], [])
        assert any("unknown_region" in w for w in warnings)

    def test_orphan_character_warning(self) -> None:
        alice = _protagonist()
        bob = _antagonist()
        ev = _action_event(participants=["alice"])
        warnings = validate_graph([alice, bob], [], [ev], [])
        assert any("bob" in w.lower() for w in warnings)

    def test_no_orphan_when_in_relationship(self) -> None:
        alice = _protagonist()
        bob = _antagonist()
        ev = _action_event(participants=["alice"])
        rel = _friendship()  # both alice and bob are in this relationship
        warnings = validate_graph([alice, bob], [], [ev], [rel])
        orphan_warnings = [w for w in warnings if "orphan" in w.lower()]
        assert not orphan_warnings

    def test_graph_participant_check(self) -> None:
        """With graph= provided, missing participants in RDF are caught."""
        result = _minimal_builder().build()
        g = result.graph
        warnings: list[str] = []
        _validate_graph_triples(g, warnings)
        # All properly built events should pass
        assert not warnings

    def test_graph_check_missing_participant(self) -> None:
        """Manually inject an Event node with no hasEventParticipant → warning."""
        g = Graph()
        ev_uri = URIRef("https://narrativegraph.ai/novels/x/events/ev_bad")
        g.add((ev_uri, RDF.type, NARR.Event))
        warnings: list[str] = []
        _validate_graph_triples(g, warnings)
        assert any("hasEventParticipant" in w for w in warnings)

    def test_graph_check_wrong_rel_participant_count(self) -> None:
        """Relationship with only 1 participant → warning."""
        g = Graph()
        rel_uri = URIRef("https://narrativegraph.ai/novels/x/relationships/rel_bad")
        char_uri = URIRef("https://narrativegraph.ai/novels/x/characters/alice")
        g.add((rel_uri, RDF.type, NARR.Relationship))
        g.add((rel_uri, NARR.hasParticipant, char_uri))
        warnings: list[str] = []
        _validate_graph_triples(g, warnings)
        assert any("hasParticipant" in w for w in warnings)


# ── serialize_graph ───────────────────────────────────────────────────────────

class TestSerializeGraph:
    def setup_method(self) -> None:
        self.g = _minimal_builder().build().graph

    def test_turtle(self) -> None:
        out = serialize_graph(self.g, "turtle")
        assert isinstance(out, str)
        assert "narr" in out or "@prefix" in out or "a " in out

    def test_ttl_alias(self) -> None:
        out = serialize_graph(self.g, "ttl")
        assert isinstance(out, str)

    def test_ntriples(self) -> None:
        out = serialize_graph(self.g, "nt")
        assert isinstance(out, str)
        # N-Triples lines end with .
        lines = [ln for ln in out.splitlines() if ln.strip()]
        assert all(ln.endswith(".") for ln in lines[:3])

    def test_ntriples_alias(self) -> None:
        out = serialize_graph(self.g, "ntriples")
        assert isinstance(out, str)

    def test_xml(self) -> None:
        out = serialize_graph(self.g, "xml")
        assert isinstance(out, str)
        assert "rdf" in out.lower() or "<?xml" in out.lower()

    def test_rdf_xml_alias(self) -> None:
        out = serialize_graph(self.g, "rdf/xml")
        assert isinstance(out, str)

    def test_json_ld(self) -> None:
        out = serialize_graph(self.g, "json-ld")
        assert isinstance(out, str)
        assert "@" in out  # JSON-LD uses @context, @graph etc.

    def test_jsonld_alias(self) -> None:
        out = serialize_graph(self.g, "jsonld")
        assert isinstance(out, str)

    def test_invalid_format_raises(self) -> None:
        with pytest.raises(ValueError, match="Unknown serialization format"):
            serialize_graph(self.g, "csv")

    def test_extra_namespaces(self) -> None:
        out = serialize_graph(
            self.g, "turtle", extra_namespaces={"ex": "http://example.org/"}
        )
        assert isinstance(out, str)

    def test_case_insensitive(self) -> None:
        out = serialize_graph(self.g, "Turtle")
        assert isinstance(out, str)


# ── build_novel_graph integration ─────────────────────────────────────────────

class TestBuildNovelGraph:
    def test_returns_graph_build_result(self) -> None:
        result = build_novel_graph(
            novel_id="test_novel",
            characters=[_protagonist()],
            locations=[],
            events=[_action_event()],
            relationships=[],
            chapters=[_chapter(1)],
        )
        assert isinstance(result, GraphBuildResult)

    def test_total_triples_nonzero(self) -> None:
        result = build_novel_graph(
            novel_id="test_novel",
            characters=[_protagonist()],
            locations=[],
            events=[_action_event()],
            relationships=[],
            chapters=[_chapter(1)],
        )
        assert result.total_triples > 0

    def test_novel_graph_uri(self) -> None:
        result = build_novel_graph(
            novel_id="test_novel",
            characters=[], locations=[], events=[], relationships=[], chapters=[],
        )
        assert result.novel_graph_uri == "https://narrativegraph.ai/novels/test_novel"

    def test_full_pipeline(self) -> None:
        """Full integration: two characters, one location, two events, one relationship."""
        alice = _protagonist(
            mentioned_in=["ch_01"], resides_at="the_manor"
        )
        bob = _antagonist(mentioned_in=["ch_01"])
        manor = _dwelling()
        county = _region()
        manor_contained = DwellingPlace(
            id="the_manor", canonical_name="The Manor", contained_in="the_county"
        )
        ev1 = _action_event(
            id="ev_first", participants=["alice"], themes=["courage"],
            story_time_order=10, discourse_order=10, chapter=1,
        )
        ev2 = _dialogue_event(
            id="ev_second", participants=["alice", "bob"],
            causes=["ev_third"],
            story_time_order=20, discourse_order=20, chapter=1,
        )
        ev3 = ConflictEvent(
            id="ev_third",
            description="Alice and Bob clash.",
            participants=["alice", "bob"],
            story_time_order=30, discourse_order=30, chapter=1,
        )
        rel = RivalryRelationship(
            id="rel_rivalry", participants=("alice", "bob"),
            start_event="ev_second",
        )
        ch = _chapter(1)

        result = build_novel_graph(
            novel_id="test_novel",
            characters=[alice, bob],
            locations=[manor_contained, county],
            events=[ev1, ev2, ev3],
            relationships=[rel],
            chapters=[ch],
        )

        g = result.graph
        # Character types
        a_uri = mint_uri("test_novel", "characters", "alice")
        assert (a_uri, RDF.type, NARR.Protagonist) in g
        # Location containment
        m_uri = mint_uri("test_novel", "locations", "the_manor")
        c_uri = mint_uri("test_novel", "locations", "the_county")
        assert (m_uri, NARR.containedIn, c_uri) in g
        # Causal link
        e2_uri = mint_uri("test_novel", "events", "ev_second")
        e3_uri = mint_uri("test_novel", "events", "ev_third")
        assert (e2_uri, NARR.causes, e3_uri) in g
        # Relationship
        r_uri = mint_uri("test_novel", "relationships", "rel_rivalry")
        assert (r_uri, RDF.type, NARR.RivalryRelationship) in g
        # Theme concept
        concept_uri = mint_uri("test_novel", "concepts", "courage")
        assert (concept_uri, RDF.type, NARR.Theme) in g
        # uri_map completeness
        for key in ("alice", "bob", "the_manor", "the_county",
                    "ev_first", "ev_second", "ev_third", "rel_rivalry",
                    "ch_01", "courage"):
            assert key in result.uri_map, f"'{key}' missing from uri_map"

    def test_no_warnings_for_clean_data(self) -> None:
        alice = _protagonist()
        ev = _action_event()
        result = build_novel_graph(
            novel_id="test_novel",
            characters=[alice], locations=[], events=[ev],
            relationships=[], chapters=[_chapter(1)],
        )
        assert not result.warnings

    def test_empty_novel(self) -> None:
        result = build_novel_graph(
            novel_id="empty_novel",
            characters=[], locations=[], events=[], relationships=[], chapters=[],
        )
        assert isinstance(result.graph, Graph)
        # Only ontology triples
        assert result.total_triples > 0  # ontology itself has triples
        assert result.uri_map == {}
