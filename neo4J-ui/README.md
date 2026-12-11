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
| POST | `/api/complaints/classify` | `{narrative, state?, dateReceived?, save?, matchBy?}` → extraction, pattern (both matches), playbook, suggested next steps |

## How a new complaint is classified (`../neo4j/classify.py`)

1. **LLM extracts** product + reason (only names that exist in Neo4j), state, date, amount, key facts.
2. **Pattern**, matched in two independent ways. Both are returned; `matchBy` picks which one to use:
   - `product_reason` (default): where most past complaints with the same product + reason ended up.
     Falls back to `narrative` when the pair has no history.
   - `narrative`: the 10 past complaints with the most similar narratives vote for their pattern.

   On the graph, the new complaint sits in the chosen pattern. With `narrative` it has dotted lines to
   those 10 complaints; with `product_reason` it is linked to its product and reason.
3. **Playbook** of that pattern, precomputed by `patterns.py`: usual procedures, root causes,
   evidence and resolutions.
4. **Suggested next steps**: the LLM reads the complaint with the playbook and suggests the likely
   root cause (quoting the words that point to it, or Undetermined), evidence to collect first and
   questions for the customer. It can only name root causes and evidence from the playbook, and is
   told when the two matches disagree.

Models are set in `../neo4j/.env` (`OPENAI_CHAT_MODEL`, default `gpt-5.4-mini`;
`OPENAI_EMBED_MODEL`, default `text-embedding-3-small`).
