"""
Integration test: Pride and Prejudice end-to-end pipeline.

Fetches the complete text of Pride and Prejudice from Project Gutenberg,
runs the full extraction pipeline, builds an RDF graph, executes all 10
named SPARQL queries, and validates the output against quality thresholds.

Run with:
    pytest -m integration tests/test_pride_and_prejudice_integration.py -v

Skip with:
    pytest -m "not integration"

The test caches the extraction result to disk (tmp/pp_integration_cache/)
so subsequent runs do not repeat LLM calls.  Delete the cache directory to
force a fresh extraction.
"""

from __future__ import annotations

import json
import re
import textwrap
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from app.extraction.orchestrator import (
    NovelExtractionResult,
    _char_ta,
    _event_ta,
    _loc_ta,
    _rel_ta,
    run_extraction_pipeline,
)
from app.graph.builder import GraphBuildResult, build_novel_graph
from app.graph.sparql import NAMED_QUERIES, QueryLibrary, SparqlProcessor
from app.ingestion.cleaner import clean
from app.ingestion.splitter import split_chapters
from app.models.events import AnyEvent

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_GUTENBERG_URL = "https://www.gutenberg.org/files/1342/1342-0.txt"
_NOVEL_ID = "pride_and_prejudice"
_CACHE_DIR = Path(__file__).parent.parent / "tmp" / "pp_integration_cache"
_RESULT_CACHE = _CACHE_DIR / "extraction_result.json"

# Quality thresholds
_MIN_CHARACTERS = 15
_MIN_EVENTS = 200
_MIN_RELATIONSHIPS = 30
_MIN_LOCATIONS = 5
_MIN_TRIPLES = 2_000

# Characters that must be present (canonical-name substrings, case-insensitive)
_REQUIRED_CHARACTERS = ["Elizabeth Bennet", "Mr. Darcy"]

# Key relationships that must exist (pairs of character name substrings)
_REQUIRED_RELATIONSHIPS = [
    ("Elizabeth", "Darcy"),
    ("Jane", "Bingley"),
    ("Lydia", "Wickham"),
]

# Locations that must be present (canonical-name substrings, case-insensitive)
_REQUIRED_LOCATIONS = ["Longbourn", "Netherfield", "Pemberley"]

# Plot milestones – fuzzy keyword sets; at least one event description must
# contain ALL keywords in a set (case-insensitive) for the milestone to count.
_CAUSAL_MILESTONES: list[tuple[str, list[str]]] = [
    ("Meryton Assembly", ["meryton", "assembly"]),
    ("First Proposal", ["darcy", "proposes"]),
    ("Darcy's Letter", ["darcy", "letter"]),
    ("Pemberley Visit", ["pemberley"]),
    ("Lydia's Elopement", ["lydia", "elope"]),
    ("Final Proposal", ["darcy", "proposes"]),
]

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _fetch_text() -> str:
    """Fetch P&P plain text from Gutenberg (or local cache)."""
    text_cache = _CACHE_DIR / "raw_text.txt"
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if text_cache.exists():
        return text_cache.read_text(encoding="utf-8")
    with urllib.request.urlopen(_GUTENBERG_URL, timeout=60) as resp:  # noqa: S310
        raw_bytes: bytes = resp.read()
    # Gutenberg plain-text files are UTF-8
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    text_cache.write_text(raw_text, encoding="utf-8")
    return raw_text


def _load_cached_result() -> NovelExtractionResult | None:
    """Load a previously-cached extraction result, or return None."""
    if not _RESULT_CACHE.exists():
        return None
    try:
        from app.extraction.orchestrator import ExtractionSummary, NovelExtractionResult  # noqa: PLC0415
        from app.models.textual import Chapter  # noqa: PLC0415

        payload = json.loads(_RESULT_CACHE.read_text(encoding="utf-8"))
        characters = _char_ta.validate_python(payload["characters"])
        locations = _loc_ta.validate_python(payload["locations"])
        events = _event_ta.validate_python(payload["events"])
        relationships = _rel_ta.validate_python(payload["relationships"])
        chapters = [Chapter.model_validate(ch) for ch in payload["chapters"]]
        summary = ExtractionSummary(**payload["summary"])
        warnings: list[str] = payload.get("warnings", [])
        return NovelExtractionResult(
            novel_id=_NOVEL_ID,
            characters=characters,
            locations=locations,
            events=events,
            relationships=relationships,
            chapters=chapters,
            summary=summary,
            warnings=warnings,
        )
    except Exception:  # noqa: BLE001
        return None


def _save_result(result: NovelExtractionResult) -> None:
    """Persist extraction result to disk as JSON."""
    import dataclasses  # noqa: PLC0415

    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "characters": _char_ta.dump_python(result.characters),
        "locations": _loc_ta.dump_python(result.locations),
        "events": _event_ta.dump_python(result.events),
        "relationships": _rel_ta.dump_python(result.relationships),
        "chapters": [ch.model_dump() for ch in result.chapters],
        "summary": dataclasses.asdict(result.summary),
        "warnings": result.warnings,
    }
    _RESULT_CACHE.write_text(
        json.dumps(payload, default=str, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


@pytest.fixture(scope="session")
def extraction_result() -> NovelExtractionResult:
    """Session-scoped fixture: extraction result (from cache or live run)."""
    cached = _load_cached_result()
    if cached is not None:
        return cached

    raw_text = _fetch_text()
    cleaned = clean(raw_text)
    result = run_extraction_pipeline(
        text=cleaned,
        novel_id=_NOVEL_ID,
        cache_dir=_CACHE_DIR,
    )
    _save_result(result)
    return result


@pytest.fixture(scope="session")
def graph_result(extraction_result: NovelExtractionResult) -> GraphBuildResult:
    """Session-scoped fixture: built RDF graph."""
    return build_novel_graph(
        novel_id=_NOVEL_ID,
        characters=extraction_result.characters,
        locations=extraction_result.locations,
        events=extraction_result.events,
        relationships=extraction_result.relationships,
        chapters=extraction_result.chapters,
    )


@pytest.fixture(scope="session")
def query_library(graph_result: GraphBuildResult) -> QueryLibrary:
    """Session-scoped fixture: QueryLibrary bound to the built graph."""
    return QueryLibrary(SparqlProcessor(graph_result.graph))


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------


def _canonical_names(entities: list[Any]) -> list[str]:
    return [getattr(e, "canonical_name", "") for e in entities]


def _name_matches(names: list[str], target: str) -> bool:
    t = target.lower()
    return any(t in n.lower() for n in names)


def _event_descriptions(events: list[AnyEvent]) -> list[str]:
    return [getattr(e, "description", "") for e in events]


def _fuzzy_match(descriptions: list[str], keywords: list[str]) -> bool:
    """Return True if any description contains ALL keywords (case-insensitive)."""
    kw_lower = [k.lower() for k in keywords]
    for desc in descriptions:
        dl = desc.lower()
        if all(k in dl for k in kw_lower):
            return True
    return False


# ---------------------------------------------------------------------------
# Test: entity counts
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_character_count(extraction_result: NovelExtractionResult) -> None:
    count = len(extraction_result.characters)
    assert count >= _MIN_CHARACTERS, (
        f"Expected >= {_MIN_CHARACTERS} characters, got {count}"
    )


@pytest.mark.integration
def test_event_count(extraction_result: NovelExtractionResult) -> None:
    count = len(extraction_result.events)
    assert count >= _MIN_EVENTS, f"Expected >= {_MIN_EVENTS} events, got {count}"


@pytest.mark.integration
def test_relationship_count(extraction_result: NovelExtractionResult) -> None:
    count = len(extraction_result.relationships)
    assert count >= _MIN_RELATIONSHIPS, (
        f"Expected >= {_MIN_RELATIONSHIPS} relationships, got {count}"
    )


@pytest.mark.integration
def test_location_count(extraction_result: NovelExtractionResult) -> None:
    count = len(extraction_result.locations)
    assert count >= _MIN_LOCATIONS, (
        f"Expected >= {_MIN_LOCATIONS} locations, got {count}"
    )


# ---------------------------------------------------------------------------
# Test: required characters present
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize("name", _REQUIRED_CHARACTERS)
def test_required_character_present(
    extraction_result: NovelExtractionResult, name: str
) -> None:
    names = _canonical_names(extraction_result.characters)
    assert _name_matches(names, name), (
        f"Required character '{name}' not found.  Extracted: {names[:20]}"
    )


# ---------------------------------------------------------------------------
# Test: required locations present
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize("location", _REQUIRED_LOCATIONS)
def test_required_location_present(
    extraction_result: NovelExtractionResult, location: str
) -> None:
    names = _canonical_names(extraction_result.locations)
    assert _name_matches(names, location), (
        f"Required location '{location}' not found.  Extracted: {names[:20]}"
    )


# ---------------------------------------------------------------------------
# Test: required relationships present
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize("pair", _REQUIRED_RELATIONSHIPS, ids=[
    f"{a}-{b}" for a, b in _REQUIRED_RELATIONSHIPS
])
def test_required_relationship_present(
    extraction_result: NovelExtractionResult, pair: tuple[str, str]
) -> None:
    char1, char2 = pair
    found = False
    for rel in extraction_result.relationships:
        participants: list[str] = getattr(rel, "participant_ids", [])
        # Match against character canonical names via participant IDs
        matched_chars = set()
        for pid in participants:
            for ch in extraction_result.characters:
                if getattr(ch, "id", "") == pid:
                    cname = getattr(ch, "canonical_name", "").lower()
                    if char1.lower() in cname:
                        matched_chars.add("first")
                    if char2.lower() in cname:
                        matched_chars.add("second")
        if "first" in matched_chars and "second" in matched_chars:
            found = True
            break
    assert found, (
        f"Expected a relationship between '{char1}' and '{char2}' but none found."
    )


# ---------------------------------------------------------------------------
# Test: causal chain milestones
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_causal_chain_milestones(extraction_result: NovelExtractionResult) -> None:
    descriptions = _event_descriptions(extraction_result.events)
    missing: list[str] = []
    for milestone_name, keywords in _CAUSAL_MILESTONES:
        if not _fuzzy_match(descriptions, keywords):
            missing.append(f"{milestone_name} {keywords}")
    # Require at least 4 of the 6 milestones to be identifiable
    found = len(_CAUSAL_MILESTONES) - len(missing)
    assert found >= 4, (
        f"Only {found}/{len(_CAUSAL_MILESTONES)} causal milestones found.  "
        f"Missing: {missing}"
    )


# ---------------------------------------------------------------------------
# Test: RDF graph size
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_rdf_triple_count(graph_result: GraphBuildResult) -> None:
    assert graph_result.total_triples >= _MIN_TRIPLES, (
        f"Expected >= {_MIN_TRIPLES} RDF triples, got {graph_result.total_triples}"
    )


# ---------------------------------------------------------------------------
# Test: no circular causal references
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_no_circular_causal_references(extraction_result: NovelExtractionResult) -> None:
    """DFS cycle detection over causes links."""
    # Build adjacency map: event_id -> list[caused_event_id]
    adj: dict[str, list[str]] = {}
    for ev in extraction_result.events:
        eid = getattr(ev, "id", "")
        causes = getattr(ev, "causes", []) or []
        adj[eid] = list(causes)

    visited: set[str] = set()
    in_stack: set[str] = set()
    cycles_found: list[str] = []

    def dfs(node: str) -> None:
        visited.add(node)
        in_stack.add(node)
        for neighbor in adj.get(node, []):
            if neighbor not in visited:
                dfs(neighbor)
            elif neighbor in in_stack:
                cycles_found.append(f"{node} -> {neighbor}")
        in_stack.discard(node)

    for node in list(adj.keys()):
        if node not in visited:
            dfs(node)

    assert not cycles_found, (
        f"Circular causal references detected: {cycles_found[:10]}"
    )


# ---------------------------------------------------------------------------
# Test: every event has at least one participant
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_every_event_has_participant(extraction_result: NovelExtractionResult) -> None:
    no_participants = [
        getattr(ev, "id", f"event@{i}")
        for i, ev in enumerate(extraction_result.events)
        if not getattr(ev, "participant_ids", None)
    ]
    assert not no_participants, (
        f"{len(no_participants)} events have no participants: "
        f"{no_participants[:10]}"
    )


# ---------------------------------------------------------------------------
# Test: every relationship has exactly 2 participants
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_every_relationship_has_two_participants(
    extraction_result: NovelExtractionResult,
) -> None:
    bad = [
        (getattr(r, "id", f"rel@{i}"), len(getattr(r, "participant_ids", [])))
        for i, r in enumerate(extraction_result.relationships)
        if len(getattr(r, "participant_ids", [])) != 2
    ]
    assert not bad, (
        f"{len(bad)} relationships do not have exactly 2 participants: "
        f"{bad[:10]}"
    )


# ---------------------------------------------------------------------------
# Test: all 10 named SPARQL queries return non-empty results
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_sparql_character_timeline(
    query_library: QueryLibrary, extraction_result: NovelExtractionResult
) -> None:
    names = _canonical_names(extraction_result.characters)
    elizabeth = next(
        (n for n in names if "elizabeth" in n.lower()), "Elizabeth Bennet"
    )
    result = query_library.character_timeline(elizabeth)
    assert result.row_count > 0, (
        f"character_timeline({elizabeth!r}) returned 0 rows"
    )


@pytest.mark.integration
def test_sparql_causal_chain(
    query_library: QueryLibrary, extraction_result: NovelExtractionResult
) -> None:
    # Use the first event that has causes or is caused_by something
    event_id: str | None = None
    for ev in extraction_result.events:
        causes = getattr(ev, "causes", []) or []
        caused_by = getattr(ev, "caused_by", []) or []
        if causes or caused_by:
            event_id = getattr(ev, "id", None)
            break
    if event_id is None and extraction_result.events:
        event_id = getattr(extraction_result.events[0], "id", "ev_001")
    assert event_id, "No events found"
    result = query_library.causal_chain(event_id)
    # The focal event itself is always returned; 1 row is acceptable
    assert result.row_count >= 1, (
        f"causal_chain({event_id!r}) returned 0 rows"
    )


@pytest.mark.integration
def test_sparql_relationship_evolution(
    query_library: QueryLibrary, extraction_result: NovelExtractionResult
) -> None:
    names = _canonical_names(extraction_result.characters)
    elizabeth = next(
        (n for n in names if "elizabeth" in n.lower()), "Elizabeth Bennet"
    )
    darcy = next((n for n in names if "darcy" in n.lower()), "Mr. Darcy")
    result = query_library.relationship_evolution(elizabeth, darcy)
    assert result.row_count > 0, (
        f"relationship_evolution({elizabeth!r}, {darcy!r}) returned 0 rows"
    )


@pytest.mark.integration
def test_sparql_chapter_summary(query_library: QueryLibrary) -> None:
    result = query_library.chapter_summary(1)
    assert result.row_count > 0, "chapter_summary(1) returned 0 rows"


@pytest.mark.integration
def test_sparql_location_events(
    query_library: QueryLibrary, extraction_result: NovelExtractionResult
) -> None:
    names = _canonical_names(extraction_result.locations)
    longbourn = next(
        (n for n in names if "longbourn" in n.lower()),
        names[0] if names else "Longbourn",
    )
    result = query_library.location_events(longbourn)
    assert result.row_count > 0, (
        f"location_events({longbourn!r}) returned 0 rows"
    )


@pytest.mark.integration
def test_sparql_pivotal_events(query_library: QueryLibrary) -> None:
    result = query_library.pivotal_events(threshold=0.5)
    assert result.row_count > 0, "pivotal_events(0.5) returned 0 rows"


@pytest.mark.integration
def test_sparql_character_relationships(
    query_library: QueryLibrary, extraction_result: NovelExtractionResult
) -> None:
    names = _canonical_names(extraction_result.characters)
    elizabeth = next(
        (n for n in names if "elizabeth" in n.lower()), "Elizabeth Bennet"
    )
    result = query_library.character_relationships(elizabeth)
    assert result.row_count > 0, (
        f"character_relationships({elizabeth!r}) returned 0 rows"
    )


@pytest.mark.integration
def test_sparql_thematic_events(
    query_library: QueryLibrary, graph_result: GraphBuildResult
) -> None:
    # Query the graph for any Theme to use as parameter
    sp = SparqlProcessor(graph_result.graph)
    themes_result = sp.query(
        "SELECT ?name WHERE { ?t a narr:Theme ; narr:canonicalName ?name . } LIMIT 5"
    )
    if not themes_result.rows:
        pytest.skip("No themes in graph — skipping thematic_events test")
    theme = themes_result.rows[0]["name"] or ""
    result = query_library.thematic_events(theme)
    assert result.row_count > 0, f"thematic_events({theme!r}) returned 0 rows"


@pytest.mark.integration
def test_sparql_full_chronology(query_library: QueryLibrary) -> None:
    result = query_library.full_chronology()
    assert result.row_count >= _MIN_EVENTS, (
        f"full_chronology() returned {result.row_count} rows, "
        f"expected >= {_MIN_EVENTS}"
    )


@pytest.mark.integration
def test_sparql_narrative_arc(
    query_library: QueryLibrary, extraction_result: NovelExtractionResult
) -> None:
    names = _canonical_names(extraction_result.characters)
    darcy = next((n for n in names if "darcy" in n.lower()), "Mr. Darcy")
    result = query_library.narrative_arc(darcy)
    assert result.row_count > 0, f"narrative_arc({darcy!r}) returned 0 rows"


# ---------------------------------------------------------------------------
# Quality report card (printed at end of session)
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_quality_report_card(
    extraction_result: NovelExtractionResult,
    graph_result: GraphBuildResult,
) -> None:
    """Print a formatted quality report card; always passes."""
    s = extraction_result.summary
    events = extraction_result.events

    # Average confidence (events that carry a confidence field)
    confidences = [
        getattr(ev, "confidence", None) for ev in events
        if getattr(ev, "confidence", None) is not None
    ]
    avg_conf = (
        sum(confidences) / len(confidences) if confidences else float("nan")
    )

    # Causal chain coverage
    total_milestones = len(_CAUSAL_MILESTONES)
    descriptions = _event_descriptions(events)
    found_milestones = sum(
        1 for _, kw in _CAUSAL_MILESTONES if _fuzzy_match(descriptions, kw)
    )

    # Entity breakdown by type
    char_types: dict[str, int] = {}
    for ch in extraction_result.characters:
        t = type(ch).__name__
        char_types[t] = char_types.get(t, 0) + 1

    loc_types: dict[str, int] = {}
    for loc in extraction_result.locations:
        t = type(loc).__name__
        loc_types[t] = loc_types.get(t, 0) + 1

    event_types: dict[str, int] = {}
    for ev in events:
        t = type(ev).__name__
        event_types[t] = event_types.get(t, 0) + 1

    report = textwrap.dedent(f"""
    ╔══════════════════════════════════════════════════════════════╗
    ║          PRIDE & PREJUDICE  ·  QUALITY REPORT CARD          ║
    ╠══════════════════════════════════════════════════════════════╣
    ║  ENTITIES                                                    ║
    ║    Characters : {s.total_characters:>5}   {char_types}
    ║    Locations  : {s.total_locations:>5}   {loc_types}
    ║    Events     : {s.total_events:>5}   (top types: {dict(sorted(event_types.items(), key=lambda x: -x[1])[:3])})
    ║    Relationships: {s.total_relationships:>4}                                      ║
    ║                                                              ║
    ║  RDF GRAPH                                                   ║
    ║    Total triples      : {graph_result.total_triples:>6}                          ║
    ║    Graph warnings     : {len(graph_result.warnings):>3}                             ║
    ║                                                              ║
    ║  EXTRACTION QUALITY                                          ║
    ║    Avg confidence     : {avg_conf:>5.3f}                           ║
    ║    Causal milestones  : {found_milestones}/{total_milestones}                              ║
    ║    API calls          : {s.total_api_calls:>5}                          ║
    ║    Coreference merges : {s.coreference_merges:>3}                             ║
    ║    Cycles broken      : {s.circular_chains_broken:>3}                             ║
    ║    Dangling refs      : {s.invalid_causal_refs_removed:>3}                             ║
    ║    Elapsed (ms)       : {s.elapsed_ms:>9.0f}                      ║
    ╠══════════════════════════════════════════════════════════════╣
    ║  WARNINGS ({len(extraction_result.warnings)})                                          ║""")

    print(report)
    for w in extraction_result.warnings[:20]:
        print(f"  ⚠  {w}")
    if len(extraction_result.warnings) > 20:
        print(f"  … and {len(extraction_result.warnings) - 20} more warnings")
    print("╚══════════════════════════════════════════════════════════════╝\n")

    # This test always passes — its job is to surface the numbers
    assert True
