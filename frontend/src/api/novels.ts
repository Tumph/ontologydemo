/**
 * Novel API client — fetch-based.
 *
 * POST /api/v1/novels/upload?title=…    → uploadNovel()
 * GET  /api/v1/novels                   → listNovels()
 * GET  /api/v1/novels/:id/status        → getNovelStatus()
 * DELETE /api/v1/novels/:id             → deleteNovel()
 */

import { apiFetch, apiPostForm, apiDelete } from './client'
import type {
  NovelSummary,
  NovelUploadResponse,
  ProcessingStatusResponse,
} from '@/types/api'

export async function uploadNovel(
  file: File,
  title?: string,
  author?: string,
): Promise<NovelUploadResponse> {
  const form = new FormData()
  form.append('file', file)

  // title and author go as query params (they're query params, not form fields)
  const params = new URLSearchParams()
  if (title) params.set('title', title)
  if (author) params.set('author', author)
  const qs = params.toString()

  return apiPostForm<NovelUploadResponse>(
    `/api/v1/novels/upload${qs ? `?${qs}` : ''}`,
    form,
  )
}

export async function listNovels(): Promise<NovelSummary[]> {
  return apiFetch<NovelSummary[]>('/api/v1/novels')
}

export async function getNovelStatus(novelId: string): Promise<ProcessingStatusResponse> {
  return apiFetch<ProcessingStatusResponse>(`/api/v1/novels/${novelId}/status`)
}

export async function deleteNovel(novelId: string): Promise<void> {
  return apiDelete(`/api/v1/novels/${novelId}`)
}
