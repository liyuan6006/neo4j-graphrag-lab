"""Classify a new complaint against the saved patterns and draft investigation guidance.

    1. LLM extracts product + reason (only names that exist in Neo4j), state, date, amount, key facts
    2. Find the pattern: where past complaints with the same product + reason ended up
       (narrative similarity breaks ties, or decides alone when the pair has no history)
    3. Load the pattern's playbook
    4. Rank its root causes: similar past cases + how often each cause occurs for this
       reason in the pattern + cases in the same state around the same time
    5. LLM writes the guidance from the playbook and the most similar cases

    .\.venv\Scripts\python.exe classify.py "Someone used my debit card at a gas station in Tampa..."
"""

import json
import sys
from collections import Counter
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, create_model

import llm
from db import NEO4J_DATABASE, get_driver

PAIR_SHARE_TRUSTED = 0.75   # below this, narrative similarity breaks the tie
NEARBY_DAYS = 90            # "same time" window for the state/date context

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
        clueStrength=(Literal["none", "some", "strong"], Field(
            description="How much the narrative says about HOW the problem happened (not just that it "
                        "happened): none = only states the problem, some = one hint, strong = clear details")),
    )


# How much the similar-case vote counts, by how much the narrative says (step 4).
SIMILARITY_WEIGHT = {"none": 0.1, "some": 0.35, "strong": 0.5}


class EvidenceStep(BaseModel):
    evidenceType: str = Field(description="An evidence type from the playbook")
    why: str = Field(description="What it confirms or rules out")


class Guidance(BaseModel):
    summary: str = Field(description="Two or three sentences for the investigator")
    likelyRootCause: str = Field(description="A root cause from the playbook, or 'Undetermined'")
    confidence: Literal["high", "medium", "low"]
    reasoning: str = Field(description="Why, referring to clues and cited cases")
    procedure: str = Field(description="Procedure to follow, from the playbook")
    evidenceToCollect: list[EvidenceStep] = Field(description="In the order to collect them")
    questionsForCustomer: list[str]
    expectedResolution: str = Field(description="Likely outcome, amount range and time, from the playbook")
    citedCases: list[str] = Field(description="complaintIds of the past cases relied on")


GUIDE_SYSTEM = """You help bank complaint investigators decide how to work a new complaint.
You get the new complaint, the pattern it matched, that pattern's playbook (counts from past
closed cases), a root cause ranking and the most similar past cases.
Rules:
- Use only root causes, procedures and evidence types that appear in the playbook.
- Order the evidence so the decisive evidence (decisive: true) for the top candidates comes first.
- Cite the complaintIds of the past cases you rely on.
- If the narrative has no distinguishing clues, say so, set confidence to low, and focus on the
  evidence and customer questions that would tell the candidate root causes apart.
- Be concise and concrete."""

# ---------- Cypher ----------

SIMILAR_CYPHER = """MATCH (c:Complaint {status: 'Closed'})-[:IN_PATTERN]->(pat:Pattern)
WHERE c.embedding IS NOT NULL
  AND ($patternId IS NULL OR pat.patternId = $patternId)
  AND ($product IS NULL OR EXISTS { (c)-[:ABOUT]->(:Product {name: $product}) })
  AND ($reason IS NULL OR EXISTS { (c)-[:HAS_REASON]->(:Reason {name: $reason}) })
WITH c, pat, vector.similarity.cosine(c.embedding, $embedding) AS score
ORDER BY score DESC LIMIT $k
MATCH (cu:Customer)-[:FILED]->(c)-[:ABOUT]->(p:Product), (c)-[:HAS_REASON]->(r:Reason),
      (c)-[:HAS_INVESTIGATION]->(i:Investigation)-[:FOLLOWED]->(proc:Procedure)
OPTIONAL MATCH (c)-[:HAS_RESOLUTION]->(res:Resolution)
CALL (c) { OPTIONAL MATCH (c)-[:HAS_ROOT_CAUSE]->(rc:RootCause) RETURN collect(rc.name) AS rootCauses }
CALL (i) {
  OPTIONAL MATCH (i)-[:COLLECTED]->(e:Evidence)
  OPTIONAL MATCH (e)-[:SUPPORTS]->(rc:RootCause)
  RETURN collect({type: e.type, description: e.description, supports: rc.name}) AS evidence
}
RETURN elementId(c) AS id, c.complaintId AS complaintId, pat.patternId AS patternId,
       round(score, 4) AS score, c.narrative AS narrative, cu.state AS state,
       toString(c.dateReceived) AS dateReceived, p.name AS product, r.name AS reason,
       proc.name AS procedure, rootCauses, evidence,
       res {.type, .description, .monetaryRelief} AS resolution
ORDER BY score DESC"""

PAIR_CYPHER = """MATCH (c:Complaint {status: 'Closed'})-[:ABOUT]->(:Product {name: $product}),
      (c)-[:HAS_REASON]->(:Reason {name: $reason}),
      (c)-[:IN_PATTERN]->(p:Pattern)
RETURN p.patternId AS patternId, p.name AS name, count(*) AS cases
ORDER BY cases DESC"""

PRIOR_CYPHER = """MATCH (c:Complaint {status: 'Closed'})-[:IN_PATTERN]->(:Pattern {patternId: $patternId})
WHERE ($product IS NULL OR EXISTS { (c)-[:ABOUT]->(:Product {name: $product}) })
  AND ($reason IS NULL OR EXISTS { (c)-[:HAS_REASON]->(:Reason {name: $reason}) })
MATCH (c)-[:HAS_ROOT_CAUSE]->(rc:RootCause)
RETURN rc.name AS rootCause, count(*) AS cases"""

NEARBY_CYPHER = """MATCH (cu:Customer)-[:FILED]->(c:Complaint {status: 'Closed'})
      -[:IN_PATTERN]->(:Pattern {patternId: $patternId})
WHERE cu.state = $state
  AND abs(duration.inDays(c.dateReceived, date($date)).days) <= $days
MATCH (c)-[:HAS_ROOT_CAUSE]->(rc:RootCause)
RETURN rc.name AS rootCause, count(*) AS cases"""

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


def _similar(session, embedding, k, pattern_id=None, product=None, reason=None):
    return session.run(
        SIMILAR_CYPHER, embedding=embedding, k=k,
        patternId=pattern_id, product=product, reason=reason,
    ).data()


# ---------- main ----------

def classify(driver, narrative: str, state: str | None = None, date_received: str | None = None,
             channel: str = "Web", customer_id: str | None = None, save: bool = False) -> dict:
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
        pair_total = sum(p["cases"] for p in pair)
        if pair_total:
            pattern_id, share = pair[0]["patternId"], pair[0]["cases"] / pair_total
            method = "product + reason"
            if share < PAIR_SHARE_TRUSTED:
                votes = _weighted_vote(_similar(session, embedding, 10, None, product, reason))
                pattern_id = votes.most_common(1)[0][0]
                share = votes[pattern_id] / sum(votes.values())
                method = "product + reason, tie broken by narrative similarity"
            level = _level(share)
        else:
            votes = _weighted_vote(_similar(session, embedding, 10))
            pattern_id = votes.most_common(1)[0][0]
            share = votes[pattern_id] / sum(votes.values())
            method = "narrative similarity only (no past complaints with this product + reason)"
            level = "medium" if _level(share) == "high" else "low"

        # 3. The pattern's playbook.
        pattern = session.run(
            "MATCH (p:Pattern {patternId: $id}) RETURN p.name AS name, p.playbook AS playbook",
            id=pattern_id,
        ).single()
        playbook = json.loads(pattern["playbook"])

        # 4. Rank root causes inside the pattern.
        # Match on pattern + reason, not product: inside a pattern, sister products
        # (Everyday vs Prime Checking) share root causes, and the story matters more.
        examples = _similar(session, embedding, 10, pattern_id, None, reason)
        if len(examples) < 3:
            examples = _similar(session, embedding, 10, pattern_id)
        similar_votes = Counter()
        for case in examples:
            for rc in case["rootCauses"]:
                similar_votes[rc] += max(case["score"], 0)

        prior_rows = session.run(PRIOR_CYPHER, patternId=pattern_id, product=None, reason=reason).data()
        if not prior_rows:
            prior_rows = session.run(PRIOR_CYPHER, patternId=pattern_id, product=None, reason=None).data()
        prior = Counter({r["rootCause"]: r["cases"] for r in prior_rows})

        nearby = Counter()
        if state:
            nearby = Counter({
                r["rootCause"]: r["cases"]
                for r in session.run(NEARBY_CYPHER, patternId=pattern_id, state=state,
                                     date=context_date, days=NEARBY_DAYS)
            })

        # Similar cases count less when the narrative has few clues: vague text still "matches"
        # something, but that match says little about the root cause.
        components = [
            (SIMILARITY_WEIGHT[extraction.clueStrength], _shares(similar_votes)),
            (0.3, _shares(prior)),
            (0.2, _shares(nearby)),
        ]
        components = [(w, s) for w, s in components if s]
        weight_sum = sum(w for w, _ in components)
        causes = set().union(*(s.keys() for _, s in components)) if components else set()
        ranking = sorted(
            (
                {
                    "rootCause": cause,
                    "score": round(sum(w * s.get(cause, 0) for w, s in components) / weight_sum, 3),
                    "similarCases": round(_shares(similar_votes).get(cause, 0), 3),
                    "historyCases": prior.get(cause, 0),
                    "sameStateSameTime": nearby.get(cause, 0),
                }
                for cause in causes
            ),
            key=lambda r: -r["score"],
        )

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

    # 5. Guidance from the playbook and the most similar cases.
    top_cases = examples[:5]
    guidance = llm.parse(
        GUIDE_SYSTEM,
        json.dumps({
            "newComplaint": {
                "narrative": narrative,
                "product": product, "reason": reason, "state": state,
                "date": context_date, "amount": extraction.amount, "keyFacts": extraction.keyFacts,
            },
            "pattern": {"patternId": pattern_id, "name": pattern["name"],
                        "matchConfidence": level, "method": method},
            "playbook": playbook,
            "rootCauseRanking": ranking,
            "similarPastCases": [
                {k: c[k] for k in ("complaintId", "score", "narrative", "state", "dateReceived",
                                   "product", "reason", "procedure", "rootCauses", "evidence", "resolution")}
                for c in top_cases
            ],
        }, default=str),
        Guidance,
    )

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
            "share": round(share, 3),
            "method": method,
            "productReasonHistory": pair,
        },
        "rootCauseRanking": ranking,
        "similarCases": [{k: v for k, v in c.items()} for c in top_cases],
        "playbook": playbook,
        "guidance": guidance.model_dump(),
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
    print(json.dumps({k: result[k] for k in ("extraction", "pattern", "rootCauseRanking", "guidance")},
                     indent=2, default=str))
    print("Similar:", [(c["complaintId"], c["score"], c["rootCauses"]) for c in result["similarCases"]])
