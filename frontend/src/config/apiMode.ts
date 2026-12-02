/** Vite resolves the mode once for the whole bundle or dev server. */
// Direct Node unit tests run without Vite. Only a Vite-selected Mock mode
// enables the bundled demo AI provider.
export const VITE_API_MODE = typeof import.meta.env === "undefined" ? undefined : import.meta.env.VITE_API_MODE;
export const API_MODE = VITE_API_MODE ?? "mock";
