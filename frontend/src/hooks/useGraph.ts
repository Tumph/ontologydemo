/**
 * Graph data hooks.
 *
 * TanStack Query hooks for fetching graph data and statistics.
 * These hooks hydrate the graphStore on successful fetch.
 *
 * Exports:
 *  useGraphData(novelId)  — fetches full node-link data, populates graphStore
 *  useGraphStats(novelId) — lightweight stats fetch (triple/node/edge counts)
 */

import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { getGraphData, getGraphStats } from '@/api/graph'
import { useGraphStore } from '@/stores/graphStore'

export function useGraphData(novelId: string | null) {
  const setGraphData = useGraphStore((s) => s.setGraphData)

  const query = useQuery({
    queryKey: ['graph', novelId],
    queryFn: () => getGraphData(novelId!),
    enabled: novelId !== null && novelId !== '',
    staleTime: 1000 * 60 * 5,  // 5 minutes — graph data changes only when re-processed
  })

  useEffect(() => {
    if (query.data) {
      setGraphData(query.data)
    }
  }, [query.data, setGraphData])

  return query
}

export function useGraphStats(novelId: string | null) {
  const setStats = useGraphStore((s) => s.setStats)

  const query = useQuery({
    queryKey: ['graphStats', novelId],
    queryFn: () => getGraphStats(novelId!),
    enabled: novelId !== null && novelId !== '',
    staleTime: 1000 * 30,
  })

  useEffect(() => {
    if (query.data) {
      setStats(query.data)
    }
  }, [query.data, setStats])

  return query
}
