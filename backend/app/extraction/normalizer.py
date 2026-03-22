"""
Extraction normaliser.

After all chunks have been processed, the raw per-chunk results contain
duplicate entity mentions (the same character appearing in multiple chunks),
inconsistent name variants (e.g. "Mr. Darcy" vs "Darcy"), and redundant
relationships.

The normaliser:
  1. Clusters entity mentions by name similarity and alias matching
  2. Selects or synthesises a canonical name for each cluster
  3. Merges attribute dicts, combining non-conflicting fields
  4. Deduplicates relationships, keeping the highest-confidence instance
  5. Returns a clean `NormalisedExtractionResult` ready for graph ingestion
"""

from dataclasses import dataclass, field

from app.extraction.extractor import ExtractionResult
from app.models.entities import Entity
from app.models.relationships import Relationship


@dataclass
class NormalisedExtractionResult:
    """Deduplicated, merged output across all chunks for a single novel."""

    novel_id: str
    entities: list[Entity] = field(default_factory=list)
    relationships: list[Relationship] = field(default_factory=list)


class ExtractionNormaliser:
    """
    Merges and deduplicates raw per-chunk extraction results.

    Usage::

        normaliser = ExtractionNormaliser(novel_id="pride_and_prejudice")
        result = normaliser.normalise(chunk_results)
    """

    def __init__(self, novel_id: str) -> None:
        self.novel_id = novel_id

    def normalise(self, results: list[ExtractionResult]) -> NormalisedExtractionResult:
        """
        Merge all *results* into a single deduplicated extraction.

        Parameters
        ----------
        results:
            Ordered list of per-chunk extraction results from `EntityExtractor`.
        """
        # TODO: implement entity clustering, canonical name selection,
        #       attribute merging, and relationship deduplication
        raise NotImplementedError

    def _cluster_entities(self, entities: list[Entity]) -> list[list[Entity]]:
        """Group entity mentions that refer to the same real-world entity."""
        # TODO: implement fuzzy name matching + alias resolution
        raise NotImplementedError

    def _merge_cluster(self, cluster: list[Entity]) -> Entity:
        """Synthesise a single canonical Entity from a cluster of mentions."""
        # TODO: pick best name, merge attributes, union source_spans
        raise NotImplementedError

    def _deduplicate_relationships(
        self, relationships: list[Relationship]
    ) -> list[Relationship]:
        """Remove duplicate (subject, predicate, object) triples, keeping highest confidence."""
        # TODO: group by (subject_uri, predicate, object_uri), select max confidence
        raise NotImplementedError
