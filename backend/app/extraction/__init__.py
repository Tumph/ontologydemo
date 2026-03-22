"""
Extraction pipeline package.

Orchestrates the multi-step process of turning raw novel text into structured
entity and relationship data:

  1. chunker    — splits the full text into overlapping windows sized for the
                  LLM context window
  2. extractor  — sends each chunk to the Claude API and receives structured
                  JSON containing entities and relationships
  3. normalizer — deduplicates, merges, and canonicalises the raw extraction
                  results before they are handed off to the graph builder
  4. pipeline   — coordinates all three steps and reports progress
"""
