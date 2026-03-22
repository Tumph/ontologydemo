"""
SPARQL query routes.

POST /api/v1/sparql/query
    Execute a SPARQL SELECT query against a novel's graph (or all graphs).

GET  /api/v1/sparql/library
    Return all 10 pre-built named queries with metadata and SPARQL text.

GET  /api/v1/sparql/prefixes
    Return the namespace prefixes auto-prepended to every query.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.graph.sparql import NAMED_QUERIES, SparqlProcessor, _PROLOGUE
from app.models.requests import SparqlQueryRequest, SparqlQueryResponse
from app.store import get_store

router = APIRouter(prefix="/sparql", tags=["sparql"])


@router.post(
    "/query",
    response_model=SparqlQueryResponse,
    summary="Execute a SPARQL SELECT query",
)
async def sparql_query(request: SparqlQueryRequest) -> SparqlQueryResponse:
    """
    Run *request.query* against the stored RDF graph and return tabular results.

    Standard namespace prefixes are prepended automatically.
    Write operations (INSERT, DELETE, DROP, …) are rejected with HTTP 400.

    If ``novel_id`` is provided the query runs against that novel's graph only;
    omit it to query the most-recently-completed novel (useful for testing).
    """
    # Resolve which graph to query
    graph = None
    if request.novel_id is not None:
        state = get_store().get(request.novel_id)
        if state is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Novel '{request.novel_id}' not found.",
            )
        if state.graph is None:
            raise HTTPException(
                status_code=status.HTTP_425_TOO_EARLY,
                detail="Graph not built yet for this novel.",
            )
        graph = state.graph
    else:
        # Fall back to the first completed novel
        for st in get_store().all():
            if st.graph is not None:
                graph = st.graph
                break

    if graph is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No completed novel graphs available. Upload and process a novel first.",
        )

    processor = SparqlProcessor(graph)
    try:
        return processor.query(request.query)
    except ValueError as exc:
        # Write operation or malformed query
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"SPARQL error: {exc}",
        )


@router.get(
    "/library",
    summary="List all pre-built named queries",
)
async def list_query_library() -> list[dict]:
    """
    Return the full library of 10 pre-built named queries.

    Each entry includes:
    - ``name``        — human-readable name
    - ``slug``        — machine-readable identifier
    - ``description`` — what the query returns
    - ``parameters``  — list of required parameter names
    - ``sparql``      — raw SPARQL template (with ``{param}`` placeholders)
    """
    return [
        {
            "name": q.name,
            "slug": q.slug,
            "description": q.description,
            "parameters": q.parameters,
            "sparql": q.template,
        }
        for q in NAMED_QUERIES.values()
    ]


@router.get(
    "/prefixes",
    summary="List automatic namespace prefixes",
    response_model=dict[str, str],
)
async def list_prefixes() -> dict[str, str]:
    """
    Return the PREFIX declarations that are automatically prepended to every query.
    The frontend SPARQL Explorer uses this to populate the editor header.
    """
    prefixes: dict[str, str] = {}
    for line in _PROLOGUE.strip().splitlines():
        line = line.strip()
        if not line.startswith("PREFIX"):
            continue
        _, rest = line.split(" ", 1)
        prefix, uri = rest.strip().split(" ", 1)
        prefixes[prefix.rstrip(":")] = uri.strip("<>")
    return prefixes
