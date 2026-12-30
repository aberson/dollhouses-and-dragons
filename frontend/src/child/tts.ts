// Browser read-aloud (Web Speech): the child screen's "?" buttons speak a choice through here.
// Adapted from the toybox project (MIT), same author.
//
// Three things this thin wrapper around window.speechSynthesis takes care of:
//
//   1. Gesture unlock. Mobile Safari silently ignores speechSynthesis.speak outside a user
//      gesture. Every caller here speaks from a tap, and the first speak() inside a gesture
//      unlocks the engine for the rest of the page's life; `isUnlocked` reports it (best effort).
//
//   2. The voice list arrives late. Some engines return an empty getVoices() at first and send
//      the real list with a `voiceschanged` event, so a one-time listener keeps a cached copy and
//      a named voice can be looked up at once.
//
//   3. No speech engine (node tests, old browsers). Every entry point checks for the API first;
//      without it, speak() resolves at once and cancel() does nothing.

export interface VoiceProfile {
  // Speaking rate and pitch, passed to the engine unchanged (it clamps them).
  rate: number;
  pitch: number;
  // A voice name from speechSynthesis.getVoices(). Unknown or unset: the engine's default voice.
  voiceName?: string;
}

let unlocked = false;
let voicesCache: SpeechSynthesisVoice[] = [];
let voiceListenerAttached = false;

function hasSynthesis(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.speechSynthesis !== "undefined" &&
    typeof window.SpeechSynthesisUtterance === "function"
  );
}

function refreshVoicesCache(): void {
  if (!hasSynthesis()) return;
  try {
    const voices = window.speechSynthesis.getVoices();
    if (Array.isArray(voices)) {
      voicesCache = voices;
    }
  } catch {
    // Some embedded engines throw on an early getVoices(); keep the cache as it is.
  }
}

function ensureVoiceListenerAttached(): void {
  if (!hasSynthesis() || voiceListenerAttached) return;
  const synth = window.speechSynthesis;
  // Older Safari has only the onvoiceschanged property.
  if (typeof synth.addEventListener === "function") {
    synth.addEventListener("voiceschanged", refreshVoicesCache);
  } else {
    (synth as unknown as { onvoiceschanged?: () => void }).onvoiceschanged = refreshVoicesCache;
  }
  voiceListenerAttached = true;
  refreshVoicesCache();
}

// True once a speak() call has gone through without throwing (the gesture unlock, best effort).
export function isUnlocked(): boolean {
  return unlocked;
}

// Speak `text` with `profile`. Resolves when the utterance ends and rejects on a speech error;
// resolves at once when there is no speech engine. A named voice that the engine does not have
// falls back to the default voice; it never throws.
export function speak(text: string, profile: VoiceProfile): Promise<void> {
  if (!hasSynthesis()) return Promise.resolve();
  ensureVoiceListenerAttached();

  return new Promise<void>((resolve, reject) => {
    let utterance: SpeechSynthesisUtterance;
    try {
      utterance = new window.SpeechSynthesisUtterance(text);
    } catch (err) {
      reject(err);
      return;
    }
    utterance.rate = profile.rate;
    utterance.pitch = profile.pitch;
    if (profile.voiceName !== undefined && profile.voiceName !== "") {
      if (voicesCache.length === 0) {
        refreshVoicesCache();
      }
      const match = voicesCache.find((v) => v.name === profile.voiceName);
      if (match !== undefined) {
        utterance.voice = match;
      }
    }
    utterance.onend = (): void => {
      resolve();
    };
    utterance.onerror = (ev): void => {
      const errName =
        typeof ev === "object" && ev !== null && "error" in ev
          ? String((ev as { error?: unknown }).error)
          : "speech_error";
      reject(new Error(`speechSynthesis: ${errName}`));
    };

    try {
      window.speechSynthesis.speak(utterance);
      unlocked = true;
    } catch (err) {
      reject(err);
    }
  });
}

// Stop speech that is playing or queued; a no-op when nothing is. The guard matters on iOS
// Safari: cancel() immediately followed by speak() while nothing is in flight makes the new
// utterance fail ("canceled") or vanish, so the native cancel runs only when there is something
// to interrupt. Callers use the `cancel(); speak(...)` pattern so a second tap starts afresh.
export function cancel(): void {
  if (!hasSynthesis()) return;
  const synth = window.speechSynthesis;
  if (!synth.speaking && !synth.pending) return;
  try {
    synth.cancel();
  } catch {
    // A failed interrupt must not break the tap that asked for it.
  }
}

// Test seam: forget the module state so a test can stage another speech engine.
export function _resetTtsStateForTests(): void {
  unlocked = false;
  voicesCache = [];
  voiceListenerAttached = false;
}
