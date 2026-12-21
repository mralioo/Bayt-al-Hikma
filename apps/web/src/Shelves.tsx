/** Dhakira's sources, mounted here: read notes and every other file, write raw notes into them, and see them as a graph. */
import { AtomicCodeMirrorEditor, wikiLinks } from "@atomic-editor/editor";
import type { EditorView } from "@codemirror/view";
import ForceGraph from "force-graph";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, call } from "./api";
import { grab, Toolbar } from "./Toolbar";
import { embeds, FileView, fileUrl, KIND_NAMES, resolveFile, type ShelfFile } from "./Viewer";

type Index = { brain: string | null; chunks: number | null; documents: number | null; indexed: string | null; notes: number | null; vectors: number | null; problems: unknown; model: string | null; job: unknown };
export type Shelf = { name: string; mounted: boolean; there: boolean; path: string; index: Index };
export type ShelfNoteRef = { path: string; title: string; tags: string[]; status: string; version: number };
export type ShelfNote = ShelfNoteRef & { source: string; body: string; own_tags: string[]; updated: string; stamp: string; file: string; windows_file: string; history: { version: number; saved: number }[] };
type GNode = { id: string; kind: "note" | "tag" | "missing" | "source" | "shared_note" | "shared_link"; label: string; sources: string[]; source?: string; path?: string; status?: string; degree: number; x?: number; y?: number };
type GEdge = { from: string; to: string; kind: "link" | "across" | "tag" | "shares" };
type ShelfGraph = { mode: "union" | "intersection"; sources: string[]; nodes: GNode[]; edges: GEdge[] };
type SourceStats = { notes: number; words: number; links: number; broken_links: number; orphans: number; tags: number; top_tags: { tag: string; notes: number }[]; raw: number; index: Index };
type Stats = { sources: Record<string, SourceStats>; shared: { notes: number; tags: string[] } };
type Pane = { kind: "note"; note: ShelfNote; load: number } | { kind: "file"; source: string; file: ShelfFile } | { kind: "new" } | { kind: "graph" } | { kind: "stats" } | null;

export const q = encodeURIComponent;
const PALETTE = ["#257de0", "#f47230", "#00a888", "#b8509c", "#8a6d1f", "#5b6ee1", "#c0392b"]; // one per source; shapes and labels carry the rest
const colourOf = (sources: string[], s: string) => PALETTE[Math.max(0, sources.indexOf(s)) % PALETTE.length];
const when = (t: string | null) => t ? new Date(t).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "never";
const obsidian = (n: ShelfNote) => `obsidian://open?path=${q(n.windows_file || n.file)}`;

export function Shelves() {
  const [shelves, setShelves] = useState<Shelf[] | null>(null), [notes, setNotes] = useState<Record<string, ShelfNoteRef[]>>({});
  const [files, setFiles] = useState<Record<string, ShelfFile[]>>({});
  const [pane, setPane] = useState<Pane>({ kind: "stats" }), [problem, setProblem] = useState(""), [filter, setFilter] = useState("");
  const attempt = useCallback(async (work: () => Promise<void>) => { try { setProblem(""); await work(); } catch (e) { setProblem((e as Error).message); } }, []);

  const load = useCallback(async () => {
    const all = await call<Shelf[]>("GET", "shelves");
    setShelves(all);
    const lists = await Promise.all(all.filter(s => s.mounted && s.there).map(async s =>
      [s.name, ...await Promise.all([call<ShelfNoteRef[]>("GET", `shelves/${q(s.name)}/notes`), call<ShelfFile[]>("GET", `shelves/${q(s.name)}/files`)])] as const));
    setNotes(Object.fromEntries(lists.map(([n, ns]) => [n, ns])));
    setFiles(Object.fromEntries(lists.map(([n, , fs]) => [n, fs])));
  }, []);
  useEffect(() => { attempt(load); }, []);

  const mount = (s: Shelf, on: boolean) => attempt(async () => { await call("PUT", `shelves/${q(s.name)}/mount`, { on }); await load(); });
  const open = (source: string, path: string) => attempt(async () => setPane({ kind: "note", note: await call<ShelfNote>("GET", `shelves/${q(source)}/note?path=${q(path)}`), load: Date.now() }));
  const mounted = (shelves ?? []).filter(s => s.mounted && s.there);
  const all = useMemo(() => mounted.flatMap(s => (notes[s.name] ?? []).map(n => ({ ...n, source: s.name }))), [notes, shelves]);

  if (!shelves) return <section className="list"><p className="blank">{problem || "Asking Dhakira for its sources..."}</p></section>;
  const f = filter.trim().toLowerCase();
  return <>
    <section className="list shelves" aria-label="Sources from Dhakira">
      <h2>Sources from Dhakira</h2>
      {!shelves.length && <p className="blank">Dhakira knows no source yet. Add one there: <code>dhakira source add NAME PATH</code>.</p>}
      {shelves.map(s => <div key={s.name} className="shelf">
        <span><strong>{s.name}</strong><small>{[s.index.brain && `brain ${s.index.brain}`, s.index.chunks != null && `${s.index.chunks} chunks`, `indexed ${when(s.index.indexed)}`].filter(Boolean).join(" · ")}</small>
          {!s.there && <small className="bad">not there now: is the disk plugged in?</small>}</span>
        <button className={s.mounted ? "" : "main"} disabled={!s.there && !s.mounted} onClick={() => mount(s, !s.mounted)}>{s.mounted ? "Unmount" : "Mount"}</button>
      </div>)}
      <div className="row tools">
        <button className="main" disabled={!mounted.length} onClick={() => setPane({ kind: "new" })}>New note</button>
        <button aria-pressed={pane?.kind === "graph"} disabled={!mounted.length} onClick={() => setPane({ kind: "graph" })}>Graph</button>
        <button aria-pressed={pane?.kind === "stats"} disabled={!mounted.length} onClick={() => setPane({ kind: "stats" })}>Statistics</button>
      </div>
      {problem && <p className="bad" role="alert">{problem}</p>}
      {mounted.length > 0 && <input type="search" placeholder="Filter notes, files or #tags" aria-label="Filter notes and files" value={filter} onChange={e => setFilter(e.target.value)} />}
      {mounted.map(s => {
        const shown = (notes[s.name] ?? []).filter(n => !f || n.title.toLowerCase().includes(f) || n.tags.some(t => `#${t}`.includes(f)));
        return <details key={s.name} open={!!f || shown.length < 40}><summary>{s.name} <small>{shown.length}</small></summary>
          {shown.slice(0, 500).map(n => <button key={n.path} className="note-ref" aria-current={pane?.kind === "note" && pane.note.source === s.name && pane.note.path === n.path} onClick={() => open(s.name, n.path)}>
            <span>{n.title}</span><small>{n.status === "raw" ? "raw · " : ""}{n.tags.slice(0, 3).map(t => `#${t}`).join(" ")}</small></button>)}
          {shown.length > 500 && <p className="blank">{shown.length - 500} more: filter to find them.</p>}
          <FileList source={s.name} files={files[s.name] ?? []} filter={f} current={pane?.kind === "file" && pane.source === s.name ? pane.file.path : ""}
            open={file => setPane({ kind: "file", source: s.name, file })} />
        </details>;
      })}
    </section>
    <main>
      {!mounted.length && <div className="blank"><p>Mount a source to read its notes, write new ones into it and see its graph.</p>
        <p>Notes written here go in as they are, marked <code>status: raw</code>. Dhakira indexes them on its next run, on the GPU worker when it is there.</p></div>}
      {pane?.kind === "new" && mounted.length > 0 && <NewNote shelves={mounted} done={async (source, path) => { await load(); open(source, path); }} />}
      {pane?.kind === "file" && <FileView key={pane.source + pane.file.path} source={pane.source} file={pane.file} onOpenNote={path => open(pane.source, path)} />}
      {pane?.kind === "note" && <ShelfEditor key={pane.note.source + pane.note.path + pane.load} note={pane.note} all={all} files={files[pane.note.source] ?? []} onOpen={open}
        onReload={() => open(pane.note.source, pane.note.path)} onSaved={() => attempt(load)} />}
      {pane?.kind === "graph" && mounted.length > 0 && <GraphPane shelves={mounted} onOpen={open} />}
      {pane?.kind === "stats" && mounted.length > 0 && <StatsPane shelves={mounted} />}
    </main>
  </>;
}

/** The pictures, PDFs and other files of a source, folded away under its notes. */
function FileList({ source, files, filter, current, open }: { source: string; files: ShelfFile[]; filter: string; current: string; open: (f: ShelfFile) => void }) {
  const shown = files.filter(x => !filter || x.path.toLowerCase().includes(filter) || KIND_NAMES[x.kind].toLowerCase() === filter);
  if (!shown.length) return null;
  return <details className="files" open={!!filter && shown.length < 40}><summary>Pictures and documents <small>{shown.length}</small></summary>
    {shown.slice(0, 500).map(x => <button key={x.path} className="note-ref" aria-current={current === x.path} title={`${source}/${x.path}`} onClick={() => open(x)}>
      <span>{x.title}</span><small>{KIND_NAMES[x.kind]}{x.text_note ? " · read by Dhakira" : ""}</small></button>)}
    {shown.length > 500 && <p className="blank">{shown.length - 500} more: filter to find them.</p>}
  </details>;
}

export function TagInput({ tags, setTags }: { tags: string[]; setTags: (t: string[]) => void }) {
  const [text, setText] = useState("");
  const add = () => {
    const t = text.trim().replace(/^#/, "").toLowerCase();
    if (t && /^[\w][\w/-]{0,59}$/.test(t) && !tags.includes(t)) setTags([...tags, t]);
    setText("");
  };
  return <div className="row tags">
    {tags.map(t => <button key={t} className="tag" type="button" aria-label={`Remove the tag ${t}`} onClick={() => setTags(tags.filter(x => x !== t))}>#{t} ×</button>)}
    <input aria-label="Add a tag" placeholder="add a tag, Enter" value={text} onChange={e => setText(e.target.value)}
      onKeyDown={e => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(); } }} onBlur={add} />
  </div>;
}

function NewNote({ shelves, done }: { shelves: Shelf[]; done: (source: string, path: string) => void }) {
  const [source, setSource] = useState(shelves[0].name), [title, setTitle] = useState(""), [folder, setFolder] = useState("Inbox");
  const [tags, setTags] = useState<string[]>([]), [body, setBody] = useState(""), [state, setState] = useState("");
  return <form className="interests new-note" onSubmit={async e => {
    e.preventDefault();
    try { const n = await call<ShelfNote>("POST", `shelves/${q(source)}/notes`, { title, body, tags, folder }); done(source, n.path); }
    catch (error) { setState((error as Error).message); }
  }}>
    <h2>New note</h2>
    <label>Title <input required maxLength={200} value={title} onChange={e => setTitle(e.target.value)} /></label>
    <div className="row">
      <label>Into the source <select value={source} onChange={e => setSource(e.target.value)}>{shelves.map(s => <option key={s.name}>{s.name}</option>)}</select></label>
      <label>Folder <input value={folder} maxLength={60} onChange={e => setFolder(e.target.value)} /></label>
    </div>
    <TagInput tags={tags} setTags={setTags} />
    <textarea aria-label="Text, in Markdown" placeholder="Markdown; [[links]] to other notes work as in Obsidian" value={body} onChange={e => setBody(e.target.value)} />
    <p className="hint">It goes in raw (<code>status: raw</code>, version 1). Dhakira indexes it on its next run.</p>
    <div className="row"><button className="main">Create</button><span role="status" className="bad">{state}</span></div>
  </form>;
}

/** A file from this computer, written as it is into a folder of the source. */
export async function bringIn(source: string, folder: string, file: File): Promise<ShelfFile> {
  const r = await fetch(`/api/shelves/${q(source)}/files?file_name=${q(file.name)}&folder=${q(folder)}`, { method: "POST", body: file });
  if (!r.ok) throw new Error((await r.json().catch(() => null))?.detail ?? `Could not bring ${file.name} in (${r.status}).`);
  return r.json();
}

const openLink = (url: string) => { if (/^https?:\/\//i.test(url)) window.open(url, "_blank", "noopener,noreferrer"); };

/** A note of a mounted source. Saves by itself; each save is a new version, the one before is kept. */
export function ShelfEditor({ note, all, files, onOpen, onReload, onSaved }: {
  note: ShelfNote; all: (ShelfNoteRef & { source: string })[]; files: ShelfFile[]; onOpen: (source: string, path: string) => void; onReload: () => void; onSaved: () => void;
}) {
  const view = useRef<EditorView | null>(null);
  // Edit: Obsidian's live preview. Read: the same page, nothing changes by a click. Raw: the Markdown as it is written.
  const [mode, setMode] = useState<"edit" | "read" | "raw">("edit"), [raw, setRaw] = useState(note.body);
  const [state, setState] = useState<{ text: string; bad?: boolean; conflict?: boolean }>({ text: `version ${note.version || 1}` });
  const [tags, setTags] = useState(note.own_tags), [history, setHistory] = useState(note.history), [old, setOld] = useState<{ version: number; body: string } | null>(null);
  const save = useRef({ stamp: note.stamp, saved: note.body, next: note.body, tags: note.own_tags, savedTags: note.own_tags, timer: 0, busy: false, stopped: false });
  const known = useRef({ all, onOpen, files });
  known.current = { all, onOpen, files };

  async function write() {
    const s = save.current;
    clearTimeout(s.timer);
    if (s.busy || s.stopped || (s.next === s.saved && s.tags === s.savedTags)) return;
    s.busy = true;
    const body = s.next, tagsNow = s.tags;
    try {
      const n = await call<ShelfNote>("PUT", `shelves/${q(note.source)}/note`, { path: note.path, body, tags: tagsNow, stamp: s.stamp });
      Object.assign(s, { stamp: n.stamp, saved: body, savedTags: tagsNow });
      setHistory(n.history);
      setState({ text: `Saved as version ${n.version}` });
      onSaved();
    } catch (e) {
      s.stopped = e instanceof ApiError && e.status === 409;
      setState({ text: (e as Error).message, bad: true, conflict: s.stopped });
    }
    s.busy = false;
    if (!s.stopped && (s.next !== s.saved || s.tags !== s.savedTags)) write();
  }
  // A version is a pause in writing, not every key: 2 seconds after the last change.
  const later = () => { const s = save.current; if (s.stopped) return; setState({ text: "Changed, saving soon..." }); clearTimeout(s.timer); s.timer = window.setTimeout(write, 2000); };
  useEffect(() => () => { write(); }, []);

  const extensions = useMemo(() => {
    const find = (target: string) => {
      const name = target.split(/[#|]/)[0].trim().toLowerCase().split("/").pop()!;
      const same = known.current.all.filter(n => n.title.toLowerCase() === name);
      return same.find(n => n.source === note.source) ?? same[0];
    };
    return [grab(view), embeds((target, wiki) => {
      const f = resolveFile(known.current.files, target, note.path, wiki);
      return f && { url: fileUrl(note.source, f.path), kind: f.kind, name: f.title };
    }), wikiLinks({
      suggest: async t => known.current.all.filter(n => n.title.toLowerCase().includes(t.toLowerCase())).slice(0, 12).map(n => ({ target: n.title, label: `${n.title} · ${n.source}` })),
      resolve: async t => { const n = find(t); return n ? { target: t, label: n.title, status: "resolved" } : { target: t, label: t, status: "missing" }; },
      serializeSuggestion: s => `[[${s.target}]]`,
      onOpen: t => { const n = find(t); if (n) known.current.onOpen(n.source, n.path); },
    })];
  }, []);

  return <>
    <header className="note-head">
      <p className="meta">{note.source} · {note.path} · {note.status === "raw" ? "raw, not indexed yet" : note.status || "from the vault"}</p>
      <TagInput tags={tags} setTags={t => { setTags(t); save.current.tags = t; later(); }} />
      <div className="row">
        <span className="modes" role="group" aria-label="How to show the note">
          {(["edit", "read", "raw"] as const).map(m => <button key={m} aria-pressed={mode === m} onClick={() => { setRaw(save.current.next); setMode(m); }}>
            {{ edit: "Edit", read: "Read", raw: "Raw" }[m]}</button>)}
        </span>
        <a href={obsidian(note)}>Open in Obsidian</a>
        <a href={fileUrl(note.source, note.path)} target="_blank" rel="noreferrer">The whole file</a>
        {history.length > 0 && <select aria-label="Earlier versions" value={old?.version ?? ""} onChange={async e => {
          const v = Number(e.target.value);
          setOld(v ? await call<{ version: number; body: string }>("GET", `shelves/${q(note.source)}/note/versions/${v}?path=${q(note.path)}`) : null);
        }}><option value="">Earlier versions ({history.length})</option>{history.map(h => <option key={h.version} value={h.version}>version {h.version}, {new Date(h.saved * 1000).toLocaleString()}</option>)}</select>}
        <span className={state.bad ? "save bad" : "save"} role="status">{state.text} {state.conflict && <button onClick={onReload}>Reload, losing my last changes</button>}</span>
      </div>
    </header>
    {old && <div className="old"><p className="meta">Version {old.version}, read only. <button onClick={() => setOld(null)}>Close</button></p>
      <div className="page"><AtomicCodeMirrorEditor key={old.version} documentId={`old-${old.version}`} markdownSource={old.body} readOnly onLinkClick={openLink} /></div></div>}
    {mode === "edit" && <Toolbar view={view} pictures={files.filter(f => f.kind !== "other").map(f => ({ name: f.title }))}
      bringIn={async file => {
        const folder = note.path.includes("/") ? note.path.slice(0, note.path.lastIndexOf("/")) : "Inbox";
        try { const made = await bringIn(note.source, folder, file); onSaved(); return made.title; }
        catch (e) { setState({ text: (e as Error).message, bad: true }); return null; }
      }} />}
    {mode === "raw"
      ? <textarea className="raw" aria-label="The Markdown of the note" spellCheck={false} value={raw}
          onChange={e => { setRaw(e.target.value); save.current.next = e.target.value; if (e.target.value !== save.current.saved) later(); }} />
      : <div className="page"><AtomicCodeMirrorEditor key={mode} documentId={`${note.source}:${note.path}:${mode}`} markdownSource={save.current.next} readOnly={mode === "read"}
          onMarkdownChange={b => { save.current.next = b; if (b !== save.current.saved) later(); }} onLinkClick={openLink} extensions={extensions} /></div>}
  </>;
}

function GraphPane({ shelves, onOpen }: { shelves: Shelf[]; onOpen: (source: string, path: string) => void }) {
  const [chosen, setChosen] = useState<string[]>(shelves.map(s => s.name)), [mode, setMode] = useState<"union" | "intersection">("union");
  const [tags, setTags] = useState(true), [alone, setAlone] = useState(false), [graph, setGraph] = useState<ShelfGraph | null>(null), [problem, setProblem] = useState("");
  useEffect(() => {
    setGraph(null);
    call<ShelfGraph>("GET", `shelves/graph?sources=${q(chosen.join(","))}&mode=${mode}&tags=${tags}`).then(setGraph, e => setProblem((e as Error).message));
  }, [chosen.join(","), mode, tags]);
  const names = shelves.map(s => s.name);
  return <div className="map shelf-map">
    <div className="row legend">
      {names.map(n => <label key={n}><input type="checkbox" checked={chosen.includes(n)} onChange={e => setChosen(c => e.target.checked ? [...c, n] : c.filter(x => x !== n))} />
        <i style={{ color: colourOf(names, n) }} aria-hidden>●</i> {n}</label>)}
      <select aria-label="Which graph" value={mode} onChange={e => setMode(e.target.value as typeof mode)}>
        <option value="union">All their notes</option><option value="intersection">Only what they share</option></select>
      {mode === "union" && <><label><input type="checkbox" checked={tags} onChange={e => setTags(e.target.checked)} /> Tags</label>
        <label><input type="checkbox" checked={alone} onChange={e => setAlone(e.target.checked)} /> Notes without links</label></>}
      {graph && <span className="hint">{graph.nodes.length} nodes{mode === "union" && !alone ? ` (${graph.nodes.filter(n => n.degree === 0).length} without links hidden)` : ""}, {graph.edges.length} lines{mode === "union" ? ". Dashed: a link into another source; ◇ tag; ○ a link to a note that does not exist" : ". ■ the same note name in several sources; ◇ shared tag; △ a target several sources link to"}</span>}
    </div>
    {problem && <p className="bad" role="alert">{problem}</p>}
    {!chosen.length ? <p className="blank">Choose at least one source.</p> : !graph ? <p className="blank">Drawing...</p>
      : mode === "intersection" && chosen.length < 2 ? <p className="blank">Choose two sources or more to see what they share.</p>
      : <Drawing graph={mode === "union" && !alone ? { ...graph, nodes: graph.nodes.filter(n => n.degree > 0) } : graph} names={names} onOpen={onOpen} />}
  </div>;
}

function Drawing({ graph, names, onOpen }: { graph: ShelfGraph; names: string[]; onOpen: (source: string, path: string) => void }) {
  const box = useRef<HTMLDivElement>(null), view = useRef<ForceGraph<GNode, any> | null>(null);
  const live = useRef({ names, onOpen });
  live.current = { names, onOpen };
  useEffect(() => {
    const el = box.current!, dark = () => document.documentElement.dataset.theme === "dark";
    const ink = () => dark() ? "#e2e1dc" : "#1f2628", line = () => dark() ? "#454d50" : "#c9c6bc", page = () => dark() ? "#1f2325" : "#ffffff";
    const r = (n: GNode) => n.kind === "source" ? 16 : n.kind === "shared_note" || n.kind === "shared_link" ? 5 : 5 + Math.min(8, Math.sqrt(n.degree) * 1.5);
    const shared = () => dark() ? "#a0a0a8" : "#69696e"; // in several sources: no one colour of a source
    const fill = (n: GNode) => n.kind === "tag" || n.kind === "missing" ? page() : n.kind === "note" || n.kind === "source" ? colourOf(live.current.names, n.source ?? n.sources[0] ?? "") : shared();
    const g = new ForceGraph<GNode, any>(el).width(el.clientWidth).height(el.clientHeight).backgroundColor("rgba(0,0,0,0)")
      .nodeLabel(() => "").linkColor(() => line()).linkWidth(1.2).linkLineDash((e: any) => e.kind === "across" ? [4, 3] : null)
      .nodeCanvasObject((n, ctx, zoom) => {
        const x = n.x!, y = n.y!, s = r(n);
        ctx.beginPath();
        if (n.kind === "tag" || n.kind === "shared_link") { ctx.moveTo(x, y - s * 1.2); ctx.lineTo(x + s * 1.2, y); ctx.lineTo(x, y + s * 1.2); ctx.lineTo(x - s * 1.2, y); ctx.closePath(); }
        else if (n.kind === "shared_note") ctx.rect(x - s, y - s, s * 2, s * 2);
        else ctx.arc(x, y, s, 0, 7);
        ctx.fillStyle = fill(n); ctx.fill();
        ctx.lineWidth = 1.5 / zoom; ctx.strokeStyle = n.kind === "tag" || n.kind === "missing" ? ink() : page(); ctx.stroke();
        if (n.kind === "source" || zoom > 2.2 || n.degree > 6 || n.kind !== "note") {
          const text = n.label.length > 30 ? n.label.slice(0, 29) + "…" : n.label;
          ctx.font = `${(n.kind === "source" ? 14 : 11) / zoom}px system-ui`; ctx.textAlign = "center"; ctx.textBaseline = "top";
          ctx.lineWidth = 3 / zoom; ctx.strokeStyle = page(); ctx.strokeText(text, x, y + s + 2 / zoom); ctx.fillStyle = ink(); ctx.fillText(text, x, y + s + 2 / zoom);
        }
      })
      .onNodeClick(n => { if (n.kind === "note" && n.source && n.path) live.current.onOpen(n.source, n.path); })
      .cooldownTime(4000).warmupTicks(40);
    (g.d3Force("charge") as any)?.strength(-60);
    let fitted = false;
    g.onEngineStop(() => { if (!fitted) g.zoomToFit(400, 40); fitted = true; });
    const resize = new ResizeObserver(() => g.width(el.clientWidth).height(el.clientHeight));
    resize.observe(el);
    view.current = g;
    return () => { resize.disconnect(); g._destructor(); el.replaceChildren(); view.current = null; };
  }, []);
  useEffect(() => {
    view.current!.graphData({ nodes: graph.nodes.map(n => ({ ...n })), links: graph.edges.map(e => ({ source: e.from, target: e.to, kind: e.kind })) });
  }, [graph]);
  return <div className="canvas" ref={box} role="img" aria-label={`Graph of ${graph.sources.join(", ")}: ${graph.nodes.length} nodes`} />;
}

function StatsPane({ shelves }: { shelves: Shelf[] }) {
  const [stats, setStats] = useState<Stats | null>(null), [problem, setProblem] = useState("");
  useEffect(() => { call<Stats>("GET", "shelves/stats").then(setStats, e => setProblem((e as Error).message)); }, [shelves.map(s => s.name).join(",")]);
  if (!stats) return <p className="blank">{problem || "Counting..."}</p>;
  const rows = Object.entries(stats.sources), n = (x: number | null | undefined) => x == null ? "–" : x.toLocaleString();
  return <section className="stats">
    <h2>Statistics</h2>
    <div className="scroll"><table>
      <thead><tr><th>Source</th><th>Notes</th><th>Words</th><th>Links</th><th>Broken links</th><th>Alone</th><th>Tags</th><th>Raw, waiting</th><th>Chunks</th><th>Vectors</th><th>Indexed</th></tr></thead>
      <tbody>{rows.map(([name, s]) => <tr key={name}><th>{name}</th><td>{n(s.notes)}</td><td>{n(s.words)}</td><td>{n(s.links)}</td><td>{n(s.broken_links)}</td><td>{n(s.orphans)}</td>
        <td>{n(s.tags)}</td><td>{n(s.raw)}</td><td>{n(s.index.chunks)}</td><td>{n(s.index.vectors)}</td><td>{s.index.indexed ? new Date(s.index.indexed).toLocaleDateString([], { day: "numeric", month: "short" }) : "never"}</td></tr>)}</tbody>
    </table></div>
    <p className="hint">Alone: no link out and none in. Raw: written here, not indexed yet. Chunks, vectors and the time come from Dhakira.</p>
    {rows.map(([name, s]) => s.top_tags.length > 0 && <p key={name} className="row"><strong>{name}</strong>{s.top_tags.map(t => <span key={t.tag} className="tag">#{t.tag} {t.notes}</span>)}</p>)}
    {rows.length > 1 && <p>{stats.shared.notes} note names are in more than one source. Tags in every source: {stats.shared.tags.length ? stats.shared.tags.map(t => `#${t}`).join(" ") : "none"}. See them in the graph, “Only what they share”.</p>}
  </section>;
}
