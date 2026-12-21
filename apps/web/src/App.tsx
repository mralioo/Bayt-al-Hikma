import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { call, day, itemPath, type IndexStatus, type Item, type Note, type NoteRef } from "./api";
import { NoteEditor, Reader } from "./Editor";
import { RelatedPanel, SearchPane } from "./Search";

const Shelves = lazy(() => import("./Shelves").then(m => ({ default: m.Shelves })));
const Projects = lazy(() => import("./Projects").then(m => ({ default: m.Projects })));

type View = "shelves" | "projects" | "search" | "notes";
type Open = { kind: "item"; item: Item } | { kind: "note"; note: Note; load: number } | null;

/** Bayt al-Hikma: the sources Dhakira knows, read here; projects written in Obsidian and synced to the brain; search; and the notes of your own vault. */
export function App() {
  const [notes, setNotes] = useState<NoteRef[] | null>(null);
  const [open, setOpen] = useState<Open>(null);
  const [problem, setProblem] = useState("");
  const [view, setView] = useState<View>("shelves"), [index, setIndex] = useState<IndexStatus | null>(null);
  const [wanted, setWanted] = useState(""); // the words in the search box
  const request = useRef(0);

  const attempt = useCallback(async (work: () => Promise<void>) => {
    try { setProblem(""); await work(); } catch (e) { setProblem((e as Error).message); }
  }, []);
  const refresh = useCallback(async () => {
    const [n, x] = await Promise.all([call<NoteRef[]>("GET", "notes"), call<IndexStatus>("GET", "index")]);
    setNotes(n); setIndex(x);
  }, []);
  useEffect(() => { attempt(refresh); }, []);

  /** Only the newest click may change what is open. */
  const show = useCallback((load: () => Promise<Open>) => {
    const mine = ++request.current;
    return attempt(async () => {
      const next = await load();
      if (mine !== request.current) return;
      setOpen(next);
      if (next) setView(v => v === "shelves" ? "notes" : v);
      // The address always names what is open, so it can be linked to.
      const id = next?.kind === "item" ? next.item.id : next?.kind === "note" ? `note:${next.note.path}` : "";
      history.replaceState(null, "", id ? `#${encodeURIComponent(id)}` : location.pathname);
    });
  }, []);
  const openItem = (i: { id: string }) => show(async () => ({ kind: "item", item: await call<Item>("GET", itemPath(i)) }));
  const openNote = (path: string) => show(async () => ({ kind: "note", note: await call<Note>("GET", `note?path=${encodeURIComponent(path)}`), load: Date.now() }));
  const openId = (id: string) => { if (id.startsWith("note:")) openNote(id.slice(5)); else if (id.startsWith("item:")) openItem({ id }); };
  const followLink = useRef(openId);
  followLink.current = openId;
  useEffect(() => {
    const follow = () => { try { followLink.current(decodeURIComponent(location.hash.slice(1))); } catch { /* not one of our links */ } };
    follow();
    addEventListener("hashchange", follow);
    return () => removeEventListener("hashchange", follow);
  }, []);
  const close = () => { request.current++; setOpen(null); history.replaceState(null, "", location.pathname); };
  const go = (v: View) => { setView(v); if (v === "shelves" || v === "projects") close(); };

  const keep = (i: Item) => show(async () => {
    const note = await call<Note>("POST", `${itemPath(i)}/keep`);
    await refresh();
    return { kind: "note", note, load: Date.now() };
  });
  const newNote = () => {
    const title = prompt("Title of the new note")?.trim();
    if (title) show(async () => { const note = await call<Note>("POST", "notes", { title }); await refresh(); return { kind: "note", note, load: Date.now() }; });
  };

  if (!notes) return <p className="blank" role="status">{problem || "Opening the library..."}</p>;
  const id = open?.kind === "item" ? open.item.id : open?.kind === "note" ? `note:${open.note.path}` : "";
  return <div className={`app on-${view}${open ? " reading" : ""}`}>
    <Sidebar notes={notes} openNote={openNote} newNote={newNote} view={view} go={go} current={open?.kind === "note" ? open.note.path : ""} />
    {view === "shelves" && <Suspense fallback={<section className="list" />}><Shelves /></Suspense>}
    {view === "projects" && <Suspense fallback={<main />}><Projects /></Suspense>}
    {view === "search" && <SearchPane query={wanted} setQuery={setWanted} index={index} current={id} />}
    {(view === "search" || view === "notes") && <main>
      {open && <button className="back" onClick={close}>← Back</button>}
      {problem && <p className="bad save" role="alert">{problem}</p>}
      {!open && <div className="blank"><p>{view === "search" ? "Search, then choose something to read." : "Choose a note of your vault."}</p></div>}
      {open?.kind === "item" && <ItemView item={open.item} keep={keep} openNote={openNote} />}
      {open?.kind === "note" && <NoteEditor key={open.note.path + open.load} note={open.note} notes={notes} onOpen={openNote} onReload={() => openNote(open.note.path)} />}
      {id && <RelatedPanel id={id} rated />}
    </main>}
  </div>;
}

function Sidebar({ notes, openNote, newNote, current, view, go }: {
  notes: NoteRef[]; openNote: (path: string) => void; newNote: () => void; current: string; view: View; go: (v: View) => void;
}) {
  const folders = Object.entries(Object.groupBy(notes, n => n.folder)) as [string, NoteRef[]][];
  return <nav aria-label="Library">
    <h1>Bayt al-Hikma <span lang="ar" dir="rtl">بيت الحكمة</span></h1>
    <button aria-current={view === "shelves"} onClick={() => go("shelves")}><span>Sources from Dhakira</span></button>
    <button aria-current={view === "projects"} onClick={() => go("projects")}><span>Projects in Obsidian</span></button>
    <button aria-current={view === "search"} onClick={() => go("search")}><span>Search</span></button>

    <h2>Notes in your vault</h2>
    {folders.map(([folder, group]) => <details key={folder} open><summary>{folder}</summary>
      {group.map(n => <button key={n.path} aria-current={current === n.path} onClick={() => openNote(n.path)}><span>{n.title}</span></button>)}</details>)}
    <button className="plain" onClick={newNote}>New note</button>
  </nav>;
}

function ItemView({ item, keep, openNote }: { item: Item; keep: (i: Item) => void; openNote: (path: string) => void }) {
  return <>
    <header>
      <h2>{item.title}</h2>
      <p className="meta">{[item.source_name, item.author, day(item.date)].filter(Boolean).join(" · ")}</p>
      <div className="row">
        {item.note ? <button onClick={() => openNote(item.note!)}>Open my note</button> : <button onClick={() => keep(item)}>Keep as note</button>}
        {item.url && <a href={item.url} target="_blank" rel="noreferrer">Original</a>}
      </div>
    </header>
    <Reader id={item.id} markdown={item.text || "*This source gives no text. Open the original.*"} />
  </>;
}
