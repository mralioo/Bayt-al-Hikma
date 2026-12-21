/** The files of a source that are not notes, shown as they are: pictures, PDF, sound, film, Word, Excel, tables and text.
 * And the pictures and documents a note embeds, ![[name]] as in Obsidian or ![alt](path), drawn under their line. */
import { type EditorState, type Extension, RangeSetBuilder, StateField } from "@codemirror/state";
import { Decoration, type DecorationSet, EditorView, WidgetType } from "@codemirror/view";
import { useEffect, useRef, useState } from "react";

export type Kind = "note" | "image" | "pdf" | "audio" | "video" | "word" | "sheet" | "table" | "slides" | "html" | "text" | "other";
export type ShelfFile = { path: string; title: string; kind: Kind; size: number; text_note: string | null };

const q = encodeURIComponent;
export const fileUrl = (source: string, path: string, download = false) =>
  `/api/shelves/${q(source)}/file?path=${q(path)}${download ? "&download=true" : ""}`;
export const size = (n: number) => n < 1024 ? `${n} B` : n < 1048576 ? `${Math.round(n / 1024)} KB` : `${(n / 1048576).toFixed(1)} MB`;
export const KIND_NAMES: Record<Kind, string> = {
  note: "note", image: "picture", pdf: "PDF", audio: "sound", video: "film", word: "Word", sheet: "Excel", table: "table",
  slides: "slides", html: "web page", text: "text", other: "file",
};
const TEXT_LIMIT = 2 * 1048576; // larger text is downloaded, not drawn

/** Which file of the source a note means. A wiki name is found anywhere; a path is read from the note's folder first. */
export function resolveFile(files: ShelfFile[], target: string, notePath: string, wiki: boolean): ShelfFile | undefined {
  let t = target.split("|")[0].split("#")[0].trim();
  try { t = decodeURIComponent(t); } catch { /* not encoded */ }
  t = t.replace(/^<|>$/g, "").replace(/^\.\//, "");
  if (!t) return undefined;
  const byPath = new Map(files.map(f => [f.path.toLowerCase(), f]));
  const parts = notePath.split("/").slice(0, -1);
  for (const p of t.split("/")) { if (p === "..") parts.pop(); else if (p !== ".") parts.push(p); }
  const name = t.toLowerCase();
  return (!wiki ? byPath.get(parts.join("/").toLowerCase()) : undefined) ?? byPath.get(name)
    ?? files.find(f => f.path.toLowerCase().endsWith(`/${name}`) || f.title.toLowerCase() === name);
}

// --- embeds in the editor ----------------------------------------------------------------------------------------

class Embed extends WidgetType {
  constructor(readonly url: string, readonly kind: Kind, readonly name: string, readonly width: number | null) { super(); }
  eq(o: Embed) { return o.url === this.url && o.width === this.width; }
  toDOM() {
    const box = document.createElement("div");
    box.className = `cm-embed cm-embed-${this.kind}`;
    if (this.kind === "image") {
      const img = document.createElement("img");
      img.src = this.url; img.alt = this.name; img.loading = "lazy";
      if (this.width) img.style.width = `${this.width}px`;
      box.append(img);
    } else if (this.kind === "pdf") {
      const frame = document.createElement("iframe");
      frame.src = this.url; frame.title = this.name;
      box.append(frame);
    } else if (this.kind === "audio" || this.kind === "video") {
      const media = document.createElement(this.kind);
      media.src = this.url; media.controls = true; media.preload = "metadata";
      box.append(media);
    } else {
      const a = document.createElement("a");
      a.href = this.url; a.target = "_blank"; a.rel = "noreferrer"; a.textContent = `${this.name} (${KIND_NAMES[this.kind]})`;
      box.append(a);
    }
    return box;
  }
  ignoreEvent() { return true; }
}

const EMBED = /!\[\[([^\]\n]+)\]\]|!\[[^\]\n]*\]\(([^)\s]+)(?:\s+"[^"]*")?\)/g;

/** Pictures and documents of the vault under the line that embeds them. Web addresses are left to the editor itself. */
export function embeds(find: (target: string, wiki: boolean) => { url: string; kind: Kind; name: string } | undefined): Extension {
  const build = (state: EditorState): DecorationSet => {
    const out = new RangeSetBuilder<Decoration>();
    let fenced = false;
    for (let i = 1; i <= state.doc.lines; i++) {
      const line = state.doc.line(i);
      if (/^\s*(```|~~~)/.test(line.text)) { fenced = !fenced; continue; }
      if (fenced || !line.text.includes("![")) continue;
      for (const m of line.text.matchAll(EMBED)) {
        const target = m[1] ?? m[2];
        if (!m[1] && /^[a-z][a-z0-9+.-]*:/i.test(target)) continue; // http:, data: and the like
        const file = find(target, !!m[1]);
        if (!file) continue;
        const width = Number(m[1]?.split("|")[1]) || null;
        out.add(line.to, line.to, Decoration.widget({ widget: new Embed(file.url, file.kind, file.name, width), block: true, side: 1 }));
      }
    }
    return out.finish();
  };
  return StateField.define<DecorationSet>({
    create: build,
    update: (deco, tr) => tr.docChanged ? build(tr.state) : deco,
    provide: f => EditorView.decorations.from(f),
  });
}

// --- one file, shown whole ---------------------------------------------------------------------------------------

export function FileView({ source, file, windowsFile, onOpenNote }: {
  source: string; file: ShelfFile; windowsFile?: string; onOpenNote: (path: string) => void;
}) {
  const url = fileUrl(source, file.path);
  return <>
    <header className="note-head">
      <h2>{file.title}</h2>
      <p className="meta">{source} · {file.path} · {KIND_NAMES[file.kind]}, {size(file.size)}{windowsFile ? ` · ${windowsFile}` : ""}</p>
      <div className="row">
        <a href={url} target="_blank" rel="noreferrer">Open alone</a>
        <a href={fileUrl(source, file.path, true)}>Download</a>
        {file.text_note && <button onClick={() => onOpenNote(file.text_note!)}>The text Dhakira read from it</button>}
      </div>
    </header>
    <div className="file-view"><Shown source={source} file={file} url={url} /></div>
  </>;
}

function Shown({ source, file, url }: { source: string; file: ShelfFile; url: string }) {
  switch (file.kind) {
    case "image": return <img className="file-image" src={url} alt={file.title} />;
    case "pdf": return <iframe className="file-frame" src={url} title={file.title} />;
    case "audio": return <audio controls src={url} />;
    case "video": return <video controls src={url} className="file-image" />;
    case "html": return <iframe className="file-frame" sandbox="" src={url} title={file.title} />;
    case "text": case "table": case "note": return <TextFile file={file} url={url} />;
    case "word": return <WordFile key={url} url={url} />;
    case "sheet": return <SheetFile key={url} url={url} />;
    default: return <p className="blank">{file.kind === "slides" ? "Slides are not drawn here yet." : "This kind of file is not shown here."}{" "}
      {file.text_note ? "Dhakira read its text: open it above." : `Download it, or open it in its own program from ${source}.`}</p>;
  }
}

function useLoaded<T>(url: string, read: (r: Response) => Promise<T>, limit?: number) {
  const [state, setState] = useState<{ data?: T; problem?: string }>({});
  useEffect(() => {
    let live = true;
    setState({});
    fetch(url).then(async r => {
      if (!r.ok) throw new Error(`The file could not be read (${r.status}).`);
      if (limit && Number(r.headers.get("content-length")) > limit) throw new Error("Too large to show here: download it.");
      return read(r);
    }).then(data => live && setState({ data }), e => live && setState({ problem: (e as Error).message }));
    return () => { live = false; };
  }, [url]);
  return state;
}

function TextFile({ file, url }: { file: ShelfFile; url: string }) {
  const { data, problem } = useLoaded(url, r => r.text(), TEXT_LIMIT);
  if (problem) return <p className="bad">{problem}</p>;
  if (data === undefined) return <p className="blank">Reading...</p>;
  if (file.kind === "table") return <Table rows={csv(data, file.path.toLowerCase().endsWith(".tsv") ? "\t" : ",")} />;
  return <pre className="file-text">{data}</pre>;
}

/** Rows of a CSV file; quoted fields may hold the separator, quotes and line breaks. */
export function csv(text: string, sep = ","): string[][] {
  const rows: string[][] = [];
  let row: string[] = [], cell = "", quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') { cell += '"'; i++; } else if (c === '"') quoted = false; else cell += c;
    } else if (c === '"' && cell === "") quoted = true;
    else if (c === sep) { row.push(cell); cell = ""; }
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(cell); rows.push(row); row = []; cell = "";
    } else cell += c;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  return rows;
}

function Table({ rows }: { rows: unknown[][] }) {
  const shown = rows.slice(0, 2000);
  const cell = (v: unknown) => v instanceof Date ? v.toLocaleDateString() : v == null ? "" : String(v);
  return <div className="file-table"><table>
    {shown.length > 0 && <thead><tr>{shown[0].map((v, i) => <th key={i}>{cell(v)}</th>)}</tr></thead>}
    <tbody>{shown.slice(1).map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j}>{cell(v)}</td>)}</tr>)}</tbody>
  </table>{rows.length > shown.length && <p className="hint">{rows.length - shown.length} more rows: download the file to see them.</p>}</div>;
}

function SheetFile({ url }: { url: string }) {
  const { data, problem } = useLoaded(url, async r => {
    const { default: read } = await import("read-excel-file/browser");
    return read(await r.blob());
  });
  const [at, setAt] = useState(0);
  if (problem) return <p className="bad">{problem}</p>;
  if (!data) return <p className="blank">Reading the workbook...</p>;
  return <>
    {data.length > 1 && <div className="row">{data.map((s, i) => <button key={s.sheet} aria-pressed={i === at} onClick={() => setAt(i)}>{s.sheet}</button>)}</div>}
    {data[at] && <Table rows={data[at].data} />}
  </>;
}

function WordFile({ url }: { url: string }) {
  const box = useRef<HTMLDivElement>(null), [problem, setProblem] = useState(""), [ready, setReady] = useState(false);
  useEffect(() => {
    let live = true;
    (async () => {
      const r = await fetch(url);
      if (!r.ok) throw new Error(`The file could not be read (${r.status}).`);
      const [{ renderAsync }, blob] = await Promise.all([import("docx-preview"), r.blob()]);
      if (!live || !box.current) return;
      await renderAsync(blob, box.current, undefined, { inWrapper: true, ignoreLastRenderedPageBreak: true, useBase64URL: true });
      // A document is shown, never run: only web and inner links stay clickable.
      box.current.querySelectorAll("a[href]").forEach(a => {
        if (!/^(https?:|mailto:|#)/i.test(a.getAttribute("href") ?? "")) a.removeAttribute("href");
        else if (!a.getAttribute("href")!.startsWith("#")) { a.setAttribute("target", "_blank"); a.setAttribute("rel", "noreferrer"); }
      });
      setReady(true);
    })().catch(e => live && setProblem((e as Error).message));
    return () => { live = false; };
  }, [url]);
  return <>{problem ? <p className="bad">{problem}</p> : !ready && <p className="blank">Reading the document...</p>}<div ref={box} className="file-word" /></>;
}
