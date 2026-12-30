// The action buttons on a child screen: the prompt, then one row per choice with a large button
// (one tap picks it) and a "?" button beside it that reads the choice aloud and does nothing else.
// Adapted from the toybox project (MIT), same author.
//
// A choice button has a local in-flight latch (a double tap sends one pick) and an inline
// "retry?" mark when the pick fails. The "?" button is a sibling, never nested in the choice; it
// cancels any speech, then speaks the label. The device's own pick (my_pick) is shown as the
// pressed button; tapping another choice changes it until the parent resolves the action. Speech
// stops when the action set changes and when the buttons go away (resolved, unpaired).

import { useEffect, useRef, useState } from "react";
import type { CSSProperties, JSX } from "react";

import type { ChildActionSet } from "../../shared/types";
import { cancel, speak } from "../tts";
import type { VoiceProfile } from "../tts";

// A little slower than the default, for young listeners.
export const CHILD_VOICE: VoiceProfile = { rate: 0.9, pitch: 1.05 };

const READ_BUTTON_PX = 64;

export interface ActionButtonsProps {
  actionSet: ChildActionSet;
  // Sends the pick. Rejects when the pick failed, so the button shows "retry?".
  onPick: (choiceIndex: number) => Promise<void>;
  voice?: VoiceProfile;
}

interface ChoiceButtonProps {
  label: string;
  index: number;
  picked: boolean;
  disabled: boolean;
  onChoose: (index: number) => Promise<void>;
}

function ChoiceButton(props: ChoiceButtonProps): JSX.Element {
  const { label, index, picked, disabled, onChoose } = props;
  const [busy, setBusy] = useState(false);
  const [errored, setErrored] = useState(false);
  // Set before the await, so two taps in one frame send a single pick.
  const busyRef = useRef(false);
  const isDisabled = busy || disabled;

  function handleClick(): void {
    if (isDisabled || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setErrored(false);
    void (async () => {
      try {
        await onChoose(index);
      } catch {
        setErrored(true);
      } finally {
        busyRef.current = false;
        setBusy(false);
      }
    })();
  }

  return (
    <button
      type="button"
      data-testid={`choice-${index}`}
      aria-pressed={picked}
      disabled={isDisabled}
      onClick={handleClick}
      style={{
        flex: 1,
        minHeight: 80,
        padding: "16px 24px",
        fontSize: 28,
        fontWeight: 700,
        borderRadius: 24,
        border: picked ? "6px solid #f9a825" : errored ? "4px solid #d32f2f" : "none",
        color: "white",
        background: isDisabled && !busy ? "#9aa0a6" : picked ? "#2e7d32" : "#1565c0",
        boxShadow: "0 4px 14px rgba(0,0,0,0.2)",
        cursor: isDisabled ? "default" : "pointer",
        textAlign: "center",
      }}
    >
      {busy ? "..." : label}
      {picked && !busy && <span aria-hidden="true"> &#10003;</span>}
      {errored && (
        <span
          data-testid={`choice-error-${index}`}
          style={{
            marginLeft: 12,
            fontSize: 18,
            background: "#d32f2f",
            borderRadius: 999,
            padding: "2px 10px",
          }}
        >
          retry?
        </span>
      )}
    </button>
  );
}

const READ_BUTTON_STYLE: CSSProperties = {
  width: READ_BUTTON_PX,
  height: READ_BUTTON_PX,
  minWidth: READ_BUTTON_PX,
  flexShrink: 0,
  borderRadius: "50%",
  border: "3px solid #1565c0",
  background: "white",
  color: "#1565c0",
  fontSize: 32,
  fontWeight: 700,
  cursor: "pointer",
  padding: 0,
  boxShadow: "0 2px 6px rgba(0,0,0,0.15)",
};

function ChoiceReadButton(props: { label: string; index: number; voice: VoiceProfile }) {
  const { label, index, voice } = props;
  function handleClick(): void {
    // Interrupt a read still playing (a double tap, another "?") so this one starts cleanly.
    cancel();
    void speak(label, voice).catch(() => undefined);
  }
  return (
    <button
      type="button"
      data-testid={`choice-read-${index}`}
      aria-label={`Read choice: ${label}`}
      onClick={handleClick}
      style={READ_BUTTON_STYLE}
    >
      ?
    </button>
  );
}

export function ActionButtons(props: ActionButtonsProps): JSX.Element {
  const { actionSet, onPick, voice = CHILD_VOICE } = props;
  // One pick in flight at a time across all the buttons.
  const [sending, setSending] = useState(false);
  // A choice still being read when the set changes or the buttons go away must not keep talking.
  useEffect(() => () => cancel(), [actionSet.id]);

  async function choose(index: number): Promise<void> {
    setSending(true);
    try {
      await onPick(index);
    } finally {
      setSending(false);
    }
  }

  return (
    <section
      data-testid="action-buttons"
      aria-label="Choices"
      style={{ maxWidth: 720, margin: "0 auto", padding: 16 }}
    >
      {actionSet.prompt !== "" && (
        <p data-testid="action-prompt" style={{ fontSize: 30, textAlign: "center", margin: 8 }}>
          {actionSet.prompt}
        </p>
      )}
      {actionSet.choices.map((label, index) => (
        <div
          key={`${actionSet.id}-${index}`}
          style={{ display: "flex", alignItems: "center", gap: 16, margin: "14px 0" }}
        >
          <ChoiceButton
            label={label}
            index={index}
            picked={actionSet.my_pick === index}
            disabled={sending}
            onChoose={choose}
          />
          <ChoiceReadButton label={label} index={index} voice={voice} />
        </div>
      ))}
    </section>
  );
}
