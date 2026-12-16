export type Verdict = "signal" | "maybe" | "noise";
export type Item = {
  id: string; source_id: string; source_name: string; private: boolean; title: string; author: string; url: string; date: string;
  score: number | null; verdict: Verdict | null; corrected: boolean; category: string | null; topics: string[];
  summary: string | null; why: string | null; note: string | null; text?: string;
};
export type NoteRef = { path: string; title: string; folder: string };
export type Note = { path: string; title: string; body: string; version: string };
export type Status = { ready: boolean; models: string[]; spent_usd: number; budget_usd: number; message: string };

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

export async function call<T = void>(method: string, path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`/api/${path}`, {
      method,
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Bayt al-Hikma is not answering. Its service may be stopped.", 0);
  }
  const text = await r.text();
  if (r.ok) return (text ? JSON.parse(text) : undefined) as T;
  let detail: unknown;
  try { detail = JSON.parse(text).detail; } catch { /* not JSON */ }
  throw new ApiError(typeof detail === "string" ? detail : `Error ${r.status}`, r.status);
}

export const itemPath = (i: { id: string }) => `library/${encodeURIComponent(i.id)}`;
export const day = (t: string) => new Date(t).toLocaleDateString([], { day: "numeric", month: "short" });

/** An item or note, always with its source. `link` opens it here, `url` is the original. */
export type Card = {
  id: string; kind: "item" | "note"; title: string; source_name: string; link: string; url: string; date: string | null;
  private: boolean; verdict: Verdict | null; score: number | null;
};
export type Hit = Card & { snippet: string; found_by: ("words" | "meaning")[] };
export type Picture = { id: string; alt: string; thumbnail: string; url: string; from: Card };
export type Found = { results: Hit[]; images: Picture[]; meaning: boolean };
export type Related = { results: (Card & { similarity: number; same_story: boolean })[]; guess: { verdict: Verdict; based_on: number } | null };
export type GraphNode = Partial<Omit<Card, "id" | "kind" | "url">> & { id: string; kind: "item" | "note" | "source" | "topic" | "name" | "page"; label: string; type?: string; url: string; degree: number };
export type GraphEdge = { from: string; to: string; kind: string; label: string; evidence: string[] };
export type Graph = { nodes: GraphNode[]; edges: GraphEdge[] };
export type IndexStatus = { documents: number; total: number; images: number; images_waiting: number; message: string };

export const host = (url: string) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; } };
