import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";

import { useAuth } from "../AuthControls.tsx";
import { isAiEndpoint } from "./AiSettingsControls.tsx";

// Persist changed non-secret form values in this tab only. Never restore a service
// activation, a credential edit or an old draft on top of concurrent changes.
function safeField(field: string, value: unknown) {
  if (typeof value === "boolean") return field === "indicatorDevelopmentEnabled" || field === "disableThinking";
  if (typeof value !== "string") return false;
  if (field === "baseUrl" || field === "serviceUrl") {
    return value === "" || (isAiEndpoint(value, field === "serviceUrl")
      && !/[?#@%]/.test(value) && !/(?:token|key|secret|sk-|[a-z0-9]{24})/i.test(new URL(value).pathname));
  }
  if (field === "model") return value.length <= 128 && !/(?:^sk-|[\s?#@]|[a-z0-9]{28})/i.test(value);
  if (field === "retrievalMode") return value === "local" || value === "external";
  return ["dailyLimit", "timeoutMs", "maxTokens", "topK"].includes(field) && /^\d{0,10}$/.test(value);
}

const LIFETIME = 12 * 60 * 60 * 1000;

export function useAiDraft<T extends Record<string, boolean | string>>(
  key: "llm" | "rag" | "quota", ready: boolean, stored: T, draft: T, setDraft: Dispatch<SetStateAction<T>>,
) {
  const { auth } = useAuth();
  const storageKey = auth.user && ready ? `dap:ai-draft:v1:${encodeURIComponent(auth.user)}:${key}` : "";
  const initialized = useRef("");
  const [restored, setRestored] = useState(false);
  const dirty = (Object.keys(stored) as (keyof T)[]).some(field => stored[field] !== draft[field]);
  useEffect(() => {
    if (!storageKey) return;
    try {
      const changes: Record<string, unknown> = {};
      if (initialized.current !== storageKey) {
        initialized.current = storageKey;
        const previous = sessionStorage.getItem(storageKey);
        if (!previous) return;
        const cache = JSON.parse(previous);
        if (cache?.until > Date.now()) {
          for (const [field, value] of Object.entries(cache.changes ?? {})) {
            if (Object.hasOwn(stored, field) && stored[field] === cache.original?.[field]
              && typeof stored[field] === typeof value && safeField(field, value)) changes[field] = value;
          }
        }
        if (Object.keys(changes).length) {
          setDraft(current => ({ ...current, ...changes }));
          setRestored(true);
        } else sessionStorage.removeItem(storageKey);
        return;
      }
      const original: Record<string, unknown> = {};
      for (const field of Object.keys(stored)) {
        if (stored[field] !== draft[field] && safeField(field, draft[field]) && safeField(field, stored[field])) {
          changes[field] = draft[field];
          original[field] = stored[field];
        }
      }
      if (Object.keys(changes).length) {
        sessionStorage.setItem(storageKey, JSON.stringify({ original, changes, until: Date.now() + LIFETIME }));
      } else {
        sessionStorage.removeItem(storageKey);
        setRestored(false);
      }
    } catch {
      // Private browsing or storage limits must never disable configuration.
    }
  }, [draft, setDraft, storageKey, stored]);
  return { restored: dirty && restored, dirty };
}
