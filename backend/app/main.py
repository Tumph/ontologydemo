"""
FastAPI application factory.

Creates and configures the NarrativeGraph ASGI application:
  - Registers middleware (CORS, request-ID injection)
  - Mounts all API routers under /api/v1
  - Adds startup/shutdown lifecycle handlers for the RDF graph store
  - Exposes /health for liveness probes

Run with: uvicorn app.main:app --reload
"""

from contextlib import asynccontextmanager
from typing import AsyncGenerator

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routes import graph as graph_router
from app.routes import health as health_router
from app.routes import novels as novels_router
from app.routes import sparql as sparql_router
from app.utils.logging import configure_logging

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Handle startup and graceful shutdown of shared resources."""
    settings = get_settings()
    configure_logging(settings.log_level)

    # Initialise the in-memory novel store singleton
    from app.store import get_store
    get_store()

    logger.info("NarrativeGraph starting", version=app.version)

    yield

    logger.info("NarrativeGraph shutting down")


def create_app() -> FastAPI:
    """Construct and return the configured FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title="NarrativeGraph API",
        description=(
            "LLM-powered semantic web extraction from novels. "
            "Builds OWL/RDF knowledge graphs and exposes them for interactive visualisation."
        ),
        version="0.1.0",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    # --- Middleware ---
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # --- Routers ---
    api_prefix = "/api/v1"
    app.include_router(health_router.router)          # /health (no prefix)
    app.include_router(novels_router.router, prefix=api_prefix)
    app.include_router(graph_router.router, prefix=api_prefix)
    app.include_router(sparql_router.router, prefix=api_prefix)

    return app


app = create_app()
