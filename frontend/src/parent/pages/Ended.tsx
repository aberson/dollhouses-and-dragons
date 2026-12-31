import { useEffect, useState } from "react";
import type { JSX } from "react";

import { isAbortError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";

import type { CampaignStory } from "../../shared/types";

interface EndedProps {
  api: ApiClient;
  campaignId: string;
  name: string;
  onContinue: () => void;
}

export function Ended({ api, campaignId, name, onContinue }: EndedProps): JSX.Element {
  const [story, setStory] = useState("");
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api.get<CampaignStory>(`/api/campaigns/${campaignId}`, { signal: controller.signal })
      .then((campaign) => setStory(campaign.story_so_far))
      .catch((err: unknown) => { if (!isAbortError(err)) setError(true); });
    return () => controller.abort();
  }, [api, campaignId]);

  return (
    <section style={{ maxWidth: 640, margin: "2rem auto", padding: 16 }}>
      <h1>Session ended</h1>
      <p>{name}</p>
      {story && <><h2>Story so far</h2><p style={{ whiteSpace: "pre-wrap" }}>{story}</p></>}
      {error && <p role="alert">Could not load the saved story.</p>}
      <button type="button" onClick={onContinue}>Set up the next session</button>
    </section>
  );
}
