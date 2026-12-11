"""Classify a new complaint, load its pattern's playbook and suggest next steps.

    1. LLM extracts product + reason (only names that exist in Neo4j), state, date, amount, key facts
    2. Find the pattern in two independent ways:
         product_reason = where most past complaints with the same product + reason ended up
         narrative      = where the past complaints with the most similar narratives ended up
       Both are returned; match_by picks the one whose playbook is loaded (narrative is used when the
       product + reason has no history)
    3. Load that pattern's playbook: its usual procedures, root causes, evidence and resolutions
    4. LLM reads the complaint with the playbook and suggests the likely root cause, the evidence
       to collect first and questions for the customer. It may only use names from the playbook,
       and is told when the two matches disagree.

    .\.venv\Scripts\python.exe classify.py "Someone used my debit card at a gas station in Tampa..."
"""

import json
import sys
from collections import Counter
from datetime import date
from typing import Literal, Optional

from pydantic import Field, create_model

import llm
from db import NEO4J_DATABASE, get_driver

MATCH_METHODS = {"product_reason": "product + reason", "narrative": "narrative similarity"}
SIMILAR_CASES = 10          # how many past complaints vote in the narrative match

# ---------- LLM schemas ----------

EXTRACT_SYSTEM = """You read consumer complaints sent to a bank and fill in structured fields.
Pick product and reason only from the allowed values. Use null when the complaint does not
make it clear. keyFacts are short phrases with the clues an investigator needs (how the money
left, whether the card is still in the customer's possession, who contacted whom, dates,
places, amounts, earlier opt-outs, insurance or escrow changes and so on).

What the products are:
- Everyday Checking: standard checking account and its DEBIT card. Use it for "checking account"
  or "debit card" when no other checking product is named.
- Prime Checking: premium checking account (and its debit card).
- Clear Access Banking: checkless account with a debit card, often students or new customers.
- Way2Save Savings, Platinum Savings: savings accounts.
- Active Cash Card, Autograph Card, Reflect Card: CREDIT cards. Use Active Cash Card for a
  credit card whose name is not given.
- Fixed-Rate Mortgage, FHA Loan, VA Loan: home loans. Use Fixed-Rate Mortgage when the type is not given.
- Auto Loan: car loans, including insurance the bank added to the loan.
- Zelle: money the customer sent or received with Zelle.

How to pick the reason:
- Trouble during payment process: mortgage payments, escrow, insurance or tax paid (or not) from
  escrow, payment amount changes, payments applied wrongly.
- Struggling to pay mortgage: hardship, loan modification, forbearance, foreclosure.
- Problems with additional add-on products or services: insurance or other products the bank
  added to an AUTO loan or account.
- Transaction was not authorized: money left the account without the customer's permission.
- Card was charged for something you did not purchase with the card: credit card charges not made.
- Fraud or scam: the customer was tricked into sending money themselves."""


def extraction_model(products: list[str], reasons: list[str]):
    return create_model(
        "Extraction",
        product=(Optional[Literal[tuple(products)]], Field(description="Product the complaint is about")),
        reason=(Optional[Literal[tuple(reasons)]], Field(description="Reason for the complaint")),
        state=(Optional[str], Field(description="Two-letter US state code if mentioned, else null")),
        incidentDate=(Optional[str], Field(description="YYYY-MM-DD of the problem if stated, else null")),
        amount=(Optional[float], Field(description="Disputed amount in dollars if stated, else null")),
        keyFacts=(list[str], Field(description="Clues from the narrative, 0 to 6 short phrases")),
    )


UNDETERMINED = "Undetermined"

GUIDE_SYSTEM = """You help a bank complaint investigator decide how to start on a new complaint.
You get the complaint and the playbook of the pattern it was matched to: counts from past closed
cases in that pattern (root causes, the evidence that proved each one, resolutions).
Rules:
- Pick the root cause the complaint's own words point to, and quote those words exactly in clues.
- The playbook counts tell you what is common, not what happened here. If the complaint has no
  words that point to one root cause, answer Undetermined with low confidence, and ask the
  questions that would tell the playbook's root causes apart.
- Evidence first: what would confirm or rule out the likely root cause. Prefer decisive evidence.
- If you are told the two pattern matches disagree, the pattern itself may be wrong: say so in
  reasoning and ask the question that would settle it.
- Be concise and concrete."""


def guidance_model(root_causes: list[str], evidence_types: list[str]):
    """Answer shape whose names must come from the playbook."""
    evidence_step = create_model(
        "EvidenceStep",
        evidenceType=(Literal[tuple(evidence_types)], Field(description="Evidence type from the playbook")),
        why=(str, Field(description="What it confirms or rules out")),
    )
    return create_model(
        "Guidance",
        likelyRootCause=(Literal[tuple(root_causes + [UNDETERMINED])], Field(
            description="Root cause from the playbook, or Undetermined")),
        confidence=(Literal["high", "medium", "low"], ...),
        clues=(list[str], Field(description="Exact words from the complaint that point to the root cause")),
        reasoning=(str, Field(description="Two or three sentences: why this root cause, or why it is unclear")),
        evidenceToCollect=(list[evidence_step], Field(description="In the order to collect them, at most 4")),
        questionsForCustomer=(list[str], Field(description="At most 3")),
    )


# ---------- Cypher ----------

SIMILAR_CYPHER = """MATCH (c:Complaint {status: 'Closed'})-[:IN_PATTERN]->(pat:Pattern)
WHERE c.embedding IS NOT NULL
RETURN elementId(c) AS id, c.complaintId AS complaintId, pat.patternId AS patternId,
       vector.similarity.cosine(c.embedding, $embedding) AS score
ORDER BY score DESC LIMIT $k"""

PAIR_CYPHER = """MATCH (c:Complaint {status: 'Closed'})-[:ABOUT]->(:Product {name: $product}),
      (c)-[:HAS_REASON]->(:Reason {name: $reason}),
      (c)-[:IN_PATTERN]->(p:Pattern)
RETURN p.patternId AS patternId, p.name AS name, count(*) AS cases
ORDER BY cases DESC"""

SAVE_CYPHER = """MATCH (pat:Pattern {patternId: $patternId})
OPTIONAL MATCH (p:Product {name: $product})
OPTIONAL MATCH (r:Reason {name: $reason})
CALL () {
  MATCH (c:Complaint) WHERE c.complaintId STARTS WITH 'C-'
  RETURN coalesce(max(toInteger(substring(c.complaintId, 2))), 100000) + 1 AS next
}
CREATE (c:Complaint {
  complaintId: 'C-' + toString(next), status: 'Received', narrative: $narrative,
  dateReceived: date($dateReceived), channel: $channel,
  embedding: $embedding, embeddingModel: $embeddingModel})
CREATE (c)-[:MATCHED_PATTERN {confidence: $confidence, method: $method, matchedAt: datetime()}]->(pat)
FOREACH (_ IN CASE WHEN p IS NULL THEN [] ELSE [1] END | CREATE (c)-[:ABOUT]->(p))
FOREACH (_ IN CASE WHEN r IS NULL THEN [] ELSE [1] END | CREATE (c)-[:HAS_REASON]->(r))
FOREACH (_ IN CASE WHEN $customerId IS NULL THEN [] ELSE [1] END |
  MERGE (cu:Customer {customerId: $customerId})
    ON CREATE SET cu.state = $state, cu.tags = []
  CREATE (cu)-[:FILED]->(c))
RETURN c.complaintId AS complaintId, elementId(c) AS id"""


# ---------- helpers ----------

def _shares(counter: Counter) -> dict:
    total = sum(counter.values())
    return {k: v / total for k, v in counter.items()} if total else {}


def _weighted_vote(cases: list[dict]) -> Counter:
    votes = Counter()
    for case in cases:
        votes[case["patternId"]] += max(case["score"], 0)
    return votes


def _level(share: float) -> str:
    return "high" if share >= 0.8 else "medium" if share >= 0.5 else "low"


def _match(votes: Counter) -> dict | None:
    """The pattern with the most votes, or None when there is nothing to count."""
    shares = _shares(votes)
    if not shares:
        return None
    pattern_id = max(shares, key=shares.get)
    return {"patternId": pattern_id, "share": round(shares[pattern_id], 3),
            "confidence": _level(shares[pattern_id]),
            "shares": {pid: round(s, 3) for pid, s in shares.items()}}


# ---------- main ----------

def classify(driver, narrative: str, state: str | None = None, date_received: str | None = None,
             channel: str = "Web", customer_id: str | None = None, save: bool = False,
             match_by: str = "product_reason") -> dict:
    if match_by not in MATCH_METHODS:
        raise ValueError(f"match_by must be one of {list(MATCH_METHODS)}")
    narrative = narrative.strip()
    if not narrative:
        raise ValueError("The complaint narrative is empty.")

    with driver.session(database=NEO4J_DATABASE) as session:
        if session.run("MATCH (p:Pattern) RETURN count(p) AS n").single()["n"] == 0:
            raise RuntimeError("No saved patterns. Run patterns.py (or POST /api/patterns/rebuild) first.")
        products = [r["name"] for r in session.run("MATCH (p:Product) RETURN p.name AS name ORDER BY name")]
        reasons = [r["name"] for r in session.run("MATCH (r:Reason) RETURN r.name AS name ORDER BY name")]

        # 1. Extract structured facts from the text.
        extraction = llm.parse(EXTRACT_SYSTEM, narrative, extraction_model(products, reasons))
        product, reason = extraction.product, extraction.reason
        state = (state or extraction.state or "").upper() or None
        context_date = extraction.incidentDate or date_received or date.today().isoformat()
        embedding = llm.embed([narrative])[0]

        # 2. Find the pattern.
        pair = session.run(PAIR_CYPHER, product=product, reason=reason).data() if product and reason else []
        # Two independent matches. The narrative search covers all products and reasons, so it
        # does not depend on what the LLM extracted.
        similar = session.run(SIMILAR_CYPHER, embedding=embedding, k=SIMILAR_CASES).data()
        matches = {
            "product_reason": _match(Counter({p["patternId"]: p["cases"] for p in pair})),
            "narrative": _match(_weighted_vote(similar)),
        }
        used = match_by if matches[match_by] else "narrative"
        method = MATCH_METHODS[used]
        if used != match_by:
            method += " (no past complaints with this product + reason)"
        pattern_id = matches[used]["patternId"]
        level = matches[used]["confidence"]

        # 3. The pattern's playbook.
        pattern = session.run(
            "MATCH (p:Pattern {patternId: $id}) RETURN p.name AS name, p.playbook AS playbook",
            id=pattern_id,
        ).single()
        playbook = json.loads(pattern["playbook"])
        names = {r["id"]: r["name"] for r in session.run(
            "MATCH (p:Pattern) RETURN p.patternId AS id, p.name AS name")}
        for match in filter(None, matches.values()):
            match["name"] = names[match["patternId"]]
        other = matches["narrative" if used == "product_reason" else "product_reason"]
        disagree_with = other["name"] if other and other["patternId"] != pattern_id else None

        # Lets the UI link the new complaint to its product and reason in the graph.
        hub_ids = {
            r["label"]: r["id"]
            for r in session.run(
                "OPTIONAL MATCH (p:Product {name: $product}) "
                "OPTIONAL MATCH (r:Reason {name: $reason}) "
                "UNWIND [['Product', elementId(p)], ['Reason', elementId(r)]] AS x "
                "RETURN x[0] AS label, x[1] AS id",
                product=product, reason=reason,
            )
            if r["id"]
        }

    # 4. Suggested next steps from the complaint and the playbook.
    root_causes = [rc["name"] for rc in playbook["rootCauses"]]
    evidence_types = sorted({e["type"] for g in playbook["evidenceByRootCause"] for e in g["evidence"]})
    guidance = llm.parse(
        GUIDE_SYSTEM,
        json.dumps({
            "complaint": narrative,
            "matchedPattern": pattern["name"],
            "otherMatchDisagrees": (
                f"The {'narrative' if used == 'product_reason' else 'product + reason'} match "
                f"chose a different pattern: {disagree_with}"
            ) if disagree_with else None,
            "playbook": {k: playbook[k] for k in ("procedures", "rootCauses", "evidenceByRootCause", "resolutions")},
        }),
        guidance_model(root_causes, evidence_types),
    ).model_dump()
    # Keep only clues that really are in the complaint (the model often adds quotation marks).
    clues = [c.strip().strip("\"'“”‘’ .,") for c in guidance["clues"]]
    guidance["clues"] = [c for c in clues if c and c.lower() in narrative.lower()]
    if guidance["likelyRootCause"] == UNDETERMINED:
        guidance["confidence"] = "low"

    saved = None
    if save:
        with driver.session(database=NEO4J_DATABASE) as session:
            saved = session.run(
                SAVE_CYPHER,
                patternId=pattern_id, product=product, reason=reason, narrative=narrative,
                dateReceived=date_received or date.today().isoformat(), channel=channel,
                embedding=embedding, embeddingModel=llm.EMBED_MODEL,
                confidence=level, method=method, customerId=customer_id, state=state,
            ).single().data()

    return {
        "extraction": {
            **extraction.model_dump(),
            "state": state,
            "contextDate": context_date,
        },
        "pattern": {
            "patternId": pattern_id,
            "name": pattern["name"],
            "confidence": level,
            "share": matches[used]["share"],
            "method": method,
            "matchedBy": used,
            "matches": matches,
            "productReasonHistory": pair,
            "disagreesWith": disagree_with,
        },
        "similarCases": similar,
        "playbook": playbook,
        "guidance": guidance,
        "hubIds": hub_ids,
        "saved": saved,
    }


if __name__ == "__main__":
    text = " ".join(sys.argv[1:]) or (
        "There are three charges on my Wells Fargo debit card from a gas station in Tampa FL "
        "in July 2024 that I did not make. I still have my card in my wallet. Total $642."
    )
    with get_driver() as driver:
        result = classify(driver, text)
    print(json.dumps({k: result[k] for k in ("extraction", "pattern", "guidance")}, indent=2, default=str))
