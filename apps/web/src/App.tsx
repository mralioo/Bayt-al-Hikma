import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { call, day, itemPath, type Item, type Note, type NoteRef, type Status, type Verdict } from "./api";
import { NoteEditor, Reader } from "./Editor";

type Filter = { kind: "verdict"; value: Verdict | "unrated" | "all" } | { kind: "category" | "source" | "topic"; value: string };
type Open = { kind: "item"; item: Item } | { kind: "note"; note: Note; load: number } | { kind: "interests"; text: string } | null;

const VERDICTS: { value: Verdict; label: string; key: string }[] = [
  { value: "signal", label: "Signal", key: "1" }, { value: "maybe", label: "Maybe", key: "2" }, { value: "noise", label: "Noise", key: "3" },
];
const matches = (i: Item, f: Filter) =>
  f.kind === "category" ? i.category === f.value && i.verdict !== "noise"
  : f.kind === "source" ? i.source_id === f.value
  : f.kind === "topic" ? i.topics.includes(f.value)
  : f.value === "all" || (i.verdict ?? "unrated") === f.value;

export function App() {
  const [items, setItems] = useState<Item[] | null>(null);
  const [notes, setNotes] = useState<NoteRef[]>([]);
  const [status, setStatus] = useState<Status | null>(null);
  const [filter, setFilter] = useState<Filter>({ kind: "verdict", value: "signal" });
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<Open>(null);
  const [problem, setProblem] = useState("");
  const request = useRef(0), chosen = useRef(false);

  const attempt = useCallback(async (work: () => Promise<void>) => {
    try { setProblem(""); await work(); } catch (e) { setProblem((e as Error).message); }
  }, []);
  const refresh = useCallback(async () => {
    const [i, n, s] = await Promise.all([call<Item[]>("GET", "library"), call<NoteRef[]>("GET", "notes"), call<Status>("GET", "analysis")]);
    setItems(i); setNotes(n); setStatus(s);
    // Before anything is rated, "Signal" would be an empty first impression.
    if (!chosen.current && !i.some(x => x.verdict === "signal")) setFilter({ kind: "verdict", value: "all" });
    chosen.current ||= i.length > 0;
  }, []);
  useEffect(() => {
    attempt(refresh);
    const t = setInterval(() => { if (!document.hidden) attempt(refresh); }, 10_000);
    return () => clearInterval(t);
  }, []);

  /** Only the newest click may change what is open. */
  const show = useCallback((load: () => Promise<Open>) => {
    const mine = ++request.current;
    return attempt(async () => { const next = await load(); if (mine === request.current) setOpen(next); });
  }, []);
  const openItem = (i: Item) => show(async () => ({ kind: "item", item: await call<Item>("GET", itemPath(i)) }));
  const openNote = (path: string) => show(async () => ({ kind: "note", note: await call<Note>("GET", `note?path=${encodeURIComponent(path)}`), load: Date.now() }));
  const choose = (f: Filter) => { chosen.current = true; setFilter(f); };

  const judge = (i: Item, verdict: Verdict) => attempt(async () => {
    const item = await call<Item>("PUT", `${itemPath(i)}/verdict`, { verdict });
    setOpen(o => o?.kind === "item" && o.item.id === item.id ? { kind: "item", item } : o);
    await refresh();
  });
  const keep = (i: Item) => show(async () => {
    const note = await call<Note>("POST", `${itemPath(i)}/keep`);
    await refresh();
    return { kind: "note", note, load: Date.now() };
  });
  const newNote = () => {
    const title = prompt("Title of the new note")?.trim();
    if (title) show(async () => { const note = await call<Note>("POST", "notes", { title }); await refresh(); return { kind: "note", note, load: Date.now() }; });
  };

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (items ?? []).filter(i => matches(i, filter) && (!q || [i.title, i.summary, i.author, i.source_name, ...i.topics].join(" ").toLowerCase().includes(q)))
      .sort((a, b) => (b.score ?? -1) - (a.score ?? -1) || b.date.localeCompare(a.date));
  }, [items, filter, query]);
  const groups = useMemo(() => Object.entries(Object.groupBy(shown, i => i.category ?? "Not rated yet")) as [string, Item[]][], [shown]);
  const flat = groups.flatMap(([, g]) => g);

  // J and K move, 1 2 3 judge, S keeps. Not while typing.
  const keys = useRef((_: KeyboardEvent) => {});
  keys.current = e => {
    const t = e.target as HTMLElement;
    if (e.ctrlKey || e.metaKey || e.altKey || t.closest("input, textarea, select") || (t.isContentEditable && open?.kind !== "item")) return;
    const current = open?.kind === "item" ? open.item : null, at = flat.findIndex(i => i.id === current?.id);
    const next = e.key === "j" ? flat[at + 1] : e.key === "k" ? flat[at - 1] : undefined;
    const verdict = VERDICTS.find(v => v.key === e.key)?.value;
    if (next) { openItem(next); document.getElementById(next.id)?.scrollIntoView({ block: "nearest" }); }
    else if (current && verdict) judge(current, verdict);
    else if (current && e.key === "s") keep(current);
    else return;
    e.preventDefault();
  };
  useEffect(() => {
    const f = (e: KeyboardEvent) => keys.current(e);
    addEventListener("keydown", f);
    return () => removeEventListener("keydown", f);
  }, []);

  if (!items) return <p className="blank" role="status">{problem || "Opening the library..."}</p>;
  return <div className={open ? "app reading" : "app"}>
    <Sidebar {...{ items, notes, status, filter, choose, openNote, newNote }} current={open?.kind === "note" ? open.note.path : ""}
      openInterests={() => show(async () => ({ kind: "interests", text: (await call<{ text: string }>("GET", "interests")).text }))} />
    <section className="list" aria-label="Items">
      <input type="search" placeholder="Filter these items" aria-label="Filter these items" value={query} onChange={e => setQuery(e.target.value)} />
      {problem && <p className="bad" role="alert">{problem}</p>}
      {!items.length && <p className="blank">Nothing here yet. <a href="/sources">Add your first source</a>, such as a newsletter.</p>}
      {items.length > 0 && !shown.length && <p className="blank">No items match.</p>}
      {groups.map(([name, group]) => <div key={name}>
        <h2>{name} <span>{group.length}</span></h2>
        {group.map(i => <button key={i.id} id={i.id} className="card" aria-current={open?.kind === "item" && open.item.id === i.id} onClick={() => openItem(i)}>
          <Score item={i} />
          <span><strong>{i.title}</strong>{i.summary && <span className="summary">{i.summary}</span>}
            <small>{[i.source_name, day(i.date), i.note && "kept", i.private && "private"].filter(Boolean).join(" · ")}</small></span>
        </button>)}
      </div>)}
    </section>
    <main>
      {open && <button className="back" onClick={() => { request.current++; setOpen(null); }}>← Back to the list</button>}
      {!open && <div className="blank"><p>Choose something to read.</p><p><kbd>J</kbd> <kbd>K</kbd> next and previous · <kbd>1</kbd> <kbd>2</kbd> <kbd>3</kbd> signal, maybe, noise · <kbd>S</kbd> keep as note</p></div>}
      {open?.kind === "item" && <ItemView item={open.item} judge={judge} keep={keep} openNote={openNote} topic={t => choose({ kind: "topic", value: t })} />}
      {open?.kind === "note" && <NoteEditor key={open.note.path + open.load} note={open.note} notes={notes} onOpen={openNote} onReload={() => openNote(open.note.path)} />}
      {open?.kind === "interests" && <Interests text={open.text} />}
    </main>
  </div>;
}

function Score({ item }: { item: Item }) {
  return <span className={`score ${item.verdict ?? "unrated"}`} title={item.corrected ? "Your verdict" : undefined}>
    {item.score ?? "–"}{item.corrected && <i aria-label="your verdict">✓</i>}
  </span>;
}

function Sidebar({ items, notes, status, filter, choose, openNote, newNote, current, openInterests }: {
  items: Item[]; notes: NoteRef[]; status: Status | null; filter: Filter; choose: (f: Filter) => void;
  openNote: (path: string) => void; newNote: () => void; current: string; openInterests: () => void;
}) {
  const entry = (f: Filter, label: string, count: number | string, extra?: React.ReactNode) =>
    <button key={f.kind + f.value} aria-current={filter.kind === f.kind && filter.value === f.value} onClick={() => choose(f)}><span>{label}</span><small>{count}</small>{extra}</button>;
  const count = (f: Filter) => items.filter(i => matches(i, f)).length;
  const categories = [...new Set(items.filter(i => i.category && i.verdict !== "noise").map(i => i.category!))].sort();
  const sources = Object.values(Object.groupBy(items, i => i.source_id)) as Item[][];
  const folders = Object.entries(Object.groupBy(notes, n => n.folder)) as [string, NoteRef[]][];

  return <nav aria-label="Library">
    <h1>Bayt al-Hikma <span lang="ar" dir="rtl">بيت الحكمة</span></h1>
    {VERDICTS.map(v => entry({ kind: "verdict", value: v.value }, v.label, count({ kind: "verdict", value: v.value }), <i className={`dot ${v.value}`} />))}
    {entry({ kind: "verdict", value: "unrated" }, "Not rated", count({ kind: "verdict", value: "unrated" }), <i className="dot unrated" />)}
    {entry({ kind: "verdict", value: "all" }, "Everything", items.length, <i className="dot all" />)}

    {categories.length > 0 && <><h2>Categories, without noise</h2>{categories.map(c => entry({ kind: "category", value: c }, c, count({ kind: "category", value: c })))}</>}

    <h2>Sources, share of signal</h2>
    {sources.map(group => {
      const rated = group.filter(i => i.verdict), share = rated.length ? Math.round(100 * rated.filter(i => i.verdict === "signal").length / rated.length) : null;
      return entry({ kind: "source", value: group[0].source_id }, group[0].source_name, share === null ? "not rated" : `${share}% of ${rated.length}`,
        share !== null && <span className="share"><span style={{ width: `${share}%` }} /></span>);
    })}
    <a href="/sources">Manage sources</a>

    <h2>Notes in your vault</h2>
    {folders.map(([folder, group]) => <details key={folder} open><summary>{folder}</summary>
      {group.map(n => <button key={n.path} aria-current={current === n.path} onClick={() => openNote(n.path)}><span>{n.title}</span></button>)}</details>)}
    <button className="plain" onClick={newNote}>New note</button>

    <footer>
      <button className="plain" onClick={openInterests}>What counts as signal for you</button>
      {status && <p>{status.ready && <>Rated by {status.models.join(", ")}. {status.spent_usd.toFixed(2)} of {status.budget_usd.toFixed(2)} USD this month. </>}{status.message}</p>}
    </footer>
  </nav>;
}

function ItemView({ item, judge, keep, openNote, topic }: {
  item: Item; judge: (i: Item, v: Verdict) => void; keep: (i: Item) => void; openNote: (path: string) => void; topic: (t: string) => void;
}) {
  return <>
    <header>
      <h2>{item.title}</h2>
      <p className="meta">{[item.source_name, item.author, day(item.date), item.category].filter(Boolean).join(" · ")}</p>
      <div className="row">
        {VERDICTS.map(v => <button key={v.value} className={v.value} aria-pressed={item.verdict === v.value} onClick={() => judge(item, v.value)}>{v.label}</button>)}
        {item.note ? <button onClick={() => openNote(item.note!)}>Open my note</button> : <button onClick={() => keep(item)}>Keep as note</button>}
        {item.url && <a href={item.url} target="_blank" rel="noreferrer">Original</a>}
      </div>
      {(item.summary || item.why) && <aside className={item.verdict ?? "unrated"}>
        {item.summary && <p>{item.summary}</p>}
        <p><strong>{item.score !== null && `${item.score}/10. `}</strong>{item.why}</p>
        {item.topics.length > 0 && <p className="row">{item.topics.map(t => <button key={t} className="topic" onClick={() => topic(t)}>#{t}</button>)}</p>}
      </aside>}
    </header>
    <Reader id={item.id} markdown={item.text || "*This source gives no text. Open the original.*"} />
  </>;
}

function Interests({ text }: { text: string }) {
  const [value, setValue] = useState(text), [state, setState] = useState("");
  return <form className="interests" onSubmit={async e => {
    e.preventDefault();
    try { await call("PUT", "interests", { text: value }); setState("Saved. New items are rated with it."); } catch (error) { setState((error as Error).message); }
  }}>
    <h2>What counts as signal for you</h2>
    <p>The model reads this with every rating. Leave out confidential details: it goes to a cloud model. Your own verdicts teach it too, through the titles you judged.</p>
    <textarea aria-label="Your interests" value={value} onChange={e => { setValue(e.target.value); setState(""); }} maxLength={20000} />
    <div className="row"><button className="main">Save</button><span role="status">{state}</span></div>
  </form>;
}
