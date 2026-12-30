// Drive the approval countdown and the server-backed settings form as a parent.
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import { ApiClient } from "../../shared/api";
import { apiError, callsTo, fakeServer, json } from "../../shared/fakeServer.testutil";
import { SettingsPanel } from "./SettingsPanel";
import { SuggestionStrip } from "./SuggestionStrip";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("counts down to the absolute expiry and removes the card at that instant", () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-01-01T00:00:00.000Z"));
  render(<SuggestionStrip api={new ApiClient()} sessionId="session-001" onChanged={vi.fn()}
    suggestions={[{ id: "sug-7", kind: "action_set", title: "Glimfin paths", detail: "Pick a path.",
      choices: ["Hum", "Hop"], expires_at: "2026-01-01T00:00:02.250Z" }]} />);
  expect(screen.getByText(/3s left/)).toBeTruthy();
  expect(screen.getByText("Hop")).toBeTruthy();
  act(() => vi.advanceTimersByTime(250));
  expect(screen.getByText(/2s left/)).toBeTruthy();
  act(() => vi.advanceTimersByTime(1999));
  expect(screen.getByText(/1s left/)).toBeTruthy();
  act(() => vi.advanceTimersByTime(1));
  expect(screen.queryByRole("article")).toBeNull();
});

it.each([200, 410, 503])("handles an approval response of %i", async (status) => {
  const onChanged = vi.fn();
  const path = "/api/sessions/session-003/suggestions/sug-17/approve";
  const calls = fakeServer({
    ["POST " + path]: () => status === 200 ? json(200, { version: 19 })
      : apiError(status, status === 410 ? "suggestion_expired" : "unavailable"),
  });
  render(<SuggestionStrip api={new ApiClient()} sessionId="session-003" onChanged={onChanged}
    suggestions={[{ id: "sug-17", kind: "npc", title: "Mirmut", detail: "Waves hello.",
      expires_at: new Date(Date.now() + 120000).toISOString() }]} />);
  await userEvent.click(screen.getByRole("button", { name: "Approve Mirmut" }));
  expect(callsTo(calls, "POST", path).map((call) => call.body)).toEqual([{}]);
  if (status === 503) {
    expect(screen.getByRole("alert").textContent).toContain("unavailable");
    expect(screen.getByRole("button", { name: "Approve Mirmut" })).toBeTruthy();
    expect(onChanged).not.toHaveBeenCalled();
  } else {
    expect(screen.queryByRole("article")).toBeNull();
    expect(onChanged).toHaveBeenCalledOnce();
    if (status === 410) expect(screen.getByRole("status").textContent).toMatch(/Mirmut.*expired/);
  }
});

function settings() {
  return {
    values: {
      suggest_interval_s: 55, drip_interval_s: 12, picture_interval_s: 90, suggestions_per_call: 3,
      suggestions_paused: false, pictures_paused: false, mic_paused: false,
      text_models: {
        suggest: { provider: "claude", model: "haiku" }, summary: { provider: "claude", model: "sonnet" },
      },
    },
    limits: {
      suggest_interval_s: { min: 41, max: 93, default: 55 },
      drip_interval_s: { min: 7, max: 17, default: 12 },
      picture_interval_s: { min: 60, max: 150, default: 90 },
      suggestions_per_call: { min: 2, max: 5, default: 3 },
    },
    text_model_choices: [
      { provider: "claude", model: "haiku", label: "Claude Haiku" },
      { provider: "claude", model: "sonnet", label: "Claude Sonnet" },
      { provider: "codex", model: "test-small", label: "Codex small" },
    ],
  };
}

it("uses the supplied limits and model catalog, saves changes, and displays the server reply", async () => {
  const snapshot = settings();
  const values = snapshot.values;
  const calls = fakeServer({
    "GET /api/settings": () => json(200, snapshot),
    "PUT /api/settings": () => json(200, { values: { ...values, suggest_interval_s: 70,
      suggestions_paused: true, text_models: { ...values.text_models,
        suggest: { provider: "codex", model: "test-small" } } } }),
  });
  const user = userEvent.setup();
  render(<SettingsPanel api={new ApiClient()} sessionOpen onSaved={vi.fn()} />);
  await user.click(screen.getByRole("button", { name: "Settings" }));
  const batch = await screen.findByRole<HTMLInputElement>("slider", { name: "Seconds between suggestion batches" });
  const drip = screen.getByRole<HTMLInputElement>("slider", { name: "Seconds between suggestion cards" });
  expect([batch.min, batch.max, batch.value]).toEqual(["41", "93", "55"]);
  fireEvent.change(batch, { target: { value: "1" } });
  fireEvent.change(drip, { target: { value: "500" } });
  expect([batch.value, drip.value]).toEqual(["41", "17"]);
  await user.click(screen.getByRole("checkbox", { name: "Pause suggestions" }));
  await user.selectOptions(screen.getByLabelText("Suggestion model"), "codex/test-small");
  await user.click(screen.getByRole("button", { name: "Save settings" }));
  expect(callsTo(calls, "PUT", "/api/settings").map((call) => call.body)).toEqual([{
    suggest_interval_s: 41, drip_interval_s: 17, suggestions_paused: true,
    text_models: { suggest: { provider: "codex", model: "test-small" } },
  }]);
  expect([batch.value, drip.value]).toEqual(["70", "12"]);
  expect(screen.getByText(/After resuming.*Suggest now/)).toBeTruthy();
});

it("retains edits on a failed save and protects the session-only picture interval in setup", async () => {
  const snapshot = settings();
  const calls = fakeServer({
    "GET /api/settings": () => json(200, snapshot),
    "PUT /api/settings": () => apiError(503, "save_unavailable"),
  });
  const user = userEvent.setup();
  render(<SettingsPanel api={new ApiClient()} sessionOpen={false} onSaved={vi.fn()} />);
  await user.click(screen.getByRole("button", { name: "Settings" }));
  const picture = await screen.findByRole<HTMLInputElement>("slider", { name: "Seconds between pictures" });
  expect(picture.disabled).toBe(true);
  await user.click(screen.getByLabelText("Pause pictures"));
  await user.click(screen.getByLabelText("Pause microphone"));
  await user.selectOptions(screen.getByLabelText("Summary model"), "codex/test-small");
  await user.click(screen.getByRole("button", { name: "Save settings" }));
  expect(callsTo(calls, "PUT", "/api/settings")[0]?.body).toEqual({
    pictures_paused: true, mic_paused: true,
    text_models: { summary: { provider: "codex", model: "test-small" } },
  });
  expect(screen.getByRole("alert").textContent).toContain("save_unavailable");
  expect((screen.getByLabelText("Pause pictures") as HTMLInputElement).checked).toBe(true);
});


it("does not send a second approval while the first request is pending", async () => {
  const api = new ApiClient();
  let finish!: () => void;
  const request = new Promise<void>((resolve) => { finish = resolve; });
  const post = vi.spyOn(api, "post").mockReturnValue(request);
  render(<SuggestionStrip api={api} onChanged={vi.fn()} sessionId="session-001"
    suggestions={[{ id: "sug-3", kind: "scene", title: "Yimfin orchard", detail: "A tiny bell.",
      expires_at: new Date(Date.now() + 60000).toISOString() }]} />);
  const button = screen.getByRole<HTMLButtonElement>("button", { name: "Approve Yimfin orchard" });
  await userEvent.click(button);
  expect(button.disabled).toBe(true);
  await userEvent.click(button);
  expect(post).toHaveBeenCalledTimes(1);
  await act(async () => finish());
  expect(screen.queryByRole("article")).toBeNull();
});

it("reloads settings on reopen after a failed read", async () => {
  let available = false;
  const snapshot = settings();
  const calls = fakeServer({ "GET /api/settings": () => available
    ? json(200, snapshot) : apiError(503, "unavailable") });
  render(<SettingsPanel api={new ApiClient()} sessionOpen onSaved={vi.fn()} />);
  const button = screen.getByRole("button", { name: "Settings" });
  expect(calls).toHaveLength(0);
  await userEvent.click(button);
  expect((await screen.findByRole("alert")).textContent).toContain("Could not load settings");
  await userEvent.click(button);
  available = true;
  await userEvent.click(button);
  expect(await screen.findByRole("slider", { name: "Seconds between suggestion batches" })).toBeTruthy();
  expect(callsTo(calls, "GET", "/api/settings")).toHaveLength(2);
});
