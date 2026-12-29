import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import ParentApp from "./parent/App";
import ChildApp from "./child/App";
import { routeFor } from "./router";

function Root() {
  switch (routeFor(window.location.pathname)) {
    case "parent":
      return <ParentApp />;
    case "child":
      return <ChildApp />;
    default:
      return (
        <main>
          <h1>Dollhouses and Dragons</h1>
          <p>
            Open <a href="/parent">/parent</a> on the host or <a href="/child">/child</a> on a
            child device.
          </p>
        </main>
      );
  }
}

const container = document.getElementById("root");
if (container === null) throw new Error("missing #root element");
createRoot(container).render(
  <StrictMode>
    <Root />
  </StrictMode>,
);
