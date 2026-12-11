import { useEffect, useRef, useState } from "react";
import ForceGraph2D from "react-force-graph-2d";

// Hub labels always show their name; other captions appear when you zoom in.
const HUB_LABELS = new Set(["Product", "Reason", "Procedure", "RootCause"]);

const truncate = (text, max) => (text.length > max ? text.slice(0, max - 1) + "…" : text);

// A custom d3 force that pulls each node toward its community's center.
function communityForce(centers, strength = 0.08) {
  let nodes = [];
  const force = (alpha) => {
    for (const n of nodes) {
      const c = centers.get(n.community);
      if (!c) continue;
      n.vx += (c.x - n.x) * strength * alpha;
      n.vy += (c.y - n.y) * strength * alpha;
    }
  };
  force.initialize = (ns) => (nodes = ns);
  return force;
}

export default function GraphCanvas({
  data, colorOf, isFaded, radiusOf, selectedId, onNodeClick, communityIds, fitKey, fitFilter,
}) {
  const fgRef = useRef();
  const boxRef = useRef();
  const [size, setSize] = useState({ width: 800, height: 600 });
  const defaultLinkStrength = useRef(null);
  const pendingFit = useRef(true);
  const latestFilter = useRef(null);
  latestFilter.current = fitFilter;

  // Keep the canvas the size of its container.
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      setSize({ width, height });
    });
    observer.observe(boxRef.current);
    return () => observer.disconnect();
  }, []);

  // Spread forces a little for a large graph; add the community pull when coloring by community.
  useEffect(() => {
    const fg = fgRef.current;
    if (!fg) return;
    fg.d3Force("charge").strength(-35).distanceMax(400);
    const linkForce = fg.d3Force("link").distance(28);
    defaultLinkStrength.current ??= linkForce.strength();
    linkForce.strength((l, ...rest) => (l.noPull ? 0 : defaultLinkStrength.current(l, ...rest)));
    if (communityIds && communityIds.length) {
      const radius = 160 + communityIds.length * 45;
      const centers = new Map(
        communityIds.map((id, i) => {
          const angle = (2 * Math.PI * i) / communityIds.length;
          return [id, { x: radius * Math.cos(angle), y: radius * Math.sin(angle) }];
        })
      );
      fg.d3Force("community", communityForce(centers));
    } else {
      fg.d3Force("community", null);
    }
    pendingFit.current = true;
    fg.d3ReheatSimulation();
  }, [data, communityIds]);

  // Zoom to a community (or everything) when asked.
  // Nodes just added have no position yet, so skip them, and zoom again once the layout has moved.
  useEffect(() => {
    if (!fitKey) return;
    const zoom = () =>
      fgRef.current?.zoomToFit(600, 40, (n) => Number.isFinite(n.x) && (!fitFilter || fitFilter(n)));
    const timers = [setTimeout(zoom, 300), setTimeout(zoom, 2500)];
    return () => timers.forEach(clearTimeout);
  }, [fitKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const drawNode = (node, ctx, scale) => {
    const r = radiusOf(node);
    const faded = isFaded(node);
    ctx.globalAlpha = faded ? 0.25 : 1;

    ctx.beginPath();
    ctx.arc(node.x, node.y, r, 0, 2 * Math.PI);
    ctx.fillStyle = colorOf(node);
    ctx.fill();
    ctx.lineWidth = (node.id === selectedId ? 3 : 1) / scale;
    ctx.strokeStyle = node.id === selectedId ? "#111" : "rgba(0,0,0,0.35)";
    ctx.stroke();

    if (node.isNew) {
      // The complaint being classified: a ring around it and its caption inside.
      ctx.beginPath();
      ctx.arc(node.x, node.y, r + 4 / scale + 2, 0, 2 * Math.PI);
      ctx.strokeStyle = "#111827";
      ctx.lineWidth = 2 / scale;
      ctx.setLineDash([4 / scale, 3 / scale]);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.font = `bold ${r * 0.7}px Segoe UI, sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "#fff";
      ctx.fillText("NEW", node.x, node.y);
      ctx.globalAlpha = 1;
      return;
    }

    const isHub = HUB_LABELS.has(node.label);
    if (!faded && (isHub || scale * r > 14)) {
      const fontSize = Math.max(10 / scale, isHub ? 3.5 : 2.2);
      ctx.font = `${fontSize}px Segoe UI, sans-serif`;
      ctx.textAlign = "center";
      if (isHub) {
        // Hub names go below the circle, with a white halo so they stay readable.
        ctx.textBaseline = "top";
        const text = truncate(node.caption, 34);
        ctx.lineWidth = 3 / scale;
        ctx.strokeStyle = "rgba(255,255,255,0.9)";
        ctx.strokeText(text, node.x, node.y + r + 1);
        ctx.fillStyle = "#1f2937";
        ctx.fillText(text, node.x, node.y + r + 1);
      } else {
        ctx.textBaseline = "middle";
        ctx.fillStyle = "#fff";
        ctx.font = `${Math.min(fontSize, (r * 1.6) / 6)}px Segoe UI, sans-serif`;
        ctx.fillText(truncate(node.caption, 12), node.x, node.y);
      }
    }
    ctx.globalAlpha = 1;
  };

  // Relationship type along the line, only when zoomed in.
  const drawLinkLabel = (link, ctx, scale) => {
    if (scale < 7) return;
    const { source: s, target: t } = link;
    if (typeof s !== "object" || typeof t !== "object") return;
    const fontSize = 9 / scale;
    let angle = Math.atan2(t.y - s.y, t.x - s.x);
    if (angle > Math.PI / 2 || angle < -Math.PI / 2) angle += Math.PI;
    ctx.save();
    ctx.translate((s.x + t.x) / 2, (s.y + t.y) / 2);
    ctx.rotate(angle);
    ctx.font = `${fontSize}px Segoe UI, sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "bottom";
    ctx.fillStyle = "#6b7280";
    ctx.fillText(link.type, 0, -1 / scale);
    ctx.restore();
  };

  return (
    <div ref={boxRef} className="graph-box">
      <ForceGraph2D
        ref={fgRef}
        width={size.width}
        height={size.height}
        graphData={data}
        backgroundColor="#f8f9fb"
        nodeRelSize={1}
        nodeVal={(n) => radiusOf(n) ** 2}
        nodeCanvasObject={drawNode}
        nodeLabel={(n) => `${n.label}: ${n.caption}`}
        linkColor={(l) =>
          l.similar ? "rgba(17,24,39,0.85)" : l.derived ? "rgba(201,178,143,0.8)" : "rgba(120,130,145,0.35)"
        }
        linkLineDash={(l) => (l.similar ? [2, 2] : l.derived ? [3, 2] : null)}
        linkWidth={(l) => (l.similar ? 1.5 : 0.6)}
        linkLabel={(l) => (l.similar ? `Similarity ${l.score.toFixed(3)}` : null)}
        linkDirectionalArrowLength={3}
        linkDirectionalArrowRelPos={1}
        linkCanvasObjectMode={() => "after"}
        linkCanvasObject={drawLinkLabel}
        onNodeClick={onNodeClick}
        onBackgroundClick={() => onNodeClick(null)}
        cooldownTicks={250}
        onEngineStop={() => {
          if (pendingFit.current) {
            pendingFit.current = false;
            fgRef.current.zoomToFit(600, 40, latestFilter.current || undefined);
          }
        }}
      />
    </div>
  );
}
