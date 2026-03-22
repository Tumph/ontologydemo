/**
 * Application router.
 *
 * Route tree:
 *   /                           → redirect to /upload
 *   /upload                     → UploadPage      (novel list + file drop)
 *   /processing/:novelId        → ProcessingPage  (live progress)
 *   /explore/:novelId           → ExploreLayout   (shell with sub-nav)
 *     /explore/:novelId/graph   → GraphView       (2D/3D force graph)
 *     /explore/:novelId/timeline → TimelineView   (D3 swimlane)
 *     /explore/:novelId/sparql  → SparqlView      (SPARQL explorer)
 *
 * Navigation flow:
 *   1. User uploads novel → redirected to /processing/:novelId
 *   2. Extraction complete → redirected to /explore/:novelId/graph
 *   3. User can switch novels or re-open upload from the Header
 */

import { createBrowserRouter, Navigate } from 'react-router-dom'
import UploadPage from '@/pages/UploadPage'
import ProcessingPage from '@/pages/ProcessingPage'
import ExploreLayout from '@/pages/ExploreLayout'
import GraphView from '@/pages/GraphView'
import TimelineView from '@/pages/TimelineView'
import SparqlView from '@/pages/SparqlView'

export const router = createBrowserRouter([
  {
    path: '/',
    element: <Navigate to="/upload" replace />,
  },
  {
    path: '/upload',
    element: <UploadPage />,
  },
  {
    path: '/processing/:novelId',
    element: <ProcessingPage />,
  },
  {
    path: '/explore/:novelId',
    element: <ExploreLayout />,
    children: [
      {
        index: true,
        element: <Navigate to="graph" replace />,
      },
      {
        path: 'graph',
        element: <GraphView />,
      },
      {
        path: 'timeline',
        element: <TimelineView />,
      },
      {
        path: 'sparql',
        element: <SparqlView />,
      },
    ],
  },
  {
    // Catch-all
    path: '*',
    element: <Navigate to="/upload" replace />,
  },
])
