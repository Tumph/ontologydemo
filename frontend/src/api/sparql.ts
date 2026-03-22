/**
 * SPARQL API client — fetch-based.
 *
 * POST /api/v1/sparql/query    → executeSparqlQuery()
 * GET  /api/v1/sparql/prefixes → getSparqlPrefixes()
 * GET  /api/v1/sparql/library  → getSparqlLibrary()
 */

import { apiFetch, apiPost } from './client'
import type { SparqlQueryRequest, SparqlQueryResponse, NamedQuery } from '@/types/api'

export async function executeSparqlQuery(
  request: SparqlQueryRequest,
): Promise<SparqlQueryResponse> {
  return apiPost<SparqlQueryRequest, SparqlQueryResponse>('/api/v1/sparql/query', request)
}

export async function getSparqlPrefixes(): Promise<Record<string, string>> {
  return apiFetch<Record<string, string>>('/api/v1/sparql/prefixes')
}

export async function getSparqlLibrary(): Promise<NamedQuery[]> {
  return apiFetch<NamedQuery[]>('/api/v1/sparql/library')
}
