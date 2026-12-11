"""FastAPI service for the complaints graph.

Run:  .\.venv\Scripts\python.exe -m uvicorn api:app --reload --port 8000

GET  /api/graph                 every complaint-data node and relationship
GET  /api/communities           the saved patterns (Louvain communities) and their playbooks
POST /api/patterns/rebuild      re-run Louvain on closed complaints and save new patterns
POST /api/complaints/classify   match a new complaint to a pattern, return its playbook and suggested next steps
"""

from collections import Counter
from contextlib import asynccontextmanager
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from neo4j.time import Date, DateTime
from pydantic import BaseModel, Field

import classify as classifier
import patterns
from db import NEO4J_DATABASE, get_driver

# Which property to show inside each circle.
CAPTION_KEYS = {
    "Customer": "customerId",
    "Complaint": "complaintId",
    "Product": "name",
    "Reason": "name",
    "Procedure": "name",
    "RootCause": "name",
    "Investigation": "investigationId",
    "Evidence": "type",
    "Resolution": "type",
}

# Not shown in the graph view: pattern bookkeeping and the large embedding vectors.
HIDDEN_LABELS = ["Pattern", "PatternRun"]
HIDDEN_TYPES = ["IN_PATTERN", "FROM_RUN", "MATCHED_PATTERN"]
HIDDEN_PROPERTIES = {"embedding", "embeddingModel", "community"}

driver = None


@asynccontextmanager
async def lifespan(_app):
    global driver
    driver = get_driver()
    yield
    driver.close()


app = FastAPI(title="Complaints Graph API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def to_json(value):
    """Neo4j temporal values are not JSON; turn them into ISO strings."""
    if isinstance(value, (Date, DateTime)):
        return value.iso_format()
    if isinstance(value, list):
        return [to_json(v) for v in value]
    return value


def node_json(node):
    label = next(iter(node.labels), "")
    props = {k: to_json(v) for k, v in node.items() if k not in HIDDEN_PROPERTIES}
    return {
        "id": node.element_id,
        "label": label,
        "caption": str(props.get(CAPTION_KEYS.get(label, ""), label)),
        "properties": props,
    }


@app.get("/api/graph")
def get_graph():
    with driver.session(database=NEO4J_DATABASE) as session:
        nodes = [
            node_json(r["n"])
            for r in session.run(
                "MATCH (n) WHERE none(l IN labels(n) WHERE l IN $hidden) RETURN n",
                hidden=HIDDEN_LABELS,
            )
        ]
        links = session.run(
            "MATCH (a)-[r]->(b) WHERE NOT type(r) IN $hidden "
            "RETURN elementId(r) AS id, elementId(a) AS source, "
            "elementId(b) AS target, type(r) AS type",
            hidden=HIDDEN_TYPES,
        ).data()
    return {
        "nodes": nodes,
        "links": links,
        "stats": {
            "nodeCount": len(nodes),
            "relationshipCount": len(links),
            "labels": dict(Counter(n["label"] for n in nodes).most_common()),
            "relationshipTypes": dict(Counter(l["type"] for l in links).most_common()),
        },
    }


@app.get("/api/communities")
def get_communities():
    """Saved patterns; runs Louvain once if nothing has been saved yet."""
    try:
        return patterns.load_saved(driver) or patterns.rebuild(driver)
    except Exception as exc:  # GDS missing, Neo4j down, ...
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/patterns/rebuild")
def rebuild_patterns():
    try:
        return patterns.rebuild(driver)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


class NewComplaint(BaseModel):
    narrative: str = Field(min_length=10, description="The complaint text")
    state: Optional[str] = Field(None, description="Two-letter state, if known")
    dateReceived: Optional[str] = Field(None, description="YYYY-MM-DD, defaults to today")
    channel: str = "Web"
    customerId: Optional[str] = None
    save: bool = Field(False, description="Store it in Neo4j as a Received complaint")
    matchBy: Literal["product_reason", "narrative"] = Field(
        "product_reason", description="Which of the two pattern matches to load the playbook from")


@app.post("/api/complaints/classify")
def classify_complaint(body: NewComplaint):
    try:
        return classifier.classify(
            driver, body.narrative, state=body.state, date_received=body.dateReceived,
            channel=body.channel, customer_id=body.customerId, save=body.save,
            match_by=body.matchBy,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
