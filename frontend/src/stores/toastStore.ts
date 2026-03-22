/**
 * Toast notification store.
 *
 * Lightweight store for ephemeral user-facing notifications.
 * Toasts auto-dismiss after `duration` ms (default 5000).
 * Error toasts may include a `retry` callback to re-attempt the failed action.
 */

import { create } from 'zustand'

export type ToastSeverity = 'info' | 'success' | 'warning' | 'error'

export interface Toast {
  id: string
  severity: ToastSeverity
  message: string
  /** Optional label + action for a retry / action button. */
  action?: { label: string; onClick: () => void }
  /** Auto-dismiss delay in ms. 0 = never auto-dismiss. Default: 5000. */
  duration: number
}

interface ToastStore {
  toasts: Toast[]
  add: (toast: Omit<Toast, 'id'>) => string
  dismiss: (id: string) => void
  dismissAll: () => void
}

let _seq = 0

export const useToastStore = create<ToastStore>((set) => ({
  toasts: [],

  add(toast) {
    const id = `toast_${++_seq}`
    set((s) => ({ toasts: [...s.toasts, { ...toast, id }] }))
    return id
  },

  dismiss(id) {
    set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }))
  },

  dismissAll() {
    set({ toasts: [] })
  },
}))

// ── Convenience helpers ────────────────────────────────────────────────────────

const store = () => useToastStore.getState()

export const toast = {
  info:    (msg: string, opts?: Partial<Omit<Toast, 'id' | 'severity' | 'message'>>) =>
    store().add({ severity: 'info',    message: msg, duration: 4000, ...opts }),
  success: (msg: string, opts?: Partial<Omit<Toast, 'id' | 'severity' | 'message'>>) =>
    store().add({ severity: 'success', message: msg, duration: 4000, ...opts }),
  warning: (msg: string, opts?: Partial<Omit<Toast, 'id' | 'severity' | 'message'>>) =>
    store().add({ severity: 'warning', message: msg, duration: 6000, ...opts }),
  error:   (msg: string, opts?: Partial<Omit<Toast, 'id' | 'severity' | 'message'>>) =>
    store().add({ severity: 'error',   message: msg, duration: 0,    ...opts }),
}
