import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import { ApiClient } from "../../shared/api";
import { fakeServer, json } from "../../shared/fakeServer.testutil";
import { ParentControls } from "./ParentControls";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("shows speech and sends the parent microphone pause and resume choices", async () => {
  let paused = false;
  let text = "Follow the glimroot";
  fakeServer({
    "GET /api/settings": () => json(200, { values: { mic_paused: paused } }),
    "PUT /api/settings": (call) => {
      expect(call.body).toEqual({ mic_paused: !paused });
      paused = !paused;
      return json(200, { values: { mic_paused: paused } });
    },
    "GET /api/sessions/session-001/transcript": () => json(200, {
      mic_paused: paused, status: paused ? "Not listening" : "Listening", lines: [{ text }],
    }),
  });
  const props = { api: new ApiClient(), transcriptSessionId: "session-001", sessionOpen: true };
  const page = render(<ParentControls {...props} revision={0} />);
  expect(await screen.findByText("Follow the glimroot")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Pause microphone" }));
  expect(await screen.findByRole("button", { name: "Resume microphone" })).toBeTruthy();
  expect(screen.getAllByText("Not listening").length).toBeGreaterThan(0);
  await userEvent.click(screen.getByRole("button", { name: "Resume microphone" }));
  expect(await screen.findByRole("button", { name: "Pause microphone" })).toBeTruthy();
  text = "Open the lumfin door";
  page.rerender(<ParentControls {...props} revision={1} />);
  expect(await screen.findByText("Open the lumfin door")).toBeTruthy();
});
