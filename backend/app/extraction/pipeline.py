"""
Extraction pipeline orchestrator.

Ties together chunking, LLM extraction, and normalisation into a single
`ExtractionPipeline` class.  The pipeline is designed to be called from a
background task and reports progress via a callback so that the API can
stream status updates to the frontend.

High-level flow:
  novel text
    → TextChunker.chunk()           [chunking phase]
    → EntityExtractor.extract()×N   [extraction phase, one call per chunk]
    → ExtractionNormaliser.normalise() [normalisation phase]
    → NormalisedExtractionResult    [handed to GraphBuilder]
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.extraction.chunker import TextChunker
from app.extraction.extractor import EntityExtractor, ExtractionResult
from app.extraction.normalizer import ExtractionNormaliser, NormalisedExtractionResult
from app.models.requests import ProcessingStatus


@dataclass
class PipelineProgress:
    """Progress snapshot passed to the optional callback on each step."""

    status: ProcessingStatus
    completed_chunks: int
    total_chunks: int

    @property
    def fraction(self) -> float:
        if self.total_chunks == 0:
            return 0.0
        return self.completed_chunks / self.total_chunks


ProgressCallback = Callable[[PipelineProgress], None]


class ExtractionPipeline:
    """
    Orchestrates the full text → knowledge extraction pipeline.

    Parameters
    ----------
    novel_id:
        Unique identifier for the novel being processed.
    progress_callback:
        Optional callable invoked after each chunk is processed.  Receives a
        `PipelineProgress` snapshot.  Useful for updating a status store from
        a background task.
    """

    def __init__(
        self,
        novel_id: str,
        progress_callback: ProgressCallback | None = None,
    ) -> None:
        self.novel_id = novel_id
        self._callback = progress_callback
        self._chunker = TextChunker()
        self._extractor = EntityExtractor()
        self._normaliser = ExtractionNormaliser(novel_id)

    def run(self, text: str) -> NormalisedExtractionResult:
        """
        Execute the full pipeline for *text* and return the normalised result.

        This method is synchronous and blocking — wrap it in
        `asyncio.to_thread()` when calling from an async context.
        """
        # TODO: chunk → extract (with progress callback) → normalise → return
        raise NotImplementedError

    def _report(self, progress: PipelineProgress) -> None:
        """Fire the progress callback if one was registered."""
        if self._callback is not None:
            self._callback(progress)

    def _extract_chunks(
        self, chunks: list  # list[TextChunk]
    ) -> list[ExtractionResult]:
        """Run extraction on each chunk, reporting progress after each."""
        # TODO: iterate, call self._extractor.extract(chunk), collect results
        raise NotImplementedError
