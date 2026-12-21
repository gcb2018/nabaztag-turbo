import { describe, expect, it } from "vitest";
import { lastDays, scale } from "./chart";

describe("the spending chart", () => {
  it("fills days without use with zero, oldest first", () => {
    const now = new Date(2026, 11, 21, 12).getTime();
    const days = lastDays([{ day: "2026-12-21", cost: 0.4, conversations: 1, talked: 60, searches: 0 }], now, 3);
    expect(days.map((d) => [d.key, d.cost])).toEqual([["2026-12-19", 0], ["2026-12-20", 0], ["2026-12-21", 0.4]]);
  });

  it("rounds the axis up to a sensible step", () => {
    expect(scale(0)).toEqual({ step: 0.05, ceil: 0.05 });
    expect(scale(0.33).ceil).toBeCloseTo(0.35);
    expect(scale(0.73)).toEqual({ step: 0.1, ceil: expect.closeTo(0.8) });
    expect(scale(1.2)).toEqual({ step: 0.5, ceil: 1.5 });
  });
});
