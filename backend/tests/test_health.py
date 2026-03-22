"""
Tests for the health-check endpoints.

These are the simplest integration tests in the suite — they verify that the
application starts correctly and that the liveness and readiness probes return
the expected shape.  They run without an Anthropic API key or a live graph
store, making them safe to run in CI with no external dependencies.
"""

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return a synchronous TestClient wrapping the FastAPI application."""
    return TestClient(app)


def test_liveness(client: TestClient) -> None:
    """GET /health returns 200 with the expected payload shape."""
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "narrativegraph-api"
    assert "timestamp" in body


def test_readiness(client: TestClient) -> None:
    """GET /health/ready returns 200 when the store is not yet wired up."""
    response = client.get("/health/ready")
    # During scaffolding the readiness probe always returns ok;
    # once the store is integrated this test should check for 503 behaviour too.
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
