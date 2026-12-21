// The numbers behind the "spent per day" bar chart, kept apart from drawing so they can be tested.
import { dayKey } from "./format";

export type Day = { day: string; cost: number; conversations: number; talked: number; searches: number };

/** The last `n` days, oldest first, with days without use at zero. */
export function lastDays(days: Day[], now: number, n = 30) {
  const byDay = new Map(days.map((d) => [d.day, d.cost]));
  return Array.from({ length: n }, (_, i) => {
    const d = new Date(now - (n - 1 - i) * 864e5);
    return { key: dayKey(d), d, cost: byDay.get(dayKey(d)) ?? 0 };
  });
}

/** A round top for the axis, and the step between its lines. */
export function scale(max: number) {
  const top = Math.max(0.05, max);
  const step = top > 1 ? 0.5 : top > 0.4 ? 0.1 : 0.05;
  return { step, ceil: Math.ceil(top / step - 1e-9) * step };
}
