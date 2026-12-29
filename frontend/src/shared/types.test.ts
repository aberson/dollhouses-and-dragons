import { describe, expect, it } from "vitest";
import { EVENT_TYPES, SUGGESTION_KINDS } from "./types";

// tests/test_frontend_types.py checks these lists against game/events.py, in order.
describe("shared type lists", () => {
  it("have no duplicates", () => {
    expect(new Set(EVENT_TYPES).size).toBe(EVENT_TYPES.length);
    expect(new Set(SUGGESTION_KINDS).size).toBe(SUGGESTION_KINDS.length);
  });
});
