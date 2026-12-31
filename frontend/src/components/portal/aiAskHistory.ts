import { businessEvidenceLink, type AiAskResponse } from "../../api/aiAsk.ts";
import { createAiAskExecutionReader, parseAiAskExecutionEvent, type AiAskExecutionEvent } from "../../api/aiAskExecution.ts";

// Each browser history entry owns its completed turn. URLs remain ordinary search deep links.
const KEY = "dapCompletedAskV1";

export function hasCompletedAskFor(owner: string): boolean {
  return window.history.state?.[KEY]?.owner === owner;
}

export function clearCompletedAsk(): void {
  if (!window.history.state?.[KEY]) return;
  const state = { ...window.history.state };
  delete state[KEY];
  window.history.replaceState(state, "");
}

function answerFor(frame: AiAskExecutionEvent) {
  return frame.event === "answer" ? frame.data?.["response"] as AiAskResponse | undefined : undefined;
}

export function isIndicatorAnswer(frame: AiAskExecutionEvent): boolean {
  return !!answerFor(frame)?.candidates?.some(candidate => candidate.indicatorReference);
}

export function hasBusinessAnswer(events: AiAskExecutionEvent[]): boolean {
  return events.some(frame => frame.data?.choices || isIndicatorAnswer(frame)
    || answerFor(frame)?.citations?.some(businessEvidenceLink));
}

export function saveCompletedAsk(owner: string, query: string, scope: string, events: AiAskExecutionEvent[]): void {
  // A publication-bound answer must not be replayed from browser history.
  if (hasBusinessAnswer(events)) {
    clearCompletedAsk();
    return;
  }
  const frames = events.map(({ event, requestId, stepId, timestamp, message, data }) => {
    let payload = data;
    if (event === "answer") {
      // statisticalResult is derived by the parser. Only store its authoritative input.
      const response = { ...(data?.["response"] as AiAskResponse) };
      delete response.statisticalResult;
      payload = { response };
    }
    return { event, data: JSON.stringify({ request_id: requestId, step_id: stepId, timestamp, message, data: payload }) };
  });
  try {
    window.history.replaceState({ ...window.history.state, [KEY]: { owner, query, scope, frames } }, "");
  } catch {
    // Some browsers limit history state size. Keep the active answer visible.
  }
}

export function readCompletedAsk(owner: string, query: string, scope: string) {
  const saved = window.history.state?.[KEY];
  if (!saved || saved.owner !== owner || saved.query !== query || saved.scope !== scope || !Array.isArray(saved.frames)) {
    return null;
  }
  try {
    const events: AiAskExecutionEvent[] = saved.frames.map(parseAiAskExecutionEvent);
    const reader = createAiAskExecutionReader();
    events.forEach(reader.accept);
    const result = reader.finish();
    if (result.status !== "completed" || "development" in result.response) return null;
    if (hasBusinessAnswer(events)) return null;
    return { events, response: result.response, status: result.status };
  } catch {
    // A history entry from an incompatible version falls back to the query in the URL.
    return null;
  }
}
