import { useEffect, useMemo, useRef, useState } from "react";
import GraphCanvas from "./GraphCanvas.jsx";
import ClassifyPanel from "./ClassifyPanel.jsx";
import Playbook from "./Playbook.jsx";
import { FADED, LABEL_COLORS, NEW_COLOR, communityColor, labelColor } from "./colors.js";

const PROJECTED_TYPES = new Set(["ABOUT", "HAS_REASON", "HAS_ROOT_CAUSE"]);
const MEMBER_GROUPS = [
  ["products", "Products"],
  ["reasons", "Reasons"],
  ["procedures", "Procedures"],
  ["rootCauses", "Root causes"],
];
const NEW_ID = "__new_complaint__";

const endId = (end) => (typeof end === "object" ? end.id : end);

async function api(path, options) {
  const r = await fetch(path, options);
  if (!r.ok) {
    let detail = await r.text();
    try { detail = JSON.parse(detail).detail ?? detail; } catch { /* plain text */ }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return r.json();
}

export default function App() {
  const [graph, setGraph] = useState(null);
  const [communities, setCommunities] = useState(null);
  const [mode, setMode] = useState("all"); // "all" | "communities"
  const [panel, setPanel] = useState("summary"); // "summary" | "classify"
  const [loading, setLoading] = useState("Loading graph…");
  const [error, setError] = useState(null);
  const [selected, setSelected] = useState(null);
  const [focus, setFocus] = useState(null); // pattern id
  const [projectedOnly, setProjectedOnly] = useState(true);
  const [hiddenLabels, setHiddenLabels] = useState(new Set());
  const [fit, setFit] = useState({ key: 0, filter: null });
  const [classifying, setClassifying] = useState(false);
  const [classifyError, setClassifyError] = useState(null);
  const [classification, setClassification] = useState(null);
  const newNode = useRef(null);

  useEffect(() => {
    api("/api/graph")
      .then(setGraph)
      .catch((e) => setError(`Could not load the graph: ${e.message}`))
      .finally(() => setLoading(null));
  }, []);

  const applyCommunities = (result) => {
    // Store the pattern on each node object so the layout can pull clusters together.
    for (const n of graph.nodes) n.community = result.assignments[n.id];
    setCommunities(result);
    setMode("communities");
  };

  const loadCommunities = async (rebuild = false) => {
    setLoading(rebuild ? "Re-running Louvain and saving patterns…" : "Loading patterns…");
    setError(null);
    try {
      const result = rebuild
        ? await api("/api/patterns/rebuild", { method: "POST" })
        : communities || (await api("/api/communities"));
      applyCommunities(result);
      setFocus(null);
      setSelected(null);
      return result;
    } catch (e) {
      setError(`Community detection failed: ${e.message}`);
      return null;
    } finally {
      setLoading(null);
    }
  };

  // Open straight in the communities view with ?view=communities
  useEffect(() => {
    if (graph && new URLSearchParams(window.location.search).get("view") === "communities") {
      loadCommunities();
    }
  }, [graph]); // eslint-disable-line react-hooks/exhaustive-deps

  const showAll = () => {
    setMode("all");
    setFocus(null);
    setSelected(null);
  };

  const classifyComplaint = async (body) => {
    setClassifying(true);
    setClassifyError(null);
    try {
      const result = await api("/api/complaints/classify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!communities) {
        if (!(await loadCommunities())) return;
      } else {
        setMode("communities");
      }
      newNode.current = {
        id: NEW_ID,
        label: "New complaint",
        caption: "NEW",
        isNew: true,
        community: result.pattern.patternId,
        properties: {
          narrative: body.narrative,
          product: result.extraction.product,
          reason: result.extraction.reason,
          pattern: result.pattern.patternId,
          ...(result.saved ? { savedAs: result.saved.complaintId } : {}),
        },
      };
      setClassification(result);
      setFocus(result.pattern.patternId);
      setSelected(null);
      setFit({
        key: Date.now(),
        filter: (n) => n.community === result.pattern.patternId,
      });
    } catch (e) {
      setClassifyError(e.message);
    } finally {
      setClassifying(false);
    }
  };

  const degree = useMemo(() => {
    const d = new Map();
    for (const l of graph?.links || []) {
      d.set(l.source, (d.get(l.source) || 0) + 1);
      d.set(l.target, (d.get(l.target) || 0) + 1);
    }
    return d;
  }, [graph]);

  // Pattern id -> palette index, largest pattern first.
  const colorIndex = useMemo(
    () => new Map((communities?.communities || []).map((c, i) => [c.communityId, i])),
    [communities]
  );
  const patternColor = (id) => (colorIndex.has(id) ? communityColor(colorIndex.get(id)) : FADED);

  // What the canvas draws. Links are fresh copies because the graph library mutates them.
  const data = useMemo(() => {
    if (!graph) return { nodes: [], links: [] };
    let nodes, links;

    if (mode === "communities" && projectedOnly) {
      // Exactly what GDS saw: complaints, their products/reasons/root causes, and
      // procedures linked straight to the complaint (through the investigation).
      const procOfInvestigation = new Map();
      for (const l of graph.links) {
        if (l.type === "FOLLOWED") procOfInvestigation.set(l.source, l.target);
      }
      links = [];
      for (const l of graph.links) {
        if (PROJECTED_TYPES.has(l.type)) {
          links.push({ source: l.source, target: l.target, type: l.type });
        } else if (l.type === "HAS_INVESTIGATION" && procOfInvestigation.has(l.target)) {
          links.push({
            source: l.source,
            target: procOfInvestigation.get(l.target),
            type: "FOLLOWED (via Investigation)",
            derived: true,
          });
        }
      }
      nodes = graph.nodes.filter((n) => n.community !== undefined);
      const kept = new Set(nodes.map((n) => n.id));
      links = links.filter((l) => kept.has(l.source) && kept.has(l.target));
    } else {
      nodes = graph.nodes.filter((n) => !hiddenLabels.has(n.label));
      const visible = new Set(nodes.map((n) => n.id));
      links = graph.links
        .filter((l) => visible.has(endId(l.source)) && visible.has(endId(l.target)))
        .map((l) => ({ source: endId(l.source), target: endId(l.target), type: l.type }));
    }

    // The classified complaint, linked to what decided its pattern: the most similar past
    // narratives, or its product and reason.
    if (mode === "communities" && classification && newNode.current) {
      const present = new Set(nodes.map((n) => n.id));
      nodes = [...nodes, newNode.current];
      if (classification.pattern.matchedBy === "narrative") {
        for (const c of classification.similarCases) {
          if (!present.has(c.id)) continue;
          links.push({
            source: NEW_ID, target: c.id, type: "SIMILAR_TO", similar: true, score: c.score,
            // Voted for another pattern: draw the line, but do not let it pull the node away.
            noPull: c.patternId !== classification.pattern.patternId,
          });
        }
      } else {
        for (const [label, id] of Object.entries(classification.hubIds)) {
          if (present.has(id)) {
            links.push({ source: NEW_ID, target: id, type: label === "Product" ? "ABOUT" : "HAS_REASON" });
          }
        }
      }
    }
    return { nodes, links };
  }, [graph, mode, projectedOnly, hiddenLabels, classification]);

  const communityIds = useMemo(
    () =>
      mode === "communities" && communities
        ? communities.communities.map((c) => c.communityId)
        : null,
    [mode, communities]
  );

  const colorOf = (n) => {
    if (n.isNew) return NEW_COLOR;
    if (mode !== "communities") return labelColor(n.label);
    return n.community === undefined ? FADED : patternColor(n.community);
  };
  // Similar cases stay in full color even when they belong to another pattern.
  const similarIds = useMemo(
    () =>
      new Set(
        classification?.pattern.matchedBy === "narrative" ? classification.similarCases.map((c) => c.id) : []
      ),
    [classification]
  );
  const isFaded = (n) =>
    !n.isNew &&
    !similarIds.has(n.id) &&
    mode === "communities" &&
    (n.community === undefined || (focus !== null && n.community !== focus));
  const radiusOf = (n) => (n.isNew ? 11 : 3 + Math.min(11, Math.sqrt(degree.get(n.id) || 1) * 0.9));

  const focusCommunity = (id) => {
    const next = focus === id ? null : id;
    setFocus(next);
    setFit({ key: Date.now(), filter: next === null ? null : (n) => n.community === next });
  };

  const toggleLabel = (label) => {
    const next = new Set(hiddenLabels);
    next.has(label) ? next.delete(label) : next.add(label);
    setHiddenLabels(next);
  };

  const selectedPattern = communities?.communities.find((c) => c.communityId === selected?.community);

  return (
    <div className="app">
      <header>
        <h1>Complaints Graph</h1>
        <div className="actions">
          <button className={mode === "all" ? "active" : ""} onClick={showAll} disabled={!graph}>
            All nodes &amp; edges
          </button>
          <button
            className={mode === "communities" ? "active primary" : "primary"}
            onClick={() => loadCommunities()}
            disabled={!graph || !!loading}
          >
            Show communities
          </button>
          <button
            className={panel === "classify" ? "active accent" : "accent"}
            onClick={() => setPanel(panel === "classify" ? "summary" : "classify")}
            disabled={!graph}
          >
            New complaint
          </button>
          {mode === "communities" && (
            <label className="toggle">
              <input
                type="checkbox"
                checked={projectedOnly}
                onChange={(e) => setProjectedOnly(e.target.checked)}
              />
              Projected nodes only
            </label>
          )}
          <button onClick={() => setFit({ key: Date.now(), filter: null })} disabled={!graph}>
            Fit view
          </button>
        </div>
        <div className="counts">
          {data.nodes.length.toLocaleString()} nodes · {data.links.length.toLocaleString()} relationships
        </div>
      </header>

      <main>
        <section className="canvas">
          {graph && (
            <GraphCanvas
              data={data}
              colorOf={colorOf}
              isFaded={isFaded}
              radiusOf={radiusOf}
              selectedId={selected?.id}
              onNodeClick={setSelected}
              communityIds={communityIds}
              fitKey={fit.key}
              fitFilter={fit.filter}
            />
          )}
          {loading && <div className="overlay">{loading}</div>}
          {error && <div className="overlay error">{error}</div>}
        </section>

        <aside>
          {selected && (
            <NodeDetails
              node={selected}
              pattern={selectedPattern}
              color={colorOf(selected)}
              onClose={() => setSelected(null)}
            />
          )}

          {panel === "classify" && (
            <ClassifyPanel
              busy={classifying}
              result={classification}
              error={classifyError}
              onClassify={classifyComplaint}
              patternColor={classification ? patternColor(classification.pattern.patternId) : "#94a3b8"}
            />
          )}

          {panel === "summary" && mode === "all" && graph && (
            <AllSummary stats={graph.stats} hidden={hiddenLabels} onToggle={toggleLabel} />
          )}

          {panel === "summary" && mode === "communities" && communities && (
            <CommunitySummary
              result={communities}
              focus={focus}
              onFocus={focusCommunity}
              colorOf={patternColor}
              onRebuild={() => loadCommunities(true)}
              busy={!!loading}
            />
          )}
        </aside>
      </main>
    </div>
  );
}

function AllSummary({ stats, hidden, onToggle }) {
  return (
    <div className="panel">
      <h2>Database</h2>
      <p className="muted">
        {stats.nodeCount.toLocaleString()} nodes and {stats.relationshipCount.toLocaleString()}{" "}
        relationships. Click a label to hide or show it.
      </p>
      <ul className="legend">
        {Object.entries(stats.labels).map(([label, count]) => (
          <li
            key={label}
            className={hidden.has(label) ? "off" : ""}
            onClick={() => onToggle(label)}
          >
            <span className="dot" style={{ background: LABEL_COLORS[label] }} />
            {label}
            <span className="num">{count}</span>
          </li>
        ))}
      </ul>
      <h3>Relationships</h3>
      <ul className="legend plain">
        {Object.entries(stats.relationshipTypes).map(([type, count]) => (
          <li key={type}>
            <code>{type}</code>
            <span className="num">{count}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function CommunitySummary({ result, focus, onFocus, colorOf, onRebuild, busy }) {
  const { stats, communities, projection, runAt } = result;
  const [open, setOpen] = useState(null);
  const shared = communities
    .flatMap((c) => MEMBER_GROUPS.flatMap(([key]) => c[key]))
    .filter((m) => m.complaintsTotal - m.complaintsHere > 0)
    .sort((a, b) => b.complaintsTotal - b.complaintsHere - (a.complaintsTotal - a.complaintsHere))
    .slice(0, 1);

  return (
    <div className="panel">
      <div className="panel-head">
        <h2>Communities</h2>
        <button onClick={onRebuild} disabled={busy} title="Run Louvain again on closed complaints and save new patterns">
          Re-run Louvain
        </button>
      </div>
      <p>
        Louvain found <b>{stats.communityCount} communities</b> in the projection of{" "}
        {stats.nodeCount} nodes and {(stats.relationshipCount / 2).toLocaleString()} relationships
        (GDS reports {stats.relationshipCount.toLocaleString()} because it stores each undirected
        relationship in both directions). Modularity is <b>{stats.modularity}</b>. Above 0.3 means the
        groups are clearly separated, so these are real patterns in the complaint history.
      </p>
      <p className="muted">
        Each community groups complaints that share products, reasons, procedures and root causes.
        Every node belongs to exactly one community, so a node used by several patterns goes to the
        one where it is used most
        {shared.length > 0 && (
          <>
            , for example <i>{shared[0].name}</i> ({shared[0].complaintsHere} of its{" "}
            {shared[0].complaintsTotal} complaints are in its own community)
          </>
        )}
        . Click a community to focus on it. Saved {new Date(runAt).toLocaleString()}.
      </p>

      <details>
        <summary>Projection used</summary>
        <pre>{projection}</pre>
      </details>

      {communities.map((c) => (
        <div
          key={c.communityId}
          className={`community ${focus === c.communityId ? "focused" : ""}`}
          onClick={() => onFocus(c.communityId)}
        >
          <div className="community-head">
            <span className="dot" style={{ background: colorOf(c.communityId) }} />
            <b>{c.name}</b>
          </div>
          <div className="muted small">
            {c.communityId} · {c.complaints} complaints
          </div>
          {MEMBER_GROUPS.map(([key, title]) =>
            c[key].length ? (
              <div key={key} className="members">
                <span className="group">{title}</span>
                {c[key].map((m) => (
                  <span key={m.name} className="chip" title={`${m.complaintsHere} complaints here, ${m.complaintsTotal} in total`}>
                    {m.name} <span className="num">{m.complaintsHere}</span>
                  </span>
                ))}
              </div>
            ) : null
          )}
          <button
            className="link"
            onClick={(e) => {
              e.stopPropagation();
              setOpen(open === c.communityId ? null : c.communityId);
            }}
          >
            {open === c.communityId ? "Hide playbook" : "Show playbook"}
          </button>
          {open === c.communityId && (
            <div onClick={(e) => e.stopPropagation()}>
              <Playbook playbook={c.playbook} color={colorOf(c.communityId)} />
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function NodeDetails({ node, pattern, color, onClose }) {
  return (
    <div className="panel details">
      <div className="details-head">
        <span className="badge" style={{ background: color }}>{node.label}</span>
        <b>{node.caption}</b>
        <button className="close" onClick={onClose}>×</button>
      </div>
      {pattern && !node.isNew && (
        <div className="muted small">Pattern {pattern.communityId}: {pattern.name}</div>
      )}
      <table>
        <tbody>
          {Object.entries(node.properties).map(([k, v]) => (
            <tr key={k}>
              <th>{k}</th>
              <td>{Array.isArray(v) ? v.join(", ") || "—" : String(v)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
