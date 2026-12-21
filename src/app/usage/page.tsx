"use client";

import { useCallback, useEffect, useState } from "react";
import { lastDays, scale, type Day } from "@/lib/chart";
import { dayKey, usd } from "@/lib/format";
import { Button, Card, inputClass, PageTitle, Quiet, Tile } from "@/components/ui";

type Usage = {
  days: Day[]; spent_today: number; daily_limit: number; now: number;
  balance: { left: number; entered: number; at: number; spent_since: number } | null;
};
type Health = { pynab?: string; wifi_dbm?: number; free_mb?: number; temp_c?: number; up_minutes?: number; last_recording?: string };
type Rabbit = { online: boolean; since?: number; at?: number; now: number; health?: Health };

export default function UsagePage() {
  const [u, setU] = useState<Usage | null>(null);
  const [balance, setBalance] = useState("");
  const [note, setNote] = useState("");

  const load = useCallback(async () => {
    const r = await fetch("/api/usage?days=30");
    if (r.ok) setU(await r.json());
  }, []);
  useEffect(() => { load(); }, [load]);

  async function saveBalance(e: React.FormEvent) {
    e.preventDefault();
    const r = await fetch("/api/balance", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ usd: Number(balance) }) });
    setNote(r.ok ? "Saved." : "Not saved.");
    if (r.ok) load();
  }

  const month = dayKey(new Date()).slice(0, 7);
  const thisMonth = u?.days.filter((d) => d.day.startsWith(month)) ?? [];
  const sum = (k: keyof Omit<Day, "day">) => thisMonth.reduce((a, d) => a + d[k], 0);
  const b = u?.balance;

  return (
    <>
      <PageTitle>Usage</PageTitle>
      <RabbitNow />
      <Quiet>Our own estimate from OpenAI&apos;s prices. Your OpenAI billing page is the real number.</Quiet>
      {u && (
        <div className="my-4 grid grid-cols-[repeat(auto-fit,minmax(170px,1fr))] gap-3">
          <Tile value={b ? usd(b.left) : "—"} label={b ? `left, of ${usd(b.entered)} entered ${new Date(b.at * 1000).toLocaleDateString()}` : "balance: set it below"} />
          <Tile value={usd(u.spent_today)} label={`today, limit ${usd(u.daily_limit)}`} />
          <Tile value={usd(sum("cost"))} label="this month" />
          <Tile value={String(sum("conversations"))} label="conversations this month" />
          <Tile value={String(Math.round(sum("talked") / 60))} label="minutes you talked, this month" />
          <Tile value={String(sum("searches"))} label="searches this month" />
        </div>
      )}
      <Card className="my-4">
        <form onSubmit={saveBalance} className="flex flex-wrap items-end gap-2">
          <label className="grid min-w-40 flex-1 gap-1">OpenAI balance right now (USD)
            <input type="number" className={inputClass} min={0} max={100000} step={0.01} required value={balance} onChange={(e) => setBalance(e.target.value)} />
          </label>
          <Button type="submit">Set balance</Button>
        </form>
        <Quiet>
          <span role="status">{note || (b ? `Last set ${new Date(b.at * 1000).toLocaleString()}. Spent since: ${usd(b.spent_since)}.` : "")}</span>
        </Quiet>
      </Card>
      <Card className="my-4" aria-labelledby="chart-title">
        <h2 id="chart-title" className="mb-2 text-lg font-semibold">Spent per day, last 30 days</h2>
        {u && <Chart days={u.days} />}
      </Card>
      <Card className="my-4" aria-labelledby="table-title">
        <h2 id="table-title" className="mb-2 text-lg font-semibold">Per day</h2>
        <table className="w-full border-collapse tabular-nums">
          <thead><tr>
            <th className="border-b p-2 text-left">Day</th><th className="border-b p-2 text-right">Spent</th>
            <th className="border-b p-2 text-right">Conversations</th><th className="border-b p-2 text-right">Minutes talked</th>
            <th className="border-b p-2 text-right">Searches</th>
          </tr></thead>
          <tbody>
            {u?.days.length === 0 && <tr><td colSpan={5} className="p-2 text-sm text-muted-foreground">Nothing yet.</td></tr>}
            {[...(u?.days ?? [])].reverse().map((d) => (
              <tr key={d.day}>
                <td className="border-b p-2">{d.day}</td><td className="border-b p-2 text-right">{usd(d.cost)}</td>
                <td className="border-b p-2 text-right">{d.conversations}</td><td className="border-b p-2 text-right">{(d.talked / 60).toFixed(1)}</td>
                <td className="border-b p-2 text-right">{d.searches}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  );
}

function Chart({ days }: { days: Day[] }) {
  const [tip, setTip] = useState<{ text: string; x: number } | null>(null);
  const [now] = useState(() => Date.now());
  const list = lastDays(days, now);
  const W = 720, H = 220, left = 44, bottom = 24, top = 8, plotW = W - left - 8, plotH = H - top - bottom;
  const { step, ceil } = scale(Math.max(...list.map((x) => x.cost)));
  const band = plotW / list.length, bw = Math.min(24, band - 2);
  const short = (d: Date) => d.toLocaleDateString([], { day: "numeric", month: "short" });
  const ticks = Array.from({ length: Math.round(ceil / step) + 1 }, (_, i) => i * step);
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Spent per day; the table below has the same numbers" className="block h-[220px] w-full">
        {ticks.map((v) => {
          const y = top + plotH - (v / ceil) * plotH;
          return (
            <g key={v}>
              <line x1={left} x2={W - 8} y1={y} y2={y} className="stroke-border" strokeWidth={1} />
              <text x={left - 6} y={y + 4} textAnchor="end" className="fill-muted-foreground text-[12px]">${v.toFixed(2)}</text>
            </g>
          );
        })}
        {list.map((x, i) => {
          const h = (x.cost / ceil) * plotH, cx = left + i * band + band / 2, label = `${short(x.d)}: ${usd(x.cost)}`;
          const r = Math.min(4, h / 2, bw / 2), x0 = cx - bw / 2, y0 = top + plotH - h, yb = top + plotH;
          const on = () => setTip({ text: label, x: cx / W });
          return (
            <g key={x.key}>
              {h > 0 && <path className="fill-chart-1 hover:opacity-75"
                d={`M${x0},${yb} V${y0 + r} Q${x0},${y0} ${x0 + r},${y0} H${x0 + bw - r} Q${x0 + bw},${y0} ${x0 + bw},${y0 + r} V${yb} Z`} />}
              <rect x={left + i * band} y={top} width={band} height={plotH} fill="transparent" tabIndex={0} aria-label={label}
                onMouseEnter={on} onFocus={on} onMouseLeave={() => setTip(null)} onBlur={() => setTip(null)} />
              {i % 7 === 29 % 7 && <text x={cx} y={H - 6} textAnchor="middle" className="fill-muted-foreground text-[12px]">{short(x.d)}</text>}
            </g>
          );
        })}
      </svg>
      {tip && (
        <div className="pointer-events-none absolute top-0 whitespace-nowrap rounded-lg bg-foreground px-2 py-1 text-[13px] text-background"
          style={{ left: `min(calc(100% - 120px), ${tip.x * 100}%)` }}>
          {tip.text}
        </div>
      )}
    </div>
  );
}

function RabbitNow() {
  const [s, setS] = useState<Rabbit | null>(null);
  useEffect(() => {
    const get = () => fetch("/api/rabbit").then((r) => (r.ok ? r.json() : null)).then((d) => d && setS(d)).catch(() => {});
    get();
    const t = setInterval(() => { if (!document.hidden) get(); }, 15000);
    return () => clearInterval(t);
  }, []);
  if (!s) return null;
  const h = s.health ?? {}, fresh = !!s.at && s.now - s.at < 150;
  const ago = (t: number) => { const m = Math.round((s.now - t) / 60); return m < 1 ? "just now" : m < 120 ? `${m} min ago` : `${Math.round(m / 60)} h ago`; };
  const wifi = h.wifi_dbm == null ? "?" : h.wifi_dbm > -60 ? "good" : h.wifi_dbm > -70 ? "fair" : "weak";
  return (
    <Card className="my-4" aria-labelledby="rabbit-title">
      <h2 id="rabbit-title" className="text-lg font-semibold">The rabbit right now</h2>
      <div className="my-4 grid grid-cols-[repeat(auto-fit,minmax(170px,1fr))] gap-3">
        <Tile value={s.online ? "Online" : "Offline"} label={s.since ? `${s.online ? "connected" : "gone"} ${ago(s.since)}` : "not seen since the brain started"} />
        <Tile value={fresh && h.pynab ? h.pynab : "?"} label="Pynab (asleep means it ignores the button)" />
        <Tile value={fresh && h.wifi_dbm != null ? `${h.wifi_dbm} dBm` : "?"} label={`wifi signal, ${wifi}`} />
        <Tile value={fresh && h.free_mb != null ? `${h.free_mb} MB` : "?"} label="memory free" />
        <Tile value={fresh && h.temp_c != null ? `${h.temp_c} °C` : "?"} label="temperature" />
        <Tile value={fresh && h.up_minutes != null ? `${Math.floor(h.up_minutes / 60)} h ${h.up_minutes % 60} m` : "?"} label="since the rabbit started" />
      </div>
      {h.last_recording && <Quiet>Last recording: {h.last_recording}.</Quiet>}
    </Card>
  );
}
