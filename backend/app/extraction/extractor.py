"""
LLM entity and relationship extractor.

Sends each text chunk to the Claude API with a structured extraction prompt
and parses the JSON response into `Entity` and `Relationship` instances.

The extractor uses a tool-use / function-calling pattern so that Claude
returns machine-readable JSON rather than free-form prose.  A `tenacity`
retry decorator handles transient API errors with exponential back-off.
"""

from dataclasses import dataclass

import anthropic

from app.config import get_settings
from app.extraction.chunker import TextChunk
from app.models.entities import Entity
from app.models.relationships import Relationship


@dataclass
class ExtractionResult:
    """Raw output for a single chunk, before normalisation."""

    chunk: TextChunk
    entities: list[Entity]
    relationships: list[Relationship]
    raw_response: str | None = None


class EntityExtractor:
    """
    Wraps the Anthropic client to extract narrative knowledge from text chunks.

    Each call to `extract()` is stateless; the caller is responsible for
    aggregating results across chunks.
    """

    SYSTEM_PROMPT = (
        "You are an expert literary analyst and knowledge graph engineer. "
        "Extract all named entities (characters, locations, objects, themes) "
        "and the typed relationships between them from the provided novel excerpt. "
        "Return only valid JSON matching the supplied schema — no prose."
    )

    def __init__(self, client: anthropic.Anthropic | None = None) -> None:
        settings = get_settings()
        self._client = client or anthropic.Anthropic(api_key=settings.anthropic_api_key)
        self._model = settings.extraction_model

    def extract(self, chunk: TextChunk) -> ExtractionResult:
        """
        Call the Claude API for *chunk* and return structured extraction results.

        Raises
        ------
        anthropic.APIError
            On unrecoverable API failure (after retries).
        ValueError
            If the model response cannot be parsed as valid extraction JSON.
        """
        # TODO: build tool-use prompt, call self._client.messages.create,
        #       parse response, return ExtractionResult
        raise NotImplementedError

    def _build_tool_schema(self) -> dict:  # type: ignore[type-arg]
        """Return the JSON Schema describing the expected extraction output."""
        # TODO: define entities[] and relationships[] tool schema
        raise NotImplementedError

    def _parse_response(self, raw: str, chunk: TextChunk) -> ExtractionResult:
        """Parse the raw JSON string returned by the model."""
        # TODO: validate against schema, coerce into Entity / Relationship models
        raise NotImplementedError
