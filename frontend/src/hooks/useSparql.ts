/**
 * SPARQL query hooks.
 *
 * TanStack Query hooks for the SPARQL Explorer panel.
 *
 * Exports:
 *  useSparqlQuery(request, enabled)  — execute a SPARQL SELECT query on demand
 *  useSparqlPrefixes()               — fetch the namespace prefix map for the editor header
 */

import { useMutation, useQuery } from '@tanstack/react-query'
import { executeSparqlQuery, getSparqlPrefixes, getSparqlLibrary } from '@/api/sparql'
import { useSparqlStore } from '@/stores'
import type { SparqlQueryRequest } from '@/types/api'

export function useSparqlQuery() {
  return useMutation({
    mutationFn: (request: SparqlQueryRequest) => executeSparqlQuery(request),
  })
}

export function useSparqlPrefixes() {
  return useQuery({
    queryKey: ['sparqlPrefixes'],
    queryFn: getSparqlPrefixes,
    staleTime: Infinity,  // prefixes don't change during a session
  })
}

export function useSparqlLibrary() {
  const libraryLoaded  = useSparqlStore((s) => s.libraryLoaded)
  const setQueryLibrary = useSparqlStore((s) => s.setQueryLibrary)

  return useQuery({
    queryKey: ['sparqlLibrary'],
    queryFn: async () => {
      const lib = await getSparqlLibrary()
      setQueryLibrary(lib)
      return lib
    },
    enabled: !libraryLoaded,
    staleTime: Infinity,
  })
}
