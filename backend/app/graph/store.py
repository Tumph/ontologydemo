"""
RDF graph store.

Wraps an RDFLib `ConjunctiveGraph` (a dataset of named graphs) with:
  - One named graph per novel (identified by its `novel_id`)
  - Persistence to/from a Turtle (.ttl) file
  - Thread-safe access via a module-level lock
  - A singleton accessor `get_store()` for use across the application

Named graph URIs follow the pattern:
    https://narrativegraph.ai/novels/{novel_id}
"""

import asyncio
import threading
from pathlib import Path

from rdflib import ConjunctiveGraph, Graph, URIRef
from rdflib.namespace import NamespaceManager

from app.graph.ontology import NARRATIVE, load_ontology

_NOVEL_GRAPH_BASE = "https://narrativegraph.ai/novels/"

_store: "GraphStore | None" = None
_store_lock = threading.Lock()


def novel_graph_uri(novel_id: str) -> URIRef:
    """Return the named graph URI for a given novel."""
    return URIRef(f"{_NOVEL_GRAPH_BASE}{novel_id}")


class GraphStore:
    """
    Singleton RDF dataset.

    Manages a `ConjunctiveGraph` where each novel occupies its own named
    graph, allowing per-novel SPARQL queries as well as cross-novel queries
    against the default (union) graph.
    """

    def __init__(self, persist_path: Path) -> None:
        self._path = persist_path
        self._graph = ConjunctiveGraph()
        self._lock = asyncio.Lock()
        self._setup_namespaces()

    # --- Lifecycle ---

    def load(self) -> None:
        """Deserialise the graph from disk if the persistence file exists."""
        # TODO: parse self._path if it exists, merge into self._graph
        raise NotImplementedError

    def save(self) -> None:
        """Serialise the full dataset to the Turtle persistence file."""
        # TODO: ensure parent dir, serialize self._graph to self._path
        raise NotImplementedError

    # --- Named-graph access ---

    def get_novel_graph(self, novel_id: str) -> Graph:
        """Return (or create) the named graph for *novel_id*."""
        # TODO: return Graph(store=self._graph.store, identifier=novel_graph_uri(novel_id))
        raise NotImplementedError

    def list_novel_ids(self) -> list[str]:
        """Return the IDs of all novels that have a named graph."""
        # TODO: iterate ConjunctiveGraph contexts, extract novel_id fragments
        raise NotImplementedError

    def clear_novel(self, novel_id: str) -> None:
        """Remove the named graph and all its triples for *novel_id*."""
        # TODO: self._graph.remove_context(...)
        raise NotImplementedError

    # --- Private helpers ---

    def _setup_namespaces(self) -> None:
        """Bind well-known namespace prefixes to the graph's namespace manager."""
        nm: NamespaceManager = self._graph.namespace_manager
        nm.bind("narrative", NARRATIVE, override=True)
        # Ontology axioms are added to the default graph
        ontology = load_ontology()
        for triple in ontology:
            self._graph.add(triple)


def get_store() -> "GraphStore":
    """
    Return the application-wide `GraphStore` singleton.

    Must be initialised with `init_store()` during application startup before
    this function is called.
    """
    if _store is None:
        raise RuntimeError("GraphStore has not been initialised. Call init_store() first.")
    return _store


def init_store(persist_path: Path) -> "GraphStore":
    """Initialise (or return) the singleton `GraphStore`."""
    global _store
    with _store_lock:
        if _store is None:
            _store = GraphStore(persist_path)
            _store.load()
    return _store
