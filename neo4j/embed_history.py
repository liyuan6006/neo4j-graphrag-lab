"""Embed the narrative of every closed complaint and store it on the node.

    .\.venv\Scripts\python.exe embed_history.py          # only complaints without one
    .\.venv\Scripts\python.exe embed_history.py --all    # redo every complaint

Stores:  (:Complaint {embedding: [float...], embeddingModel: 'text-embedding-3-small'})
"""

import argparse

from db import NEO4J_DATABASE, get_driver
from llm import EMBED_MODEL, embed


def embed_history(driver, redo_all: bool = False) -> int:
    with driver.session(database=NEO4J_DATABASE) as session:
        rows = session.run(
            """MATCH (c:Complaint {status: 'Closed'})
            WHERE $all OR c.embedding IS NULL OR c.embeddingModel <> $model
            RETURN c.complaintId AS id, c.narrative AS narrative""",
            all=redo_all, model=EMBED_MODEL,
        ).data()
        if not rows:
            return 0

        # Identical narratives only need one API call.
        texts = sorted({r["narrative"] for r in rows})
        vector_of = dict(zip(texts, embed(texts)))

        session.run(
            """UNWIND $rows AS row
            MATCH (c:Complaint {complaintId: row.id})
            SET c.embedding = row.embedding, c.embeddingModel = $model""",
            rows=[{"id": r["id"], "embedding": vector_of[r["narrative"]]} for r in rows],
            model=EMBED_MODEL,
        ).consume()
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="re-embed every complaint")
    args = parser.parse_args()
    with get_driver() as driver:
        count = embed_history(driver, args.all)
    print(f"Embedded {count} complaints with {EMBED_MODEL}.")
