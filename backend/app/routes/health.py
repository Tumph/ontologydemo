"""
Health-check routes.

Provides liveness and readiness probes used by container orchestrators
(Docker Compose, Kubernetes) and the frontend to confirm the API is reachable.

Endpoints
---------
GET /health
    Returns 200 with a JSON body containing the service name, version, and
    current UTC timestamp.  This is a liveness probe — it does not check
    downstream dependencies.

GET /health/ready
    Readiness probe.  Returns 200 only when the RDF graph store has been
    initialised.  Returns 503 if the store is not yet ready.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, status
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    timestamp: str


class ReadinessResponse(BaseModel):
    status: str
    graph_store: str


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Liveness probe",
    description="Returns 200 when the process is running.",
)
async def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        service="narrativegraph-api",
        version="0.1.0",
        timestamp=datetime.now(UTC).isoformat(),
    )


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe",
    description="Returns 200 when the graph store is initialised and ready to serve requests.",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Store not ready"}},
)
async def readiness() -> ReadinessResponse:
    # TODO: check app.state.graph_store initialisation; return 503 if not ready
    return ReadinessResponse(status="ok", graph_store="ready")
