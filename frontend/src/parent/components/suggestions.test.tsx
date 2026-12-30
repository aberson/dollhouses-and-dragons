// Drive the approval countdown and the server-backed settings form as a parent.
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import { ApiClient } from "../../shared/api";
import { apiError, callsTo, fakeServer, json } from "../../shared/fakeServer.testutil";
import { ParentControls } from "./ParentControls";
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
    "PUT /api/settings": (call) => ("suggestions_paused" in (call.body as object))
      ? json(200, { values: { ...values, suggestions_paused: true } })
      : json(200, { values: { ...values, suggest_interval_s: 70,
      suggestions_paused: true, text_models: { ...values.text_models,
        suggest: { provider: "codex", model: "test-small" } } } }),
  });
  const user = userEvent.setup();
  render(<ParentControls api={new ApiClient()} sessionOpen />);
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
  expect(callsTo(calls, "PUT", "/api/settings").map((call) => call.body)).toEqual([{ suggestions_paused: true }, {
    suggest_interval_s: 41, drip_interval_s: 17,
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
  render(<ParentControls api={new ApiClient()} sessionOpen={false} />);
  await user.click(screen.getByRole("button", { name: "Settings" }));
  const picture = await screen.findByRole<HTMLInputElement>("slider", { name: "Seconds between pictures" });
  expect(picture.disabled).toBe(true);
  await user.click(screen.getByLabelText("Pause pictures"));
  await user.click(screen.getByLabelText("Pause microphone"));
  await user.selectOptions(screen.getByLabelText("Summary model"), "codex/test-small");
  await user.click(screen.getByRole("button", { name: "Save settings" }));
  expect(callsTo(calls, "PUT", "/api/settings").map((call) => call.body)).toEqual([
    { pictures_paused: true }, { mic_paused: true },
    { text_models: { summary: { provider: "codex", model: "test-small" } } },
  ]);
  expect(screen.getByRole("alert").textContent).toContain("save_unavailable");
  expect((screen.getByLabelText("Pause pictures") as HTMLInputElement).checked).toBe(false);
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
  render(<ParentControls api={new ApiClient()} sessionOpen />);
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


it("immediately writes all pause switches and retains the confirmed state on failure", async () => {
  const snapshot = settings();
  const calls = fakeServer({
    "GET /api/settings": () => json(200, snapshot),
    "PUT /api/settings": (call) => {
      const patch = call.body as Partial<typeof snapshot.values>;
      if ("mic_paused" in patch) return apiError(503, "microphone_busy");
      // The server is authoritative even when a successful response differs from the request.
      Object.assign(snapshot.values, patch, { pictures_paused: false });
      return json(200, { values: snapshot.values });
    },
  });
  render(<ParentControls api={new ApiClient()} sessionOpen />);
  await userEvent.click(screen.getByRole("button", { name: "Settings" }));
  const suggestions = await screen.findByRole<HTMLInputElement>("checkbox", { name: "Pause suggestions" });
  const pictures = screen.getByRole<HTMLInputElement>("checkbox", { name: "Pause pictures" });
  const mic = screen.getByRole<HTMLInputElement>("checkbox", { name: "Pause microphone" });
  await userEvent.click(suggestions);
  expect(suggestions.checked).toBe(true);
  await userEvent.click(pictures);
  expect(pictures.checked).toBe(false);
  await userEvent.click(mic);
  expect(mic.checked).toBe(false);
  expect(screen.getByRole("alert").textContent).toContain("microphone_busy");
  expect(callsTo(calls, "PUT", "/api/settings").map((call) => call.body)).toEqual([
    { suggestions_paused: true }, { pictures_paused: true }, { mic_paused: true },
  ]);
});

it("keeps both microphone controls synchronized through writes and outside changes", async () => {
  const api = new ApiClient();
  const snapshot = settings();
  fakeServer({
    "GET /api/settings": () => json(200, snapshot),
    "GET /api/sessions/session-001/transcript": () => json(200, {
      status: snapshot.values.mic_paused ? "Not listening" : "Listening", lines: [],
    }),
  });
  const props = { api, sessionOpen: true, transcriptSessionId: "session-001" };
  const page = render(<ParentControls {...props} revision={0} />);
  await userEvent.click(screen.getByRole("button", { name: "Settings" }));
  const mic = await screen.findByRole<HTMLInputElement>("checkbox", { name: "Pause microphone" });
  const large = screen.getByRole<HTMLButtonElement>("button", { name: "Pause microphone" });
  const slider = screen.getByRole<HTMLInputElement>("slider", { name: "Seconds between suggestion cards" });
  fireEvent.change(slider, { target: { value: "14" } });

  let finish!: () => void;
  const original = api.request.bind(api);
  const put = vi.spyOn(api, "request").mockImplementation((path, init) => {
    if (init?.method !== "PUT") return original(path, init);
    return new Promise((resolve) => {
      finish = () => {
        Object.assign(snapshot.values, JSON.parse(String(init.body)));
        resolve({ values: { ...snapshot.values } });
      };
    });
  });
  await userEvent.click(mic);
  expect(mic.matches(":disabled") && large.disabled).toBe(true);
  expect(mic.checked).toBe(false);
  expect(large.getAttribute("aria-pressed")).toBe("false");
  await act(async () => finish());
  expect(mic.checked).toBe(true);
  expect(large.getAttribute("aria-pressed")).toBe("true");
  await userEvent.click(large);
  await act(async () => finish());
  expect(mic.checked).toBe(false);
  expect(large.getAttribute("aria-pressed")).toBe("false");
  expect(put.mock.calls.filter(([, init]) => init?.method === "PUT")
    .map(([, init]) => JSON.parse(String(init?.body)))).toEqual([{ mic_paused: true }, { mic_paused: false }]);

  snapshot.values.mic_paused = true;
  snapshot.values.suggestions_paused = true;
  page.rerender(<ParentControls {...props} revision={1} />);
  await waitFor(() => expect(mic.checked).toBe(true));
  expect(large.getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByRole<HTMLInputElement>("checkbox", { name: "Pause suggestions" }).checked).toBe(true);
  expect(slider.value).toBe("14");
});


it("ignores a pre-write settings read and rechecks an outside signal received during the write", async () => {
  const snapshot = settings();
  const api = new ApiClient();
  const firstRead = structuredClone(snapshot);
  const written = structuredClone(snapshot);
  written.values.mic_paused = true;
  let finishRead!: () => void;
  let finishWrite!: () => void;
  const get = vi.spyOn(api, "get")
    .mockResolvedValueOnce(firstRead)
    .mockImplementationOnce(() => new Promise((resolve) => { finishRead = () => resolve(firstRead); }))
    .mockResolvedValue({ ...snapshot, values: { ...snapshot.values, mic_paused: true, pictures_paused: true } });
  vi.spyOn(api, "request").mockImplementation(() => new Promise((resolve) => {
    finishWrite = () => resolve({ values: written.values });
  }));
  const page = render(<ParentControls api={api} revision={0} sessionOpen />);
  await userEvent.click(screen.getByRole("button", { name: "Settings" }));
  const mic = await screen.findByRole<HTMLInputElement>("checkbox", { name: "Pause microphone" });
  const pictures = screen.getByRole<HTMLInputElement>("checkbox", { name: "Pause pictures" });
  page.rerender(<ParentControls api={api} revision={1} sessionOpen />);
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  await userEvent.click(mic);
  page.rerender(<ParentControls api={api} revision={2} sessionOpen />);
  expect(get).toHaveBeenCalledTimes(2);
  await act(async () => finishWrite());
  await waitFor(() => expect(get).toHaveBeenCalledTimes(3));
  expect(mic.checked && pictures.checked).toBe(true);
  await act(async () => finishRead());
  expect(mic.checked && pictures.checked).toBe(true);
});

it.each([true, false])("keeps the write error after a lost pause reply (read succeeds: %s)", async (readSucceeds) => {
  const snapshot = settings();
  const calls = fakeServer({
    "GET /api/settings": () => !snapshot.values.mic_paused || readSucceeds
      ? json(200, snapshot) : apiError(503, "read_unavailable"),
    "PUT /api/settings": () => {
      snapshot.values.mic_paused = true;
      throw new TypeError("Reply lost");
    },
    "GET /api/sessions/session-001/transcript": () => json(200, { status: "Listening", lines: [] }),
  });
  render(<ParentControls api={new ApiClient()} sessionOpen transcriptSessionId="session-001" />);
  const mic = screen.getByRole<HTMLButtonElement>("button", { name: "Pause microphone" });
  await waitFor(() => expect(mic.disabled).toBe(false));
  await userEvent.click(mic);
  await waitFor(() => expect(callsTo(calls, "GET", "/api/settings")).toHaveLength(2));
  expect(mic.getAttribute("aria-pressed")).toBe(String(readSucceeds));
  expect(calls.filter((call) => call.url === "/api/settings").map((call) => call.method))
    .toEqual(["GET", "PUT", "GET"]);
  expect(screen.getByRole("alert").textContent).toContain("Could not change settings.");
});

it("polls every five seconds only while settings are open and stops on unmount", async () => {
  vi.useFakeTimers();
  const snapshot = settings();
  const calls = fakeServer({
    "GET /api/settings": () => json(200, snapshot),
    "GET /api/sessions/session-001/transcript": () => json(200, { status: "Listening", lines: [] }),
  });
  const reads = () => callsTo(calls, "GET", "/api/settings").length;
  const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
  const page = render(<ParentControls api={new ApiClient()} sessionOpen transcriptSessionId="session-001" />);
  await advance(10000);
  expect(reads()).toBe(1);
  const toggle = screen.getByRole("button", { name: "Settings" });
  await act(async () => { fireEvent.click(toggle); });
  const pictures = screen.getByRole<HTMLInputElement>("checkbox", { name: "Pause pictures" });
  expect(reads()).toBe(2);
  expect(pictures.checked).toBe(false);
  snapshot.values.pictures_paused = true;
  await advance(4999);
  expect(reads()).toBe(2);
  await advance(1);
  expect(reads()).toBe(3);
  expect(pictures.checked).toBe(true);

  await act(async () => { fireEvent.click(toggle); });
  const closedReads = reads();
  await advance(10000);
  expect(reads()).toBe(closedReads);
  await act(async () => { fireEvent.click(toggle); });
  page.unmount();
  const unmountedReads = reads();
  await advance(10000);
  expect(reads()).toBe(unmountedReads);
});
