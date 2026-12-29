import { describe, expect, it } from "vitest";
import { routeFor } from "./router";

describe("routeFor", () => {
  it("maps /parent and /child to their pages", () => {
    expect(routeFor("/parent")).toBe("parent");
    expect(routeFor("/parent/")).toBe("parent");
    expect(routeFor("/child")).toBe("child");
    expect(routeFor("/child/anything")).toBe("child");
  });

  it("treats anything else as not found", () => {
    expect(routeFor("/")).toBe("not-found");
    expect(routeFor("/parents")).toBe("not-found");
    expect(routeFor("/api/campaigns")).toBe("not-found");
  });
});
