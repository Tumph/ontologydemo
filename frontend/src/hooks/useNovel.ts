/**
 * Novel management hooks.
 *
 * TanStack Query hooks for novel upload, listing, and status polling.
 * Plus a WebSocket hook for real-time processing progress.
 *
 * Exports:
 *  useNovels()                        — list all ingested novels
 *  useNovelStatus(id)                 — poll processing status with auto-refetch until complete
 *  useUploadNovel()                   — mutation hook for file upload
 *  useDeleteNovel()                   — mutation hook for novel deletion
 *  useNovelWebSocket(novelId, opts)   — open WS connection, stream progress into novelStore
 */

import { useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { deleteNovel, getNovelStatus, listNovels, uploadNovel } from '@/api/novels'
import { useNovelStore } from '@/stores/novelStore'
import type { WsMessage } from '@/types/ws'

const WS_RECONNECT_BASE_MS  = 1_000
const WS_RECONNECT_MAX_MS   = 30_000
const WS_RECONNECT_ATTEMPTS = 8

export function useNovels() {
  return useQuery({
    queryKey: ['novels'],
    queryFn: listNovels,
    staleTime: 1000 * 30,
  })
}

export function useNovelStatus(novelId: string | null) {
  return useQuery({
    queryKey: ['novelStatus', novelId],
    queryFn: () => getNovelStatus(novelId!),
    enabled: novelId !== null,
    // Refetch every 2 seconds while processing; stop when complete or failed
    refetchInterval: (query) => {
      const data = query.state.data
      if (!data || data.status === 'complete' || data.status === 'failed') return false
      return 2000
    },
  })
}

export function useUploadNovel() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ file, title, author }: { file: File; title?: string; author?: string }) =>
      uploadNovel(file, title, author),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['novels'] })
    },
  })
}

export function useDeleteNovel() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (novelId: string) => deleteNovel(novelId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['novels'] })
    },
  })
}

// ── WebSocket hook ────────────────────────────────────────────────────────────

interface WebSocketOptions {
  /** Called when the socket opens successfully. */
  onOpen?: () => void
  /** Called when the socket closes (normally or on error). */
  onClose?: () => void
  /** Only connect when true (default: true). */
  enabled?: boolean
}

// Derive WebSocket base from the current page host so the connection goes
// through Vite's proxy in dev (ws://localhost:5173) or direct in prod.
const WS_BASE = (() => {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${window.location.host}`
})()

/**
 * useNovelWebSocket
 *
 * Opens a WebSocket to WS /api/v1/novels/{novelId}/ws and dispatches
 * incoming messages into novelStore.  Auto-reconnects on disconnect with
 * exponential back-off; sets `wsReconnecting` while retrying.
 *
 *   'progress' → appendProgressEvent
 *   'status'   → setProcessingStatus (partial update)
 *   'complete' → setProcessingStatus + invalidate novelStatus query
 *   'error'    → setProcessingStatus with failed status
 */
export function useNovelWebSocket(novelId: string | null, options: WebSocketOptions = {}) {
  const { onOpen, onClose, enabled = true } = options

  const appendProgressEvent = useNovelStore((s) => s.appendProgressEvent)
  const setProcessingStatus = useNovelStore((s) => s.setProcessingStatus)
  const setWsConnected      = useNovelStore((s) => s.setWsConnected)
  const setWsReconnecting   = useNovelStore((s) => s.setWsReconnecting)
  const queryClient = useQueryClient()

  const socketRef    = useRef<WebSocket | null>(null)
  const attemptRef   = useRef(0)
  const timeoutRef   = useRef<ReturnType<typeof setTimeout> | null>(null)
  // true once we've seen a 'complete' or 'error' — stop reconnecting
  const terminalRef  = useRef(false)

  useEffect(() => {
    if (!novelId || !enabled) return

    terminalRef.current  = false
    attemptRef.current   = 0

    function connect() {
      const url = `${WS_BASE}/api/v1/novels/${novelId}/ws`
      const ws = new WebSocket(url)
      socketRef.current = ws

      ws.onopen = () => {
        attemptRef.current = 0
        setWsConnected(true)
        setWsReconnecting(false)
        onOpen?.()
      }

      ws.onmessage = (event) => {
        let msg: WsMessage
        try {
          msg = JSON.parse(event.data as string) as WsMessage
        } catch {
          return
        }

        switch (msg.type) {
          case 'progress':
            appendProgressEvent(msg)
            setProcessingStatus({
              novel_id: novelId!,
              status: msg.status,
              progress: msg.progress,
              current_step: msg.step,
              error: null,
            })
            break

          case 'status':
            setProcessingStatus({
              novel_id: novelId!,
              status: msg.status,
              progress: msg.progress,
              current_step: msg.step,
              error: null,
            })
            break

          case 'complete':
            terminalRef.current = true
            setProcessingStatus({
              novel_id: novelId!,
              status: msg.status,
              progress: msg.progress,
              current_step: null,
              error: null,
            })
            queryClient.invalidateQueries({ queryKey: ['novelStatus', novelId] })
            queryClient.invalidateQueries({ queryKey: ['novels'] })
            break

          case 'error':
            terminalRef.current = true
            setProcessingStatus({
              novel_id: novelId!,
              status: msg.status,
              progress: 0,
              current_step: null,
              error: msg.error,
            })
            break

          case 'ping':
            break

          default:
            break
        }
      }

      ws.onerror = () => {
        setWsConnected(false)
      }

      ws.onclose = () => {
        setWsConnected(false)

        if (terminalRef.current) {
          onClose?.()
          return
        }

        // Attempt reconnect with exponential back-off
        const attempt = ++attemptRef.current
        if (attempt > WS_RECONNECT_ATTEMPTS) {
          setWsReconnecting(false)
          onClose?.()
          return
        }

        const delay = Math.min(
          WS_RECONNECT_BASE_MS * Math.pow(2, attempt - 1),
          WS_RECONNECT_MAX_MS,
        )
        setWsReconnecting(true)
        timeoutRef.current = setTimeout(connect, delay)
      }
    }

    connect()

    return () => {
      terminalRef.current = true
      if (timeoutRef.current) clearTimeout(timeoutRef.current)
      socketRef.current?.close()
      socketRef.current = null
      setWsConnected(false)
      setWsReconnecting(false)
    }
  }, [novelId, enabled]) // eslint-disable-line react-hooks/exhaustive-deps

  return { socket: socketRef.current }
}
