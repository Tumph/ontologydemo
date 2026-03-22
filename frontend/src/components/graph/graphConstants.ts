/**
 * Shared visual constants for the 2D graph canvas.
 * Imported by Graph2DCanvas and SearchBar.
 */

// ── Node colours ──────────────────────────────────────────────────────────────

/** Warm tones for Characters, cool for Events, earthy for Locations */
export const NODE_TYPE_COLORS: Record<string, string> = {
  // Characters — warm reds / oranges
  Character:          '#fb923c',
  Protagonist:        '#ef4444',
  Antagonist:         '#dc2626',
  SupportingCharacter:'#f97316',
  NarratorCharacter:  '#f59e0b',

  // Events — cool blues / purples
  Event:                  '#60a5fa',
  DialogueEvent:          '#818cf8',
  ActionEvent:            '#38bdf8',
  TravelEvent:            '#22d3ee',
  ConflictEvent:          '#c084fc',
  TransformationEvent:    '#a78bfa',
  DiscoveryEvent:         '#67e8f9',
  SocialEvent:            '#93c5fd',
  RomanceEvent:           '#f9a8d4',
  MentalEvent:            '#a5b4fc',
  PoliticalEvent:         '#7dd3fc',
  EconomicEvent:          '#bfdbfe',

  // Locations — earthy greens
  Location:           '#4ade80',
  UrbanLocation:      '#86efac',
  RuralLocation:      '#65a30d',
  NaturalLocation:    '#a7f3d0',
  FictionalLocation:  '#6ee7b7',

  // Physical objects — amber
  PhysicalObject:     '#fbbf24',
  Weapon:             '#f59e0b',
  Artifact:           '#d97706',
  Vehicle:            '#fcd34d',
  Document:           '#fde68a',

  // Abstract concepts — violet
  AbstractConcept:    '#c084fc',
  Theme:              '#d946ef',
  Symbol:             '#a855f7',
  Ideology:           '#9333ea',

  // Relationships — orange
  Relationship:       '#fb923c',
}

/** Fall-back colour per high-level group (used in search results + legend) */
export const GROUP_COLORS: Record<string, string> = {
  Character:      '#f97316',
  Event:          '#60a5fa',
  Location:       '#4ade80',
  PhysicalObject: '#fbbf24',
  AbstractConcept:'#c084fc',
  Relationship:   '#fb923c',
}

export function nodeColor(type: string, group: string): string {
  return NODE_TYPE_COLORS[type] ?? GROUP_COLORS[group] ?? '#8b949e'
}

// ── Edge styles ───────────────────────────────────────────────────────────────

export interface EdgeStyle {
  stroke:           string
  strokeWidth:      number
  strokeDasharray?: string
  arrowId?:         string   // marker-end id when directed
  baseOpacity:      number
}

export const EDGE_STYLES: Record<string, EdgeStyle> = {
  participatesIn:   { stroke: '#6e7681', strokeWidth: 1,   baseOpacity: 0.45 },
  hasParticipant:   { stroke: '#6e7681', strokeWidth: 1,   baseOpacity: 0.45 },
  causes:           { stroke: '#f97316', strokeWidth: 2.5, baseOpacity: 0.75, arrowId: 'arrow-causes' },
  precedes:         { stroke: '#8b949e', strokeWidth: 1,   baseOpacity: 0.35, strokeDasharray: '5 4' },
  follows:          { stroke: '#8b949e', strokeWidth: 1,   baseOpacity: 0.35, strokeDasharray: '5 4' },
  occursAt:         { stroke: '#4ade80', strokeWidth: 1,   baseOpacity: 0.50, strokeDasharray: '2 4' },
  hasLocation:      { stroke: '#4ade80', strokeWidth: 1,   baseOpacity: 0.45, strokeDasharray: '2 4' },
  isLocatedIn:      { stroke: '#4ade80', strokeWidth: 1,   baseOpacity: 0.45, strokeDasharray: '2 4' },
  relatedTo:        { stroke: '#818cf8', strokeWidth: 1,   baseOpacity: 0.40 },
  mentions:         { stroke: '#484f58', strokeWidth: 1,   baseOpacity: 0.30 },
  relatesToConcept: { stroke: '#c084fc', strokeWidth: 1,   baseOpacity: 0.40 },
  default:          { stroke: '#484f58', strokeWidth: 1,   baseOpacity: 0.30 },
}

export function edgeStyle(type: string): EdgeStyle {
  return EDGE_STYLES[type] ?? EDGE_STYLES.default
}
