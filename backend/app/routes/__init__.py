"""
API routes package.

Each module in this package registers an APIRouter that is mounted by the
application factory in app.main.  Route modules:

  - health  : liveness and readiness probes (/health)
  - novels  : novel upload, status polling, and listing (/api/v1/novels)
  - graph   : graph data retrieval and stats (/api/v1/graph)
  - sparql  : SPARQL query endpoint (/api/v1/sparql)
"""
