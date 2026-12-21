"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Button, cn, inputClass, PageTitle, Quiet } from "@/components/ui";

type LogLine = { at: number; source: string; level: string; text: string };

export default function LogsPage() {
  const [q, setQ] = useState("");
  const [source, setSource] = useState("");
  const [lines, setLines] = useState<LogLine[] | null>(null);
  const [more, setMore] = useState(false);
  const filters = useRef(new URLSearchParams());

  const load = useCallback(async (before?: number) => {
    const p = new URLSearchParams(filters.current);
    if (before) p.set("before", String(before));
    const r = await fetch(`/api/logs?${p}`);
    if (!r.ok) return;
    const found: LogLine[] = await r.json();
    setLines((old) => (before ? [...(old ?? []), ...found] : found));
    setMore(found.length >= 300);
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(() => { if (!document.hidden && window.scrollY < 200) load(); }, 4000);
    return () => clearInterval(t);
  }, [load]);

  return (
    <>
      <PageTitle>Logs</PageTitle>
      <Quiet>What the rabbit and the brain did, newest first. Kept for up to 30 days. Updates every few seconds.</Quiet>
      <form role="search" className="my-4 flex flex-wrap items-end gap-2"
        onSubmit={(e) => { e.preventDefault(); filters.current = new URLSearchParams({ q: q.trim(), source }); load(); }}>
        <label className="grid min-w-40 flex-1 gap-1">Search
          <input type="search" className={inputClass} value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <label className="grid min-w-40 flex-1 gap-1">From
          <select className={inputClass} value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">Rabbit and brain</option><option value="rabbit">Rabbit</option><option value="brain">Brain</option>
          </select>
        </label>
        <Button type="submit">Search</Button>
      </form>
      <table className="w-full border-collapse tabular-nums">
        <thead><tr className="text-left"><th className="border-b p-2">Time</th><th className="border-b p-2">From</th><th className="border-b p-2">What happened</th></tr></thead>
        <tbody>
          {lines?.length === 0 && <tr><td colSpan={3} className="p-2 text-sm text-muted-foreground">Nothing found.</td></tr>}
          {lines?.map((l, i) => (
            <tr key={`${l.at}-${i}`} className={cn((l.level === "warning" || l.level === "error") && "text-destructive")}>
              <td className="whitespace-nowrap border-b p-2 align-top text-muted-foreground">
                {new Date(l.at * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" })}
              </td>
              <td className="border-b p-2 align-top">{l.source}</td>
              <td className="[overflow-wrap:anywhere] border-b p-2 align-top">{(l.level === "info" ? "" : `${l.level}: `) + l.text}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {more && lines && <Button plain className="mt-3" onClick={() => load(lines[lines.length - 1].at)}>Show older</Button>}
    </>
  );
}
