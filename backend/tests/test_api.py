"""
Integration tests for the NarrativeGraph REST API.

These tests use FastAPI's TestClient (synchronous) and test the full request/
response cycle including routing, validation, and in-memory store behaviour.

No real LLM calls are made — extraction is mocked at the store level so that
data-layer endpoints can be exercised with known fixtures.

Run with:
    ANTHROPIC_API_KEY=test PYTHONPATH=. python3 -m pytest tests/test_api.py -v
"""

from __future__ import annotations

import io
import json
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.requests import ProcessingStatus
from app.store import NovelStore, NovelState, get_store

# ── Shared client ─────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_upload_file(text: str = "Chapter 1\nOnce upon a time.") -> dict:
    """Return kwargs suitable for client.post(..., files=..., data=...)"""
    return {
        "files": {"file": ("novel.txt", io.BytesIO(text.encode()), "text/plain")},
    }


def _inject_completed_novel(
    store: NovelStore,
    novel_id: str = "test_novel_001",
    title: str = "Test Novel",
) -> NovelState:
    """
    Insert a fully-built NovelState with mock extraction result and RDF graph
    directly into the store, bypassing the real extraction pipeline.
    """
    from rdflib import Graph, Literal, URIRef
    from rdflib.namespace import RDF, RDFS, XSD
    from app.graph.ontology import NARRATIVE as NARR

    # Build minimal mock entities
    from app.models.entities import Protagonist, DwellingPlace
    from app.models.events import DialogueEvent
    from app.models.relationships import FamilialRelationship

    alice = Protagonist(
        id="alice",
        canonical_name="Alice",
        character_type="Protagonist",
        first_appearance_chapter=1,
    )
    bob = Protagonist(
        id="bob",
        canonical_name="Bob",
        character_type="Protagonist",
        first_appearance_chapter=1,
    )
    home = DwellingPlace(
        id="home",
        canonical_name="Home",
        location_type="DwellingPlace",
        first_appearance_chapter=1,
    )
    ev1 = DialogueEvent(
        id="ev_greeting",
        event_type="DialogueEvent",
        description="Alice greets Bob",
        participants=["alice", "bob"],
        chapter=1,
        story_time_order=1,
        discourse_order=1,
        importance_score=0.8,
    )
    ev2 = DialogueEvent(
        id="ev_farewell",
        event_type="DialogueEvent",
        description="Bob says goodbye to Alice",
        participants=["bob", "alice"],
        chapter=1,
        story_time_order=2,
        discourse_order=2,
        importance_score=0.5,
    )
    rel1 = FamilialRelationship(
        id="rel_alice_bob",
        relationship_type="FamilialRelationship",
        participants=["alice", "bob"],
        description="Alice and Bob are siblings",
    )

    # Simple namespace object — avoids dataclass closure issues
    class _Ns:
        pass

    result = _Ns()
    result.novel_id = novel_id  # type: ignore[attr-defined]
    result.characters = [alice, bob]  # type: ignore[attr-defined]
    result.locations = [home]  # type: ignore[attr-defined]
    result.events = [ev1, ev2]  # type: ignore[attr-defined]
    result.relationships = [rel1]  # type: ignore[attr-defined]
    result.warnings = []  # type: ignore[attr-defined]

    # --- Minimal RDF graph ---
    _BASE = f"https://narrativegraph.ai/novels/{novel_id}"
    g = Graph()
    g.bind("narr", NARR)

    alice_uri = URIRef(f"{_BASE}/characters/alice")
    bob_uri = URIRef(f"{_BASE}/characters/bob")
    ev_uri = URIRef(f"{_BASE}/events/ev_greeting")

    for uri, label, cls in [
        (alice_uri, "Alice", NARR.Protagonist),
        (bob_uri, "Bob", NARR.Protagonist),
        (ev_uri, "Alice greets Bob", NARR.DialogueEvent),
    ]:
        g.add((uri, RDF.type, cls))
        g.add((uri, RDFS.label, Literal(label, datatype=XSD.string)))

    g.add((alice_uri, NARR.hasEventParticipant, ev_uri))
    g.add((bob_uri, NARR.hasEventParticipant, ev_uri))

    # --- Insert into store ---
    state = store.create(novel_id, title, None)
    state.extraction_result = result
    state.graph = g
    state.status = ProcessingStatus.COMPLETE
    state.progress = 1.0

    return state


# ── Test: novel upload ────────────────────────────────────────────────────────


class TestNovelUpload:
    def test_returns_202(self, client: TestClient) -> None:
        with patch("app.routes.novels._run_extraction"):
            resp = client.post(
                "/api/v1/novels/upload",
                **_make_upload_file(),
            )
        assert resp.status_code == 202

    def test_response_has_novel_id(self, client: TestClient) -> None:
        with patch("app.routes.novels._run_extraction"):
            resp = client.post("/api/v1/novels/upload", **_make_upload_file())
        body = resp.json()
        assert "novel_id" in body
        assert len(body["novel_id"]) == 32  # uuid4 hex

    def test_title_query_param(self, client: TestClient) -> None:
        with patch("app.routes.novels._run_extraction"):
            resp = client.post(
                "/api/v1/novels/upload?title=My+Book",
                **_make_upload_file(),
            )
        assert resp.json()["title"] == "My Book"

    def test_filename_used_as_title_fallback(self, client: TestClient) -> None:
        with patch("app.routes.novels._run_extraction"):
            resp = client.post(
                "/api/v1/novels/upload",
                files={"file": ("pride_and_prejudice.txt", io.BytesIO(b"text"), "text/plain")},
            )
        assert resp.json()["title"] == "Pride And Prejudice"

    def test_empty_file_rejected(self, client: TestClient) -> None:
        resp = client.post(
            "/api/v1/novels/upload",
            files={"file": ("empty.txt", io.BytesIO(b"   "), "text/plain")},
        )
        assert resp.status_code == 422

    def test_non_utf8_rejected(self, client: TestClient) -> None:
        resp = client.post(
            "/api/v1/novels/upload",
            files={"file": ("bad.txt", io.BytesIO(b"\xff\xfe invalid"), "text/plain")},
        )
        assert resp.status_code == 422


# ── Test: status endpoint ─────────────────────────────────────────────────────


class TestStatus:
    def test_404_unknown_novel(self, client: TestClient) -> None:
        resp = client.get("/api/v1/novels/does_not_exist/status")
        assert resp.status_code == 404

    def test_returns_status_for_known_novel(self, client: TestClient) -> None:
        store = get_store()
        state = store.create("status_test_001", "Status Test", None)
        state.status = ProcessingStatus.EXTRACTING
        state.progress = 0.5

        resp = client.get("/api/v1/novels/status_test_001/status")
        assert resp.status_code == 200
        body = resp.json()
        assert body["novel_id"] == "status_test_001"
        assert body["status"] == "extracting"
        assert body["progress"] == 0.5

    def test_complete_status(self, client: TestClient) -> None:
        store = get_store()
        _inject_completed_novel(store, "status_complete_001", "Complete Novel")
        resp = client.get("/api/v1/novels/status_complete_001/status")
        assert resp.status_code == 200
        assert resp.json()["status"] == "complete"
        assert resp.json()["progress"] == 1.0


# ── Test: list novels ─────────────────────────────────────────────────────────


class TestListNovels:
    def test_returns_list(self, client: TestClient) -> None:
        resp = client.get("/api/v1/novels")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_includes_injected_novel(self, client: TestClient) -> None:
        store = get_store()
        _inject_completed_novel(store, "list_test_001", "List Test Novel")
        resp = client.get("/api/v1/novels")
        ids = [n["novel_id"] for n in resp.json()]
        assert "list_test_001" in ids


# ── Test: delete novel ────────────────────────────────────────────────────────


class TestDeleteNovel:
    def test_404_unknown(self, client: TestClient) -> None:
        resp = client.delete("/api/v1/novels/ghost_novel")
        assert resp.status_code == 404

    def test_delete_removes_novel(self, client: TestClient) -> None:
        store = get_store()
        store.create("to_delete_001", "To Delete", None)
        resp = client.delete("/api/v1/novels/to_delete_001")
        assert resp.status_code == 204
        assert store.get("to_delete_001") is None


# ── Test: graph endpoints ─────────────────────────────────────────────────────


class TestGraphEndpoints:
    @pytest.fixture(autouse=True)
    def inject(self) -> None:
        store = get_store()
        _inject_completed_novel(store, "graph_test_001", "Graph Test")

    def test_get_graph_200(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001")
        assert resp.status_code == 200
        body = resp.json()
        assert "nodes" in body
        assert "edges" in body
        assert len(body["nodes"]) >= 1

    def test_graph_nodes_have_required_fields(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001")
        node = resp.json()["nodes"][0]
        for field in ("id", "label", "type", "group"):
            assert field in node, f"Missing field: {field}"

    def test_graph_edges_have_required_fields(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001")
        edges = resp.json()["edges"]
        if edges:
            edge = edges[0]
            for field in ("id", "source", "target", "type", "label"):
                assert field in edge, f"Missing edge field: {field}"

    def test_get_stats_200(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/stats")
        assert resp.status_code == 200
        body = resp.json()
        assert "node_count" in body
        assert "edge_count" in body
        assert "triple_count" in body

    def test_404_unknown_novel(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/no_such_novel")
        assert resp.status_code == 404

    def test_get_characters_200(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/characters")
        assert resp.status_code == 200
        chars = resp.json()
        assert len(chars) == 2
        names = {c["canonical_name"] for c in chars}
        assert "Alice" in names
        assert "Bob" in names

    def test_get_events_200(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/events")
        assert resp.status_code == 200
        events = resp.json()
        assert len(events) == 2

    def test_events_filter_by_chapter(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/events?chapter=1")
        assert resp.status_code == 200
        assert len(resp.json()) == 2

    def test_events_filter_by_chapter_no_results(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/events?chapter=99")
        assert resp.status_code == 200
        assert len(resp.json()) == 0

    def test_events_filter_by_character(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/events?character=alice")
        assert resp.status_code == 200
        events = resp.json()
        # Both ev_greeting and ev_farewell include alice as participant
        assert len(events) == 2
        ids = {e["id"] for e in events}
        assert "ev_greeting" in ids
        assert "ev_farewell" in ids

    def test_events_filter_by_min_importance(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/events?min_importance=0.7")
        assert resp.status_code == 200
        events = resp.json()
        assert all(e["importance_score"] >= 0.7 for e in events)

    def test_events_filter_by_event_type(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/events?event_type=DialogueEvent")
        assert resp.status_code == 200
        assert len(resp.json()) == 2

    def test_get_relationships_200(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/relationships")
        assert resp.status_code == 200
        assert len(resp.json()) == 1

    def test_relationships_filter_by_character(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/relationships?character=alice")
        assert resp.status_code == 200
        assert len(resp.json()) == 1

    def test_relationships_filter_by_character_miss(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/relationships?character=charlie")
        assert resp.status_code == 200
        assert len(resp.json()) == 0

    def test_relationships_filter_by_type(self, client: TestClient) -> None:
        resp = client.get(
            "/api/v1/graph/graph_test_001/relationships?relationship_type=FamilialRelationship"
        )
        assert resp.status_code == 200
        assert len(resp.json()) == 1

    def test_get_timeline_200(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/timeline")
        assert resp.status_code == 200
        events = resp.json()
        assert len(events) == 2
        # Verify ascending story_time_order
        orders = [e.get("story_time_order") or 0 for e in events]
        assert orders == sorted(orders)

    def test_export_rdf_turtle(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/export/rdf?format=turtle")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/turtle")
        assert "@prefix" in resp.text or "PREFIX" in resp.text or "<" in resp.text

    def test_export_rdf_nt(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/export/rdf?format=nt")
        assert resp.status_code == 200

    def test_export_rdf_bad_format(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/export/rdf?format=badformat")
        assert resp.status_code == 400

    def test_export_json(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/export/json")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("application/json")
        body = json.loads(resp.content)
        assert "characters" in body
        assert "events" in body
        assert "relationships" in body
        assert "locations" in body

    def test_export_json_attachment(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/graph_test_001/export/json")
        assert "attachment" in resp.headers.get("content-disposition", "")


# ── Test: 425 before extraction complete ─────────────────────────────────────


class TestTooEarly:
    def test_graph_425_pending(self, client: TestClient) -> None:
        store = get_store()
        store.create("pending_novel_001", "Pending", None)
        resp = client.get("/api/v1/graph/pending_novel_001")
        assert resp.status_code == 425

    def test_characters_425_pending(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/pending_novel_001/characters")
        assert resp.status_code == 425


# ── Test: SPARQL endpoints ────────────────────────────────────────────────────


class TestSparqlEndpoints:
    @pytest.fixture(autouse=True)
    def inject(self) -> None:
        store = get_store()
        _inject_completed_novel(store, "sparql_test_001", "SPARQL Test")

    def test_list_prefixes(self, client: TestClient) -> None:
        resp = client.get("/api/v1/sparql/prefixes")
        assert resp.status_code == 200
        prefixes = resp.json()
        assert "narr" in prefixes
        assert "rdf" in prefixes
        assert "rdfs" in prefixes

    def test_sparql_query_select(self, client: TestClient) -> None:
        resp = client.post(
            "/api/v1/sparql/query",
            json={
                "query": "SELECT ?s WHERE { ?s a ?t } LIMIT 5",
                "novel_id": "sparql_test_001",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert "columns" in body
        assert "rows" in body
        assert "row_count" in body

    def test_sparql_query_write_rejected(self, client: TestClient) -> None:
        resp = client.post(
            "/api/v1/sparql/query",
            json={
                "query": "INSERT DATA { <http://x> <http://y> <http://z> }",
                "novel_id": "sparql_test_001",
            },
        )
        assert resp.status_code == 400

    def test_sparql_query_missing_novel(self, client: TestClient) -> None:
        resp = client.post(
            "/api/v1/sparql/query",
            json={"query": "SELECT ?s WHERE { ?s ?p ?o } LIMIT 1", "novel_id": "ghost"},
        )
        assert resp.status_code == 404

    def test_sparql_query_no_novel_id_uses_first_available(
        self, client: TestClient
    ) -> None:
        resp = client.post(
            "/api/v1/sparql/query",
            json={"query": "SELECT ?s WHERE { ?s ?p ?o } LIMIT 1"},
        )
        assert resp.status_code == 200

    def test_sparql_library(self, client: TestClient) -> None:
        resp = client.get("/api/v1/sparql/library")
        assert resp.status_code == 200
        queries = resp.json()
        assert isinstance(queries, list)
        assert len(queries) == 10

    def test_sparql_library_entry_shape(self, client: TestClient) -> None:
        resp = client.get("/api/v1/sparql/library")
        entry = resp.json()[0]
        assert "name" in entry
        assert "slug" in entry
        assert "description" in entry
        assert "parameters" in entry
        assert "sparql" in entry


# ── Test: ontology download ───────────────────────────────────────────────────


class TestOntologyDownload:
    def test_returns_turtle(self, client: TestClient) -> None:
        resp = client.get("/api/v1/graph/ontology?format=turtle")
        # Will return 503 if ontology file is absent; that's acceptable in CI
        assert resp.status_code in (200, 503)
        if resp.status_code == 200:
            assert "attachment" in resp.headers.get("content-disposition", "")


# ── Test: in-memory store ─────────────────────────────────────────────────────


class TestNovelStore:
    def test_create_and_get(self) -> None:
        store = NovelStore()
        state = store.create("abc", "My Book", "Author")
        assert state.novel_id == "abc"
        assert store.get("abc") is state

    def test_get_missing_returns_none(self) -> None:
        store = NovelStore()
        assert store.get("missing") is None

    def test_delete(self) -> None:
        store = NovelStore()
        store.create("del", "Del", None)
        assert store.delete("del") is True
        assert store.get("del") is None

    def test_delete_missing_returns_false(self) -> None:
        store = NovelStore()
        assert store.delete("nope") is False

    def test_all_returns_list(self) -> None:
        store = NovelStore()
        store.create("a", None, None)
        store.create("b", None, None)
        assert len(store.all()) == 2

    def test_broadcast_puts_into_queues(self) -> None:
        import asyncio

        store = NovelStore()
        state = store.create("bcast", None, None)
        q: asyncio.Queue = asyncio.Queue()
        state.add_ws_queue(q)
        state.broadcast({"type": "ping"})
        assert not q.empty()
        msg = q.get_nowait()
        assert msg["type"] == "ping"

    def test_remove_ws_queue(self) -> None:
        import asyncio

        store = NovelStore()
        state = store.create("rm_q", None, None)
        q: asyncio.Queue = asyncio.Queue()
        state.add_ws_queue(q)
        state.remove_ws_queue(q)
        state.broadcast({"type": "x"})
        assert q.empty()
