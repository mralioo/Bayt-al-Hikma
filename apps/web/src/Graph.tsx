import ForceGraph from "force-graph";
import { useEffect, useMemo, useRef, useState } from "react";
import { host, type Card, type Graph, type GraphNode } from "./api";
import { Origin } from "./Search";

type Kind = GraphNode["kind"];
type Drawn = GraphNode & { x?: number; y?: number };
const KINDS: { kind: Kind; label: string; shape: string }[] = [
  { kind: "item", label: "Items", shape: "●" }, { kind: "note", label: "Notes", shape: "■" }, { kind: "topic", label: "Topics", shape: "◆" },
  { kind: "name", label: "People, organizations, products", shape: "◆" }, { kind: "page", label: "Linked pages", shape: "▲" }, { kind: "source", label: "Sources", shape: "○" },
];
const COLOURS = { // checked for colour blindness on both backgrounds; shapes tell the rest apart
  light: { text: "#257de0", own: "#f47230", idea: "#00b894", other: "#69696e", ink: "#1f2628", line: "#c9c6bc", page: "#ffffff" },
  dark: { text: "#338ced", own: "#e76624", idea: "#00a888", other: "#a0a0a8", ink: "#e2e1dc", line: "#454d50", page: "#1f2325" },
};
const colour = (k: Kind, c: typeof COLOURS.light) => k === "item" ? c.text : k === "note" ? c.own : k === "topic" || k === "name" ? c.idea : c.other;
const size = (n: GraphNode) => 4 + Math.min(8, Math.sqrt(n.degree) * 1.4);

function shape(g: CanvasRenderingContext2D, k: Kind, x: number, y: number, r: number) {
  g.beginPath();
  if (k === "note") g.rect(x - r * .85, y - r * .85, r * 1.7, r * 1.7);
  else if (k === "topic" || k === "name") { g.moveTo(x, y - r * 1.2); g.lineTo(x + r * 1.2, y); g.lineTo(x, y + r * 1.2); g.lineTo(x - r * 1.2, y); g.closePath(); }
  else if (k === "page") { g.moveTo(x, y - r * 1.1); g.lineTo(x + r, y + r * .8); g.lineTo(x - r, y + r * .8); g.closePath(); }
  else g.arc(x, y, r, 0, 7);
}

export function GraphView({ picked, pick, hidden, toggle, graph }: {
  picked: string; pick: (id: string) => void; hidden: Set<Kind>; toggle: (k: Kind) => void; graph: Graph;
}) {
  const box = useRef<HTMLDivElement>(null), view = useRef<ForceGraph<Drawn, any> | null>(null);
  const near = useMemo(() => new Set(graph.edges.flatMap(e => e.from === picked || e.to === picked ? [e.from, e.to] : [])), [graph, picked]);
  const live = useRef({ picked, near, pick });
  live.current = { picked, near, pick };

  useEffect(() => {
    const element = box.current!, c = () => COLOURS[document.documentElement.dataset.theme === "dark" ? "dark" : "light"];
    const end = (n: any) => typeof n === "object" ? n.id : n;
    const touches = (e: any) => !live.current.picked || end(e.source) === live.current.picked || end(e.target) === live.current.picked;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const g = new ForceGraph<Drawn, any>(element)
      .width(element.clientWidth).height(element.clientHeight).backgroundColor("rgba(0,0,0,0)")
      .nodeLabel(() => "").linkLabel(() => "") // labels are drawn on the canvas, since the built-in ones are HTML and titles come from the web
      .linkColor((e: any) => live.current.picked && touches(e) ? c().ink : touches(e) ? c().line : c().line + "40")
      .linkWidth((e: any) => live.current.picked && touches(e) ? 1.5 : 1)
      .linkLineDash((e: any) => e.kind === "similar" ? [3, 3] : null)
      .linkDirectionalArrowLength((e: any) => e.kind === "fact" ? 5 : 0)
      .nodeCanvasObject((n, ctx, zoom) => {
        const { picked, near } = live.current, r = size(n), faded = picked && n.id !== picked && !near.has(n.id);
        ctx.globalAlpha = faded ? .18 : 1;
        shape(ctx, n.kind, n.x!, n.y!, r);
        ctx.fillStyle = n.kind === "source" ? c().page : colour(n.kind, c());
        ctx.fill();
        ctx.lineWidth = n.id === picked ? 3 / zoom : n.kind === "source" ? 2 : 1.5 / zoom;
        ctx.strokeStyle = n.id === picked ? c().ink : n.kind === "source" ? c().other : c().page;
        ctx.stroke();
        ctx.globalAlpha = 1;
      })
      .onRenderFramePost((ctx, zoom) => {
        // Names last and most connected first; one that would cover another is left out until you zoom in.
        const { picked, near } = live.current, taken: number[][] = [];
        const named = g.graphData().nodes.filter(n => n.x !== undefined && (picked ? n.id === picked || near.has(n.id) : zoom > 1.8 || (n.kind !== "item" && n.kind !== "page") || n.degree > 12));
        ctx.font = `${12 / zoom}px system-ui`; ctx.textAlign = "center"; ctx.textBaseline = "top";
        for (const n of named.sort((a, b) => Number(b.id === picked) - Number(a.id === picked) || b.degree - a.degree)) {
          const text = n.label.length > 34 ? n.label.slice(0, 33) + "…" : n.label, w = ctx.measureText(text).width / 2 + 2 / zoom, y = n.y! + size(n) * 1.2 + 2 / zoom, h = 14 / zoom;
          if (taken.some(([x0, y0, x1, y1]) => n.x! - w < x1 && n.x! + w > x0 && y < y1 && y + h > y0)) continue;
          taken.push([n.x! - w, y, n.x! + w, y + h]);
          ctx.lineWidth = 3 / zoom; ctx.strokeStyle = c().page; ctx.strokeText(text, n.x!, y);
          ctx.fillStyle = c().ink; ctx.fillText(text, n.x!, y);
        }
      })
      .nodePointerAreaPaint((n, paint, ctx) => { ctx.fillStyle = paint; shape(ctx, n.kind, n.x!, n.y!, size(n) + 4); ctx.fill(); })
      .onNodeClick(n => live.current.pick(n.id)).onBackgroundClick(() => live.current.pick(""))
      .cooldownTime(still ? 0 : 4000).warmupTicks(still ? 200 : 40);
    (g.d3Force("charge") as any)?.strength(-90);
    let fitted = false;
    g.onEngineStop(() => { if (!fitted) g.zoomToFit(still ? 0 : 400, 40); fitted = true; });
    const resize = new ResizeObserver(() => g.width(element.clientWidth).height(element.clientHeight));
    resize.observe(element);
    const theme = new MutationObserver(() => g.linkWidth(g.linkWidth())); // draws again
    theme.observe(document.documentElement, { attributeFilter: ["data-theme"] });
    view.current = g;
    return () => { resize.disconnect(); theme.disconnect(); g._destructor(); element.replaceChildren(); view.current = null; };
  }, []);

  useEffect(() => {
    const old = new Map(view.current!.graphData().nodes.map(n => [n.id, n]));
    const nodes = graph.nodes.filter(n => !hidden.has(n.kind)).map(n => ({ ...n, x: old.get(n.id)?.x, y: old.get(n.id)?.y })), here = new Set(nodes.map(n => n.id));
    view.current!.graphData({ nodes, links: graph.edges.filter(e => here.has(e.from) && here.has(e.to)).map(e => ({ source: e.from, target: e.to, kind: e.kind })) });
  }, [graph, hidden]);
  useEffect(() => {
    const g = view.current!; // a new accessor value makes the canvas draw again
    g.linkWidth(g.linkWidth());
    const n = picked && g.graphData().nodes.find(n => n.id === picked);
    if (n && n.x !== undefined) g.centerAt(n.x, n.y, 400);
  }, [picked]);

  return <div className="map">
    <div className="row legend">{KINDS.filter(k => graph.nodes.some(n => n.kind === k.kind)).map(k =>
      <button key={k.kind} aria-pressed={!hidden.has(k.kind)} onClick={() => toggle(k.kind)}><i className={`k-${k.kind}`} aria-hidden>{k.shape}</i> {k.label}</button>)}
      <span className="hint">Dashed lines: similar in meaning</span></div>
    <div ref={box} className="canvas" role="img" aria-label="Knowledge graph. The list beside it gives the same connections as text." />
  </div>;
}

/** The same graph as text: what a node is connected to, by which relation, and which documents show it. */
export function GraphPane({ graph, picked, pick }: { graph: Graph; picked: string; pick: (id: string) => void }) {
  const [query, setQuery] = useState("");
  const nodes = useMemo(() => new Map(graph.nodes.map(n => [n.id, n])), [graph]);
  const node = nodes.get(picked);
  const isText = (n: GraphNode): n is GraphNode & Card => n.kind === "item" || n.kind === "note";
  const groups = useMemo(() => {
    const found: Record<string, { node: GraphNode; evidence: string[] }[]> = {};
    for (const e of graph.edges) {
      if (e.from !== picked && e.to !== picked) continue;
      const other = nodes.get(e.from === picked ? e.to : e.from);
      if (!other) continue;
      const name = e.kind === "fact" ? (e.from === picked ? e.label : `${e.label} (by)`) : e.kind === "links to" && e.to === picked ? "linked from" : e.label;
      (found[name] ??= []).push({ node: other, evidence: e.kind === "fact" ? e.evidence : [] });
    }
    return Object.entries(found);
  }, [graph, picked]);

  if (!node) {
    const q = query.trim().toLowerCase();
    const top = graph.nodes.filter(n => q ? n.label.toLowerCase().includes(q) : n.kind !== "source" && !isText(n)).sort((a, b) => b.degree - a.degree).slice(0, 60);
    return <section className="list" aria-label="Graph">
      <input type="search" placeholder="Find in the graph" aria-label="Find in the graph" value={query} onChange={e => setQuery(e.target.value)} />
      <h2>{q ? "Found" : "Most connected"} <span>{top.length}</span></h2>
      {!graph.nodes.length && <p className="blank">The graph grows with your items and notes. <a href="/sources">Add a source</a>.</p>}
      {top.map(n => <button key={n.id} className="node" onClick={() => pick(n.id)}><i className={`k-${n.kind}`} aria-hidden>{KINDS.find(k => k.kind === n.kind)!.shape}</i><span>{n.label}</span><small>{n.degree}</small></button>)}
    </section>;
  }
  return <section className="list" aria-label="Graph">
    <button className="small" onClick={() => pick("")}>← All</button>
    <h2 className="title">{node.label}</h2>
    {isText(node) ? <p><a href={node.link}>Read it</a> · <Origin card={node} /></p>
      : <p className="hint">{node.type ?? KINDS.find(k => k.kind === node.kind)!.label}{node.url && <> · <a href={node.url} target="_blank" rel="noreferrer">{host(node.url)} ↗</a></>}</p>}
    {groups.map(([name, list]) => <div key={name}><h2>{name} <span>{list.length}</span></h2>
      {list.map(({ node: n, evidence }) => <div key={n.id} className="link">
        <button className="node" onClick={() => pick(n.id)}><i className={`k-${n.kind}`} aria-hidden>{KINDS.find(k => k.kind === n.kind)!.shape}</i><span>{n.label}</span></button>
        {isText(n) ? <Origin card={n} /> : n.url && <small><a href={n.url} target="_blank" rel="noreferrer">{host(n.url)} ↗</a></small>}
        {evidence.map(id => nodes.get(id)).filter(p => p && isText(p)).map(p => <p key={p!.id} className="proof">Said in <a href={p!.link}>{p!.label}</a> · <Origin card={p as GraphNode & Card} /></p>)}
      </div>)}</div>)}
  </section>;
}
