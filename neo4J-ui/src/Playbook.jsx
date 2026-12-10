// A pattern's playbook: what past closed cases in this community had in common.

const pct = (x) => `${Math.round(x * 100)}%`;
const money = (x) => `$${Math.round(x).toLocaleString()}`;

function Bar({ share, color = "#94a3b8" }) {
  return (
    <span className="bar">
      <span style={{ width: pct(share), background: color }} />
    </span>
  );
}

export default function Playbook({ playbook, color, highlightCause }) {
  const maxQuarter = Math.max(...playbook.trendByQuarter.map((q) => q.cases), 1);
  return (
    <div className="playbook">
      <div className="pb-row">
        <span className="pb-label">Procedure</span>
        {playbook.procedures.map((p) => (
          <div key={p.name} className="pb-line">
            {p.name} <span className="num">{p.cases} · {pct(p.share)}</span>
          </div>
        ))}
      </div>

      <div className="pb-row">
        <span className="pb-label">Root causes</span>
        {playbook.rootCauses.map((rc) => (
          <div key={rc.name} className={`pb-line ${rc.name === highlightCause ? "hl" : ""}`}>
            <Bar share={rc.share} color={color} />
            <span className="grow">{rc.name}</span>
            <span className="num">{rc.cases}</span>
          </div>
        ))}
      </div>

      <div className="pb-row">
        <span className="pb-label">Evidence that proved each root cause</span>
        {playbook.evidenceByRootCause.map((group) => (
          <div key={group.rootCause} className={`pb-evidence ${group.rootCause === highlightCause ? "hl" : ""}`}>
            <div className="small muted">{group.rootCause}</div>
            <div className="chips">
              {group.evidence.map((e) => (
                <span
                  key={e.type}
                  className={`chip ${e.decisive ? "decisive" : ""}`}
                  title={e.decisive ? "Decisive: proved only this root cause in this pattern" : "Also proved other root causes"}
                >
                  {e.decisive && "★ "}{e.type} <span className="num">{e.cases}</span>
                </span>
              ))}
            </div>
          </div>
        ))}
      </div>

      <div className="pb-row">
        <span className="pb-label">Resolutions</span>
        {playbook.resolutions.map((r) => (
          <div key={r.type} className="pb-line">
            <Bar share={r.share} color={color} />
            <span className="grow">
              {r.type}
              {r.medianRelief > 0 && (
                <span className="muted small"> · median {money(r.medianRelief)}, max {money(r.maxRelief)}</span>
              )}
            </span>
            <span className="num">{r.cases}</span>
          </div>
        ))}
      </div>

      <div className="pb-cols">
        {playbook.daysToResolve && (
          <div>
            <span className="pb-label">Days to resolve</span>
            <div>
              <b>{playbook.daysToResolve.median}</b> median
              <span className="muted small"> ({playbook.daysToResolve.min}–{playbook.daysToResolve.max})</span>
            </div>
          </div>
        )}
        <div>
          <span className="pb-label">Top states</span>
          <div className="small">
            {playbook.topStates.map((s) => `${s.state} ${s.cases}`).join(" · ")}
          </div>
        </div>
      </div>

      <div className="pb-row">
        <span className="pb-label">Complaints per quarter</span>
        <div className="trend">
          {playbook.trendByQuarter.map((q) => (
            <span key={q.quarter} title={`${q.quarter}: ${q.cases}`}>
              <span style={{ height: `${(q.cases / maxQuarter) * 100}%`, background: color }} />
            </span>
          ))}
        </div>
        <div className="trend-axis small muted">
          <span>{playbook.trendByQuarter[0]?.quarter}</span>
          <span>{playbook.trendByQuarter.at(-1)?.quarter}</span>
        </div>
      </div>
    </div>
  );
}
