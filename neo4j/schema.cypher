// ===================================================================
// Complaints graph: schema (constraints + indexes)
// Safe to run more than once.
//
//   (:Customer)-[:FILED]->(:Complaint)
//   (:Complaint)-[:ABOUT]->(:Product)
//   (:Complaint)-[:HAS_REASON]->(:Reason)
//   (:Complaint)-[:HAS_INVESTIGATION]->(:Investigation)-[:FOLLOWED]->(:Procedure)
//   (:Complaint)-[:HAS_ROOT_CAUSE]->(:RootCause)
//   (:Investigation)-[:COLLECTED]->(:Evidence)-[:SUPPORTS]->(:RootCause)
//   (:Complaint)-[:HAS_RESOLUTION]->(:Resolution)
// ===================================================================

// ---- Per-case nodes ----
CREATE CONSTRAINT customer_id IF NOT EXISTS
FOR (n:Customer) REQUIRE n.customerId IS UNIQUE;

CREATE CONSTRAINT complaint_id IF NOT EXISTS
FOR (n:Complaint) REQUIRE n.complaintId IS UNIQUE;

CREATE CONSTRAINT investigation_id IF NOT EXISTS
FOR (n:Investigation) REQUIRE n.investigationId IS UNIQUE;

CREATE CONSTRAINT evidence_id IF NOT EXISTS
FOR (n:Evidence) REQUIRE n.evidenceId IS UNIQUE;

CREATE CONSTRAINT resolution_id IF NOT EXISTS
FOR (n:Resolution) REQUIRE n.resolutionId IS UNIQUE;

// ---- Shared reference nodes ----
CREATE CONSTRAINT product_name IF NOT EXISTS
FOR (n:Product) REQUIRE n.name IS UNIQUE;

CREATE CONSTRAINT reason_name IF NOT EXISTS
FOR (n:Reason) REQUIRE n.name IS UNIQUE;

CREATE CONSTRAINT procedure_code IF NOT EXISTS
FOR (n:Procedure) REQUIRE n.code IS UNIQUE;

CREATE CONSTRAINT root_cause_code IF NOT EXISTS
FOR (n:RootCause) REQUIRE n.code IS UNIQUE;

// Patterns (Louvain communities) saved by patterns.py
CREATE CONSTRAINT pattern_id IF NOT EXISTS
FOR (n:Pattern) REQUIRE n.patternId IS UNIQUE;

// ---- Lookup indexes ----
CREATE INDEX complaint_date IF NOT EXISTS
FOR (n:Complaint) ON (n.dateReceived);

CREATE INDEX complaint_status IF NOT EXISTS
FOR (n:Complaint) ON (n.status);

CREATE INDEX customer_state IF NOT EXISTS
FOR (n:Customer) ON (n.state);

CREATE INDEX resolution_type IF NOT EXISTS
FOR (n:Resolution) ON (n.type);

CREATE INDEX root_cause_category IF NOT EXISTS
FOR (n:RootCause) ON (n.category);

CREATE INDEX evidence_type IF NOT EXISTS
FOR (n:Evidence) ON (n.type);

// ---- Full-text search on complaint text ----
CREATE FULLTEXT INDEX complaint_narrative IF NOT EXISTS
FOR (n:Complaint) ON EACH [n.narrative];
