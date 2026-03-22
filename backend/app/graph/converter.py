"""
RDF graph → frontend visualization converter.

Converts a built RDFLib ``Graph`` into the ``GraphData`` / ``GraphNode`` /
``GraphEdge`` wire format consumed by the react-force-graph renderer.

Only novel-entity URIs (those starting with the novel's base URI) are
included; ontology axiom triples and Chapter/TextualUnit nodes are excluded
so the visualization shows only story-world entities.
"""

from __future__ import annotations

import re
from typing import Any

from rdflib import Graph, URIRef
from rdflib.namespace import RDF, RDFS

from app.graph.ontology import NARRATIVE as NARR
from app.models.enums import ObjectPropertyName, OntologyNodeGroup
from app.models.visualization import GraphData, GraphEdge, GraphNode, GraphStats

_NOVEL_BASE = "https://narrativegraph.ai/novels"

# ── Type → group mapping ──────────────────────────────────────────────────────

_TYPE_TO_GROUP: dict[str, OntologyNodeGroup] = {
    # Characters
    "Protagonist": OntologyNodeGroup.CHARACTER,
    "Antagonist": OntologyNodeGroup.CHARACTER,
    "SupportingCharacter": OntologyNodeGroup.CHARACTER,
    "Character": OntologyNodeGroup.CHARACTER,
    # Locations
    "DwellingPlace": OntologyNodeGroup.LOCATION,
    "PublicVenue": OntologyNodeGroup.LOCATION,
    "Region": OntologyNodeGroup.LOCATION,
    "Location": OntologyNodeGroup.LOCATION,
    # Physical objects
    "Letter": OntologyNodeGroup.PHYSICAL_OBJECT,
    "Vehicle": OntologyNodeGroup.PHYSICAL_OBJECT,
    "PersonalEffect": OntologyNodeGroup.PHYSICAL_OBJECT,
    "PhysicalObject": OntologyNodeGroup.PHYSICAL_OBJECT,
    # Abstract concepts
    "Theme": OntologyNodeGroup.ABSTRACT_CONCEPT,
    "Emotion": OntologyNodeGroup.ABSTRACT_CONCEPT,
    "SocialNorm": OntologyNodeGroup.ABSTRACT_CONCEPT,
    "AbstractConcept": OntologyNodeGroup.ABSTRACT_CONCEPT,
    # Events
    "DialogueEvent": OntologyNodeGroup.EVENT,
    "ActionEvent": OntologyNodeGroup.EVENT,
    "InternalEvent": OntologyNodeGroup.EVENT,
    "SocialEvent": OntologyNodeGroup.EVENT,
    "Ball": OntologyNodeGroup.EVENT,
    "Dinner": OntologyNodeGroup.EVENT,
    "Visit": OntologyNodeGroup.EVENT,
    "Wedding": OntologyNodeGroup.EVENT,
    "TravelEvent": OntologyNodeGroup.EVENT,
    "ConflictEvent": OntologyNodeGroup.EVENT,
    "RevelationEvent": OntologyNodeGroup.EVENT,
    "Event": OntologyNodeGroup.EVENT,
    # Relationships
    "FamilialRelationship": OntologyNodeGroup.RELATIONSHIP,
    "RomanticRelationship": OntologyNodeGroup.RELATIONSHIP,
    "FriendshipRelationship": OntologyNodeGroup.RELATIONSHIP,
    "RivalryRelationship": OntologyNodeGroup.RELATIONSHIP,
    "EmploymentRelationship": OntologyNodeGroup.RELATIONSHIP,
    "SocialAcquaintance": OntologyNodeGroup.RELATIONSHIP,
    "Relationship": OntologyNodeGroup.RELATIONSHIP,
}

# Base (non-leaf) types — leaf types are preferred when both are present
_BASE_TYPES = frozenset(
    {"Character", "Location", "Event", "Relationship", "PhysicalObject", "AbstractConcept"}
)

# Full NARR URIRefs for every known object property
_OBJECT_PROPS: frozenset[URIRef] = frozenset(
    NARR[p.value] for p in ObjectPropertyName
)

_NARR_NS = str(NARR)

# Human-readable edge labels
_PROP_LABELS: dict[str, str] = {
    "hasEventParticipant": "has event participant",
    "participatesIn": "participates in",
    "initiates": "initiates",
    "occursAt": "occurs at",
    "departureLocation": "departure location",
    "arrivalLocation": "arrival location",
    "containedIn": "contained in",
    "residesAt": "resides at",
    "precedes": "precedes",
    "follows": "follows",
    "narratedBefore": "narrated before",
    "causes": "causes",
    "subEventOf": "sub event of",
    "hasTemporalAnchor": "has temporal anchor",
    "hasParticipant": "has participant",
    "isParticipantIn": "is participant in",
    "startEvent": "start event",
    "endEvent": "end event",
    "evolvesFrom": "evolves from",
    "embodies": "embodies",
    "hasEmotionalValence": "has emotional valence",
    "experiencesEmotion": "experiences emotion",
    "perceives": "perceives",
    "governedBy": "governed by",
    "mentionedIn": "mentioned in",
    "occursWithin": "occurs within",
    "containsUnit": "contains unit",
    "partOfUnit": "part of unit",
    "usesVehicle": "uses vehicle",
}


def _camel_to_kebab(name: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1-\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", s1).lower()


def _uri_to_slug(uri: str, novel_prefix: str) -> str | None:
    """Return the entity slug from a novel URI, or None if not a novel entity."""
    if not uri.startswith(novel_prefix):
        return None
    tail = uri[len(novel_prefix):]  # e.g. "characters/alice"
    parts = tail.split("/")
    return parts[1] if len(parts) >= 2 else None


def _best_type(g: Graph, subject: URIRef) -> tuple[str, OntologyNodeGroup] | None:
    """
    Find the most specific NARR type asserted for *subject*.

    Returns (local_name, group) or None if no known type is found.
    """
    leaf: list[str] = []
    base: list[str] = []
    for o in g.objects(subject, RDF.type):
        if not isinstance(o, URIRef):
            continue
        local = str(o)[len(_NARR_NS):]
        if local not in _TYPE_TO_GROUP:
            continue
        (base if local in _BASE_TYPES else leaf).append(local)

    chosen_list = leaf if leaf else base
    if not chosen_list:
        return None
    chosen = chosen_list[0]
    return chosen, _TYPE_TO_GROUP[chosen]


def graph_to_visualization(
    graph: Graph,
    novel_id: str,
    novel_title: str | None = None,
) -> GraphData:
    """
    Convert an RDFLib Graph into ``GraphData`` for the frontend visualizer.

    Only subjects whose URI lives under the novel's base URI are included.
    Chapter and TextualUnit nodes are excluded (they are provenance, not story).
    """
    novel_prefix = f"{_NOVEL_BASE}/{novel_id}/"

    # ── Pass 1: build nodes ───────────────────────────────────────────────────
    nodes: list[GraphNode] = []
    # Map full URI → entity slug, used to resolve edge endpoints
    uri_to_slug: dict[str, str] = {}

    for subject in set(graph.subjects(RDF.type, None)):
        if not isinstance(subject, URIRef):
            continue
        s_str = str(subject)
        if not s_str.startswith(novel_prefix):
            continue
        # Skip provenance layer (chapters)
        if "/chapters/" in s_str:
            continue

        slug = _uri_to_slug(s_str, novel_prefix)
        if not slug:
            continue

        type_info = _best_type(graph, subject)
        if not type_info:
            continue
        type_name, group = type_info

        # rdfs:label — fall back to slug
        labels = list(graph.objects(subject, RDFS.label))
        label = str(labels[0]) if labels else slug.replace("_", " ").title()

        # Datatype properties → node properties dict
        properties: dict[str, Any] = {}
        multi_valued = {"aliases"}
        for pred, obj in graph.predicate_objects(subject):
            pred_str = str(pred)
            if not pred_str.startswith(_NARR_NS):
                continue
            local = pred_str[len(_NARR_NS):]
            # Skip object properties and irrelevant ones
            if local in (
                "canonicalName",  # already in label
            ):
                continue
            val = str(obj)
            key = local
            if key in multi_valued:
                if key not in properties:
                    properties[key] = []
                properties[key].append(val)
            else:
                properties[key] = val

        # Node size proportional to importance
        try:
            val_float = float(properties.get("importanceScore", 1.0)) * 10
        except (ValueError, TypeError):
            val_float = 1.0

        uri_to_slug[s_str] = slug
        nodes.append(
            GraphNode(
                id=slug,
                uri=s_str,
                label=label,
                type=type_name,
                group=group,
                properties=properties,
                val=val_float,
            )
        )

    node_slugs: set[str] = {n.id for n in nodes}

    # ── Pass 2: build edges ───────────────────────────────────────────────────
    edges: list[GraphEdge] = []
    seen_edge_ids: set[str] = set()

    for subj, pred, obj in graph:
        if pred not in _OBJECT_PROPS:
            continue
        if not isinstance(subj, URIRef) or not isinstance(obj, URIRef):
            continue

        source_slug = uri_to_slug.get(str(subj))
        target_slug = uri_to_slug.get(str(obj))

        if not source_slug or not target_slug:
            continue
        if source_slug not in node_slugs or target_slug not in node_slugs:
            continue
        if source_slug == target_slug:
            continue

        prop_local = str(pred)[len(_NARR_NS):]
        prop_kebab = _camel_to_kebab(prop_local)
        edge_id = f"{source_slug}--{prop_kebab}--{target_slug}"

        if edge_id in seen_edge_ids:
            continue
        seen_edge_ids.add(edge_id)

        label = _PROP_LABELS.get(prop_local, prop_local)
        edges.append(
            GraphEdge(
                id=edge_id,
                source=source_slug,
                target=target_slug,
                type=prop_local,
                label=label,
                weight=1.0,
            )
        )

    # ── Build stats ───────────────────────────────────────────────────────────
    entity_type_counts: dict[str, int] = {}
    event_type_counts: dict[str, int] = {}
    rel_type_counts: dict[str, int] = {}
    edge_type_counts: dict[str, int] = {}

    for node in nodes:
        if node.group == OntologyNodeGroup.EVENT:
            event_type_counts[node.type] = event_type_counts.get(node.type, 0) + 1
        elif node.group == OntologyNodeGroup.RELATIONSHIP:
            rel_type_counts[node.type] = rel_type_counts.get(node.type, 0) + 1
        else:
            entity_type_counts[node.type] = entity_type_counts.get(node.type, 0) + 1

    for edge in edges:
        edge_type_counts[edge.type] = edge_type_counts.get(edge.type, 0) + 1

    stats = GraphStats(
        id=f"{novel_id}-stats",
        novel_title=novel_title,
        node_count=len(nodes),
        edge_count=len(edges),
        triple_count=len(graph),
        entity_type_counts=entity_type_counts,
        event_type_counts=event_type_counts,
        relationship_type_counts=rel_type_counts,
        edge_type_counts=edge_type_counts,
    )

    return GraphData(
        id=novel_id,
        novel_title=novel_title,
        nodes=nodes,
        edges=edges,
        stats=stats,
    )
