"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { usd, when } from "@/lib/format";
import { Button, Card, cn, inputClass, PageTitle, Problem, Quiet } from "@/components/ui";

type Summary = { id: number; started: number; source: string; questions: number; cost: number; first?: string };
type Conversation = {
  id: number; started: number; source: string; model: string; voice: string; cost: number; summary: string | null;
  lines: { at: number; who: string; text: string; sources: { title: string; url: string }[] }[];
};
const WHO: Record<string, string> = { you: "You", rabbit: "Rabbit", search: "Looked up" };

export default function HistoryPage() {
  const [query, setQuery] = useState("");
  const [all, setAll] = useState(false);
  const [rows, setRows] = useState<Summary[] | null>(null);
  const [more, setMore] = useState(false);
  const [chosen, setChosen] = useState<Conversation | null>(null);
  const [note, setNote] = useState("Choose a conversation.");
  const [problem, setProblem] = useState("");

  const load = useCallback(async (q: string, before?: number, everything = false) => {
    const params = new URLSearchParams({ q });
    if (everything) params.set("all", "1");
    if (before) params.set("before", String(before));
    const r = await fetch(`/api/history?${params}`);
    if (!r.ok) return setProblem("Couldn't load the history.");
    const found: Summary[] = await r.json();
    setRows((old) => (before ? [...(old ?? []), ...found] : found));
    setMore(found.length >= 50);
  }, []);

  useEffect(() => { load(""); }, [load]);

  async function show(id: number) {
    const r = await fetch(`/api/history/${id}`);
    if (!r.ok) return setProblem("That conversation is gone.");
    setChosen(await r.json());
  }

  async function deleteAll() {
    if (!confirm("Delete ALL conversations? The usage figures stay.")) return;
    const r = await fetch("/api/history?sure=yes", { method: "DELETE" });
    if (!r.ok) return setProblem("Couldn't delete.");
    setChosen(null);
    setNote("All conversations deleted.");
    load(query, undefined, all);
  }

  return (
    <>
      <PageTitle>History</PageTitle>
      <Quiet>Every conversation, as text. Kept on the brain&apos;s computer only, for the number of days set on the settings page.</Quiet>
      <form role="search" className="my-4 flex flex-wrap items-end gap-2"
        onSubmit={(e) => { e.preventDefault(); load(query.trim(), undefined, all); }}>
        <label className="grid min-w-40 flex-1 gap-1">Search what was said
          <input type="search" className={inputClass} value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
        <Button type="submit">Search</Button>
        <Button plain onClick={deleteAll}>Delete all conversations</Button>
        <label className="flex w-full items-center gap-2 text-sm text-muted-foreground">
          <input type="checkbox" className="size-4 accent-primary" checked={all}
            onChange={(e) => { setAll(e.target.checked); load(query.trim(), undefined, e.target.checked); }} />
          Also show tries where nothing you said came through (handy when the microphone acts up)
        </label>
      </form>
      <Problem text={problem} />
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(260px,380px)_minmax(0,1fr)]">
        <section aria-label="Conversations">
          <ul className="m-0 grid list-none gap-1.5 p-0">
            {rows?.length === 0 && <li className="text-sm text-muted-foreground">{query ? "Nothing found." : "No conversations yet."}</li>}
            {rows?.map((c) => (
              <li key={c.id}>
                <button type="button" aria-pressed={chosen?.id === c.id} onClick={() => show(c.id)}
                  className={cn("w-full rounded-lg border bg-card px-4 py-2 text-left",
                    chosen?.id === c.id && "border-primary outline-2 outline-primary")}>
                  {when(c.started)} · {c.source === "rabbit" ? "rabbit" : "browser"}
                  <small className="block text-muted-foreground">
                    {c.questions} question{c.questions === 1 ? "" : "s"} · {usd(c.cost, true)}{c.first ? ` · ${c.first.slice(0, 70)}` : ""}
                  </small>
                </button>
              </li>
            ))}
          </ul>
          {more && rows && <Button plain className="mt-2" onClick={() => load(query.trim(), rows[rows.length - 1].started, all)}>Show older</Button>}
        </section>
        <Card aria-live="polite" className="my-0">
          {chosen ? (
            <Detail key={chosen.id} c={chosen} onDeleted={() => { setChosen(null); setNote("Deleted."); load(query, undefined, all); }} />
          ) : (
            <Quiet>{note}</Quiet>
          )}
        </Card>
      </div>
    </>
  );
}

function Detail({ c, onDeleted }: { c: Conversation; onDeleted: () => void }) {
  const text = useRef<string | null>(null);
  const [copied, setCopied] = useState("");
  const [fallback, setFallback] = useState<string | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);

  // Fetched now, so the click can copy straight away: Safari only allows copying right after a click.
  useEffect(() => {
    fetch(`/api/history/${c.id}/text`).then((t) => (t.ok ? t.text() : null)).then((t) => { text.current = t; }).catch(() => {});
  }, [c.id]);

  useEffect(() => { if (fallback !== null) { box.current?.focus(); box.current?.select(); } }, [fallback]);

  // The page is plain http on the home network, where browsers refuse navigator.clipboard, so this uses the
  // older copy command, and shows the text to select by hand if that fails too.
  async function copy() {
    const t = text.current;
    if (t === null) return setCopied("Still loading the text, try again in a moment.");
    const done = () => { setCopied("Copied, with its log lines. Paste it to Claude."); setTimeout(() => setCopied(""), 5000); };
    if (navigator.clipboard && window.isSecureContext) {
      try { await navigator.clipboard.writeText(t); return done(); } catch { /* try the older way */ }
    }
    const area = Object.assign(document.createElement("textarea"), { value: t, readOnly: true });
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.append(area);
    area.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { /* shown below */ }
    area.remove();
    if (ok) return done();
    setFallback(t);
    setCopied("Couldn't copy by itself: the text is selected below, press Cmd+C.");
  }

  async function remove() {
    if (!confirm("Delete this conversation?")) return;
    await fetch(`/api/history/${c.id}`, { method: "DELETE" });
    onDeleted();
  }

  return (
    <>
      <h2 className="text-lg font-semibold">{when(c.started)}</h2>
      <Quiet>{c.source === "rabbit" ? "On the rabbit" : "In the browser"} · {c.model} · voice {c.voice} · {usd(c.cost, true)}</Quiet>
      {c.summary && (
        <p className="my-3 rounded-lg bg-muted px-3 py-2 text-sm">
          <b className="font-semibold">Note for next time:</b> {c.summary}
        </p>
      )}
      <p className="my-3 flex flex-wrap items-center gap-3">
        <Button onClick={copy}>Copy conversation</Button>
        <span role="status" className="text-sm text-muted-foreground">{copied}</span>
      </p>
      {fallback !== null && <textarea ref={box} readOnly rows={12} value={fallback} className={cn(inputClass, "my-2 font-mono text-xs")} />}
      {c.lines.length ? c.lines.map((l, i) => (
        <div key={i} className={cn("mb-3", l.who === "search" && "border-l-4 pl-2.5")}>
          <b className="block text-[13px] font-normal text-muted-foreground">
            {WHO[l.who] ?? l.who} · {new Date(l.at * 1000).toLocaleTimeString()}
          </b>
          <p className="my-0.5 whitespace-pre-wrap break-words">{l.text}</p>
          {l.sources.filter((s) => /^https?:\/\//.test(s.url)).map((s) => (
            <a key={s.url} href={s.url} target="_blank" rel="noopener noreferrer" className="block text-primary underline">{s.title}</a>
          ))}
        </div>
      )) : <Quiet>Nothing was said, or keeping text was switched off.</Quiet>}
      <Button plain onClick={remove}>Delete this conversation</Button>
    </>
  );
}
