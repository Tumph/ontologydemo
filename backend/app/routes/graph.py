"""
Graph data routes.

GET /api/v1/graph/ontology                   — download the OWL ontology
GET /api/v1/graph/{novel_id}                 — full visualization graph (nodes + edges)
GET /api/v1/graph/{novel_id}/stats           — graph statistics
GET /api/v1/graph/{novel_id}/characters      — all characters
GET /api/v1/graph/{novel_id}/events          — events (filterable)
GET /api/v1/graph/{novel_id}/relationships   — relationships (filterable)
GET /api/v1/graph/{novel_id}/timeline        — events in story-time order
GET /api/v1/graph/{novel_id}/export/rdf      — RDF download (Turtle / JSON-LD / N-Triples / XML)
GET /api/v1/graph/{novel_id}/export/json     — full extraction as JSON download
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.graph.converter import graph_to_visualization
from app.models.enums import EventType, RelationshipType
from app.models.visualization import GraphData, GraphStats
from app.store import get_store

router = APIRouter(prefix="/graph", tags=["graph"])

# ── RDF media types and file extensions ──────────────────────────────────────

_RDF_MEDIA_TYPES: dict[str, str] = {
    "turtle": "text/turtle",
    "ttl": "text/turtle",
    "json-ld": "application/ld+json",
    "jsonld": "application/ld+json",
    "nt": "application/n-triples",
    "ntriples": "application/n-triples",
    "xml": "application/rdf+xml",
    "rdf/xml": "application/rdf+xml",
}

_RDF_EXTENSIONS: dict[str, str] = {
    "turtle": "ttl",
    "ttl": "ttl",
    "json-ld": "jsonld",
    "jsonld": "jsonld",
    "nt": "nt",
    "ntriples": "nt",
    "xml": "rdf",
    "rdf/xml": "rdf",
}


# ── Guard helpers ─────────────────────────────────────────────────────────────


def _require_novel(novel_id: str):
    """Return NovelState or raise 404."""
    state = get_store().get(novel_id)
    if state is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Novel not found")
    return state


def _require_extraction(novel_id: str):
    """Return NovelState; raise 425 if extraction not complete yet."""
    state = _require_novel(novel_id)
    if state.extraction_result is None:
        raise HTTPException(
            status_code=status.HTTP_425_TOO_EARLY,
            detail="Extraction not complete yet. Check /status for progress.",
        )
    return state


def _require_graph(novel_id: str):
    """Return NovelState; raise 425 if RDF graph is not built yet."""
    state = _require_extraction(novel_id)
    if state.graph is None:
        raise HTTPException(
            status_code=status.HTTP_425_TOO_EARLY,
            detail="Graph build not complete yet.",
        )
    return state


# ── Ontology download (literal path — must be registered before /{novel_id}) ─


@router.get(
    "/ontology",
    summary="Download the NarrativeGraph OWL ontology",
    response_class=Response,
    tags=["ontology"],
)
async def download_ontology(
    format: str = Query(
        default="turtle",
        description="Serialization format: turtle (default), xml, nt, json-ld",
    ),
) -> Response:
    """Download the NarrativeGraph OWL 2 ontology in the requested format."""
    from app.graph.builder import serialize_graph
    from app.graph.ontology import load_ontology

    try:
        ontology = load_ontology()
        content = serialize_graph(ontology, format)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    media_type = _RDF_MEDIA_TYPES.get(format.lower(), "text/turtle")
    ext = _RDF_EXTENSIONS.get(format.lower(), "ttl")
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="narrative.{ext}"'},
    )


# ── Graph visualization ───────────────────────────────────────────────────────


@router.get(
    "/{novel_id}",
    response_model=GraphData,
    summary="Get visualization graph for a novel",
)
async def get_graph(novel_id: str) -> GraphData:
    """
    Return all nodes and edges for *novel_id* in the force-graph wire format
    consumed by react-force-graph-2d / react-force-graph-3d.
    """
    state = _require_graph(novel_id)
    return graph_to_visualization(state.graph, novel_id, novel_title=state.title)


@router.get(
    "/{novel_id}/stats",
    response_model=GraphStats,
    summary="Get graph statistics for a novel",
)
async def get_graph_stats(novel_id: str) -> GraphStats:
    """Return triple and entity counts without transferring full node/edge lists."""
    state = _require_graph(novel_id)
    gd = graph_to_visualization(state.graph, novel_id, novel_title=state.title)
    return gd.stats  # type: ignore[return-value]


# ── Entity data endpoints ─────────────────────────────────────────────────────


@router.get(
    "/{novel_id}/characters",
    summary="Get all characters",
)
async def get_characters(novel_id: str) -> list[dict[str, Any]]:
    """Return all extracted characters with their full property set."""
    state = _require_extraction(novel_id)
    from pydantic import TypeAdapter
    from app.models.entities import AnyCharacter

    ta: TypeAdapter[list[AnyCharacter]] = TypeAdapter(list[AnyCharacter])
    return ta.dump_python(state.extraction_result.characters, mode="json")  # type: ignore[union-attr]


@router.get(
    "/{novel_id}/events",
    summary="Get events (filterable)",
)
async def get_events(
    novel_id: str,
    chapter: int | None = Query(default=None, description="Filter by chapter number"),
    character: str | None = Query(default=None, description="Filter by participant character ID"),
    min_importance: float | None = Query(
        default=None, ge=0.0, le=1.0, description="Minimum importance score"
    ),
    event_type: EventType | None = Query(default=None, description="Filter by event type"),
) -> list[dict[str, Any]]:
    """Return extracted events, optionally filtered by chapter, character, importance, or type."""
    state = _require_extraction(novel_id)
    events = list(state.extraction_result.events)  # type: ignore[union-attr]

    if chapter is not None:
        events = [e for e in events if e.chapter == chapter]
    if character is not None:
        events = [e for e in events if character in (e.participants or [])]
    if min_importance is not None:
        events = [
            e for e in events
            if getattr(e, "importance_score", 0.0) >= min_importance
        ]
    if event_type is not None:
        events = [e for e in events if e.event_type == event_type]

    from pydantic import TypeAdapter
    from app.models.events import AnyEvent

    ta: TypeAdapter[list[AnyEvent]] = TypeAdapter(list[AnyEvent])
    return ta.dump_python(events, mode="json")


@router.get(
    "/{novel_id}/relationships",
    summary="Get relationships (filterable)",
)
async def get_relationships(
    novel_id: str,
    character: str | None = Query(default=None, description="Filter by participant character ID"),
    relationship_type: RelationshipType | None = Query(
        default=None, description="Filter by relationship type"
    ),
) -> list[dict[str, Any]]:
    """Return extracted relationships, optionally filtered by character or type."""
    state = _require_extraction(novel_id)
    relationships = list(state.extraction_result.relationships)  # type: ignore[union-attr]

    if character is not None:
        relationships = [
            r for r in relationships if character in (r.participants or [])
        ]
    if relationship_type is not None:
        relationships = [
            r for r in relationships if r.relationship_type == relationship_type
        ]

    from pydantic import TypeAdapter
    from app.models.relationships import AnyRelationship

    ta: TypeAdapter[list[AnyRelationship]] = TypeAdapter(list[AnyRelationship])
    return ta.dump_python(relationships, mode="json")


@router.get(
    "/{novel_id}/timeline",
    summary="Get events in story-time order",
)
async def get_timeline(novel_id: str) -> list[dict[str, Any]]:
    """
    Return all events sorted ascending by ``story_time_order``, giving a
    chronological story-world view independent of chapter structure.
    """
    state = _require_extraction(novel_id)
    events = list(state.extraction_result.events)  # type: ignore[union-attr]
    events.sort(key=lambda e: (getattr(e, "story_time_order", None) or 0))

    from pydantic import TypeAdapter
    from app.models.events import AnyEvent

    ta: TypeAdapter[list[AnyEvent]] = TypeAdapter(list[AnyEvent])
    return ta.dump_python(events, mode="json")


# ── Export endpoints ──────────────────────────────────────────────────────────


@router.get(
    "/{novel_id}/export/rdf",
    summary="Download RDF graph",
    response_class=Response,
)
async def export_rdf(
    novel_id: str,
    format: str = Query(
        default="turtle",
        description="Serialization format: turtle (default), json-ld, nt, xml",
    ),
) -> Response:
    """
    Download the full RDF knowledge graph in the requested serialization format.
    """
    state = _require_graph(novel_id)

    from app.graph.builder import serialize_graph

    try:
        content = serialize_graph(state.graph, format)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    media_type = _RDF_MEDIA_TYPES.get(format.lower(), "text/plain")
    ext = _RDF_EXTENSIONS.get(format.lower(), "ttl")
    filename = f"{novel_id}.{ext}"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/{novel_id}/export/json",
    summary="Download full extraction as JSON",
    response_class=Response,
)
async def export_json(novel_id: str) -> Response:
    """Download the complete extraction result (all entities) as a JSON file."""
    state = _require_extraction(novel_id)
    result = state.extraction_result

    import json
    from pydantic import TypeAdapter
    from app.models.entities import AnyCharacter, AnyLocation
    from app.models.events import AnyEvent
    from app.models.relationships import AnyRelationship

    payload = {
        "novel_id": result.novel_id,  # type: ignore[union-attr]
        "title": state.title,
        "author": state.author,
        "characters": TypeAdapter(list[AnyCharacter]).dump_python(
            result.characters, mode="json"  # type: ignore[union-attr]
        ),
        "locations": TypeAdapter(list[AnyLocation]).dump_python(
            result.locations, mode="json"  # type: ignore[union-attr]
        ),
        "events": TypeAdapter(list[AnyEvent]).dump_python(
            result.events, mode="json"  # type: ignore[union-attr]
        ),
        "relationships": TypeAdapter(list[AnyRelationship]).dump_python(
            result.relationships, mode="json"  # type: ignore[union-attr]
        ),
        "warnings": result.warnings,  # type: ignore[union-attr]
    }

    content = json.dumps(payload, ensure_ascii=False, indent=2)
    return Response(
        content=content,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{novel_id}_extraction.json"'
        },
    )
