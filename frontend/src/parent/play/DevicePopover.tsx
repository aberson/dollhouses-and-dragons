import { useEffect, useState } from "react";
import type { ApiClient } from "../../shared/api";
import { SeatAvatar } from "../../child/components/SeatHeader";
import type { ChildSeat, PairingCode } from "../../shared/types";

interface Props {
  api: ApiClient;
  seat: string;
  label: string;
  person?: ChildSeat | null;
  connected: boolean;
  open: boolean;
  toggle: () => void;
  refresh: () => void;
}

export function DevicePopover({ api, seat, label, person, connected, open, toggle, refresh }: Props) {
  const [code, setCode] = useState<PairingCode | null>(null);
  const [now, setNow] = useState(Date.now);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { if (connected) setCode(null); }, [connected]);
  useEffect(() => {
    if (!open || !code) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, [open, code]);
  const remaining = code ? Math.max(0, Math.ceil((Date.parse(code.expires_at) - now) / 1000)) : 0;
  async function issue() {
    setBusy(true);
    setError("");
    try {
      const result = await api.post<PairingCode>("/api/auth/pairing-codes", { seat });
      setNow(Date.now());
      setCode(result);
      refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not get a new code.");
    } finally {
      setBusy(false);
    }
  }
  return <>
    <button className="device-chip" data-connected={connected} aria-label={label} aria-expanded={open}
      title={connected ? "Tablet connected" : "Not connected"} onClick={toggle}>
      {person && <SeatAvatar api={api} seat={{ ...person, name: person.name ?? label }} size={18} testId={`device-face-${seat}`} />}
      {person?.name ?? label}
    </button>
    {open && <section className="play-pop" role="dialog" aria-label={label + " tablet"}>
      <h2>{label}</h2><p>{connected ? "Connected" : "Not connected"}</p>
      {code && !connected && (remaining > 0
        ? <p>Code <strong>{code.code}</strong> &middot; {Math.floor(remaining / 60)}:{String(remaining % 60).padStart(2, "0")} left</p>
        : <p>Code expired</p>)}
      <button disabled={busy} onClick={() => void issue()}>New code</button>
      <button onClick={toggle}>Close</button>
      {error && <p role="alert">{error}</p>}
    </section>}
  </>;
}
