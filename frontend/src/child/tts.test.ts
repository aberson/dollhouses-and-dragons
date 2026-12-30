// tts.ts against a fake speech engine (node environment: window exists only when a test stubs it).
// Adapted from the toybox project's tts tests (MIT), same author.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { makeFakeSpeech } from "./fakeSpeech.testutil";
import type { FakeSpeech } from "./fakeSpeech.testutil";
import { _resetTtsStateForTests, cancel, isUnlocked, speak } from "./tts";

const PROFILE = { rate: 0.9, pitch: 1.05 };

function install(speech: FakeSpeech): void {
  vi.stubGlobal("window", {
    speechSynthesis: speech.synth,
    SpeechSynthesisUtterance: speech.Utterance,
  });
}

beforeEach(() => {
  _resetTtsStateForTests();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("speak", () => {
  it("resolves at once and speaks nothing without a speech engine", async () => {
    await expect(speak("Hello", PROFILE)).resolves.toBeUndefined();
    expect(isUnlocked()).toBe(false);
  });

  it("speaks the text with the profile's rate and pitch and resolves at the end", async () => {
    const speech = makeFakeSpeech();
    install(speech);
    const done = speak("Over the bridge", PROFILE);
    expect(speech.spoken()).toEqual(["Over the bridge"]);
    const utterance = speech.utterances[0]!;
    expect([utterance.rate, utterance.pitch]).toEqual([0.9, 1.05]);
    expect(isUnlocked()).toBe(true);
    utterance.onend?.();
    await expect(done).resolves.toBeUndefined();
  });

  it("rejects on a speech error", async () => {
    const speech = makeFakeSpeech();
    install(speech);
    const done = speak("Hop", PROFILE);
    speech.utterances[0]!.onerror?.({ error: "interrupted" });
    await expect(done).rejects.toThrow("speechSynthesis: interrupted");
  });

  it("uses a named voice when the engine has it, the default otherwise", () => {
    const speech = makeFakeSpeech([{ name: "Bright" }]);
    install(speech);
    void speak("One", { ...PROFILE, voiceName: "Bright" });
    void speak("Two", { ...PROFILE, voiceName: "Missing" });
    expect(speech.utterances.map((u) => u.voice?.name ?? null)).toEqual(["Bright", null]);
  });
});

describe("cancel", () => {
  it("does nothing when nothing is speaking (the iOS cancel-then-speak bug)", () => {
    const speech = makeFakeSpeech();
    install(speech);
    cancel();
    expect(speech.synth.cancel).not.toHaveBeenCalled();
  });

  it("interrupts speech in flight", () => {
    const speech = makeFakeSpeech();
    install(speech);
    speech.synth.speaking = true;
    cancel();
    expect(speech.synth.cancel).toHaveBeenCalledTimes(1);
  });

  it("is a no-op without a speech engine", () => {
    expect(() => cancel()).not.toThrow();
  });
});
