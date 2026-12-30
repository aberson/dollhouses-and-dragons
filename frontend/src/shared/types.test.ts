import { describe, expect, it } from "vitest";
import { EVENT_TYPES, NOTICE_LEVELS, NOTICE_SOURCES, SUGGESTION_KINDS, TOPICS } from "./types";

// tests/test_frontend_types.py checks these lists against game/events.py, in order.
describe("shared type lists", () => {
  it("have no duplicates", () => {
    expect(new Set(EVENT_TYPES).size).toBe(EVENT_TYPES.length);
    expect(new Set(SUGGESTION_KINDS).size).toBe(SUGGESTION_KINDS.length);
    expect(new Set(TOPICS).size).toBe(TOPICS.length);
    expect(new Set(NOTICE_LEVELS).size).toBe(NOTICE_LEVELS.length);
    expect(new Set(NOTICE_SOURCES).size).toBe(NOTICE_SOURCES.length);
  });
});
