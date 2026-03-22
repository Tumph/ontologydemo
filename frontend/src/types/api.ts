/**
 * API request / response types — exact mirrors of app/models/requests.py.
 *
 * All field names use snake_case matching the JSON produced by FastAPI/Pydantic.
 */

// ── Novel processing ──────────────────────────────────────────────────────────

/** Mirrors ProcessingStatus StrEnum in app/models/requests.py */
export type ProcessingStatus =
  | 'pending'
  | 'chunking'
  | 'extracting'
  | 'building_graph'
  | 'complete'
  | 'failed'

/** POST /api/v1/novels/upload → 202 */
export interface NovelUploadResponse {
  novel_id: string
  title: string | null
  status: ProcessingStatus
  message: string
}

/** GET /api/v1/novels/{novel_id}/status */
export interface ProcessingStatusResponse {
  novel_id: string
  status: ProcessingStatus
  progress: number          // [0.0, 1.0]
  current_step: string | null
  error: string | null
}

/** One entry in GET /api/v1/novels */
export interface NovelSummary {
  novel_id: string
  title: string | null
  author: string | null
  status: ProcessingStatus
  node_count: number
  edge_count: number
}

// ── SPARQL ────────────────────────────────────────────────────────────────────

/** POST /api/v1/sparql/query – request body */
export interface SparqlQueryRequest {
  query: string
  novel_id?: string | null
}

/** POST /api/v1/sparql/query – response */
export interface SparqlQueryResponse {
  columns: string[]
  rows: Record<string, string | null>[]
  row_count: number
}

/** One entry in GET /api/v1/sparql/library */
export interface NamedQuery {
  name: string
  slug: string
  description: string
  parameters: string[]    // placeholder names, e.g. ['character_name']
  sparql: string          // raw SPARQL template with {param} placeholders
}

// ── Errors ────────────────────────────────────────────────────────────────────

/** Standard error body — mirrors app/models/requests.py ErrorDetail */
export interface ErrorDetail {
  code: string
  message: string
  detail: string | null
}

/** Structured error thrown by the fetch API client */
export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly detail?: string | null,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}
