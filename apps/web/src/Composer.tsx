/** The editor: write a new note, make a text file, or bring pictures and documents into a source Dhakira knows. */
import { AtomicCodeMirrorEditor, wikiLinks } from "@atomic-editor/editor";
import type { EditorView } from "@codemirror/view";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { call } from "./api";
import { bringIn, q, type Shelf, ShelfEditor, type ShelfNote, type ShelfNoteRef, TagInput } from "./Shelves";
import { grab, Toolbar } from "./Toolbar";
import { embeds, FileView, fileUrl, resolveFile, type ShelfFile, size } from "./Viewer";

type What = "note" | "text" | "bring";
type Made = { kind: "note"; note: ShelfNote; load: number } | { kind: "file"; file: ShelfFile } | null;
const ENDINGS = [".txt", ".csv", ".json", ".yaml", ".toml", ".py", ".js", ".ts", ".sh", ".sql", ".html", ".css", ".tex"];
const DRAFT = "hikma.editor.draft"; // a note not created yet stays in this browser, not lost by a reload

type Draft = { source: string; folder: string; title: string; tags: string[]; body: string };
const readDraft = (): Partial<Draft> => { try { return JSON.parse(localStorage.getItem(DRAFT) ?? "{}"); } catch { return {}; } };

export function Composer() {
  const [shelves, setShelves] = useState<Shelf[] | null>(null), [problem, setProblem] = useState("");
  const [notes, setNotes] = useState<ShelfNoteRef[]>([]), [files, setFiles] = useState<ShelfFile[]>([]);
  const start = useMemo(readDraft, []);
  const [what, setWhat] = useState<What>("note"), [source, setSource] = useState(start.source ?? "");
  const [folder, setFolder] = useState(start.folder ?? "Inbox"), [title, setTitle] = useState(start.title ?? "");
  const [tags, setTags] = useState<string[]>(start.tags ?? []), [body, setBody] = useState(start.body ?? ""), [draftKey, setDraftKey] = useState(0);
  const [ending, setEnding] = useState(".txt"), [text, setText] = useState(""), [brought, setBrought] = useState<ShelfFile[]>([]);
  const [made, setMade] = useState<Made>(null), [busy, setBusy] = useState(false);
  const opening = useMemo(() => body, [draftKey]); // the editor is given its text once; it reports each change
  const view = useRef<EditorView | null>(null), known = useRef({ files, notes, source });
  known.current = { files, notes, source };

  const attempt = useCallback(async (work: () => Promise<void>) => { try { setProblem(""); await work(); } catch (e) { setProblem((e as Error).message); } }, []);
  const loadShelves = useCallback(async () => {
    const all = await call<Shelf[]>("GET", "shelves");
    setShelves(all);
    setSource(s => all.some(x => x.name === s && x.mounted && x.there) ? s : all.find(x => x.mounted && x.there)?.name ?? "");
  }, []);
  const loadSource = useCallback(async () => {
    if (!source) { setNotes([]); setFiles([]); return; }
    const [n, f] = await Promise.all([call<ShelfNoteRef[]>("GET", `shelves/${q(source)}/notes`), call<ShelfFile[]>("GET", `shelves/${q(source)}/files`)]);
    setNotes(n); setFiles(f);
  }, [source]);
  useEffect(() => { attempt(loadShelves); }, []);
  useEffect(() => { attempt(loadSource); }, [source]);
  useEffect(() => { localStorage.setItem(DRAFT, JSON.stringify({ source, folder, title, tags, body })); }, [source, folder, title, tags, body]);

  const folders = useMemo(() => [...new Set([...notes.map(n => n.path), ...files.map(f => f.path)]
    .filter(p => p.includes("/")).map(p => p.slice(0, p.lastIndexOf("/"))))].sort(), [notes, files]);
  const extensions = useMemo(() => [grab(view), embeds((target, wiki) => {
    const f = resolveFile(known.current.files, target, `${folder}/draft.md`, wiki);
    return f && { url: fileUrl(known.current.source, f.path), kind: f.kind, name: f.title };
  }), wikiLinks({
    suggest: async t => known.current.notes.filter(n => n.title.toLowerCase().includes(t.toLowerCase())).slice(0, 12).map(n => ({ target: n.title, label: n.title })),
    resolve: async t => known.current.notes.some(n => n.title.toLowerCase() === t.split(/[#|]/)[0].trim().toLowerCase())
      ? { target: t, label: t, status: "resolved" } : { target: t, label: t, status: "missing" },
    serializeSuggestion: s => `[[${s.target}]]`,
  })], [folder]);

  const mounted = (shelves ?? []).filter(s => s.mounted && s.there);
  const mount = (s: Shelf) => attempt(async () => { await call("PUT", `shelves/${q(s.name)}/mount`, { on: true }); await loadShelves(); });
  const createNote = () => attempt(async () => {
    setBusy(true);
    try {
      const note = await call<ShelfNote>("POST", `shelves/${q(source)}/notes`, { title, body, tags, folder });
      setMade({ kind: "note", note, load: Date.now() });
      setTitle(""); setBody(""); setTags([]); setDraftKey(k => k + 1);
      await loadSource();
    } finally { setBusy(false); }
  });
  const createText = () => attempt(async () => {
    setBusy(true);
    try {
      const name = title.trim().replace(/[^\w .()+,-]/g, "-") + (title.trim().toLowerCase().endsWith(ending) ? "" : ending);
      const file = await bringIn(source, folder, new File([text], name, { type: "text/plain" }));
      setMade({ kind: "file", file }); setTitle(""); setText("");
      await loadSource();
    } finally { setBusy(false); }
  });
  const bring = (list: FileList | File[]) => attempt(async () => {
    setBusy(true);
    try {
      const done: ShelfFile[] = [];
      for (const f of Array.from(list)) done.push(await bringIn(source, folder, f));
      setBrought(b => [...done, ...b]);
      await loadSource();
    } finally { setBusy(false); }
  });

  if (!shelves) return <main className="composer"><p className="blank">{problem || "Asking Dhakira for its sources..."}</p></main>;
  if (made) return <main className="composer">
    <div className="row made"><span>{made.kind === "note" ? "Created. It saves by itself as you write." : "Created."}</span>
      <button className="main" onClick={() => setMade(null)}>Write another</button></div>
    {made.kind === "note"
      ? <ShelfEditor key={made.note.path + made.load} note={made.note} all={notes.map(n => ({ ...n, source }))} files={files}
          onOpen={(s, path) => attempt(async () => setMade({ kind: "note", note: await call<ShelfNote>("GET", `shelves/${q(s)}/note?path=${q(path)}`), load: Date.now() }))}
          onReload={() => attempt(async () => setMade({ kind: "note", note: await call<ShelfNote>("GET", `shelves/${q(source)}/note?path=${q(made.note.path)}`), load: Date.now() }))}
          onSaved={() => attempt(loadSource)} />
      : <FileView source={source} file={made.file} onOpenNote={() => {}} />}
  </main>;

  return <main className="composer">
    <header className="composer-head">
      <div className="row">
        <h2>Editor</h2>
        <span className="modes" role="group" aria-label="What to make">
          {(["note", "text", "bring"] as const).map(w => <button key={w} aria-pressed={what === w} onClick={() => setWhat(w)}>
            {{ note: "Note", text: "Text file", bring: "Bring in files" }[w]}</button>)}
        </span>
      </div>
      {!mounted.length ? <div className="blank">
        <p>Choose the source to write into: mount one first.</p>
        {shelves.filter(s => s.there).map(s => <button key={s.name} className="main" onClick={() => mount(s)}>Mount {s.name}</button>)}
        {!shelves.length && <p>Dhakira knows no source yet.</p>}
      </div> : <div className="row fields">
        <label>Source <select value={source} onChange={e => setSource(e.target.value)}>{mounted.map(s => <option key={s.name}>{s.name}</option>)}</select></label>
        <label>Folder <input list="composer-folders" value={folder} maxLength={200} onChange={e => setFolder(e.target.value)} /></label>
        <datalist id="composer-folders">{["Inbox", ...folders].map(f => <option key={f} value={f} />)}</datalist>
        {what !== "bring" && <label className="grow">{what === "note" ? "Title" : "File name"}
          <input value={title} maxLength={120} placeholder={what === "note" ? "What the note is about" : "name, the ending is added"} onChange={e => setTitle(e.target.value)} /></label>}
        {what === "text" && <label>Ending <select value={ending} onChange={e => setEnding(e.target.value)}>{ENDINGS.map(x => <option key={x}>{x}</option>)}</select></label>}
      </div>}
      {problem && <p className="bad" role="alert">{problem}</p>}
    </header>

    {mounted.length > 0 && what === "note" && <>
      <TagInput tags={tags} setTags={setTags} />
      <Toolbar view={view} pictures={files.filter(f => f.kind !== "other").map(f => ({ name: f.title }))}
        bringIn={async f => { try { const m = await bringIn(source, folder, f); await loadSource(); return m.title; } catch (e) { setProblem((e as Error).message); return null; } }} />
      <div className="page composer-page"><AtomicCodeMirrorEditor key={draftKey} documentId={`draft-${draftKey}`} markdownSource={opening}
        onMarkdownChange={setBody} extensions={extensions} /></div>
      <footer className="row composer-foot">
        <button className="main" disabled={busy || !title.trim() || !source} onClick={createNote}>Create the note in {source}/{folder}</button>
        <span className="hint">It goes in raw (<code>status: raw</code>, version 1); Dhakira indexes it on its next run. The draft is kept in this browser until then.</span>
      </footer>
    </>}

    {mounted.length > 0 && what === "text" && <>
      <textarea className="raw composer-text" aria-label="The text of the file" spellCheck={false} value={text} onChange={e => setText(e.target.value)}
        placeholder="Plain text: a list, a table as CSV, a script, data as JSON" />
      <footer className="row composer-foot">
        <button className="main" disabled={busy || !title.trim() || !source} onClick={createText}>Create {title.trim() || "the file"}{title.trim().toLowerCase().endsWith(ending) ? "" : ending}</button>
      </footer>
    </>}

    {mounted.length > 0 && what === "bring" && <div className="drop" onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); bring(e.dataTransfer.files); }}>
      <p>Drop pictures, PDFs or any files here, or <label className="button main">choose them<input type="file" multiple hidden onChange={e => e.target.files && bring(e.target.files)} /></label></p>
      <p className="hint">They are written as they are into {source}/{folder}, at most 50 MB each; a file never replaces another of the same name. Embed one in a note with <code>![[name]]</code>.</p>
      {busy && <p className="blank">Bringing them in...</p>}
      {brought.map(f => <button key={f.path} className="note-ref" onClick={() => setMade({ kind: "file", file: f })}><span>{f.title}</span><small>{f.path} · {size(f.size)}</small></button>)}
    </div>}
  </main>;
}
