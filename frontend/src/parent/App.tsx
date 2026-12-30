// Parent control page: sign-in for now. With no PIN set it shows PIN setup; otherwise PIN login.
// The parent token is kept for the browser session only (sessionStorage) and sent on every API
// call by the shared request wrapper. The setup, lobby and play pages arrive in later steps.

import { useCallback, useEffect, useMemo, useState } from "react";
import type { JSX } from "react";

import { ApiClient, isAbortError } from "../shared/api";
import { PinLogin } from "./components/PinLogin";
import { PinSetup } from "./components/PinSetup";

export type Screen = "loading" | "setup" | "login" | "signed-in" | "error";

// Which screen to show. A stored token is only trusted once the server says a PIN exists (a
// token from before a PIN reset is useless); a token the server refuses is cleared by the
// request wrapper, which then sends the parent back to login.
export function chooseScreen(token: string | null, pinSet: boolean | null): Screen {
  if (pinSet === null) return "loading";
  if (!pinSet) return "setup";
  return token !== null ? "signed-in" : "login";
}

export interface ParentAppProps {
  api?: ApiClient;
}

export default function ParentApp(props: ParentAppProps): JSX.Element {
  const [token, setToken] = useState<string | null>(null);
  const [pinSet, setPinSet] = useState<boolean | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [campaignCount, setCampaignCount] = useState<number | null>(null);

  const api = useMemo(
    () => props.api ?? new ApiClient({ onUnauthorized: () => setToken(null) }),
    [props.api],
  );

  useEffect(() => {
    setToken(api.tokens.get());
    const aborter = new AbortController();
    api
      .getAuthStatus({ signal: aborter.signal })
      .then((status) => setPinSet(status.pin_set))
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setLoadError(err instanceof Error ? err.message : "could not reach the server");
      });
    return () => aborter.abort();
  }, [api]);

  const screen: Screen = loadError !== null ? "error" : chooseScreen(token, pinSet);

  // Signed in: one parent route proves the token works (a refused token returns to login).
  useEffect(() => {
    if (screen !== "signed-in") return;
    const aborter = new AbortController();
    api
      .get<unknown[]>("/api/campaigns", { signal: aborter.signal })
      .then((campaigns) => setCampaignCount(campaigns.length))
      .catch(() => setCampaignCount(null));
    return () => aborter.abort();
  }, [api, screen]);

  const signedIn = useCallback(
    (newToken: string) => {
      api.tokens.set(newToken);
      setPinSet(true);
      setToken(newToken);
    },
    [api],
  );

  const signOut = useCallback(() => {
    api.tokens.clear();
    setToken(null);
  }, [api]);

  switch (screen) {
    case "loading":
      return (
        <main data-page="parent">
          <p>Loading...</p>
        </main>
      );
    case "error":
      return (
        <main data-page="parent">
          <h1>Dollhouses and Dragons</h1>
          <p role="alert">Could not reach the server: {loadError}</p>
        </main>
      );
    case "setup":
      return (
        <main data-page="parent">
          <PinSetup api={api} onSuccess={signedIn} onPinAlreadySet={() => setPinSet(true)} />
        </main>
      );
    case "login":
      return (
        <main data-page="parent">
          <PinLogin api={api} onSuccess={signedIn} onPinNotSet={() => setPinSet(false)} />
        </main>
      );
    case "signed-in":
      return (
        <main data-page="parent">
          <h1>Dollhouses and Dragons</h1>
          <p data-testid="signed-in">
            Signed in.
            {campaignCount !== null && ` Campaigns: ${campaignCount}.`}
          </p>
          <button type="button" onClick={signOut}>
            Sign out
          </button>
        </main>
      );
  }
}
