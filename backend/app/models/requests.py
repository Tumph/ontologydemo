"""
API request / response schemas.

Defines the inbound request bodies and standardised response envelopes used
by the NarrativeGraph REST API.  Keeping these separate from domain models
lets us evolve the API surface independently of internal representations.
"""

from enum import StrEnum

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Novel upload & processing
# ---------------------------------------------------------------------------


class ProcessingStatus(StrEnum):
    PENDING = "pending"
    CHUNKING = "chunking"
    EXTRACTING = "extracting"
    BUILDING_GRAPH = "building_graph"
    COMPLETE = "complete"
    FAILED = "failed"


class NovelUploadResponse(BaseModel):
    """Returned immediately after a novel text is accepted for processing."""

    novel_id: str = Field(..., description="Unique identifier for this novel")
    title: str | None = None
    status: ProcessingStatus = ProcessingStatus.PENDING
    message: str = "Novel accepted for processing"


class ProcessingStatusResponse(BaseModel):
    """Polling response for GET /api/v1/novels/{novel_id}/status."""

    novel_id: str
    status: ProcessingStatus
    progress: float = Field(default=0.0, ge=0.0, le=1.0, description="Completion ratio [0, 1]")
    current_step: str | None = None
    error: str | None = None


class NovelSummary(BaseModel):
    """Brief metadata about an ingested novel, used in list responses."""

    novel_id: str
    title: str | None = None
    author: str | None = None
    status: ProcessingStatus
    node_count: int = 0
    edge_count: int = 0


# ---------------------------------------------------------------------------
# SPARQL
# ---------------------------------------------------------------------------


class SparqlQueryRequest(BaseModel):
    """Request body for POST /api/v1/sparql/query."""

    query: str = Field(..., description="SPARQL SELECT or CONSTRUCT query")
    novel_id: str | None = Field(
        None, description="Scope query to a specific novel; omit for global scope"
    )


class SparqlQueryResponse(BaseModel):
    """Response envelope for SPARQL query results."""

    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, str | None]] = Field(default_factory=list)
    row_count: int = 0


# ---------------------------------------------------------------------------
# Generic API envelope
# ---------------------------------------------------------------------------


class ErrorDetail(BaseModel):
    """Standard error body."""

    code: str
    message: str
    detail: str | None = None
