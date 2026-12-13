/** Android share sheet: hands each shared link to `onLink`. Loaded only inside the app. */

import { sharedUrl } from "./share";

/** Returns an unsubscribe. Shares that arrived before this call (cold start) are delivered too. */
export function listenForShares(onLink: (url: string) => void): () => void {
  let active = true;
  let remove: (() => void) | undefined;
  void import("@capgo/capacitor-share-target").then(async ({ CapacitorShareTarget }) => {
    const handle = await CapacitorShareTarget.addListener("shareReceived", (event) => {
      const url = sharedUrl(event);
      if (url && active) onLink(url);
    });
    if (active) remove = () => void handle.remove();
    else void handle.remove();
  });
  return () => {
    active = false;
    remove?.();
  };
}
