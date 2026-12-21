export const usd = (n: number, precise = false) => `$${n.toFixed(precise && n < 0.1 ? 3 : 2)}`;

export const when = (t: number) =>
  new Date(t * 1000).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

/** A local calendar day as YYYY-MM-DD, the way the brain groups usage. */
export const dayKey = (d: Date) => d.toLocaleDateString("sv-SE");
