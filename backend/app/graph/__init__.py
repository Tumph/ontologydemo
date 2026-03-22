"""
Graph / semantic web layer.

Manages the RDF knowledge graph built from extracted narrative data:

  - ontology  : loads and exposes the OWL ontology from narrative.owl
  - store     : singleton RDFLib ConjunctiveGraph with named graphs per novel
  - builder   : translates NormalisedExtractionResult into RDF triples and
                asserts them into the store
  - sparql    : wraps RDFLib's SPARQL processor with convenience helpers
                and query sanitisation
"""
