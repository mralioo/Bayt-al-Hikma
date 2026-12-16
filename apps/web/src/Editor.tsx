import { AtomicCodeMirrorEditor, wikiLinks } from "@atomic-editor/editor";
import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError, call, type Note, type NoteRef } from "./api";

const openLink = (url: string) => { if (/^https?:\/\//i.test(url)) window.open(url, "_blank", "noopener,noreferrer"); };

/** A document you can only read. */
export function Reader({ id, markdown }: { id: string; markdown: string }) {
  return <div className="page"><AtomicCodeMirrorEditor key={id} documentId={id} markdownSource={markdown} readOnly blurEditorOnMount onLinkClick={openLink} /></div>;
}

/** A note from the vault. Saves by itself, and stops if the file was changed elsewhere. */
export function NoteEditor({ note, notes, onOpen, onReload }: {
  note: Note; notes: NoteRef[]; onOpen: (path: string) => void; onReload: () => void;
}) {
  const [state, setState] = useState<{ text: string; bad?: boolean; conflict?: boolean }>({ text: "Saved" });
  const save = useRef({ version: note.version, saved: note.body, next: note.body, timer: 0, busy: false, stopped: false });
  const known = useRef({ notes, onOpen });
  known.current = { notes, onOpen };

  async function write() {
    const s = save.current;
    clearTimeout(s.timer);
    if (s.busy || s.stopped || s.next === s.saved) return; // a running save looks again when it ends
    s.busy = true;
    const body = s.next;
    try {
      s.version = (await call<Note>("PUT", "note", { path: note.path, body, version: s.version })).version;
      s.saved = body;
      setState({ text: "Saved" });
    } catch (e) {
      s.stopped = e instanceof ApiError && e.status === 409;
      setState({ text: (e as Error).message, bad: true, conflict: s.stopped });
      s.busy = false;
      return;
    }
    s.busy = false;
    if (s.next !== s.saved) write();
  }
  function changed(body: string) {
    const s = save.current;
    s.next = body;
    if (s.stopped || body === s.saved) return;
    setState({ text: "Saving..." });
    clearTimeout(s.timer);
    s.timer = window.setTimeout(write, 700);
  }
  useEffect(() => {
    const leave = (e: BeforeUnloadEvent) => { if (save.current.next !== save.current.saved) { write(); e.preventDefault(); } };
    addEventListener("beforeunload", leave);
    return () => { removeEventListener("beforeunload", leave); write(); };
  }, []);

  // [[links]] find notes by title, as in Obsidian.
  const extensions = useMemo(() => {
    const find = (target: string) => {
      const name = target.split("#")[0].trim().toLowerCase();
      return known.current.notes.find(n => n.title.toLowerCase() === name || n.path.toLowerCase() === `${name}.md`);
    };
    return [wikiLinks({
      suggest: async q => known.current.notes.filter(n => n.title.toLowerCase().includes(q.toLowerCase())).slice(0, 12).map(n => ({ target: n.title, label: n.title })),
      resolve: async t => { const n = find(t); return n ? { target: t, label: n.title, status: "resolved" } : { target: t, label: t, status: "missing" }; },
      serializeSuggestion: s => `[[${s.target}]]`,
      onOpen: t => { const n = find(t); if (n) known.current.onOpen(n.path); },
    })];
  }, []);

  return <>
    <p className={state.bad ? "save bad" : "save"} role="status">{note.path} · {state.text} {state.conflict && <button onClick={onReload}>Reload, losing my last changes</button>}</p>
    <div className="page"><AtomicCodeMirrorEditor documentId={note.path} markdownSource={note.body} onMarkdownChange={changed} onLinkClick={openLink} extensions={extensions} /></div>
  </>;
}
