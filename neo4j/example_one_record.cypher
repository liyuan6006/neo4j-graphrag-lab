// ===================================================================
// Complaints graph: data. SYNTHETIC training data, not a real complaint.
// Run schema.cypher first. Safe to run more than once (MERGE throughout).
//
// One complaint, built step by step:
//
//   (Customer)-[:FILED]->(Complaint)
//   (Complaint)-[:ABOUT]->(Product)
//   (Complaint)-[:HAS_REASON]->(Reason)
//   (Complaint)-[:HAS_INVESTIGATION]->(Investigation)-[:FOLLOWED]->(Procedure)
//   (Investigation)-[:COLLECTED]->(Evidence)-[:SUPPORTS]->(RootCause)
//   (Complaint)-[:HAS_ROOT_CAUSE]->(RootCause)
//   (Complaint)-[:HAS_RESOLUTION]->(Resolution)
//
// The story: someone put a skimmer on a gas pump, copied the customer's
// debit card, made a counterfeit card and used it in Miami. The customer
// complained, the bank ran a Regulation E dispute, found the skimmer,
// and refunded the money.
// ===================================================================


// ---- Step 1: shared reference nodes ----
// These are reused by many complaints, so each exists once in the graph.

// The product the complaint is about.
MERGE (p:Product {name: "Everyday Checking"});

// Why the customer complained (CFPB complaint reason).
MERGE (r:Reason {name: "Transaction was not authorized"});

// The procedure used to investigate. Unauthorized debit card transactions
// fall under Regulation E.
MERGE (proc:Procedure {code: "PROC_REG_E_DISPUTE"})
SET proc.name = "Regulation E electronic transfer dispute",
    proc.description = "Transfers the customer did not authorize: debit card, ATM, online banking and Zelle payments sent by someone else. Provisional credit by day 10, decision by day 45.";

// What actually went wrong, as found by the investigation.
MERGE (rc:RootCause {code: "RC_CARD_SKIMMING"})
SET rc.name = "Card data captured by a skimming device",
    rc.category = "Fraud";


// ---- Step 2: the customer ----
MERGE (cu:Customer {customerId: "CUST-001"})
SET cu.state = "CA",
    cu.zipCode = "921XX",
    cu.tags = [];


// ---- Step 3: the complaint, linked to customer, product and reason ----
MATCH (cu:Customer {customerId: "CUST-001"})
MATCH (p:Product {name: "Everyday Checking"})
MATCH (r:Reason {name: "Transaction was not authorized"})
MERGE (c:Complaint {complaintId: "C-1001"})
SET c.dateReceived = date("2025-02-11"),
    c.channel = "Web",
    c.narrative = "Three debit card purchases at an electronics store in Miami that I never made. My card was in my wallet in San Diego the whole time.",
    c.status = "Closed",
    c.timelyResponse = true,
    c.consumerDisputed = false
MERGE (cu)-[:FILED]->(c)
MERGE (c)-[:ABOUT]->(p)
MERGE (c)-[:HAS_REASON]->(r);


// ---- Step 4: the investigation, and the procedure it followed ----
MATCH (c:Complaint {complaintId: "C-1001"})
MATCH (proc:Procedure {code: "PROC_REG_E_DISPUTE"})
MERGE (inv:Investigation {investigationId: "C-1001-INV"})
SET inv.openedDate = date("2025-02-12"),
    inv.closedDate = date("2025-03-04"),
    inv.status = "Closed"
MERGE (c)-[:HAS_INVESTIGATION]->(inv)
MERGE (inv)-[:FOLLOWED]->(proc);


// ---- Step 5: evidence collected, and the root cause it supports ----
// Evidence belongs to this one investigation. The root cause is shared,
// so other complaints with the same cause will point to the same node.
MATCH (inv:Investigation {investigationId: "C-1001-INV"})
MATCH (rc:RootCause {code: "RC_CARD_SKIMMING"})
MERGE (e1:Evidence {evidenceId: "C-1001-E1"})
SET e1.type = "Card transaction authorization log",
    e1.description = "Purchases made with the magnetic stripe, not the chip, while the customer's phone was in San Diego",
    e1.date = date("2025-02-13")
MERGE (e2:Evidence {evidenceId: "C-1001-E2"})
SET e2.type = "Merchant terminal compromise report",
    e2.description = "Card used two days earlier at a gas pump later found to have a skimmer",
    e2.date = date("2025-02-16")
MERGE (inv)-[:COLLECTED]->(e1)
MERGE (inv)-[:COLLECTED]->(e2)
MERGE (e1)-[:SUPPORTS]->(rc)
MERGE (e2)-[:SUPPORTS]->(rc);


// ---- Step 6: the root cause the complaint was attributed to ----
MATCH (c:Complaint {complaintId: "C-1001"})
MATCH (rc:RootCause {code: "RC_CARD_SKIMMING"})
MERGE (c)-[:HAS_ROOT_CAUSE]->(rc);


// ---- Step 7: the resolution ----
MATCH (c:Complaint {complaintId: "C-1001"})
MERGE (res:Resolution {resolutionId: "C-1001-RES"})
SET res.type = "Closed with monetary relief",
    res.monetaryRelief = 1284.50,
    res.description = "Disputed purchases refunded and card reissued",
    res.date = date("2025-03-04")
MERGE (c)-[:HAS_RESOLUTION]->(res);


// ---- See the whole record as a graph ----
MATCH path = (:Customer)-[:FILED]->(c:Complaint {complaintId: "C-1001"})-[*1..3]->()
RETURN path;
