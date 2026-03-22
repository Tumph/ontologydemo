/**
 * Graph API client — fetch-based.
 *
 * GET /api/v1/graph/:id              → getGraphData()
 * GET /api/v1/graph/:id/stats        → getGraphStats()
 * GET /api/v1/graph/:id/characters   → getCharacters()
 * GET /api/v1/graph/:id/events       → getEvents()
 * GET /api/v1/graph/:id/relationships → getRelationships()
 * GET /api/v1/graph/:id/timeline     → getTimeline()
 * GET /api/v1/graph/:id/export/rdf   → exportRdf()  (Blob)
 * GET /api/v1/graph/:id/export/json  → exportJson() (Blob)
 * GET /api/v1/graph/ontology         → downloadOntology() (Blob)
 */

import { apiFetch, apiFetchBlob } from './client'
import type { GraphData, GraphStats } from '@/types/graph'
import type { AnyCharacter, AnyEvent, AnyRelationship } from '@/types/novel'
import type { EventType, RelationshipType } from '@/types/enums'

// ── Full graph visualization ──────────────────────────────────────────────────

export async function getGraphData(novelId: string): Promise<GraphData> {
  return apiFetch<GraphData>(`/api/v1/graph/${novelId}`)
}

export async function getGraphStats(novelId: string): Promise<GraphStats> {
  return apiFetch<GraphStats>(`/api/v1/graph/${novelId}/stats`)
}

// ── Entity data endpoints ─────────────────────────────────────────────────────

export async function getCharacters(novelId: string): Promise<AnyCharacter[]> {
  return apiFetch<AnyCharacter[]>(`/api/v1/graph/${novelId}/characters`)
}

export interface GetEventsOptions {
  chapter?: number
  character?: string
  min_importance?: number
  event_type?: EventType
}

export async function getEvents(
  novelId: string,
  opts: GetEventsOptions = {},
): Promise<AnyEvent[]> {
  const params = new URLSearchParams()
  if (opts.chapter != null) params.set('chapter', String(opts.chapter))
  if (opts.character) params.set('character', opts.character)
  if (opts.min_importance != null) params.set('min_importance', String(opts.min_importance))
  if (opts.event_type) params.set('event_type', opts.event_type)
  const qs = params.toString()
  return apiFetch<AnyEvent[]>(`/api/v1/graph/${novelId}/events${qs ? `?${qs}` : ''}`)
}

export interface GetRelationshipsOptions {
  character?: string
  relationship_type?: RelationshipType
}

export async function getRelationships(
  novelId: string,
  opts: GetRelationshipsOptions = {},
): Promise<AnyRelationship[]> {
  const params = new URLSearchParams()
  if (opts.character) params.set('character', opts.character)
  if (opts.relationship_type) params.set('relationship_type', opts.relationship_type)
  const qs = params.toString()
  return apiFetch<AnyRelationship[]>(`/api/v1/graph/${novelId}/relationships${qs ? `?${qs}` : ''}`)
}

export async function getTimeline(novelId: string): Promise<AnyEvent[]> {
  return apiFetch<AnyEvent[]>(`/api/v1/graph/${novelId}/timeline`)
}

// ── Export endpoints ──────────────────────────────────────────────────────────

export type RdfFormat = 'turtle' | 'json-ld' | 'nt' | 'xml'

export async function exportRdf(novelId: string, format: RdfFormat = 'turtle'): Promise<Blob> {
  return apiFetchBlob(`/api/v1/graph/${novelId}/export/rdf?format=${format}`)
}

export async function exportJson(novelId: string): Promise<Blob> {
  return apiFetchBlob(`/api/v1/graph/${novelId}/export/json`)
}

export async function downloadOntology(format: RdfFormat = 'turtle'): Promise<Blob> {
  return apiFetchBlob(`/api/v1/graph/ontology?format=${format}`)
}
