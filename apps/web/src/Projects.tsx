/** Projects written in Obsidian on this node: make one, open it in Obsidian, sync it to the brain when it changed. */
import { useCallback, useEffect, useState } from "react";
import { call } from "./api";

type Changes = { new: number; changed: number; removed: number; words: string };
type Project = { name: string; here: boolean; copy: string | null; path?: string; windows_path?: string; changes?: Changes; synced?: boolean; last_sync?: number | null };
type List = { root: string; windows_root: string; node: string; brain: string | null; projects: Project[] };
type Synced = Project & { committed: string | null; sent: boolean; received: number; copied: number };
type Opened = { path: string; windows_path: string; obsidian: string | null };

const q = encodeURIComponent;
const ago = (t: number | null | undefined) => t ? new Date(t * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "never";
/** Obsidian opens a vault it knows by its id; a folder it does not know yet, by its path. */
const obsidianLink = (o: Opened) => o.obsidian ? `obsidian://open?vault=${q(o.obsidian)}` : `obsidian://open?path=${q(o.windows_path || o.path)}`;

export function Projects() {
  const [list, setList] = useState<List | null>(null), [problem, setProblem] = useState(""), [name, setName] = useState("");
  const [busy, setBusy] = useState(""), [said, setSaid] = useState<Record<string, string>>({}), [opened, setOpened] = useState<Opened | null>(null);
  const attempt = useCallback(async (work: () => Promise<void>, who = "") => {
    setBusy(who || "list"); setProblem("");
    try { await work(); } catch (e) { setProblem((e as Error).message); } finally { setBusy(""); }
  }, []);
  const load = useCallback(async () => setList(await call<List>("GET", "projects")), []);
  useEffect(() => { attempt(load); }, []);

  const open = (p: string) => attempt(async () => {
    const o = await call<Opened>("POST", `projects/${q(p)}/open`);
    setOpened(o);
    location.href = obsidianLink(o);
  }, p);
  const sync = (p: string) => attempt(async () => {
    const r = await call<Synced>("POST", `projects/${q(p)}/sync`);
    const words = !r.sent && !r.received && !r.committed ? "Already on the brain: nothing to copy."
      : [r.committed && `Kept: ${r.committed}.`, r.received && `${r.received} change${r.received > 1 ? "s" : ""} from another node taken in.`,
        r.sent && `Sent to the brain, ${r.copied} file${r.copied === 1 ? "" : "s"} updated in its copy.`].filter(Boolean).join(" ");
    setSaid(s => ({ ...s, [p]: words }));
    await load();
  }, p);
  const make = () => attempt(async () => {
    const made = await call<Project & Opened>("POST", "projects", { name });
    setName("");
    await load();
    setSaid(s => ({ ...s, [made.name]: "Made. Open it in Obsidian and write." }));
  }, "new");
  const bring = (p: string) => attempt(async () => { await call("POST", `projects/${q(p)}/bring`); await load(); setSaid(s => ({ ...s, [p]: "Brought here from the brain." })); }, p);

  if (!list) return <main className="projects"><p className="blank">{problem || "Reading the projects..."}</p></main>;
  const here = list.projects.filter(p => p.here), away = list.projects.filter(p => !p.here);
  return <main className="projects">
    <header className="projects-head">
      <h2>Projects in Obsidian</h2>
      <p className="meta">On <strong>{list.node}</strong>, in <code>{list.windows_root}</code>. Write in Obsidian; sync sends what changed to the brain{list.brain
        ? <>, into <code>{list.brain}/vaults/</code>, where Dhakira can index it.</> : <>. <span className="bad">The brain is not plugged in here: projects can be made and written, and synced once it is back.</span></>}</p>
      <form className="row" onSubmit={e => { e.preventDefault(); if (name.trim()) make(); }}>
        <input aria-label="Name of a new project" placeholder="Name of a new project" value={name} maxLength={60} onChange={e => setName(e.target.value)} />
        <button className="main" disabled={!name.trim() || busy === "new"}>New project</button>
      </form>
      {problem && <p className="bad" role="alert">{problem}</p>}
    </header>

    {!here.length && <p className="blank">No project on this node yet. Make one: it becomes a folder Obsidian opens as a vault.</p>}
    <div className="cards">
      {here.map(p => <article key={p.name} className="project">
        <div className="row top">
          <strong>{p.name}</strong>
          <span className={`state ${p.synced ? "ok" : "due"}`}>{p.synced ? "on the brain" : p.changes?.words === "nothing changed" ? "not sent yet" : p.changes?.words}</span>
        </div>
        <p className="meta"><code>{p.windows_path}</code></p>
        <p className="meta">Last sync {ago(p.last_sync)}{p.copy && <> · copy in <code>{p.copy}</code></>}</p>
        <div className="row">
          <button className="main" disabled={busy === p.name} onClick={() => open(p.name)}>Open in Obsidian</button>
          <button disabled={busy === p.name || !list.brain || p.synced} onClick={() => sync(p.name)} title={list.brain ? undefined : "The brain is not plugged in"}>
            {busy === p.name ? "Syncing..." : "Sync to the brain"}</button>
        </div>
        {said[p.name] && <p className="hint" role="status">{said[p.name]}</p>}
      </article>)}
    </div>

    {away.length > 0 && <>
      <h3>On the brain, not on this node</h3>
      <div className="cards">{away.map(p => <article key={p.name} className="project">
        <div className="row top"><strong>{p.name}</strong><span className="state">from another node</span></div>
        <div className="row"><button disabled={busy === p.name} onClick={() => bring(p.name)}>Bring it here</button></div>
        {said[p.name] && <p className="hint">{said[p.name]}</p>}
      </article>)}</div>
    </>}

    {opened && <p className="hint opened">Obsidian should open <code>{opened.windows_path}</code>. If it says the vault is not found, Obsidian was already running:
      close and open Obsidian once, or choose <em>Open folder as vault</em> and paste that path. <button className="small" onClick={() => navigator.clipboard?.writeText(opened.windows_path)}>Copy the path</button></p>}
    <p className="hint">Git keeps each project: a file is stored once however often it is synced, the folders stay as they are, and a sync
      with nothing new writes nothing. Each node sends to the same project on the brain; when two nodes change the same lines, the sync stops and nothing is lost.</p>
  </main>;
}
