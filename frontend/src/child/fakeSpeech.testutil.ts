// Test helper (imported only by tests): a fake Web Speech engine, so the real tts.ts runs and a
// test can see what was spoken. Install with vi.stubGlobal (component tests, where window is the
// global object) or on a stubbed window (node tests). Undo with vi.unstubAllGlobals().

import { vi } from "vitest";

export interface FakeUtterance {
  text: string;
  rate: number;
  pitch: number;
  voice: { name: string } | null;
  onend: (() => void) | null;
  onerror: ((ev: { error: string }) => void) | null;
}

export interface FakeSpeech {
  synth: {
    speaking: boolean;
    pending: boolean;
    getVoices: () => { name: string }[];
    speak: ReturnType<typeof vi.fn>;
    cancel: ReturnType<typeof vi.fn>;
    addEventListener: ReturnType<typeof vi.fn>;
  };
  Utterance: new (text: string) => FakeUtterance;
  utterances: FakeUtterance[];
  // The texts handed to speechSynthesis.speak, in order.
  spoken: () => string[];
}

export function makeFakeSpeech(voices: { name: string }[] = []): FakeSpeech {
  const utterances: FakeUtterance[] = [];
  class Utterance implements FakeUtterance {
    text: string;
    rate = 1;
    pitch = 1;
    voice: { name: string } | null = null;
    onend: (() => void) | null = null;
    onerror: ((ev: { error: string }) => void) | null = null;
    constructor(text: string) {
      this.text = text;
      utterances.push(this);
    }
  }
  const synth = {
    speaking: false,
    pending: false,
    getVoices: () => voices,
    speak: vi.fn(),
    cancel: vi.fn(),
    addEventListener: vi.fn(),
  };
  return {
    synth,
    Utterance,
    utterances,
    spoken: () => synth.speak.mock.calls.map((call) => (call[0] as FakeUtterance).text),
  };
}

// Put the fake engine where tts.ts looks for it (window.speechSynthesis and
// window.SpeechSynthesisUtterance), for component tests whose window is the global object.
export function installFakeSpeech(stub: (name: string, value: unknown) => unknown): FakeSpeech {
  const speech = makeFakeSpeech();
  stub("speechSynthesis", speech.synth);
  stub("SpeechSynthesisUtterance", speech.Utterance);
  return speech;
}
