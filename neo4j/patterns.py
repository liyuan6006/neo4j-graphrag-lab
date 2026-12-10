"""Find the complaint patterns (Louvain communities) and save a playbook for each.

    .\.venv\Scripts\python.exe patterns.py

What it does:
  1. Projects CLOSED complaints with their product, reason, procedure and root cause into GDS.
  2. Runs Louvain (in memory) to group them into communities.
  3. For each community, summarizes its complaints into a playbook:
     procedure, root causes, evidence that proved each root cause, resolutions,
     days to resolve, trend by quarter, top states.
  4. Replaces the saved patterns in Neo4j:
       (:PatternRun {runAt, modularity, ...})
       (:Pattern {patternId, name, complaints, playbook, summary})-[:FROM_RUN]->(:PatternRun)
       (:Complaint)-[:IN_PATTERN]->(:Pattern)
"""

import json
import statistics
from collections import Counter, defaultdict

from db import NEO4J_DATABASE, get_driver

GRAPH_NAME = "complaints"

PROJECTION_CYPHER = """MATCH (c:Complaint {status: 'Closed'})
CALL (c) {
  MATCH (c)-[:ABOUT|HAS_REASON|HAS_ROOT_CAUSE]->(x) RETURN x
  UNION
  MATCH (c)-[:HAS_INVESTIGATION]->(:Investigation)-[:FOLLOWED]->(x) RETURN x
}
WITH gds.graph.project(
  'complaints', c, x,
  {sourceNodeLabels: labels(c), targetNodeLabels: labels(x)},
  {undirectedRelationshipTypes: ['*']}
) AS g
RETURN g.nodeCount AS nodeCount, g.relationshipCount AS relationshipCount"""

# One row per closed complaint, with everything the playbook summarizes.
HISTORY_CYPHER = """MATCH (cu:Customer)-[:FILED]->(c:Complaint {status: 'Closed'})
MATCH (c)-[:ABOUT]->(p:Product), (c)-[:HAS_REASON]->(r:Reason)
MATCH (c)-[:HAS_INVESTIGATION]->(i:Investigation)-[:FOLLOWED]->(proc:Procedure)
OPTIONAL MATCH (c)-[:HAS_RESOLUTION]->(res:Resolution)
CALL (c) {
  OPTIONAL MATCH (c)-[:HAS_ROOT_CAUSE]->(rc:RootCause)
  RETURN collect({code: rc.code, name: rc.name}) AS rootCauses
}
CALL (i) {
  OPTIONAL MATCH (i)-[:COLLECTED]->(e:Evidence)-[:SUPPORTS]->(rc:RootCause)
  RETURN collect({type: e.type, supports: rc.name}) AS evidence
}
RETURN elementId(c) AS id, c.complaintId AS complaintId, cu.state AS state,
       toString(c.dateReceived) AS dateReceived,
       p.name AS product, r.name AS reason, proc.name AS procedure, proc.code AS procedureCode,
       rootCauses, evidence, res.type AS resolutionType, res.monetaryRelief AS relief,
       duration.inDays(i.openedDate, i.closedDate).days AS days"""

MEMBER_GROUPS = {"Product": "products", "Reason": "reasons", "Procedure": "procedures", "RootCause": "rootCauses"}


def _ranked(counter: Counter, total: int) -> list[dict]:
    return [{"name": k, "cases": n, "share": round(n / total, 3)} for k, n in counter.most_common()]


def _quarter(iso_date: str) -> str:
    year, month = iso_date[:4], int(iso_date[5:7])
    return f"{year}-Q{(month - 1) // 3 + 1}"


def build_playbook(rows: list[dict]) -> dict:
    """Summarize a group of past complaints. Unique records become counts and medians."""
    total = len(rows)
    root_causes = Counter(rc["name"] for r in rows for rc in r["rootCauses"] if rc["name"])

    # Evidence types that proved each root cause. An evidence type that proved only one
    # root cause in this pattern is "decisive": finding it settles the case.
    evidence = defaultdict(Counter)
    for r in rows:
        for e in r["evidence"]:
            if e["type"] and e["supports"]:
                evidence[e["supports"]][e["type"]] += 1
    causes_per_type = Counter(t for counts in evidence.values() for t in counts)
    evidence_by_cause = [
        {
            "rootCause": cause,
            "evidence": [
                {"type": t, "cases": n, "decisive": causes_per_type[t] == 1}
                for t, n in evidence[cause].most_common()
            ],
        }
        for cause, _ in root_causes.most_common()
        if cause in evidence
    ]

    resolutions = []
    by_type = defaultdict(list)
    for r in rows:
        if r["resolutionType"]:
            by_type[r["resolutionType"]].append(r["relief"] or 0.0)
    for res_type, reliefs in sorted(by_type.items(), key=lambda kv: -len(kv[1])):
        resolutions.append({
            "type": res_type,
            "cases": len(reliefs),
            "share": round(len(reliefs) / total, 3),
            "medianRelief": round(statistics.median(reliefs), 2),
            "maxRelief": round(max(reliefs), 2),
        })

    days = [r["days"] for r in rows if r["days"] is not None]
    quarters = Counter(_quarter(r["dateReceived"]) for r in rows)

    return {
        "complaints": total,
        "products": _ranked(Counter(r["product"] for r in rows), total),
        "reasons": _ranked(Counter(r["reason"] for r in rows), total),
        "procedures": _ranked(Counter(r["procedure"] for r in rows), total),
        "rootCauses": _ranked(root_causes, total),
        "evidenceByRootCause": evidence_by_cause,
        "resolutions": resolutions,
        "daysToResolve": {
            "min": min(days), "median": statistics.median(days), "max": max(days),
        } if days else None,
        "trendByQuarter": [{"quarter": q, "cases": quarters[q]} for q in sorted(quarters)],
        "topStates": [{"state": s, "cases": n} for s, n in Counter(r["state"] for r in rows).most_common(5)],
    }


def _short(code: str, prefix: str) -> str:
    return code[len(prefix):] if code and code.startswith(prefix) else (code or "NONE")


def rebuild(driver) -> dict:
    """Run Louvain on closed complaints and replace the saved Pattern nodes."""
    with driver.session(database=NEO4J_DATABASE) as session:
        drop = "CALL gds.graph.drop($g, false) YIELD graphName RETURN graphName"
        session.run(drop, g=GRAPH_NAME).consume()
        try:
            projection = session.run(PROJECTION_CYPHER).single()
            louvain = session.run(
                "CALL gds.louvain.mutate($g, {mutateProperty: 'community'}) "
                "YIELD communityCount, modularity RETURN communityCount, modularity",
                g=GRAPH_NAME,
            ).single()
            assignment = {
                r["id"]: r["community"]
                for r in session.run(
                    "CALL gds.graph.nodeProperty.stream($g, 'community') YIELD nodeId, propertyValue "
                    "RETURN elementId(gds.util.asNode(nodeId)) AS id, propertyValue AS community",
                    g=GRAPH_NAME,
                )
            }
        finally:
            session.run(drop, g=GRAPH_NAME).consume()

        history = session.run(HISTORY_CYPHER).data()
        hubs = session.run(
            "MATCH (n) WHERE n:Product OR n:Reason OR n:Procedure OR n:RootCause "
            "RETURN elementId(n) AS id, labels(n)[0] AS label, n.name AS name"
        ).data()

        # Group complaints by community, largest first.
        groups = defaultdict(list)
        for row in history:
            groups[assignment[row["id"]]].append(row)
        ordered = sorted(groups.items(), key=lambda kv: -len(kv[1]))

        # How many closed complaints use each hub node overall.
        totals = Counter()
        for row in history:
            totals[("Product", row["product"])] += 1
            totals[("Reason", row["reason"])] += 1
            totals[("Procedure", row["procedure"])] += 1
            for rc in row["rootCauses"]:
                totals[("RootCause", rc["name"])] += 1

        patterns, used_ids = [], set()
        for community_id, rows in ordered:
            playbook = build_playbook(rows)
            top_proc_code = Counter(r["procedureCode"] for r in rows).most_common(1)[0][0]
            top_rc = Counter(rc["code"] for r in rows for rc in r["rootCauses"] if rc["code"])
            top_rc_code = top_rc.most_common(1)[0][0] if top_rc else None

            # A readable id that stays the same across runs while the pattern does.
            pattern_id = f"PAT-{_short(top_proc_code, 'PROC_')}-{_short(top_rc_code, 'RC_')}"
            base, n = pattern_id, 2
            while pattern_id in used_ids:
                pattern_id, n = f"{base}-{n}", n + 1
            used_ids.add(pattern_id)

            name = " · ".join(
                x["name"] for x in (playbook["procedures"][:1] + playbook["rootCauses"][:1])
            )

            # Hub nodes Louvain put in this community (each hub is in exactly one).
            here = Counter()
            for row in rows:
                here[("Product", row["product"])] += 1
                here[("Reason", row["reason"])] += 1
                here[("Procedure", row["procedure"])] += 1
                for rc in row["rootCauses"]:
                    here[("RootCause", rc["name"])] += 1
            members = {group: [] for group in MEMBER_GROUPS.values()}
            for hub in hubs:
                if assignment.get(hub["id"]) != community_id:
                    continue
                key = (hub["label"], hub["name"])
                members[MEMBER_GROUPS[hub["label"]]].append({
                    "name": hub["name"],
                    "complaintsHere": here[key],
                    "complaintsTotal": totals[key],
                })
            for group in members.values():
                group.sort(key=lambda m: -m["complaintsHere"])

            patterns.append({
                "patternId": pattern_id,
                "name": name,
                "communityId": community_id,
                "complaints": len(rows),
                "playbook": json.dumps(playbook),
                "members": json.dumps(members),
                "complaintIds": [r["id"] for r in rows],
            })

        session.run("MATCH (n) WHERE n:Pattern OR n:PatternRun DETACH DELETE n").consume()
        session.run(
            """CREATE (run:PatternRun {
                 runAt: datetime(), algorithm: 'Louvain',
                 communityCount: $communityCount, modularity: $modularity,
                 nodeCount: $nodeCount, relationshipCount: $relationshipCount,
                 projection: $projection})
            WITH run
            UNWIND $patterns AS pat
            CREATE (p:Pattern {
              patternId: pat.patternId, name: pat.name, communityId: pat.communityId,
              complaints: pat.complaints, playbook: pat.playbook, members: pat.members})
            CREATE (p)-[:FROM_RUN]->(run)
            WITH p, pat
            UNWIND pat.complaintIds AS cid
            MATCH (c:Complaint) WHERE elementId(c) = cid
            CREATE (c)-[:IN_PATTERN]->(p)""",
            communityCount=louvain["communityCount"],
            modularity=round(louvain["modularity"], 3),
            nodeCount=projection["nodeCount"],
            relationshipCount=projection["relationshipCount"],
            projection=PROJECTION_CYPHER,
            patterns=patterns,
        ).consume()

    return load_saved(driver)


def load_saved(driver) -> dict | None:
    """The saved patterns, in the shape the UI's communities view uses."""
    with driver.session(database=NEO4J_DATABASE) as session:
        run = session.run("MATCH (run:PatternRun) RETURN run LIMIT 1").single()
        if run is None:
            return None
        run = dict(run["run"])
        saved = session.run(
            "MATCH (p:Pattern) RETURN p ORDER BY p.complaints DESC"
        ).data()
        complaint_rows = session.run(
            "MATCH (c:Complaint)-[:IN_PATTERN]->(p:Pattern) "
            "RETURN elementId(c) AS id, p.patternId AS patternId"
        ).data()
        hubs = session.run(
            "MATCH (n) WHERE n:Product OR n:Reason OR n:Procedure OR n:RootCause "
            "RETURN elementId(n) AS id, labels(n)[0] AS label, n.name AS name"
        ).data()

    assignments = {r["id"]: r["patternId"] for r in complaint_rows}
    hub_id = {(h["label"], h["name"]): h["id"] for h in hubs}
    label_of = {group: label for label, group in MEMBER_GROUPS.items()}

    communities = []
    for row in saved:
        p = row["p"]
        members = json.loads(p["members"])
        for group, items in members.items():
            for m in items:
                node_id = hub_id.get((label_of[group], m["name"]))
                if node_id:
                    assignments[node_id] = p["patternId"]
        communities.append({
            "communityId": p["patternId"],
            "louvainId": p["communityId"],
            "name": p["name"],
            "complaints": p["complaints"],
            **members,
            "playbook": json.loads(p["playbook"]),
        })

    return {
        "projection": run["projection"],
        "runAt": run["runAt"].iso_format(),
        "stats": {
            "nodeCount": run["nodeCount"],
            "relationshipCount": run["relationshipCount"],
            "communityCount": run["communityCount"],
            "modularity": run["modularity"],
        },
        "assignments": assignments,
        "communities": communities,
    }


if __name__ == "__main__":
    with get_driver() as driver:
        result = rebuild(driver)
    print(f"{result['stats']['communityCount']} patterns, modularity {result['stats']['modularity']}")
    for c in result["communities"]:
        print(f"  {c['communityId']:<45} {c['complaints']:>4}  {c['name']}")
