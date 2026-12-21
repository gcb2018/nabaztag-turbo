import { describe, expect, it } from "vitest";
import { changed, type Settings } from "./settings";

const saved = { name: "Bunny", humour: 7, guardrails: ["Be kind."] } as unknown as Settings;

describe("unsaved changes", () => {
  it("sees no change in an untouched form", () => {
    expect(changed(structuredClone(saved), saved)).toBe(false);
  });

  it("sees a changed field, rule or emptied number", () => {
    expect(changed({ ...saved, name: "Turbo" }, saved)).toBe(true);
    expect(changed({ ...saved, guardrails: [] }, saved)).toBe(true);
    expect(changed({ ...saved, humour: NaN }, saved)).toBe(true);
  });

  it("sees no change after changing something back", () => {
    expect(changed({ ...saved, name: "Bunny" }, saved)).toBe(false);
  });
});
