"""
Graph serialisation models.

Defines the API-facing representations of the knowledge graph that are
returned to the frontend for rendering.  These are intentionally flat and
frontend-friendly — they trade full RDF fidelity for ease of consumption by
D3.js and 3d-force-graph.

`GraphNode` and `GraphEdge` follow the node-link format expected by both
D3's `forceSimulation` and the `react-force-graph` / `3d-force-graph`
libraries.
"""

from typing import Any

from pydantic import BaseModel, Field

from app.models.entities import EntityType
from app.models.relationships import RelationshipType


class GraphNode(BaseModel):
    """A node in the serialised graph, corresponding to an RDF entity."""

    id: str = Field(..., description="Stable node identifier (URI fragment or slug)")
    uri: str = Field(..., description="Full RDF URI")
    label: str = Field(..., description="Human-readable display label")
    entity_type: EntityType = Field(..., description="Ontology class of this node")
    description: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)

    # Layout hints (optionally pre-computed by the backend)
    x: float | None = None
    y: float | None = None
    z: float | None = None
    val: float = Field(default=1.0, description="Node size/weight hint for the renderer")


class GraphEdge(BaseModel):
    """A directed edge in the serialised graph, corresponding to an RDF triple."""

    id: str = Field(..., description="Stable edge identifier")
    source: str = Field(..., description="Source node id")
    target: str = Field(..., description="Target node id")
    predicate: RelationshipType = Field(..., description="Ontology property label")
    label: str = Field(..., description="Human-readable edge label")
    weight: float = Field(default=1.0, ge=0.0, description="Edge weight for layout algorithms")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    chapter: int | None = None


class GraphData(BaseModel):
    """Complete serialised graph returned by GET /api/v1/graph/{novel_id}."""

    novel_id: str
    novel_title: str | None = None
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)
    triple_count: int = Field(default=0, description="Total RDF triples in the underlying store")


class GraphStats(BaseModel):
    """Lightweight statistics returned by GET /api/v1/graph/{novel_id}/stats."""

    novel_id: str
    node_count: int
    edge_count: int
    triple_count: int
    entity_type_counts: dict[str, int] = Field(default_factory=dict)
    relationship_type_counts: dict[str, int] = Field(default_factory=dict)
