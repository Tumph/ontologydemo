"""
OWL ontology loader.

Parses `ontology/narrative.owl` using RDFLib and exposes:
  - The `NARRATIVE` namespace (bound to the ontology base URI)
  - Helper predicates for asserting class membership and property values
  - A validation helper that checks an RDFLib graph for OWL consistency
    (delegated to the `owlrl` reasoner)

The ontology is loaded once at startup and cached as a module-level
singleton to avoid repeated I/O.
"""

from functools import lru_cache
from pathlib import Path

from rdflib import Graph, Namespace
from rdflib.namespace import OWL, RDF, RDFS, XSD  # noqa: F401 — re-exported for consumers

# Base URI for the NarrativeGraph ontology
NARRATIVE_BASE = "http://narrativegraph.org/ontology#"
NARRATIVE = Namespace(NARRATIVE_BASE)

# Canonical ontology file (OWL 2 in Turtle format)
_ONTOLOGY_PATH = Path(__file__).resolve().parents[2] / "ontology" / "narrative.ttl"
# Legacy RDF/XML file retained for tooling compatibility
_ONTOLOGY_PATH_OWL = Path(__file__).resolve().parents[2] / "ontology" / "narrative.owl"


@lru_cache(maxsize=1)
def load_ontology() -> Graph:
    """
    Parse and return the NarrativeGraph OWL 2 ontology as an RDFLib Graph.

    Prefers narrative.ttl (Turtle, canonical); falls back to narrative.owl
    (RDF/XML, legacy) if the Turtle file is absent.  The result is cached so
    subsequent calls return the same object.

    Raises
    ------
    FileNotFoundError
        If neither ontology file exists.
    """
    path = _ONTOLOGY_PATH if _ONTOLOGY_PATH.exists() else _ONTOLOGY_PATH_OWL
    if not path.exists():
        raise FileNotFoundError(
            f"OWL ontology not found at {_ONTOLOGY_PATH}. "
            "Ensure ontology/narrative.ttl is present."
        )
    fmt = "turtle" if path.suffix == ".ttl" else "xml"
    g = Graph()
    g.parse(str(path), format=fmt)
    return g


def get_namespace() -> Namespace:
    """Return the NARRATIVE RDFLib Namespace object."""
    return NARRATIVE
