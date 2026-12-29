// Minimal router: the app has two top-level pages, /parent and /child.

export type Route = "parent" | "child" | "not-found";

export function routeFor(pathname: string): Route {
  const first = pathname.split("/").filter((part) => part !== "")[0] ?? "";
  if (first === "parent") return "parent";
  if (first === "child") return "child";
  return "not-found";
}
