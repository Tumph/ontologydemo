/**
 * WebSocket message types for the novel progress stream.
 *
 * Mirrors the message dict shapes broadcast by app/routes/novels.py:
 *   WS /api/v1/novels/{novel_id}/ws
 */

import type { ProcessingStatus } from './api'

export interface WsStateMessage {
  type: 'state'
  status: ProcessingStatus
  progress: number
  step: string | null
  total_chapters: number
}

export interface WsProgressMessage {
  type: 'progress'
  status: ProcessingStatus
  step: string
  progress: number
  chapter: number | null
  chapters_done: number
  total_chapters: number
  message: string
  entity_counts: Record<string, number>
  elapsed_ms: number
}

export interface WsStatusMessage {
  type: 'status'
  status: ProcessingStatus
  step: string
  progress: number
}

export interface WsCompleteMessage {
  type: 'complete'
  status: ProcessingStatus
  progress: number
}

export interface WsErrorMessage {
  type: 'error'
  status: ProcessingStatus
  error: string
}

export interface WsPingMessage {
  type: 'ping'
}

export type WsMessage =
  | WsStateMessage
  | WsProgressMessage
  | WsStatusMessage
  | WsCompleteMessage
  | WsErrorMessage
  | WsPingMessage
