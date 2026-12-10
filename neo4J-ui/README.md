# Complaints Graph UI

React + Vite front end for the FastAPI service in `../neo4j/api.py`.

## Run

1. Neo4j (with GDS) running in Docker: `graphrag-neo4j`
2. One-time setup, from `../neo4j` (and again after reloading data with `run.ps1`):
   ```
   .\.venv\Scripts\python.exe embed_history.py   # embed past narratives (OpenAI)
   .\.venv\Scripts\python.exe patterns.py        # Louvain + save patterns and playbooks
   ```
3. API, from `../neo4j`:
   ```
   .\.venv\Scripts\python.exe -m uvicorn api:app --reload --port 8000
   ```
4. UI, from this folder:
   ```
   npm install
   npm run dev
   ```
5. Open http://localhost:5173 (or http://localhost:5173/?view=communities)

Vite forwards `/api/*` to `http://localhost:8000`.

## Endpoints

| Method | Path | Returns |
|---|---|---|
| GET | `/api/graph` | every complaint-data node and relationship |
| GET | `/api/communities` | saved patterns: node → pattern, summary and playbook per pattern |
| POST | `/api/patterns/rebuild` | re-runs Louvain on closed complaints and saves new patterns |
| POST | `/api/complaints/classify` | `{narrative, state?, dateReceived?, save?}` → extraction, pattern, root cause ranking, guidance, similar cases |

## How a new complaint is classified (`../neo4j/classify.py`)

1. **LLM extracts** product + reason (only names that exist in Neo4j), state, date, amount, key facts, clue strength.
2. **Pattern**: where past complaints with the same product + reason ended up. Narrative
   similarity breaks ties, or decides alone when the pair has no history.
3. **Playbook** of that pattern, precomputed by `patterns.py`.
4. **Root cause ranking** inside the pattern: similar past cases (weighted by clue strength)
   + history for this reason + same state within 90 days.
5. **LLM guidance** from the playbook and the 5 most similar cases, citing complaint IDs.

Models are set in `../neo4j/.env` (`OPENAI_CHAT_MODEL`, default `gpt-5.4-mini`;
`OPENAI_EMBED_MODEL`, default `text-embedding-3-small`).
