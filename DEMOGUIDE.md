# NarrativeGraph — Complete Technical Guide & Demo Reference

> A full-stack system that reads a novel and produces a queryable semantic knowledge graph: characters, events, locations, relationships, causal chains, and a navigable timeline — all encoded in OWL/RDF and explorable in 2D, 3D, and SPARQL.

---

## Table of Contents

1. [What This System Does (30-second pitch)](#1-what-this-system-does)
2. [Architecture Overview](#2-architecture-overview)
3. [Repository Layout](#3-repository-layout)
4. [The Math & Algorithms](#4-the-math--algorithms)
   - 4.1 [Text Ingestion & Chunking](#41-text-ingestion--chunking)
   - 4.2 [LLM Structured Extraction](#42-llm-structured-extraction)
   - 4.3 [Coreference Resolution](#43-coreference-resolution)
   - 4.4 [Causal Graph Validation](#44-causal-graph-validation)
   - 4.5 [The Dual Time-Axis Model](#45-the-dual-time-axis-model)
   - 4.6 [RDF Triple Construction](#46-rdf-triple-construction)
   - 4.7 [Force-Directed Graph Layout](#47-force-directed-graph-layout)
   - 4.8 [SPARQL Query Processing](#48-sparql-query-processing)
5. [The OWL Ontology](#5-the-owl-ontology)
6. [Pipeline Deep-Dive](#6-pipeline-deep-dive)
   - 6.1 [Stage 0 — Ingestion](#61-stage-0--ingestion)
   - 6.2 [Stage 1 — Location Extraction](#62-stage-1--location-extraction)
   - 6.3 [Stage 2 — Character Extraction](#63-stage-2--character-extraction)
   - 6.4 [Stage 3 — Event Extraction](#64-stage-3--event-extraction)
   - 6.5 [Stage 4 — Relationship Extraction](#65-stage-4--relationship-extraction)
   - 6.6 [Stage 5 — Global Post-Processing](#66-stage-5--global-post-processing)
   - 6.7 [Stage 6 — Graph Construction](#67-stage-6--graph-construction)
7. [Backend API Reference](#7-backend-api-reference)
8. [Frontend Components](#8-frontend-components)
9. [Data Models Reference](#9-data-models-reference)
10. [Configuration & Environment](#10-configuration--environment)
11. [End-to-End Demo Commands](#11-end-to-end-demo-commands)
12. [SPARQL Query Examples](#12-sparql-query-examples)
13. [Testing](#13-testing)
14. [Troubleshooting](#14-troubleshooting)

---

## 1. What This System Does

You paste in a novel. The system:

1. **Reads** the text and splits it into chapters
2. **Extracts** every character, location, event, and relationship using an LLM
3. **Resolves** duplicate references (e.g. "Lizzy" = "Miss Bennet" = "Elizabeth Bennet")
4. **Builds** a formal OWL knowledge graph with 2,000+ RDF triples
5. **Exposes** the graph over a REST API, a WebSocket (live progress), and a SPARQL endpoint
6. **Renders** it as an interactive 2D/3D force-directed graph, a swimlane timeline, and a SPARQL explorer

The same system that processes *Pride and Prejudice* (61 chapters, ~130,000 words, ~20 characters, ~200 events) works on any English novel.

---

## 2. Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                          BROWSER (React 18)                         │
│                                                                     │
│  UploadPage → ProcessingPage → ExploreLayout                        │
│                    │               ├── GraphView  (2D/3D)           │
│                    │               ├── TimelineView (D3 swimlane)   │
│                    │               └── SparqlView  (query explorer) │
│                    │                                                 │
│    Zustand stores  │  TanStack Query hooks  │  axios API client     │
└────────────────────┼────────────────────────┼─────────────────────-─┘
                     │ WebSocket (WS)          │ HTTP
                     ▼                         ▼
┌─────────────────────────────────────────────────────────────────────┐
│                       FastAPI (Python 3.11)                         │
│                                                                     │
│  POST /api/v1/novels/upload                                         │
│   └─► background task ──► Orchestrator ──► Graph Builder           │
│                                 │                                   │
│  WS  /api/v1/novels/{id}/ws ◄──┘ (ProgressEvent stream)           │
│                                                                     │
│  GET  /api/v1/graph/{id}        (GraphData wire format)             │
│  POST /api/v1/sparql/query      (SELECT/ASK over RDFLib graph)      │
│  GET  /api/v1/graph/{id}/export/rdf  (Turtle/JSON-LD/NT/XML)        │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
              ┌────────────┴────────────┐
              │                         │
    ┌─────────▼──────────┐   ┌──────────▼──────────┐
    │  Anthropic Claude  │   │   Google Gemini      │
    │  (claude-sonnet-4) │   │  (gemini-3-flash-preview)  │
    └────────────────────┘   └─────────────────────-┘
              │  forced tool-use            response_mime_type=json
              └──────────────────────────────────────┘
                           structured JSON extraction
```

**Key design choice:** The backend holds the entire extracted graph in memory per novel (in `app/store.py`). There is no database. The RDF graph is an RDFLib `Graph` object that also serialises to `.ttl`. This makes the demo self-contained with zero infrastructure beyond the two Docker containers.

---

## 3. Repository Layout

```
ontology/
├── DEMOGUIDE.md                  ← this file
├── docker-compose.yml            ← one command to start everything
│
├── backend/
│   ├── pyproject.toml            ← Python deps, ruff/mypy/pytest config
│   ├── Dockerfile
│   ├── ontology/
│   │   └── narrative.ttl         ← OWL 2 ontology (the schema)
│   ├── fixtures/
│   │   ├── ch01_ground_truth.py  ← expected extraction for P&P chapter 1
│   │   └── sample_graph.json     ← pre-built example (skip LLM for demos)
│   ├── app/
│   │   ├── main.py               ← FastAPI app factory
│   │   ├── config.py             ← Pydantic Settings (all env vars)
│   │   ├── store.py              ← In-memory per-novel state store
│   │   ├── routes/
│   │   │   ├── novels.py         ← upload, status, WS, list, delete
│   │   │   ├── graph.py          ← GraphData, export, stats
│   │   │   └── sparql.py         ← query, library, prefixes
│   │   ├── models/
│   │   │   ├── base.py           ← OntologyBase, NarrativeEntityBase
│   │   │   ├── enums.py          ← all StrEnums (event types, rel types…)
│   │   │   ├── entities.py       ← Character / Location / PhysicalObject / AbstractConcept
│   │   │   ├── events.py         ← Event hierarchy (12 leaf types)
│   │   │   ├── relationships.py  ← Relationship hierarchy (6 leaf types)
│   │   │   ├── textual.py        ← Chapter, Paragraph, Passage
│   │   │   ├── visualization.py  ← GraphNode, GraphEdge, GraphData (wire)
│   │   │   └── requests.py       ← API request/response schemas
│   │   ├── ingestion/
│   │   │   ├── cleaner.py        ← Gutenberg stripping, Unicode, whitespace
│   │   │   ├── splitter.py       ← Chapter boundary detection → RawChapter[]
│   │   │   └── chunker.py        ← Overlapping word-window chunks
│   │   ├── extraction/
│   │   │   ├── orchestrator.py   ← run_extraction_pipeline() — the main loop
│   │   │   ├── llm_client.py     ← LLMClient protocol + Anthropic + Gemini
│   │   │   ├── character_extractor.py
│   │   │   ├── location_extractor.py
│   │   │   ├── event_extractor.py
│   │   │   ├── relationship_extractor.py
│   │   │   └── coreference.py    ← merge duplicate character references
│   │   └── graph/
│   │       ├── ontology.py       ← load narrative.ttl into RDFLib
│   │       ├── builder.py        ← build_novel_graph() → GraphBuildResult
│   │       ├── converter.py      ← RDF Graph → GraphData wire format
│   │       └── sparql.py         ← SparqlProcessor, NAMED_QUERIES, QueryLibrary
│   └── tests/
│       ├── test_*.py             ← unit tests (no LLM)
│       └── test_pride_and_prejudice_integration.py  ← full-novel integration test
│
└── frontend/
    ├── package.json
    ├── Dockerfile
    └── src/
        ├── App.tsx               ← QueryClient, MutationCache, error toasts
        ├── router.tsx            ← 5 routes
        ├── pages/                ← UploadPage, ProcessingPage, ExploreLayout, GraphView, TimelineView, SparqlView
        ├── components/           ← graph/, timeline/, sparql/, upload/, ui/
        ├── stores/               ← graphStore, novelStore, sparqlStore, toastStore
        ├── hooks/                ← useGraph, useNovel, useSparql
        ├── api/                  ← axios client + typed API functions
        └── types/                ← TypeScript mirrors of Python models
```

---

## 4. The Math & Algorithms

### 4.1 Text Ingestion & Chunking

**Chapter Detection** (`splitter.py`)

The splitter searches for chapter headings using a priority-ordered set of regex patterns:

```
Pattern 1: "Chapter 1" / "Chapter I" / "Chapter One"       (most common)
Pattern 2: "CHAPTER 1" / "CHAPTER ONE"                      (all-caps variants)
Pattern 3: "Part I" / "Part 1" / "Book I"                   (larger divisions)
Pattern 4: "Letter 1" / "Letter I"                          (epistolary novels)
Pattern 5: Roman numeral alone on a line: "I.", "II.", "III."
```

A candidate heading is accepted only if:
- It is short (< 150 characters)
- It is surrounded by blank lines (paragraph-isolated)
- It matches one of the patterns

If fewer than 2 headings are found (unusual structure: stream-of-consciousness, single-chapter novellas), the text falls back to fixed-size section splitting:

```
sections = split at paragraph boundaries closest to every 3,000 words
```

**Overlapping Chunking** (`ingestion/chunker.py`)

Long chapters (> 6,000 words) are split into overlapping windows to prevent entity extraction from losing context at chunk boundaries:

```
chunk_size   = 3,000 words
overlap      = 500 words

Chunk 0: words[0 : 3000]
Chunk 1: words[2500 : 5500]   ← 500-word overlap from Chunk 0
Chunk 2: words[5000 : 8000]   ← 500-word overlap from Chunk 1
...
```

Token estimation (for LLM context budgeting):

```
estimated_tokens ≈ word_count × 1.3
```

The 1.3× factor accounts for punctuation tokens and subword tokenisation (empirically validated against Claude's tokeniser on English prose).

---

### 4.2 LLM Structured Extraction

Each extraction pass uses **forced structured output** — the LLM is required to call a specific tool with a strict JSON schema. This eliminates free-form generation and guarantees parseable output.

**Anthropic (default):**
```json
{
  "tool_choice": { "type": "tool", "name": "extract_characters" },
  "tools": [{ "name": "extract_characters", "input_schema": { ... } }]
}
```
Claude is forced to emit exactly the tool call, never prose. The tool schema acts as a typed contract.

**Gemini:**
```json
{
  "response_mime_type": "application/json",
  "response_schema": { ... }
}
```

Both paths return the same Python dataclasses. The `LLMClient` protocol abstracts the difference:

```python
class LLMClient(Protocol):
    def complete(self, messages, system?) -> LLMResponse
    def complete_json(self, messages, schema, system?) -> dict
```

**Retry strategy for malformed output:**

Each extractor retries up to 3 times. On retry 2+, it appends a clarifying addendum to the conversation:

```
"Your previous response could not be parsed as valid JSON.
 Specifically: {parse_error}. Please return only a valid JSON
 object matching the schema."
```

**Rate-limit retry (LLM client layer, separate from parse retries):**

```
max retries:  5
backoff:      min(2.0 × 2^(attempt−1), 120.0) seconds

attempt 1 → wait  2s
attempt 2 → wait  4s
attempt 3 → wait  8s
attempt 4 → wait 16s
attempt 5 → wait 32s  (capped at 120s)
```

Triggered by `anthropic.RateLimitError`, `anthropic.OverloadedError` (HTTP 429/529), or Gemini quota errors detected by string matching on the exception message.

**Sliding-window rate limiter** (`_RateLimiter` in `orchestrator.py`):

```python
window = 60 seconds
max_calls = 5   (default; configurable via RATE_LIMIT_CALLS_PER_MINUTE)

On acquire():
    expire timestamps older than 60s from the deque
    if len(deque) < max_calls: append now, return
    else: sleep until oldest timestamp exits the window
```

This ensures the orchestrator never exceeds 5 LLM calls per minute regardless of chapter length.

---

### 4.3 Coreference Resolution

After all chapters are extracted, the same character may exist under multiple names:

```
"Elizabeth Bennet" (ch 1) = "Lizzy" (ch 3) = "Miss Bennet" (ch 7)
```

The coreference step uses the LLM to identify merge groups:

**Input prompt:** List all extracted characters with their IDs, names, and aliases.

**LLM output (tool schema):**
```json
{
  "merge_groups": [
    {
      "canonical_id": "elizabeth_bennet",
      "member_ids": ["elizabeth_bennet", "lizzy", "miss_bennet_ch7"],
      "confidence": 0.95
    }
  ]
}
```

**Confidence threshold:** Only groups with `confidence ≥ 0.8` are merged. Groups below 0.8 are logged and discarded to avoid false collapses (e.g. "Miss Bennet" could be Jane *or* Elizabeth depending on context chapter).

**Post-merge:** Every `participant_id` in events and relationships is rewritten from member IDs to the canonical ID. This is done in `_rebuild_entity_references()`.

---

### 4.4 Causal Graph Validation

Events can reference each other via `causes: list[event_id]`. The orchestrator validates this graph in two steps:

**Step 1 — Dangling reference removal:**
```
for each event E:
    for each id in E.causes:
        if id not in known_event_ids:
            remove id from E.causes
            log WARNING
```

**Step 2 — Cycle detection and breaking (DFS):**

```python
WHITE, GRAY, BLACK = 0, 1, 2

def dfs(node):
    color[node] = GRAY
    for neighbor in adj[node]:
        if color[neighbor] == GRAY:          # back-edge → cycle
            remove edge (node → neighbor)    # break the cycle
            log WARNING "circular causal chain broken"
        elif color[neighbor] == WHITE:
            dfs(neighbor)
    color[node] = BLACK
```

This is a standard iterative DFS with a three-colour scheme. The first back edge found in each strongly-connected component is removed, which is sufficient to make the graph a DAG.

After cycle removal, `caused_by` is rebuilt as the exact inverse of `causes` for consistency.

---

### 4.5 The Dual Time-Axis Model

Every event carries two integer timestamps:

| Field | Meaning | Example |
|---|---|---|
| `story_time_order` | Chronological position in the *fictional world* | The Darcy-Wickham history (chapter 36) happened *before* the assembly (chapter 2) in story-time |
| `discourse_order` | The order in which the *text presents* events | The assembly is chapter 2; the history is revealed in chapter 36 |

This distinction, borrowed from narratology (Gérard Genette's *Narrative Discourse*), enables two modes:

- **Timeline view** sorts by `story_time_order` → shows the story as it happened
- **Chapter-order view** sorts by `discourse_order` → shows the reading experience

When the LLM assigns `story_time_order`, it assigns relative integers within a chapter. The orchestrator then **reassigns globally unique values** after all chapters are processed:

```python
# _reassign_global_story_time_order()
# Sort events by (chapter_number, original_story_time_order)
# Re-index 1..N with step 10 (leaves room for insertions)
for i, event in enumerate(sorted_events, start=1):
    event.story_time_order = i * 10
```

The step-10 spacing means future events can be inserted between existing ones without renumbering.

---

### 4.6 RDF Triple Construction

Every extracted entity becomes a set of RDF triples in the ontology namespace `narr:`.

**URI minting:**
```
https://narrativegraph.ai/novels/{novel_id}/{segment}/{entity_id}

Examples:
  https://narrativegraph.ai/novels/pride_and_prejudice/characters/elizabeth_bennet
  https://narrativegraph.ai/novels/pride_and_prejudice/events/ev_netherfield_ball
  https://narrativegraph.ai/novels/pride_and_prejudice/relationships/rel_darcy_elizabeth_romantic
```

**Triple patterns for a character:**
```turtle
<.../elizabeth_bennet>  rdf:type              narr:Protagonist ;
                        narr:canonicalName    "Elizabeth Bennet"^^xsd:string ;
                        narr:alias            "Lizzy" ;
                        narr:alias            "Miss Bennet" ;
                        narr:confidence       0.98^^xsd:decimal ;
                        narr:importanceScore  0.95^^xsd:decimal ;
                        narr:gender           "female" ;
                        narr:residesAt        <.../locations/longbourn> .
```

**Triple patterns for a reified relationship:**
```turtle
<.../relationships/rel_darcy_elizabeth>
    rdf:type                    narr:RomanticRelationship ;
    narr:hasParticipant         <.../characters/fitzwilliam_darcy> ;
    narr:hasParticipant         <.../characters/elizabeth_bennet> ;
    narr:relationshipSentiment  "negative" ;   ← Phase 1 (antagonism)
    narr:startEvent             <.../events/ev_meryton_assembly> ;
    narr:endEvent               <.../events/ev_darcy_second_proposal> ;
    narr:evolvesFrom            owl:Nothing .   ← No predecessor phase
```

Relationships are **reified** — they are nodes, not edges. This enables them to:
- Have their own properties (sentiment, duration, evolution chain)
- Be linked to the specific events that start/end them
- Change over time via `evolvesFrom` chains

**Triple count:** A Pride & Prejudice extraction typically produces 2,000–3,500 triples. A triple count breakdown for a mid-sized novel:

```
Character triples:     ~15 chars × ~12 triples each  = ~180
Location triples:      ~10 locs  × ~8 triples each   =  ~80
Event triples:         ~200 evts × ~10 triples each  = ~2000
Relationship triples:  ~35 rels  × ~8 triples each   =  ~280
Chapter/TextUnit:      ~61 chs   × ~4 triples each   =  ~244
Ontology axioms:       (from narrative.ttl)           =  ~500
                                              Total:  ~3284
```

---

### 4.7 Force-Directed Graph Layout

The frontend uses **react-force-graph-2d** (D3.js) and **react-force-graph-3d** (three.js) for graph visualisation.

D3's force simulation applies these forces per frame until kinetic energy drops below a threshold (alpha < 0.001):

| Force | Formula | Effect |
|---|---|---|
| **Charge** (repulsion) | `F = k / r²` | Nodes repel each other |
| **Link** (spring) | `F = k(d − rest_length)` | Edges pull connected nodes together |
| **Centering** | `F ∝ (center − pos)` | Keeps the graph on-screen |
| **Collision** | `r = node_radius` | Prevents node overlap |

Node sizing is proportional to `importance_score`:
```
node_val = importance_score × 5  + 1   (range: 1.0 to 6.0)
```

Edge weight influences link strength (how stiff the spring is):
```
link_strength = 0.2 + (weight × 0.5)   (range: 0.2 to 0.7)
```

Node colour is determined by group:

| Group | Colour |
|---|---|
| Character | Amber `#f59e0b` |
| Location | Teal `#14b8a6` |
| Event | Purple `#a855f7` |
| Relationship | Rose `#f43f5e` |
| Abstract Concept | Sky `#38bdf8` |

---

### 4.8 SPARQL Query Processing

SPARQL queries are executed against the in-memory RDFLib `Graph` using its built-in SPARQL 1.1 engine.

Every query is automatically prefixed with the standard prologue:
```sparql
PREFIX rdf:   <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
PREFIX owl:   <http://www.w3.org/2002/07/owl#>
PREFIX xsd:   <http://www.w3.org/2001/XMLSchema#>
PREFIX narr:  <http://narrativegraph.org/ontology#>
PREFIX novel: <https://narrativegraph.ai/novels/>
```

Write operations (`INSERT`, `DELETE`, `DROP`, etc.) are blocked by a regex guard before the query reaches RDFLib.

The `NAMED_QUERIES` library (10 pre-built queries) uses `{param}` placeholders that are filled via `_fill_template()`, which SPARQL-escapes all string values (backslashes, double quotes, newlines) to prevent injection:

```python
def _escape_sparql_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
```

---

## 5. The OWL Ontology

**File:** `backend/ontology/narrative.ttl`
**Namespace:** `http://narrativegraph.org/ontology#`  (prefix: `narr:`)
**OWL version:** OWL 2 DL

### Class Hierarchy

```
owl:Thing
└─ narr:NarrativeEntity             (abstract, all story-world entities)
   ├─ narr:Character
   │  ├─ narr:Protagonist           (main character, drives plot)
   │  ├─ narr:Antagonist            (opposes protagonist)
   │  └─ narr:SupportingCharacter   (secondary characters)
   ├─ narr:Location
   │  ├─ narr:DwellingPlace         (homes, estates)
   │  ├─ narr:PublicVenue           (ballrooms, churches, inns)
   │  └─ narr:Region                (counties, countries)
   ├─ narr:PhysicalObject
   │  ├─ narr:Letter
   │  ├─ narr:Vehicle
   │  └─ narr:PersonalEffect
   └─ narr:AbstractConcept
      ├─ narr:Theme                 (e.g. "pride", "class mobility")
      ├─ narr:Emotion               (e.g. "embarrassment", "admiration")
      └─ narr:SocialNorm            (e.g. "entailment", "propriety")

narr:Event                          (abstract)
├─ narr:DialogueEvent               (conversations)
├─ narr:ActionEvent                 (physical actions)
├─ narr:InternalEvent               (thoughts, realisations)
├─ narr:SocialEvent                 (abstract intermediate)
│  ├─ narr:Ball
│  ├─ narr:Dinner
│  ├─ narr:Visit
│  └─ narr:Wedding
├─ narr:TravelEvent
├─ narr:ConflictEvent
└─ narr:RevelationEvent             (secrets revealed, letters read)

narr:Relationship                   (reified — a node, not just an edge)
├─ narr:FamilialRelationship
├─ narr:RomanticRelationship
├─ narr:FriendshipRelationship
├─ narr:RivalryRelationship
├─ narr:EmploymentRelationship
└─ narr:SocialAcquaintance
```

### Key Properties

**Datatype properties (NarrativeEntity):**

| Property | Range | Notes |
|---|---|---|
| `narr:canonicalName` | `xsd:string` | Functional (one per entity) |
| `narr:alias` | `xsd:string` | Multiple allowed |
| `narr:description` | `xsd:string` | LLM-synthesised |
| `narr:confidence` | `xsd:decimal [0,1]` | Extraction certainty |
| `narr:importanceScore` | `xsd:decimal [0,1]` | Story prominence |

**Object properties (Event):**

| Property | Domain → Range | Notes |
|---|---|---|
| `narr:hasEventParticipant` | Event → Character | Min cardinality 1 |
| `narr:occursAt` | Event → Location | |
| `narr:occursWithin` | Event → Chapter | |
| `narr:causes` | Event → Event | DAG (cycles removed) |
| `narr:precedes` | Event → Event | Direct temporal successor |
| `narr:storyTimeOrder` | Event → xsd:integer | Fiction chronology |
| `narr:discourseOrder` | Event → xsd:integer | Text order |

**Object properties (Relationship):**

| Property | Domain → Range | Notes |
|---|---|---|
| `narr:hasParticipant` | Relationship → Character | Exactly 2 (OWL constraint) |
| `narr:evolvesFrom` | Relationship → Relationship | Phase history |
| `narr:startEvent` | Relationship → Event | When it began |
| `narr:endEvent` | Relationship → Event | When it ended/changed |

---

## 6. Pipeline Deep-Dive

### 6.1 Stage 0 — Ingestion

**Input:** Raw text (file upload or string)
**Output:** `List[RawChapter]`

```python
# cleaner.py
text = clean(raw_text)
# 1. strip_gutenberg_boilerplate()   — removes *** START/END *** markers
# 2. normalize_unicode()             — NFC, curly quotes → ASCII
# 3. collapse_whitespace()           — CRLF → LF, 3+ blanks → 2
# 4. fix_linebreak_artifacts()       — join word-wrapped lines within paragraphs

# splitter.py
chapters = split_chapters(text)
# → List[RawChapter(number, heading, title, text)]
```

The minimum word count check (200 words) happens in `routes/novels.py` before the pipeline is started.

---

### 6.2 Stage 1 — Location Extraction

**Per chapter (or per chunk if chapter > 6,000 words)**
**Input:** Chapter text + chapter number
**Output:** `List[AnyLocation]`

The system optionally runs a spaCy NER first-pass to pre-identify `GPE` (geopolitical entity) and `LOC` (location) tokens. These are passed to the LLM as candidate hints (not constraints). The LLM is then asked to:

1. Identify all narrative locations mentioned
2. Classify each as DwellingPlace / PublicVenue / Region
3. Assign a canonical name and description
4. Note containment relationships (`located_in`)

For very long chapters, location extraction runs only on the **first chunk** (the LLM has the chapter's full location vocabulary from the opening pages; locations introduced mid-chapter are rare).

---

### 6.3 Stage 2 — Character Extraction

**Per chunk**
**Input:** Chunk text + chapter number + known_characters (from all previous chapters)
**Output:** `List[AnyCharacter]`

The known-character list is passed to the LLM to reduce duplication. The prompt explicitly says:

> "The following characters are already known. Do not re-create them unless you see strong evidence of a new character with the same name."

The LLM classifies each character as Protagonist / Antagonist / SupportingCharacter, assigns a canonical name (the most formal, unambiguous form — "Mr. Fitzwilliam Darcy" not "Darcy"), a list of aliases seen in this chapter, gender, social class, and importance score.

Stub characters are created if events reference participant IDs that have no corresponding character record (guards against extraction ordering issues).

---

### 6.4 Stage 3 — Event Extraction

**Per chunk**
**Input:** Chunk text + chapter number + known characters + known locations
**Output:** `List[AnyEvent]`

The LLM identifies every discrete, narratively significant action, dialogue, or mental event. For each event:

- **Type:** one of the 12 leaf event types
- **Description:** 1–2 sentence neutral summary
- **Excerpt:** verbatim quote from the text (anchor to source)
- **Participants:** list of character IDs from the known-character list
- **Location:** location ID from the known-location list (optional)
- **story_time_order:** relative integer within chapter (re-indexed globally later)
- **discourse_order:** position in the text (paragraph index)
- **sentiment:** positive / negative / neutral / mixed
- **importance_score:** 0–1 (subjective but consistent within a call)
- **causes:** list of event IDs from this chunk that this event causes
- **narrative_phase:** exposition / rising_action / climax / falling_action / resolution

---

### 6.5 Stage 4 — Relationship Extraction

**Per chapter (full text, not per chunk)**
**Input:** Full chapter text + all characters from this chapter + all events from this chapter
**Output:** `List[AnyRelationship]`

Relationships run on the full chapter text (not per-chunk) because they need global context to identify whether two characters interact across multiple scenes. The LLM is asked to identify **pairs** and model their relationship as:

- **Type:** FamilialRelationship / RomanticRelationship / FriendshipRelationship / RivalryRelationship / EmploymentRelationship / SocialAcquaintance
- **Participants:** exactly 2 character IDs (validated; extras raise a schema error)
- **Sentiment:** positive / negative / neutral / mixed / ambivalent
- **Start event:** the event where this relationship phase begins
- **End event:** the event where it ends or transforms (may be null)
- **Evolves from:** the ID of a previous relationship phase (if this is an evolution)

The `evolves_from` chain enables tracking relationship arcs:
```
SocialAcquaintance (assembly) → RivalryRelationship (ball) → RomanticRelationship (letter) → RomanticRelationship:married (proposal 2)
```

---

### 6.6 Stage 5 — Global Post-Processing

After all chapters are extracted, seven global passes run in order:

| Step | Function | What it does |
|---|---|---|
| 1 | `resolve_coreferences()` | LLM identifies merge groups across all characters |
| 2 | `_build_merge_map()` | Builds `{member_id → canonical_id}` lookup |
| 3 | `_rebuild_entity_references()` | Rewrites participant_ids in events + relationships |
| 4 | `_global_relationship_dedup()` | Removes duplicate (char_pair, type) relationship pairs across chapters |
| 5 | `_reassign_global_story_time_order()` | Re-indexes story_time_order 10, 20, 30… globally |
| 6 | `_validate_and_rebuild_causal()` | Removes dangling causes references; rebuilds caused_by |
| 7 | `_detect_and_break_cycles()` | DFS cycle detection; removes back-edges |

---

### 6.7 Stage 6 — Graph Construction

**Input:** `NovelExtractionResult` (characters, locations, events, relationships, chapters)
**Output:** `GraphBuildResult` (RDFLib Graph, URI map, triple count)

The `GraphBuilder` class:
1. Loads `narrative.ttl` as the base graph (ontology axioms)
2. Iterates entities in order: characters → locations → events → relationships → chapters
3. For each entity: mints a URI, asserts `rdf:type`, asserts all datatype and object properties
4. Resolves cross-references in a deferred second pass (avoids dangling reference errors)
5. Generates abstract concept nodes (Themes, Emotions, SocialNorms) mentioned in event metadata
6. Validates the final graph
7. Returns the in-memory `rdflib.Graph`

The graph is stored in `app/store.py`'s `NovelState` and queried directly — there is no separate triple store process.

---

## 7. Backend API Reference

Base URL: `http://localhost:8000`

### Novel Management

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/v1/novels/upload` | Upload a novel (multipart or plain text). Returns `{novel_id, title}`. Starts background extraction. |
| `GET` | `/api/v1/novels` | List all novels with status and entity counts |
| `GET` | `/api/v1/novels/{id}/status` | Extraction progress `{status, progress 0–1, current_step, error}` |
| `WS` | `/api/v1/novels/{id}/ws` | WebSocket: streaming `ProgressEvent` messages |
| `DELETE` | `/api/v1/novels/{id}` | Remove novel from in-memory store |

**WebSocket message types:**
```json
{ "type": "state",    "data": { ...full NovelState... } }
{ "type": "progress", "data": { "stage": "ch05_events", "progress": 0.42, "entity_counts": {...}, "elapsed_ms": 12400 } }
{ "type": "complete", "data": { "novel_id": "...", "summary": {...} } }
{ "type": "error",    "data": { "message": "..." } }
{ "type": "ping",     "data": {} }
```

### Graph & Visualization

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/v1/graph/{id}` | Full `GraphData` (nodes + edges + stats) for react-force-graph |
| `GET` | `/api/v1/graph/{id}/stats` | Triple/node/edge counts + type distributions |
| `GET` | `/api/v1/graph/{id}/characters` | All extracted characters |
| `GET` | `/api/v1/graph/{id}/events` | All events (query: `chapter`, `character`, `min_importance`, `event_type`) |
| `GET` | `/api/v1/graph/{id}/relationships` | All relationships (query: `character`, `relationship_type`) |
| `GET` | `/api/v1/graph/{id}/timeline` | Events sorted by `story_time_order` |
| `GET` | `/api/v1/graph/{id}/export/rdf` | Download RDF (query: `format=turtle\|json-ld\|nt\|xml`) |
| `GET` | `/api/v1/graph/{id}/export/json` | Download full extraction JSON |
| `GET` | `/api/v1/graph/ontology` | Download the ontology (query: `format=turtle\|xml`) |

### SPARQL

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/v1/sparql/query` | Execute a SELECT or ASK query. Body: `{query, novel_id?}` |
| `GET` | `/api/v1/sparql/library` | Return all 10 named queries with descriptions and parameter lists |
| `GET` | `/api/v1/sparql/prefixes` | Return the standard PREFIX prologue |

---

## 8. Frontend Components

### Page Flow

```
/upload
  → upload a .txt file (DropZone)
  → see existing novels (NovelList)

/processing/:novelId
  → real-time progress bar
  → live entity counts (characters found so far, events, etc.)
  → chapter-by-chapter status
  → auto-navigates to /explore when complete

/explore/:novelId/graph    ← default sub-route
  → 2D/3D toggle
  → filter by: node group, edge type, chapter range, importance threshold
  → click node → NodeDetail panel (aliases, description, confidence, linked events)
  → click edge → EdgeDetail panel (relationship type, sentiment, evolution)
  → search bar → highlights matching nodes

/explore/:novelId/timeline
  → D3 swimlane: x=chapter, y=character lane
  → event bubbles sized by importance
  → click bubble → event detail
  → filter by chapter range, importance, character visibility

/explore/:novelId/sparql
  → query editor (with syntax error parsing)
  → 10 named queries in side panel (click to load and fill params)
  → tabular results with sorting
```

### Zustand Store Structure

```typescript
// novelStore
{
  activeNovelId: string | null
  novels: Record<string, NovelState>
  wsReconnecting: boolean

  setActiveNovel(id): void
  setWsReconnecting(v: boolean): void
}

// graphStore
{
  viewMode: '2d' | '3d'
  filters: {
    nodeGroups: Set<string>        // which entity types to show
    edgeTypes: Set<string>         // which edge types to show
    chapterRange: [number, number] | null
    importanceThreshold: number    // 0–1
    hiddenCharacters: Set<string>  // node IDs of hidden chars
  }
  selectedNode: GraphNode | null
  selectedEdge: GraphEdge | null

  // Derived (computed in selector, not stored)
  filteredNodes: GraphNode[]
  filteredEdges: GraphEdge[]
}

// toastStore
{
  toasts: Toast[]                  // { id, severity, message, action?, duration }
  add(toast): void
  dismiss(id): void
}
```

### Error Handling

- **WebSocket disconnect:** Exponential back-off reconnect (1s → 2s → 4s → … → 30s, max 8 attempts). Shows "Reconnecting…" amber banner at top.
- **Network errors:** `MutationCache.onError` and `QueryCache.onError` in `App.tsx` show toast notifications with a Retry button.
- **SPARQL errors:** `_formatSparqlError()` in `QueryEditor.tsx` parses line/column, unexpected token, timeout, and network errors into human-readable messages.
- **Empty states:** FilterPanel, TimelineChart, and QueryResults all have context-sensitive empty states explaining *why* nothing is shown and offering reset buttons.

---

## 9. Data Models Reference

### AnyCharacter (discriminated union)

```python
# Discriminant field: character_type
AnyCharacter = Annotated[
    Protagonist | Antagonist | SupportingCharacter,
    Field(discriminator="character_type")
]

class Protagonist(NarrativeEntityBase):
    character_type: Literal[CharacterType.PROTAGONIST]
    gender: str | None
    social_class: str | None
    resides_at: str | None            # Location ID
    participant_in_events: list[str]  # Event IDs
    participant_in_relationships: list[str]
```

### AnyEvent (discriminated union, 12 leaf types)

```python
class EventBase(OntologyBase):
    event_type: EventType             # discriminant
    description: str
    excerpt_text: str | None
    participant_ids: list[str]        # min 1 Character ID
    location_id: str | None
    chapter_id: str | None
    story_time_order: int
    discourse_order: int
    sentiment: SentimentValue
    importance_score: float           # 0–1
    narrative_phase: NarrativePhase | None
    causes: list[str]                 # Event IDs
    caused_by: list[str]              # Event IDs (derived from causes)
    confidence: float                 # 0–1
```

### AnyRelationship (discriminated union, 6 leaf types)

```python
class RelationshipBase(OntologyBase):
    relationship_type: RelationshipType  # discriminant
    participant_ids: list[str]           # exactly 2 Character IDs
    relationship_sentiment: RelationshipSentiment
    description: str | None
    start_event_id: str | None
    end_event_id: str | None
    evolves_from_id: str | None
    relationship_status: str | None      # for RomanticRelationship
    relationship_intensity: float | None # 0–1
    confidence: float
```

### GraphData (wire format for react-force-graph)

```typescript
interface GraphNode {
  id: string          // entity slug
  uri: string         // full RDF URI
  label: string       // canonical name
  type: string        // OWL class name
  group: string       // "Character" | "Location" | "Event" | "Relationship"
  properties: Record<string, unknown>
  val: number         // node size (importance × 5 + 1)
}

interface GraphEdge {
  id: string
  source: string      // node id
  target: string      // node id
  type: string        // property local name
  label: string       // human-readable
  weight: number      // 0–1
}
```

---

## 10. Configuration & Environment

### Backend (`.env` or shell exports)

```bash
# Required
ANTHROPIC_API_KEY=sk-ant-api03-...

# Optional: switch to Gemini
LLM_PROVIDER=anthropic                  # or "gemini"
GOOGLE_API_KEY=AIza...                  # required if LLM_PROVIDER=gemini

# Server
HOST=0.0.0.0
PORT=8000
RELOAD=false                            # true for hot-reload in dev
LOG_LEVEL=info                          # debug | info | warning | error

# CORS
ALLOWED_ORIGINS=http://localhost:5173,http://localhost:4173

# Extraction
EXTRACTION_MODEL=claude-sonnet-4-20250514
GEMINI_MODEL=gemini-3-flash-preview
CHUNK_SIZE=4000                         # words per LLM context window
CHUNK_OVERLAP=200                       # overlap words between chunks
RATE_LIMIT_CALLS_PER_MINUTE=5          # LLM calls/minute (Anthropic free tier: 5)
```

### Frontend (`.env.local`)

```bash
VITE_API_BASE_URL=http://localhost:8000   # only needed if not using Docker Compose proxy
```

---

## 11. End-to-End Demo Commands

### Quick Start (Docker — recommended for demo)

```bash
# 1. Clone and enter repo
cd /path/to/ontology

# 2. Set your API key
export ANTHROPIC_API_KEY=sk-ant-...

# 3. Start everything (backend + frontend)
docker compose up --build

# Backend:  http://localhost:8000
# Frontend: http://localhost:5173
# API docs: http://localhost:8000/docs   (FastAPI Swagger UI)
```

---

### Manual Start (development)

**Terminal 1 — Backend:**
```bash
cd backend

# Install (first time)
pip install -e ".[dev]"
# or with Gemini support:
pip install -e ".[dev,gemini]"

# Set env
export ANTHROPIC_API_KEY=sk-ant-...

# Run
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# API docs: http://localhost:8000/docs
# Health:   http://localhost:8000/health
```

**Terminal 2 — Frontend:**
```bash
cd frontend
npm install
npm run dev
# Frontend: http://localhost:5173
```

---

### Upload a Novel via CLI (curl)

```bash
# Upload Pride and Prejudice (plain text from Gutenberg)
curl -X POST http://localhost:8000/api/v1/novels/upload \
  -F "file=@/path/to/pride_and_prejudice.txt" \
  -F "title=Pride and Prejudice" \
  -F "author=Jane Austen"

# Response:
# { "novel_id": "abc123...", "title": "Pride and Prejudice" }

# Poll status
NOVEL_ID="abc123..."
curl http://localhost:8000/api/v1/novels/${NOVEL_ID}/status

# Get graph (once status=COMPLETE)
curl http://localhost:8000/api/v1/graph/${NOVEL_ID} | python3 -m json.tool | head -100

# Export as Turtle
curl "http://localhost:8000/api/v1/graph/${NOVEL_ID}/export/rdf?format=turtle" \
  -o pride_and_prejudice.ttl
```

---

### Download P&P Plain Text

```bash
# Gutenberg plain text (no HTML)
curl -L "https://www.gutenberg.org/files/1342/1342-0.txt" -o pride_and_prejudice.txt
wc -w pride_and_prejudice.txt   # ~130,000 words
```

---

### SPARQL via curl

```bash
NOVEL_ID="abc123..."

# All characters by importance
curl -X POST http://localhost:8000/api/v1/sparql/query \
  -H "Content-Type: application/json" \
  -d "{
    \"novel_id\": \"${NOVEL_ID}\",
    \"query\": \"SELECT ?name ?importance WHERE { ?c a narr:Character ; narr:canonicalName ?name ; narr:importanceScore ?importance . } ORDER BY DESC(?importance) LIMIT 10\"
  }"

# Get the pre-built query library
curl http://localhost:8000/api/v1/sparql/library | python3 -m json.tool
```

---

### Run Tests

```bash
cd backend

# Unit tests (fast, no LLM calls)
pytest -m "not integration" -v

# Integration test — Pride and Prejudice end-to-end (costs real API calls, ~60 min first run)
pytest -m integration tests/test_pride_and_prejudice_integration.py -v -s

# Run a specific unit test file
pytest tests/test_graph_builder.py -v

# Check types
mypy app/

# Lint
ruff check app/ tests/
```

---

### Python REPL — Run the Pipeline Directly

```python
cd backend
python3

>>> from app.ingestion.cleaner import clean
>>> from app.ingestion.splitter import split_chapters
>>> from app.extraction.orchestrator import run_extraction_pipeline
>>> from app.graph.builder import build_novel_graph
>>> from app.graph.sparql import SparqlProcessor, QueryLibrary

# Load and clean a novel
text = open("path/to/book.txt").read()
cleaned = clean(text)
chapters = split_chapters(cleaned)
print(f"{len(chapters)} chapters detected")

# Run extraction (this calls the LLM)
result = run_extraction_pipeline(
    text=cleaned,
    novel_id="my_novel",
    cache_dir=Path("./cache"),
)
print(f"Characters: {len(result.characters)}")
print(f"Events:     {len(result.events)}")
print(f"Relationships: {len(result.relationships)}")
print(f"Warnings: {result.warnings[:5]}")

# Build RDF graph
graph_result = build_novel_graph(
    novel_id="my_novel",
    characters=result.characters,
    locations=result.locations,
    events=result.events,
    relationships=result.relationships,
    chapters=result.chapters,
)
print(f"Triples: {graph_result.total_triples}")

# Query with SPARQL
lib = QueryLibrary(SparqlProcessor(graph_result.graph))
rows = lib.character_timeline("Elizabeth Bennet").rows
for r in rows[:5]:
    print(r["description"])
```

---

### Export the Ontology

```bash
# Download the OWL schema
curl "http://localhost:8000/api/v1/graph/ontology?format=turtle" -o narrative.ttl

# View it
cat backend/ontology/narrative.ttl | head -100
```

---

### Inspect the In-Memory Store

```python
# After uploading via API:
from app.store import store
novel_ids = list(store._novels.keys())
state = store.get(novel_ids[0])
print(state.extraction_result.summary)
```

---

### Frontend Demo Flow (browser)

1. Open `http://localhost:5173`
2. Drag and drop a `.txt` novel file onto the upload area (or click to browse)
3. Watch the progress page — you'll see:
   - Chapter detection count
   - Per-chapter extraction stages (locations → characters → events → relationships)
   - Running entity counts updating live
   - Estimated time remaining
4. When extraction completes, you land on the **Graph View**
5. **Graph interactions:**
   - Drag nodes to rearrange
   - Toggle 2D/3D with the button in the top-right
   - Click a character node → see aliases, description, relationships
   - Use Filter Panel to show only Characters + Relationships (hide Events, Locations)
   - Adjust Importance threshold slider to show only major events
   - Use chapter range to focus on a single chapter
6. Switch to **Timeline View:**
   - See all events on a swimlane ordered by story-time
   - Events for each character appear in their horizontal lane
   - Drag the chapter range selector to zoom in
7. Switch to **SPARQL View:**
   - Click "Character Timeline" from the library panel
   - Type "Elizabeth Bennet" as the parameter
   - Hit Run — see all events she participates in
   - Try writing your own query (PREFIX is auto-added)

---

## 12. SPARQL Query Examples

Copy-paste these directly into the SPARQL explorer (prefix declarations are added automatically).

### All characters by importance

```sparql
SELECT ?name ?type ?importance
WHERE {
  ?char narr:canonicalName ?name ;
        narr:importanceScore ?importance ;
        rdf:type ?type .
  FILTER (STRSTARTS(STR(?type), "http://narrativegraph.org/ontology#"))
  FILTER (?type != narr:Character)
}
ORDER BY DESC(?importance)
```

### Elizabeth Bennet's complete event timeline

```sparql
SELECT ?description ?story_order ?sentiment ?importance ?chapter_num
WHERE {
  ?char narr:canonicalName "Elizabeth Bennet" .
  ?event narr:hasEventParticipant ?char ;
         narr:description ?description ;
         narr:storyTimeOrder ?story_order ;
         narr:sentiment ?sentiment ;
         narr:importanceScore ?importance .
  OPTIONAL {
    ?event narr:occursWithin ?ch .
    ?ch narr:chapterNumber ?chapter_num .
  }
}
ORDER BY ?story_order
```

### All events at Pemberley

```sparql
SELECT ?description ?story_order ?sentiment
WHERE {
  ?loc narr:canonicalName ?ln .
  FILTER (CONTAINS(LCASE(STR(?ln)), "pemberley"))
  ?event narr:occursAt ?loc ;
         narr:description ?description ;
         narr:storyTimeOrder ?story_order ;
         narr:sentiment ?sentiment .
}
ORDER BY ?story_order
```

### The Darcy-Elizabeth relationship arc

```sparql
SELECT ?rel_type ?sentiment ?description ?start_desc ?status
WHERE {
  ?char1 narr:canonicalName ?cn1 .
  FILTER (CONTAINS(LCASE(STR(?cn1)), "darcy"))
  ?char2 narr:canonicalName ?cn2 .
  FILTER (CONTAINS(LCASE(STR(?cn2)), "elizabeth"))
  ?rel narr:hasParticipant ?char1 ;
       narr:hasParticipant ?char2 ;
       rdf:type ?rel_type ;
       narr:relationshipSentiment ?sentiment .
  FILTER (STRSTARTS(STR(?rel_type), "http://narrativegraph.org/ontology#"))
  FILTER (?rel_type != narr:Relationship)
  OPTIONAL { ?rel narr:description ?description . }
  OPTIONAL { ?rel narr:relationshipStatus ?status . }
  OPTIONAL {
    ?rel narr:startEvent ?sev .
    ?sev narr:description ?start_desc .
  }
}
```

### Causal chain from Darcy's letter

```sparql
SELECT ?role ?description ?story_order ?sentiment
WHERE {
  ?focal rdfs:label "ev_darcy_letter"^^xsd:string .
  {
    BIND(?focal AS ?event) BIND("focal" AS ?role)
    ?event narr:description ?description ;
           narr:storyTimeOrder ?story_order ;
           narr:sentiment ?sentiment .
  } UNION {
    ?focal narr:causes+ ?event .
    BIND("descendant" AS ?role)
    ?event narr:description ?description ;
           narr:storyTimeOrder ?story_order ;
           narr:sentiment ?sentiment .
  } UNION {
    ?event narr:causes+ ?focal .
    BIND("ancestor" AS ?role)
    ?event narr:description ?description ;
           narr:storyTimeOrder ?story_order ;
           narr:sentiment ?sentiment .
  }
}
ORDER BY ?story_order
```

### Count of events per chapter

```sparql
SELECT ?chapter_num (COUNT(?event) AS ?event_count)
WHERE {
  ?chapter narr:chapterNumber ?chapter_num .
  ?event narr:occursWithin ?chapter .
}
GROUP BY ?chapter_num
ORDER BY ?chapter_num
```

### All weddings and their participants

```sparql
SELECT ?name ?participant1 ?participant2
WHERE {
  ?event a narr:Wedding ;
         narr:description ?name .
  ?event narr:hasEventParticipant ?p1 ;
         narr:hasEventParticipant ?p2 .
  ?p1 narr:canonicalName ?participant1 .
  ?p2 narr:canonicalName ?participant2 .
  FILTER (?p1 != ?p2)
  FILTER (STR(?p1) < STR(?p2))
}
```

### Characters who are both in romantic and familial relationships

```sparql
SELECT DISTINCT ?name
WHERE {
  ?char narr:canonicalName ?name .
  ?rel1 a narr:RomanticRelationship ; narr:hasParticipant ?char .
  ?rel2 a narr:FamilialRelationship ; narr:hasParticipant ?char .
}
ORDER BY ?name
```

### The 10 most pivotal events with their location

```sparql
SELECT ?description ?importance ?location_name ?chapter_num
WHERE {
  ?event a narr:Event ;
         narr:description ?description ;
         narr:importanceScore ?importance .
  OPTIONAL {
    ?event narr:occursAt ?loc .
    ?loc narr:canonicalName ?location_name .
  }
  OPTIONAL {
    ?event narr:occursWithin ?ch .
    ?ch narr:chapterNumber ?chapter_num .
  }
}
ORDER BY DESC(?importance)
LIMIT 10
```

---

## 13. Testing

### Test Structure

```
tests/
├── test_health.py                        ← API liveness
├── test_api.py                           ← Route integration (mocked extractors)
├── test_ingestion.py                     ← cleaner + splitter
├── test_character_extraction.py          ← LLM mocked, schema validation
├── test_event_extraction.py
├── test_location_extraction.py
├── test_relationship_extraction.py
├── test_graph_builder.py                 ← RDF builder, triple assertions
├── test_sparql.py                        ← SPARQL processor, all 10 named queries
├── test_orchestrator.py                  ← Rate limiter, cache, merge map, cycles
└── test_pride_and_prejudice_integration.py  ← @pytest.mark.integration
```

### Running Tests

```bash
# Fast (no API calls, <30 seconds)
pytest -m "not integration" -v

# Specific module
pytest tests/test_graph_builder.py -v
pytest tests/test_sparql.py -v

# Full integration (first run ~60 min, subsequent runs use disk cache)
# Requires ANTHROPIC_API_KEY
pytest -m integration -v -s

# Coverage report
pytest -m "not integration" --cov=app --cov-report=html
open htmlcov/index.html

# Type checking
mypy app/ --strict

# Linting
ruff check app/ tests/
ruff format --check app/ tests/
```

### Integration Test Assertions

The P&P integration test (`test_pride_and_prejudice_integration.py`) validates 28 conditions:

| Category | Threshold |
|---|---|
| Unique characters | ≥ 15 |
| Events total | ≥ 200 |
| Relationships | ≥ 30 |
| Named locations | ≥ 5 |
| RDF triples | ≥ 2,000 |
| Required characters | Elizabeth Bennet, Mr. Darcy (name matching) |
| Required locations | Longbourn, Netherfield, Pemberley |
| Required relationships | Elizabeth-Darcy, Jane-Bingley, Lydia-Wickham |
| Causal milestones | ≥ 4 of 6 plot milestones identifiable |
| No circular causes | DFS cycle check = 0 cycles |
| Every event | ≥ 1 participant |
| Every relationship | exactly 2 participants |
| All 10 SPARQL queries | return non-empty results |

The test caches the extraction result in `backend/tmp/pp_integration_cache/` so you can re-run validation without paying LLM costs again.

---

## 14. Troubleshooting

### Backend won't start

```bash
# Check API key is set
echo $ANTHROPIC_API_KEY

# Check port is free
lsof -i :8000

# Verbose start
uvicorn app.main:app --reload --log-level debug
```

### "Text is too short" error on upload

The minimum is 200 words. Make sure you're uploading a novel, not a summary. For testing with shorter texts, temporarily lower the threshold in `app/routes/novels.py`.

### Extraction is very slow

The default rate limiter is 5 calls/minute to stay on Anthropic's free tier. To speed up with a paid tier:

```bash
RATE_LIMIT_CALLS_PER_MINUTE=60 uvicorn app.main:app --reload
```

### LLM returns malformed JSON

The extractor retries up to 3 times with a clarifying addendum. If all 3 fail, that chapter is skipped with a WARNING logged in `result.warnings`. Check warnings via:

```bash
curl http://localhost:8000/api/v1/graph/${NOVEL_ID}/export/json | python3 -c "
import json, sys
data = json.load(sys.stdin)
for w in data.get('warnings', []):
    print(w)
"
```

### No chapters detected (0 chapters found)

The splitter falls back to fixed-size sections. Check:
```bash
curl http://localhost:8000/api/v1/novels/${NOVEL_ID}/status
```

Look for a warning like `"Falling back to section splitting"` in logs. This is expected for stream-of-consciousness novels (e.g. Woolf, Joyce) and section-heavy texts.

### WebSocket disconnects during processing

The frontend auto-reconnects with exponential back-off. The amber "Reconnecting…" banner will appear. This is normal — large novels take 30–90 minutes and the WS may timeout. The extraction continues in the background; refresh the page to see the current status.

### SPARQL query returns 0 rows

1. Check you're using the right `novel_id` — the SPARQL endpoint is global; pass `novel_id` in the request body or ensure the frontend's active novel is set.
2. Character/location names are case-insensitive in named queries (`LCASE(STR(?cn)) = LCASE("...")`) but literal SPARQL queries are case-sensitive.
3. Use `CONTAINS()` for partial matching:
   ```sparql
   FILTER (CONTAINS(LCASE(STR(?name)), "darcy"))
   ```
4. Check the prefix — all narr: classes require the auto-prepended PREFIX. Don't add your own (it will conflict).

### RDF export is empty

The graph is only in memory. Export immediately after extraction completes. After server restart, the graph is gone (no persistence by default). To persist, set `GRAPH_STORE_PATH` and the graph builder writes to that path automatically.

### Docker Compose: frontend can't reach backend

The frontend dev server proxies `/api` to the backend container. Check `vite.config.ts` or `frontend/Dockerfile` for the proxy target. If running outside Docker, set:
```bash
# frontend/.env.local
VITE_API_BASE_URL=http://localhost:8000
```

---

*Last updated: March 2026 — NarrativeGraph v0.1.0*
