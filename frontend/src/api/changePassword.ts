import { z } from "zod";
import { requestRemote } from "./http.ts";

const response = z.object({ message: z.string().min(1) });
const problem = z.object({ payload: z.object({ error: z.object({ code: z.string() }) }) });

// Never show a server-supplied error string in a credential form.
export function passwordProblem(error: unknown) {
  switch (problem.safeParse(error).data?.payload.error.code) {
    case "INVALID_PASSWORD_CHANGE": return "invalid";
    case "PASSWORD_UNCHANGED": return "unchanged";
    case "CURRENT_PASSWORD_INCORRECT": return "incorrect";
    case "DEMO_PASSWORD_CHANGE_DISABLED": return "demo";
    case "TOO_MANY_LOGIN_ATTEMPTS": return "rateLimit";
    case "PASSWORD_CHANGE_CONFLICT": return "conflict";
    default: return "failure";
  }
}

export async function changePassword(currentPassword: string, newPassword: string, signal: AbortSignal, owner: string) {
  if (import.meta.env?.VITE_API_MODE === "mock") throw new Error("Password changes require the remote API");
  response.parse(await requestRemote("/auth/change-password", {
    headers: { "X-DAP-Account": encodeURIComponent(owner) },
    method: "POST", body: { currentPassword, newPassword }, signal, cache: "no-store",
    suppressTimeoutPayloadLogging: true,
  }));
}
