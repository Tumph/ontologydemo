/**
 * Fetch-based HTTP client.
 *
 * All API modules call `apiFetch` / `apiPost` rather than using fetch()
 * directly.  This gives us a single place to:
 *  - Resolve the base URL (empty in dev — proxied by Vite to localhost:8000)
 *  - Set default headers
 *  - Normalise errors into ApiError instances
 *
 * Do not use fetch() directly in components or hooks.
 */

import { ApiError } from '@/types/api'

const BASE_URL: string = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? ''

/** Fetch + deserialise JSON; throw ApiError on non-2xx responses. */
export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const url = `${BASE_URL}${path}`

  let response: Response
  try {
    response = await fetch(url, {
      ...init,
      headers: {
        Accept: 'application/json',
        ...init.headers,
      },
    })
  } catch (networkErr) {
    throw new ApiError(0, `Network error: ${(networkErr as Error).message}`)
  }

  if (!response.ok) {
    let detail: string | null = null
    let message = response.statusText || `HTTP ${response.status}`
    try {
      const body = await response.json() as { detail?: string; message?: string }
      if (body.detail) detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
      if (body.message) message = body.message
    } catch {
      // body wasn't JSON — keep defaults
    }
    throw new ApiError(response.status, message, detail)
  }

  // 204 No Content
  if (response.status === 204) return undefined as unknown as T

  return response.json() as Promise<T>
}

/** POST with JSON body. */
export async function apiPost<TBody, TResponse>(
  path: string,
  body: TBody,
): Promise<TResponse> {
  return apiFetch<TResponse>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

/** POST with FormData (multipart/form-data — browser sets boundary automatically). */
export async function apiPostForm<T>(path: string, form: FormData): Promise<T> {
  return apiFetch<T>(path, {
    method: 'POST',
    body: form,
    // Note: do NOT set Content-Type header — browser must set it with boundary
  })
}

/** DELETE request; returns nothing (204 expected). */
export async function apiDelete(path: string): Promise<void> {
  await apiFetch<void>(path, { method: 'DELETE' })
}

/** Fetch raw Blob (for file downloads). */
export async function apiFetchBlob(path: string): Promise<Blob> {
  const url = `${BASE_URL}${path}`
  let response: Response
  try {
    response = await fetch(url, { headers: { Accept: '*/*' } })
  } catch (err) {
    throw new ApiError(0, `Network error: ${(err as Error).message}`)
  }
  if (!response.ok) {
    throw new ApiError(response.status, response.statusText)
  }
  return response.blob()
}
