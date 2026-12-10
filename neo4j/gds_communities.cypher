// ===================================================================
// GDS: find communities among complaint histories.
// Run in the Neo4j browser one statement at a time (select it, then run),
// or all at once with: .\run.ps1 gds_communities.cypher
// ===================================================================


// ---- Step 0: drop the in-memory graph if it is left over from an earlier run ----
CALL gds.graph.drop('complaints', false) YIELD graphName
RETURN graphName;


// ---- Step 1: project ----
// Copy into GDS memory: every complaint, linked to its product, reason,
// root cause, and the procedure its investigation followed.
// The procedure sits two hops away in the database
// (Complaint -> Investigation -> Procedure); the projection links it to
// the complaint directly. Relationships are treated as undirected.
MATCH (c:Complaint {status: 'Closed'})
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
RETURN g.graphName AS graph, g.nodeCount AS nodes, g.relationshipCount AS relationships;


// ---- Step 2: how cleanly does it split? ----
// modularity: 0 = no structure, above 0.3 = real communities.
CALL gds.louvain.stats('complaints')
YIELD communityCount, modularity
RETURN communityCount, modularity;


// ---- Step 3: see each community ----
// Every node gets a community id, including the shared ones, so a community
// is literally a set of complaints plus the products, reasons, procedures
// and root causes they cluster around.
CALL gds.louvain.stream('complaints')
YIELD nodeId, communityId
WITH communityId, gds.util.asNode(nodeId) AS n
RETURN communityId,
       count(CASE WHEN n:Complaint THEN 1 END) AS complaints,
       collect(CASE WHEN n:Product THEN n.name END) AS products,
       collect(CASE WHEN n:Reason THEN n.name END) AS reasons,
       collect(CASE WHEN n:Procedure THEN n.name END) AS procedures,
       collect(CASE WHEN n:RootCause THEN n.name END) AS rootCauses
ORDER BY complaints DESC;


// ---- Step 4 (optional): save the community on each node ----
// Writes a `community` property into the database so you can query and draw it.
CALL gds.louvain.write('complaints', {writeProperty: 'community'})
YIELD communityCount, nodePropertiesWritten
RETURN communityCount, nodePropertiesWritten;


// ---- Step 5 (optional): draw the largest community ----
MATCH (c:Complaint)
WITH c.community AS community, count(*) AS size
ORDER BY size DESC LIMIT 1
MATCH (c:Complaint {community: community})-[r:ABOUT|HAS_REASON|HAS_ROOT_CAUSE]->(x)
RETURN c, r, x;
