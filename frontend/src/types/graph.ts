/**
 * Graph visualisation types — exact mirrors of app/models/visualization.py.
 *
 * These are the wire types returned by GET /api/v1/graph/{novel_id} and
 * consumed by react-force-graph-2d / react-force-graph-3d.
 *
 * Node-link format contract:
 *  - GraphNode.id and GraphEdge.source / GraphEdge.target share the same ID space
 *  - The graph libraries mutate nodes in-place (x/y/z/vx/vy/vz) — use
 *    SimulationNode / SimulationLink when you need mutation-safe copies
 */

import type { OntologyNodeGroup } from './enums'

// ── Core visualization models ─────────────────────────────────────────────────

/** Mirrors app/models/visualization.py GraphNode */
export interface GraphNode {
  /** Stable slug, e.g. 'elizabeth_bennet' */
  id: string
  /** Full RDF URI, e.g. 'https://narrativegraph.ai/novels/…' */
  uri: string | null
  /** Human-readable display label shown next to the node */
  label: string
  /** Specific OWL class name, e.g. 'Protagonist', 'Ball', 'RomanticRelationship' */
  type: string
  /** Root-class group for colour assignment */
  group: OntologyNodeGroup
  /** All additional datatype properties, displayed in the detail panel */
  properties: Record<string, unknown>
  /** Node size hint for the force-directed renderer ([0, ∞)) */
  val: number
  /** Pre-computed x coordinate (null = let the simulation place it) */
  x?: number | null
  y?: number | null
  z?: number | null
}

/** Mirrors app/models/visualization.py GraphEdge */
export interface GraphEdge {
  /** Stable edge slug: '{source}--{property-kebab}--{target}' */
  id: string
  /** ID of the source (domain) node — must match a GraphNode.id */
  source: string
  /** ID of the target (range) node — must match a GraphNode.id */
  target: string
  /** OWL ObjectProperty local name, e.g. 'participatesIn', 'causes' */
  type: string
  /** Human-readable label, e.g. 'participates in' */
  label: string
  /** Edge weight for the force-directed layout ([0, ∞)) */
  weight: number
  /** Additional edge properties for tooltip rendering */
  metadata: Record<string, unknown>
}

/** Mirrors app/models/visualization.py GraphStats */
export interface GraphStats {
  id: string
  uri?: string | null
  novel_title: string | null
  node_count: number
  edge_count: number
  /** Total RDF triple count (superset of edge_count) */
  triple_count: number
  entity_type_counts: Record<string, number>
  event_type_counts: Record<string, number>
  relationship_type_counts: Record<string, number>
  edge_type_counts: Record<string, number>
}

/** Mirrors app/models/visualization.py GraphData — root object from GET /graph/{id} */
export interface GraphData {
  id: string
  uri?: string | null
  novel_title: string | null
  nodes: GraphNode[]
  edges: GraphEdge[]
  stats: GraphStats | null
}

// ── Simulation-mutable variants ───────────────────────────────────────────────

/**
 * A GraphNode with force-simulation state added by D3 / three-force-graph.
 * The graph libraries mutate nodes in-place — cast to this type after the
 * simulation has started running.
 */
export type SimulationNode = GraphNode & {
  x: number
  y: number
  z: number
  vx: number
  vy: number
  vz: number
  fx: number | null
  fy: number | null
  fz: number | null
  /** Index assigned by the force simulation */
  index?: number
}

/**
 * A GraphEdge where source/target may be resolved to SimulationNode objects
 * by the D3 link force after simulation initialisation.
 */
export type SimulationLink = Omit<GraphEdge, 'source' | 'target'> & {
  source: SimulationNode | string
  target: SimulationNode | string
}
