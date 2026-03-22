/**
 * Application root component.
 *
 * Wraps the full app in:
 *   - TanStack QueryClient (shared data-fetching cache)
 *   - React Router RouterProvider (declarative routing)
 *
 * QueryClient defaults:
 *   - staleTime: 30 s  (most endpoints are stable within a session)
 *   - retry: 2         (network blips)
 *   - refetchOnWindowFocus: false (graph data doesn't change on tab switch)
 */

import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ReactQueryDevtools } from '@tanstack/react-query-devtools'
import { RouterProvider } from 'react-router-dom'
import { router } from './router'
import ToastContainer from '@/components/ui/ToastContainer'
import ReconnectingBanner from '@/components/ui/ReconnectingBanner'
import { toast } from '@/stores/toastStore'
import { ApiError } from '@/types/api'
import '@/styles/index.css'

function formatApiError(error: unknown): string {
  if (error instanceof ApiError) {
    return error.detail ?? error.message
  }
  if (error instanceof Error) return error.message
  return 'An unexpected error occurred.'
}

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 1000 * 30,
      retry: 2,
      refetchOnWindowFocus: false,
    },
  },
  queryCache: new QueryCache({
    onError(error, query) {
      // Only surface background-refetch failures — not initial load errors
      // (those are handled inline by the component).
      if (query.state.data !== undefined) {
        toast.error(formatApiError(error), {
          action: {
            label: 'Retry',
            onClick: () => void queryClient.refetchQueries({ queryKey: query.queryKey }),
          },
        })
      }
    },
  }),
  mutationCache: new MutationCache({
    onError(error) {
      // Mutations surface their own errors inline; we catch only network-level
      // failures (status 0 = no network) here so the caller can still handle
      // validation errors (4xx) themselves.
      if (error instanceof ApiError && error.status === 0) {
        toast.error('Network error — check your connection.', {
          action: {
            label: 'Dismiss',
            onClick: () => undefined,
          },
        })
      }
    },
  }),
})

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ReconnectingBanner />
      <RouterProvider router={router} />
      <ToastContainer />
      {import.meta.env.DEV && <ReactQueryDevtools initialIsOpen={false} />}
    </QueryClientProvider>
  )
}

export default App
