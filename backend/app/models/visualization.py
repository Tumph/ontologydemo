"""
Graph visualisation models.

Defines the wire format consumed by the frontend graph renderers
(react-force-graph-2d / react-force-graph-3d).  These models are deliberately
flat and frontend-friendly — they trade full OWL fidelity for ease of
consumption by D3.js and three.js.

``GraphNode``  — one node in the force-directed graph; corresponds to any RDF
               individual (Character, Location, Event, Relationship, etc.)

``GraphEdge``  — one directed edge; corresponds to one RDF triple whose
               predicate is an ``owl:ObjectProperty``

``GraphData``  — the complete serialised graph for a single novel; root object
               returned by GET /api/v1/graph/{novel_id}

``GraphStats`` — lightweight statistics without transferring full node/edge lists;
               returned by GET /api/v1/graph/{novel_id}/stats

Design contract
───────────────
• ``GraphNode.id`` and ``GraphEdge.source`` / ``GraphEdge.target`` must use the
  same ID space — the slugs from ``OntologyBase.id``.

• ``GraphNode.type`` carries the *specific* OWL class name (e.g. 'Protagonist',
  'RevelationEvent', 'Ball'), enabling per-type visual styling.

• ``GraphNode.group`` carries the *root* class name (e.g. 'Character', 'Event')
  for colour grouping, since the renderer needs a small, stable set of colours.

• ``GraphEdge.type`` carries the OWL ``ObjectProperty`` name
  (e.g. 'participatesIn', 'evolvesFrom').

• ``GraphNode.val`` scales node size (importance_score × 10 is a good default).

• The graph libraries mutate node objects in-place to add x/y/z/vx/vy
  simulation state — consumers should clone if they need the pristine data.
"""

from __future__ import annotations

from typing import Any

from pydantic import ConfigDict, Field, field_validator, model_validator

from app.models.base import OntologyBase
from app.models.enums import ObjectPropertyName, OntologyNodeGroup


class GraphNode(OntologyBase):
    """
    A node in the serialised force-directed graph.

    Every ``narr:NarrativeEntity``, ``narr:Event``, and ``narr:Relationship``
    that appears in the named graph is serialised as a ``GraphNode``.
    ``narr:TextualUnit`` and ``narr:TemporalAnchor`` are NOT included as nodes
    by default (they live in the provenance layer, not the story-world layer).
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "elizabeth_bennet",
                "uri": "http://narrativegraph.org/novels/pride_and_prejudice/entities/elizabeth_bennet",
                "label": "Elizabeth Bennet",
                "type": "Protagonist",
                "group": "Character",
                "properties": {
                    "description": "The second Bennet daughter, celebrated for her wit.",
                    "gender": "female",
                    "social_class": "gentry",
                    "aliases": ["Lizzy", "Miss Bennet"],
                    "first_appearance_chapter": 1,
                    "confidence": 0.99,
                },
                "val": 9.5,
                "x": None,
                "y": None,
                "z": None,
            }
        }
    )

    label: str = Field(
        ...,
        description=(
            "Human-readable display label shown next to the node in the graph. "
            "Set to the entity's canonical_name or the event's description "
            "(truncated to 40 chars). Example: 'Elizabeth Bennet'."
        ),
    )

    type: str = Field(
        ...,
        description=(
            "The specific OWL class name of this individual — the leaf-level "
            "rdf:type. Used for per-type icon and tooltip rendering. "
            "Example: 'Protagonist', 'RevelationEvent', 'Ball', "
            "'RomanticRelationship'."
        ),
    )

    group: OntologyNodeGroup = Field(
        ...,
        description=(
            "The root-class group for colour assignment in the visualiser. "
            "One of: 'Character', 'Location', 'PhysicalObject', "
            "'AbstractConcept', 'Event', 'Relationship'. "
            "Allows the renderer to use a stable, small colour palette while "
            "preserving fine-grained type in 'type'. "
            "Example: 'Character' for a Protagonist node."
        ),
    )

    properties: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "All additional properties for this node, serialised as a flat "
            "key-value dict. Includes all datatype property values and any "
            "derived attributes not captured by top-level fields. "
            "Displayed in the detail panel's properties table. "
            "Example: {'gender': 'female', 'social_class': 'gentry', "
            "'first_appearance_chapter': 1, 'confidence': 0.99}."
        ),
    )

    # Node size hint for the graph renderer
    val: float = Field(
        default=1.0,
        ge=0.0,
        description=(
            "Node size/weight hint for the force-directed renderer. "
            "Scaled from importance_score (for Events) or participant count "
            "(for Relationships) or a constant default. "
            "Range: [0.0, ∞). Typical range: 0.5–10.0. "
            "Example: 9.5 for Elizabeth Bennet (high importance)."
        ),
    )

    # Optional pre-computed layout positions (set by the backend layouter
    # or by the frontend simulation after convergence)
    x: float | None = Field(
        default=None,
        description="Pre-computed x coordinate in the 2D/3D layout space. None = let the simulation place it.",
    )
    y: float | None = Field(
        default=None,
        description="Pre-computed y coordinate.",
    )
    z: float | None = Field(
        default=None,
        description="Pre-computed z coordinate (3D only).",
    )


class GraphEdge(OntologyBase):
    """
    A directed edge in the serialised graph.

    Each ``GraphEdge`` corresponds to a single RDF triple whose predicate is
    an ``owl:ObjectProperty``.  The ``id`` is a stable, deterministic slug
    constructed by the graph builder as ``{source}__{type}__{target}``.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "elizabeth_bennet--participates-in--ev_netherfield_ball",
                "source": "elizabeth_bennet",
                "target": "ev_netherfield_ball",
                "type": "participatesIn",
                "label": "participates in",
                "weight": 1.0,
                "metadata": {
                    "chapter": 18,
                    "confidence": 0.99,
                    "sentiment": None,
                },
            }
        }
    )

    # Override id: edge slugs follow source--type--target convention with
    # double-hyphens as separator, which satisfies the base slug pattern.
    id: str = Field(
        ...,
        pattern=r"^[a-z0-9][a-z0-9_-]*$",
        description=(
            "Stable edge identifier in the form "
            "``{source}--{property-kebab}--{target}``. "
            "All components are lowercased; camelCase property names are "
            "converted to kebab-case by the graph builder "
            "(e.g. participatesIn → participates-in). "
            "Example: 'elizabeth-bennet--participates-in--ev-netherfield-ball'."
        ),
    )

    source: str = Field(
        ...,
        description=(
            "ID of the source (domain) node. Must match a GraphNode.id in the "
            "same GraphData.nodes list. Corresponds to the RDF subject. "
            "Example: 'elizabeth_bennet'."
        ),
    )

    target: str = Field(
        ...,
        description=(
            "ID of the target (range) node. Must match a GraphNode.id in the "
            "same GraphData.nodes list. Corresponds to the RDF object. "
            "Example: 'ev_netherfield_ball'."
        ),
    )

    type: str = Field(
        ...,
        description=(
            "The OWL ObjectProperty name that labels this edge. Uses the local "
            "name from the narr: namespace. Should be a member of "
            "ObjectPropertyName enum but is typed as str for forward "
            "compatibility with ontology extensions. "
            "Example: 'participatesIn', 'evolvesFrom', 'causes', 'embodies'."
        ),
    )

    label: str = Field(
        ...,
        description=(
            "Human-readable edge label shown in tooltips and edge annotations. "
            "Typically the property's rdfs:label value with spaces: "
            "'participates in', 'evolves from', 'causes', 'embodies'. "
            "Example: 'participates in'."
        ),
    )

    weight: float = Field(
        default=1.0,
        ge=0.0,
        description=(
            "Edge weight used by the force-directed layout algorithm: higher "
            "weight = shorter spring. Set to relationship intensity for "
            "FriendshipRelationship edges; confidence for other edges; "
            "1.0 as default. Range: [0.0, ∞). Example: 1.0."
        ),
    )

    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Additional edge properties for tooltip rendering and filtering. "
            "Keys depend on edge type; common keys: 'chapter', 'confidence', "
            "'sentiment', 'phase_label', 'importance_score'. "
            "Example: {'chapter': 18, 'confidence': 0.99}."
        ),
    )

    @field_validator("type")
    @classmethod
    def type_is_valid_property(cls, v: str) -> str:
        """Warn if type is not a known ObjectPropertyName (soft validation)."""
        known = {p.value for p in ObjectPropertyName}
        if v not in known:
            # Not an error — allows ontology extensions without code changes
            pass
        return v

    @model_validator(mode="after")
    def source_and_target_differ(self) -> "GraphEdge":
        """Edges must be between distinct nodes."""
        if self.source == self.target:
            raise ValueError(
                f"GraphEdge source and target must differ; got '{self.source}' for both. "
                "Self-loops are not supported by the force-directed renderer."
            )
        return self


class GraphStats(OntologyBase):
    """
    Lightweight statistics for a novel's named graph.

    Returned by GET /api/v1/graph/{novel_id}/stats.  Allows the frontend to
    display summary info and render a legend without fetching the full
    node and edge lists.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "pride_and_prejudice",
                "novel_title": "Pride and Prejudice",
                "node_count": 193,
                "edge_count": 541,
                "triple_count": 4821,
                "entity_type_counts": {
                    "Protagonist": 2,
                    "Antagonist": 3,
                    "SupportingCharacter": 19,
                    "DwellingPlace": 8,
                    "PublicVenue": 5,
                    "Region": 4,
                    "Letter": 6,
                    "Vehicle": 2,
                    "PersonalEffect": 3,
                    "Theme": 9,
                    "Emotion": 14,
                    "SocialNorm": 7,
                },
                "event_type_counts": {
                    "DialogueEvent": 38,
                    "ActionEvent": 22,
                    "InternalEvent": 18,
                    "Ball": 2,
                    "Dinner": 4,
                    "Visit": 11,
                    "Wedding": 3,
                    "TravelEvent": 9,
                    "ConflictEvent": 7,
                    "RevelationEvent": 4,
                },
                "relationship_type_counts": {
                    "FamilialRelationship": 12,
                    "RomanticRelationship": 11,
                    "FriendshipRelationship": 8,
                    "RivalryRelationship": 5,
                    "EmploymentRelationship": 4,
                    "SocialAcquaintance": 7,
                },
                "edge_type_counts": {
                    "participatesIn": 187,
                    "initiates": 62,
                    "occursAt": 74,
                    "causes": 38,
                    "embodies": 51,
                    "evolvesFrom": 19,
                    "hasParticipant": 94,
                },
            }
        }
    )

    novel_title: str | None = Field(
        default=None,
        description="Display title of the novel. Example: 'Pride and Prejudice'.",
    )

    node_count: int = Field(
        ...,
        ge=0,
        description="Total number of nodes in the serialised graph (NarrativeEntities + Events + Relationships).",
    )

    edge_count: int = Field(
        ...,
        ge=0,
        description="Total number of directed edges in the serialised graph.",
    )

    triple_count: int = Field(
        ...,
        ge=0,
        description="Total RDF triple count in the named graph (superset of edge_count — includes datatype property triples).",
    )

    entity_type_counts: dict[str, int] = Field(
        default_factory=dict,
        description="Node count broken down by specific OWL class name. Includes all entity and concept subtypes.",
    )

    event_type_counts: dict[str, int] = Field(
        default_factory=dict,
        description="Event node count broken down by EventType value.",
    )

    relationship_type_counts: dict[str, int] = Field(
        default_factory=dict,
        description="Relationship node count broken down by RelationshipType value.",
    )

    edge_type_counts: dict[str, int] = Field(
        default_factory=dict,
        description="Edge count broken down by ObjectPropertyName value.",
    )


class GraphData(OntologyBase):
    """
    Complete serialised graph for a single novel.

    Root object returned by GET /api/v1/graph/{novel_id}.  This is the primary
    payload consumed by the frontend graph renderers; it must serialise quickly
    and have a stable, documented shape.

    ``nodes`` and ``edges`` use the same slug ID space so that
    ``GraphEdge.source`` / ``GraphEdge.target`` always resolve to a node.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "pride_and_prejudice",
                "novel_title": "Pride and Prejudice",
                "nodes": [
                    {
                        "id": "elizabeth_bennet",
                        "label": "Elizabeth Bennet",
                        "type": "Protagonist",
                        "group": "Character",
                        "val": 9.5,
                        "properties": {"confidence": 0.99},
                    }
                ],
                "edges": [
                    {
                        "id": "elizabeth-bennet--participates-in--ev-netherfield-ball",
                        "source": "elizabeth_bennet",
                        "target": "ev_netherfield_ball",
                        "type": "participatesIn",
                        "label": "participates in",
                        "weight": 1.0,
                        "metadata": {"chapter": 18},
                    }
                ],
                "stats": {
                    "id": "pride-and-prejudice-stats",
                    "node_count": 193,
                    "edge_count": 541,
                    "triple_count": 4821,
                },
            }
        }
    )

    novel_title: str | None = Field(
        default=None,
        description="Display title of the novel, carried here for convenience so the renderer doesn't need a separate metadata fetch.",
    )

    nodes: list[GraphNode] = Field(
        default_factory=list,
        description=(
            "All nodes in the graph. Each corresponds to an OWL individual. "
            "May be filtered by entity type or relationship type via query params."
        ),
    )

    edges: list[GraphEdge] = Field(
        default_factory=list,
        description=(
            "All directed edges. Each corresponds to one RDF object property triple. "
            "Edges whose source or target was removed by a filter are excluded."
        ),
    )

    stats: GraphStats | None = Field(
        default=None,
        description=(
            "Aggregate statistics for the graph. Included in full-graph responses; "
            "None when the client requested a filtered subset."
        ),
    )

    @model_validator(mode="after")
    def edges_reference_existing_nodes(self) -> "GraphData":
        """
        Every edge source and target must exist in nodes.

        Only enforced when both collections are non-empty (during construction
        the graph builder may add edges before all nodes are present).
        """
        if not self.nodes or not self.edges:
            return self
        node_ids = {n.id for n in self.nodes}
        for edge in self.edges:
            if edge.source not in node_ids:
                raise ValueError(
                    f"GraphEdge '{edge.id}' source '{edge.source}' is not in nodes. "
                    "All edge endpoints must reference a node in GraphData.nodes."
                )
            if edge.target not in node_ids:
                raise ValueError(
                    f"GraphEdge '{edge.id}' target '{edge.target}' is not in nodes. "
                    "All edge endpoints must reference a node in GraphData.nodes."
                )
        return self
