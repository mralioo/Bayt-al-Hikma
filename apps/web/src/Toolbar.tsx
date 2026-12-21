/** A formatting bar over the editor. It writes Markdown as Obsidian writes it, into the text, and changes nothing else. */
import { EditorSelection, type Extension } from "@codemirror/state";
import { EditorView, ViewPlugin } from "@codemirror/view";
import { type MutableRefObject, useState } from "react";

/** Keeps the editor's view in a ref, so buttons outside it can write into it. */
export const grab = (ref: MutableRefObject<EditorView | null>): Extension =>
  ViewPlugin.define(view => { ref.current = view; return { destroy: () => { if (ref.current === view) ref.current = null; } }; });

/** Put `before` and `after` around each selection, or take them away when they are there; with no selection, the cursor goes between. */
function wrap(view: EditorView, before: string, after = before) {
  view.dispatch(view.state.changeByRange(r => {
    const text = view.state.sliceDoc(r.from, r.to);
    const outside = view.state.sliceDoc(r.from - before.length, r.to + after.length);
    if (r.empty || !text) return { changes: { from: r.from, insert: before + after }, range: EditorSelection.cursor(r.from + before.length) };
    if (outside.startsWith(before) && outside.endsWith(after) && outside.length >= before.length + after.length + text.length)
      return { changes: [{ from: r.from - before.length, to: r.from }, { from: r.to, to: r.to + after.length }],
        range: EditorSelection.range(r.from - before.length, r.to - before.length) };
    return { changes: [{ from: r.from, insert: before }, { from: r.to, insert: after }], range: EditorSelection.range(r.from + before.length, r.to + before.length) };
  }));
  view.focus();
}

/** Give every line of the selection a mark at its start, such as "## " or "- [ ] "; the same mark again takes it away. */
function lines(view: EditorView, mark: string, family: RegExp) {
  const { state } = view, changes: { from: number; to?: number; insert?: string }[] = [];
  const first = state.doc.lineAt(state.selection.main.from).number, last = state.doc.lineAt(state.selection.main.to).number;
  const all = Array.from({ length: last - first + 1 }, (_, i) => state.doc.line(first + i));
  const has = all.every(l => l.text.startsWith(mark));
  for (const l of all) {
    const old = l.text.match(family)?.[0] ?? "";
    changes.push({ from: l.from, to: l.from + old.length, insert: has ? "" : mark });
  }
  const set = state.changes(changes);
  view.dispatch({ changes: set, selection: state.selection.map(set, 1) }); // the cursor goes after a mark put where it stood
  view.focus();
}

/** A block of its own, on a new line after the cursor's line. */
function block(view: EditorView, text: string, cursorAt = text.length) {
  const line = view.state.doc.lineAt(view.state.selection.main.head);
  const lead = line.text.trim() ? "\n\n" : line.from === 0 ? "" : "\n";
  view.dispatch({ changes: { from: line.to, insert: lead + text }, selection: { anchor: line.to + lead.length + cursorAt } });
  view.focus();
}

const HEADING = /^#{1,6}\s+/, LIST = /^(\s*)([-*+]|\d+\.)\s+(\[[ xX]\]\s+)?/, QUOTE = /^>\s?/;

export type Picture = { name: string };

export function Toolbar({ view, pictures, bringIn }: {
  view: MutableRefObject<EditorView | null>; pictures: Picture[]; bringIn?: (file: File) => Promise<string | null>;
}) {
  const [picking, setPicking] = useState(false), [find, setFind] = useState("");
  const on = (act: (v: EditorView) => void) => () => { if (view.current) act(view.current); };
  const embed = (name: string) => { if (view.current) { const v = view.current; v.dispatch(v.state.replaceSelection(`![[${name}]]`)); v.focus(); } setPicking(false); };
  const groups: [string, string, () => void][][] = [
    [["H1", "Heading 1", on(v => lines(v, "# ", HEADING))], ["H2", "Heading 2", on(v => lines(v, "## ", HEADING))], ["H3", "Heading 3", on(v => lines(v, "### ", HEADING))]],
    [["B", "Bold", on(v => wrap(v, "**"))], ["I", "Italic", on(v => wrap(v, "*"))], ["S", "Strikethrough", on(v => wrap(v, "~~"))],
      ["H", "Highlight", on(v => wrap(v, "=="))], ["</>", "Code", on(v => wrap(v, "`"))]],
    [["•", "List", on(v => lines(v, "- ", LIST))], ["1.", "Numbered list", on(v => lines(v, "1. ", LIST))], ["☐", "Task", on(v => lines(v, "- [ ] ", LIST))],
      ["❝", "Quote", on(v => lines(v, "> ", QUOTE))]],
    [["[[ ]]", "Link to a note", on(v => wrap(v, "[[", "]]"))], ["↗", "Web link", on(v => wrap(v, "[", "](https://)"))],
      ["ℹ", "Callout", on(v => block(v, "> [!note] Title\n> ", 19))], ["▦", "Table", on(v => block(v, "| Column | Column |\n| --- | --- |\n|  |  |\n", 2))],
      ["{ }", "Code block", on(v => block(v, "```\n\n```\n", 4))], ["∑", "Math", on(v => wrap(v, "$"))], ["—", "Line", on(v => block(v, "---\n"))]],
  ];
  const shown = pictures.filter(p => p.name.toLowerCase().includes(find.toLowerCase())).slice(0, 60);
  return <div className="toolbar" role="toolbar" aria-label="Format">
    {groups.map((g, i) => <span key={i} className="group">{g.map(([label, name, act]) =>
      <button key={name} type="button" title={name} aria-label={name} onMouseDown={e => e.preventDefault()} onClick={act}>{label}</button>)}</span>)}
    <span className="group">
      <button type="button" title="Picture or document" aria-label="Picture or document" aria-expanded={picking} onClick={() => setPicking(p => !p)}>Picture</button>
    </span>
    {picking && <div className="picker">
      <div className="row">
        <input type="search" autoFocus placeholder="Find a picture or document of this source" value={find} onChange={e => setFind(e.target.value)} />
        {bringIn && <label className="button">Bring one in<input type="file" hidden onChange={async e => {
          const f = e.target.files?.[0];
          if (f) { const name = await bringIn(f); if (name) embed(name); }
        }} /></label>}
      </div>
      {shown.map(p => <button key={p.name} type="button" className="note-ref" onClick={() => embed(p.name)}><span>{p.name}</span></button>)}
      {!shown.length && <p className="hint">None found.</p>}
    </div>}
  </div>;
}
