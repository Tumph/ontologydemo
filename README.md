# NarrativeGraph

LLM-powered semantic knowledge graph extraction and interactive visualisation for novels.

Upload a plain-text novel → Claude extracts entities and relationships → browse the narrative as an interactive OWL/RDF knowledge graph in 2D or 3D.

## Architecture

```
narrativegraph/
├── backend/                Python · FastAPI · RDFLib · Anthropic SDK
│   ├── app/
│   │   ├── models/         Pydantic DTOs (entities, relationships, graph, requests)
│   │   ├── extraction/     Text chunker → LLM extractor → normaliser → pipeline
│   │   ├── graph/          OWL ontology loader, RDF store, graph builder, SPARQL
│   │   ├── routes/         health, novels, graph, sparql
│   │   └── utils/          structured logging, text helpers
│   ├── ontology/           narrative.owl  (OWL/RDF-XML)
│   ├── fixtures/           Sample novel excerpt + pre-built graph JSON
│   └── tests/
└── frontend/               React · TypeScript · Vite
    └── src/
        ├── components/     upload/ graph/ timeline/ sparql/ detail/ layout/
        ├── stores/         graphStore · novelStore · uiStore  (Zustand)
        ├── hooks/          useGraph · useNovel · useSparql  (TanStack Query)
        ├── api/            client · novels · graph · sparql  (axios)
        ├── types/          graph · novel · api
        └── styles/         index.css · graph.css
```

## Quick start

### Backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env          # add your ANTHROPIC_API_KEY
uvicorn app.main:app --reload
# API docs: http://localhost:8000/api/docs
```

### Frontend

```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
# App: http://localhost:5173
```

### Docker Compose (full stack)

```bash
cp backend/.env.example backend/.env   # add ANTHROPIC_API_KEY
docker compose up --build
```

## Tech stack

| Layer | Technology |
|---|---|
| Backend API | FastAPI + uvicorn |
| LLM extraction | Anthropic Claude (claude-sonnet-4-20250514) |
| Semantic web | RDFLib + OWL-RL reasoner |
| Ontology | OWL 2 (RDF/XML) |
| Frontend | React 18 + TypeScript + Vite |
| 2D graph | react-force-graph-2d (D3.js) |
| 3D graph | react-force-graph-3d (three.js) |
| State | Zustand |
| Data fetching | TanStack Query v5 |
