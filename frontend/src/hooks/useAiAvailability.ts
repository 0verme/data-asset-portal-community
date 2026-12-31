import { useEffect, useEffectEvent, useState } from "react";
import { flushSync } from "react-dom";

import { getAiAskAvailability, type AiAskAvailability } from "../api/aiAsk.ts";
import type { ApiHttpError } from "../api/http.ts";
import type { UseAuthSessionResult } from "./useAuthSession.ts";

const REFRESH = "app:refresh-ai-availability";
export const AI_ACCESS_LOST = "app:ai-access-lost";

export function refreshAiAvailability() {
  window.dispatchEvent(new Event(REFRESH));
}

export interface AiAvailability {
  status: AiAskAvailability | undefined;
  failed: boolean;
}

const loading: AiAvailability = { status: undefined, failed: false };

// The shell owns a single poll for both the workspace and the portal. A
// remounted session must never render the previous owner's grant, even once.
export function useAiAvailability(owner: string | null, revalidate: UseAuthSessionResult["revalidateSession"]): AiAvailability {
  const [snapshot, setSnapshot] = useState<AiAvailability & { owner: string }>();
  const checkOwner = useEffectEvent((request: AbortController, status: AiAskAvailability) =>
    revalidate(request.signal, () => {
      // AppSession will request its own status after the identity change.
      request.abort();
      window.dispatchEvent(new Event(AI_ACCESS_LOST));
    }, !!status.indicatorAskScope || status.indicatorDevelopmentScope?.startsWith("signed_in:")));

  useEffect(() => {
    setSnapshot(undefined);
    if (owner === null) return;
    let controller: AbortController | undefined;
    let timer: number | undefined;
    const onCapability = (status?: AiAskAvailability) => {
      setSnapshot({ owner, status, failed: status === undefined });
    };
    function stop() {
      window.clearTimeout(timer);
      controller?.abort();
    }
    function refresh() {
      stop();
      const request = new AbortController();
      controller = request;
      void getAiAskAvailability(request.signal).then(async status => {
        if (!request.signal.aborted) await checkOwner(request, status);
        if (request.signal.aborted) return;
        onCapability(status);
      }).catch((error: unknown) => {
        if (request.signal.aborted) return;
        const code = (error as ApiHttpError | null)?.status;
        if (code === 401 || code === 403) {
          window.dispatchEvent(new Event(AI_ACCESS_LOST));
          onCapability({ enabled: false });
          return;
        }
        onCapability();
      }).finally(() => {
        if (!request.signal.aborted) timer = window.setTimeout(refresh, 15000);
      });
    }
    function invalidate() {
      setSnapshot(undefined);
      refresh();
    }
    function leave() {
      stop();
      // A page restored from the back-forward cache needs fresh entry and
      // execution permissions. Keep the ordinary Ask history flow intact.
      setSnapshot(current => current?.status?.indicatorDevelopmentVisible || current?.status?.indicatorAskScope
        ? { ...current, status: { enabled: current.status.enabled } } : current);
    }
    function onPageHide() {
      flushSync(leave);
    }
    function onVisibility() {
      if (document.hidden) leave();
      else refresh();
    }
    refresh();
    window.addEventListener(REFRESH, invalidate);
    window.addEventListener("pageshow", refresh);
    window.addEventListener("focus", refresh);
    window.addEventListener("pagehide", onPageHide);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      stop();
      window.removeEventListener(REFRESH, invalidate);
      window.removeEventListener("pageshow", refresh);
      window.removeEventListener("focus", refresh);
      window.removeEventListener("pagehide", onPageHide);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [owner]);

  return owner !== null && owner === snapshot?.owner ? snapshot : loading;
}
