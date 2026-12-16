import { useEffect, useRef, useState } from "react";
import { call, day, host, type Card, type Found, type IndexStatus, type Picture, type Related } from "./api";

/** Where something comes from: its source, and a link to the original or to the copy here. */
export function Origin({ card }: { card: Card }) {
  return <small>{card.source_name}{card.date && ` · ${day(card.date)}`}{card.private && card.kind === "item" && " · private"} · {
    card.url ? <a href={card.url} target="_blank" rel="noreferrer">{host(card.url)} ↗</a> : <a href={card.link}>open here</a>}</small>;
}

export function SearchPane({ query, setQuery, index, current }: {
  query: string; setQuery: (q: string) => void; index: IndexStatus | null; current: string;
}) {
  const [found, setFound] = useState<Found | null>(null), [problem, setProblem] = useState(""), [busy, setBusy] = useState(false);
  const [like, setLike] = useState<{ of: Picture; pictures: Picture[] } | null>(null);
  const [retry, setRetry] = useState(0), [more, setMore] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { input.current?.focus(); }, []);

  useEffect(() => {
    setLike(null); setMore(false);
    const q = query.trim();
    if (!q) { setFound(null); setBusy(false); return; }
    let live = true, again = 0;
    setBusy(true);
    const wait = setTimeout(async () => {
      try {
        const f = await call<Found>("GET", `search?q=${encodeURIComponent(q)}`);
        if (!live) return;
        setFound(f); setProblem("");
        if (!f.meaning) again = window.setTimeout(() => setRetry(n => n + 1), 2500); // the model is loading
      } catch (e) { if (live) setProblem((e as Error).message); }
      if (live) setBusy(false);
    }, 250);
    return () => { live = false; clearTimeout(wait); clearTimeout(again); };
  }, [query, retry]);

  async function similar(p: Picture) {
    try { setLike({ of: p, pictures: await call<Picture[]>("GET", `images/${p.id}/similar`) }); } catch (e) { setProblem((e as Error).message); }
  }
  const all = like ? like.pictures : found?.images ?? [], pictures = like || more ? all : all.slice(0, 4);

  return <section className="list" aria-label="Search">
    <input ref={input} type="search" placeholder="Search by word or meaning, in any language" aria-label="Search everything" maxLength={500} value={query} onChange={e => setQuery(e.target.value)} />
    <p className="hint" role="status">{problem ? <span className="bad">{problem}</span>
      : index?.message ? <span className="bad">{index.message}</span>
      : found && !found.meaning ? "Words only for now. Search by meaning is loading; the first time, this downloads the models."
      : index && index.documents < index.total ? `${index.documents} of ${index.total} texts are searchable so far.`
      : index ? `${index.documents} texts and ${index.images} pictures, searched on this machine.` : ""}</p>
    {pictures.length > 0 && <>
      <h2>{like ? <>Pictures like this one <button className="small" onClick={() => setLike(null)}>Back</button></> : <>Pictures <span>{all.length}</span> {all.length > pictures.length && <button className="small" onClick={() => setMore(true)}>Show all</button>}</>}</h2>
      <div className="pictures">{pictures.map(p => <figure key={p.id}>
        <a href={p.from.link}><img src={p.thumbnail} alt={p.alt || `Picture from ${p.from.title}`} loading="lazy" /></a>
        <figcaption><a href={p.from.link}>{p.from.title}</a><Origin card={p.from} />
          <span className="row">{p.url && <a href={p.url} target="_blank" rel="noreferrer">Full size ↗</a>}<button className="small" onClick={() => similar(p)}>Similar</button></span></figcaption>
      </figure>)}</div>
    </>}
    {found && found.results.length > 0 && <h2>Texts <span>{found.results.length}</span></h2>}
    {found?.results.map(h => <article key={h.id} className="hit" aria-current={current === h.id}>
      <a href={h.link}><strong>{h.title}</strong></a>
      <p>{h.snippet}</p>
      <Origin card={h} />
    </article>)}
    {found && !busy && found.meaning && !found.results.length && !found.images.length && <p className="blank">Nothing close enough. Try other words.</p>}
  </section>;
}

export function RelatedPanel({ id, rated }: { id: string; rated: boolean }) {
  const [related, setRelated] = useState<Related | null>(null);
  useEffect(() => {
    let live = true;
    setRelated(null);
    call<Related>("GET", `related?id=${encodeURIComponent(id)}`).then(r => { if (live) setRelated(r); }, () => {});
    return () => { live = false; };
  }, [id]);
  if (!related || (!related.results.length && !related.guess)) return null;
  return <details className="related" open>
    <summary>Related ({related.results.length})</summary>
    {related.guess && !rated && <p>Going by {related.guess.based_on} similar items you judged, this looks like <strong>{related.guess.verdict}</strong>.</p>}
    <div>{related.results.map(r => <article key={r.id}>
      <a href={r.link}><strong>{r.title}</strong></a>
      <small>{r.same_story ? "Probably the same story" : `${Math.round(r.similarity * 100)}% similar`}</small>
      <Origin card={r} />
    </article>)}</div>
  </details>;
}
