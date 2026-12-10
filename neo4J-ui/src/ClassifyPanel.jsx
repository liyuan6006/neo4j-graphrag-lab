import { useState } from "react";
import Playbook from "./Playbook.jsx";

const SAMPLES = [
  {
    title: "Debit card, gas station",
    narrative:
      "There are three charges on my Wells Fargo debit card from a gas station in Tampa that I did not make. " +
      "I still have my card in my wallet. The charges total $642.",
    state: "FL",
    dateReceived: "2024-07-22",
  },
  {
    title: "Zelle, fake bank caller",
    narrative:
      "A man called saying he was from the Wells Fargo fraud department and told me to send money to myself " +
      "through Zelle to protect my account. I sent $2,400 and now the bank says I authorized it.",
    state: "TX",
    dateReceived: "2025-04-10",
  },
  {
    title: "Overdraft after opt-out",
    narrative:
      "My checking account was charged three overdraft fees in one day even though I opted out of overdraft " +
      "coverage last year.",
    state: "CA",
    dateReceived: "2025-03-15",
  },
  {
    title: "Mortgage escrow shortage",
    narrative:
      "My mortgage payment went up $310 a month. My homeowners insurance renewal was never paid from escrow " +
      "and now the bank says I have an escrow shortage.",
    state: "OH",
    dateReceived: "2024-03-05",
  },
  {
    title: "Vague: no clues",
    narrative: "There is a charge on my account that I did not make. Please fix it.",
    state: "",
    dateReceived: "",
  },
];

const pct = (x) => `${Math.round(x * 100)}%`;

export default function ClassifyPanel({ busy, result, error, onClassify, onSelectCase, patternColor }) {
  const [form, setForm] = useState({ narrative: "", state: "", dateReceived: "", save: false });
  const set = (key) => (e) =>
    setForm({ ...form, [key]: e.target.type === "checkbox" ? e.target.checked : e.target.value });

  const submit = (e) => {
    e.preventDefault();
    onClassify({
      narrative: form.narrative,
      state: form.state || null,
      dateReceived: form.dateReceived || null,
      save: form.save,
    });
  };

  return (
    <div className="panel classify">
      <h2>New complaint</h2>
      <div className="samples">
        {SAMPLES.map((s) => (
          <button
            key={s.title}
            type="button"
            className="sample"
            onClick={() => setForm({ ...form, narrative: s.narrative, state: s.state, dateReceived: s.dateReceived })}
          >
            {s.title}
          </button>
        ))}
      </div>
      <form onSubmit={submit}>
        <textarea
          rows={5}
          placeholder="Paste or type the customer's complaint…"
          value={form.narrative}
          onChange={set("narrative")}
        />
        <div className="form-row">
          <label>
            State <input value={form.state} onChange={set("state")} maxLength={2} placeholder="FL" />
          </label>
          <label>
            Received <input type="date" value={form.dateReceived} onChange={set("dateReceived")} />
          </label>
        </div>
        <div className="form-row">
          <label className="toggle">
            <input type="checkbox" checked={form.save} onChange={set("save")} />
            Save to Neo4j as a Received complaint
          </label>
          <button className="primary" disabled={busy || form.narrative.trim().length < 10}>
            {busy ? "Classifying…" : "Classify"}
          </button>
        </div>
      </form>
      {error && <div className="error-box">{error}</div>}
      {result && <ClassifyResult result={result} onSelectCase={onSelectCase} color={patternColor} />}
    </div>
  );
}

function ClassifyResult({ result, onSelectCase, color }) {
  const { extraction: x, pattern, rootCauseRanking, guidance: g, similarCases, playbook, saved } = result;
  return (
    <div className="result">
      <h3>1 · What the LLM extracted</h3>
      <div className="chips">
        <span className="chip"><span className="muted">Product</span> {x.product || "unclear"}</span>
        <span className="chip"><span className="muted">Reason</span> {x.reason || "unclear"}</span>
        {x.state && <span className="chip"><span className="muted">State</span> {x.state}</span>}
        <span className="chip"><span className="muted">Date</span> {x.contextDate}</span>
        {x.amount != null && <span className="chip"><span className="muted">Amount</span> ${x.amount}</span>}
        <span className="chip"><span className="muted">Clues</span> {x.clueStrength}</span>
      </div>
      {x.keyFacts.length > 0 && (
        <ul className="facts">
          {x.keyFacts.map((f) => <li key={f}>{f}</li>)}
        </ul>
      )}

      <h3>2 · Matched pattern</h3>
      <div className="pattern-box" style={{ borderColor: color }}>
        <b>{pattern.name}</b>
        <div className="small muted">
          {pattern.patternId} · <span className={`conf ${pattern.confidence}`}>{pattern.confidence}</span> ·{" "}
          {pct(pattern.share)} · {pattern.method}
        </div>
        {pattern.productReasonHistory.length > 0 && (
          <div className="small muted">
            Past complaints with this product + reason:{" "}
            {pattern.productReasonHistory.map((p) => `${p.cases} in ${p.patternId}`).join(", ")}
          </div>
        )}
      </div>

      <h3>3 · Likely root cause</h3>
      <table className="ranking">
        <thead>
          <tr>
            <th>Root cause</th>
            <th title="Combined score">Score</th>
            <th title="Weighted vote of the most similar past cases">Similar</th>
            <th title="Past cases with this reason in this pattern">History</th>
            <th title="Same state, within 90 days">Nearby</th>
          </tr>
        </thead>
        <tbody>
          {rootCauseRanking.map((r) => (
            <tr key={r.rootCause}>
              <td>
                {r.rootCause}
                <span className="bar block"><span style={{ width: pct(r.score), background: color }} /></span>
              </td>
              <td className="num">{pct(r.score)}</td>
              <td className="num">{pct(r.similarCases)}</td>
              <td className="num">{r.historyCases}</td>
              <td className="num">{r.sameStateSameTime}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>4 · Guidance</h3>
      <div className="guidance">
        <div>
          <b>{g.likelyRootCause}</b>{" "}
          <span className={`conf ${g.confidence}`}>{g.confidence} confidence</span>
        </div>
        <p>{g.summary}</p>
        <p className="small muted">{g.reasoning}</p>
        <div className="g-row"><span className="pb-label">Procedure</span>{g.procedure}</div>
        <div className="g-row">
          <span className="pb-label">Collect, in this order</span>
          <ol>
            {g.evidenceToCollect.map((s) => (
              <li key={s.evidenceType}><b>{s.evidenceType}</b>: {s.why}</li>
            ))}
          </ol>
        </div>
        {g.questionsForCustomer.length > 0 && (
          <div className="g-row">
            <span className="pb-label">Ask the customer</span>
            <ul>{g.questionsForCustomer.map((q) => <li key={q}>{q}</li>)}</ul>
          </div>
        )}
        <div className="g-row"><span className="pb-label">Expected resolution</span>{g.expectedResolution}</div>
      </div>

      <h3>5 · Most similar past cases</h3>
      {similarCases.map((c) => (
        <div
          key={c.complaintId}
          className={`case ${g.citedCases.includes(c.complaintId) ? "cited" : ""}`}
          onClick={() => onSelectCase(c.id)}
          title="Show on the graph"
        >
          <div className="case-head">
            <b>{c.complaintId}</b>
            <span className="muted small">{c.product} · {c.state} · {c.dateReceived}</span>
            <span className="num">{c.score.toFixed(3)}</span>
          </div>
          <div className="small">“{c.narrative}”</div>
          <div className="small muted">
            Root cause: {c.rootCauses.join(", ")} · {c.resolution?.type}
            {c.resolution?.monetaryRelief > 0 && ` ($${Math.round(c.resolution.monetaryRelief)})`}
          </div>
        </div>
      ))}

      <details>
        <summary>Pattern playbook</summary>
        <Playbook playbook={playbook} color={color} highlightCause={g.likelyRootCause} />
      </details>

      {saved && <div className="saved">Saved as <b>{saved.complaintId}</b> (status Received)</div>}
    </div>
  );
}
