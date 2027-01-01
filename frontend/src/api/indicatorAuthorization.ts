import { z } from "zod";
import { API_MODE } from "../config/apiMode.ts";
import { requestRemote } from "./http.ts";

const endpoint = "/system/indicator-authorization";
export const indicatorPurposes = ["ask", "development"] as const;
export type IndicatorPurpose = typeof indicatorPurposes[number];
const attribute = z.enum(["code", "name", "meaning", "formula", "caliber"]);
const label = z.string().min(1).refine(value => value.trim() === value && !/[\r\n]/.test(value));
const unique = (items: string[]) => new Set(items).size === items.length;
const subjects = z.array(label.refine(value => Array.from(value).length <= 128)).max(32).refine(unique);
const purposes = z.array(z.enum(indicatorPurposes)).max(2).refine(unique);
const preview = z.string().regex(/^[a-f0-9]{64}$/);

const capability = z.enum(["configured", "disabled", "unauthorized", "not_published", "not_configured",
  "stale", "unsupported", "unavailable", "model_unavailable"]);
// A demo metric must have a registered source. Multiple sources consume
// multiple slots in the backend's aggregate 256-relation grant budget.
const maxMetricSources = 256;
const authorization = z.object({
  status: z.enum(["unconfigured", "review_required", "pending", "authorized", "published", "unavailable"]),
  preview: preview.optional(),
  serviceUrl: label.refine(value => {
    try {
      const url = new URL(value);
      return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password && !url.search && !url.hash;
    } catch {
      return false;
    }
  }).optional(),
  catalogId: label.optional(),
  users: subjects,
  purposes,
  metrics: z.array(z.object({
    code: label, name: label, attributes: z.array(attribute).refine(keys =>
      unique(keys) && keys.includes("code") && keys.includes("name")),
  })).max(maxMetricSources),
  tables: z.array(z.object({ name: label, fields: z.array(label) })),
  indexGeneration: label.optional(),
  publishedAt: z.iso.datetime({ offset: true }).optional(),
  entityCount: z.number().int().positive().max(maxMetricSources).optional(),
  chunkCount: z.number().int().positive().optional(),
  accountListed: z.boolean().optional(),
  indexReason: z.literal("stale").optional(),
  purposeStatus: z.object({ ask: capability, development: capability }).optional(),
  availability: z.object({ ask: z.boolean(), development: z.boolean() }).optional(),
}).refine(data => {
  if (!!data.users.length !== !!data.purposes.length) return false;
  if (data.status === "pending" && data.users.length) return false;
  if (["authorized", "published"].includes(data.status) && !data.users.length) return false;
  if (data.status === "published") {
    if (!data.indexGeneration || data.indexReason) return false;
    if (data.entityCount !== undefined && data.entityCount !== data.metrics.length) return false;
    if (data.chunkCount !== undefined && data.chunkCount < data.metrics.length) return false;
    if (data.purposeStatus && indicatorPurposes.some(purpose =>
      (data.purposeStatus?.[purpose] === "configured") !== !!data.availability?.[purpose])) return false;
    if (data.accountListed === false && indicatorPurposes.some(purpose => data.availability?.[purpose])) return false;
    return indicatorPurposes.every(purpose => !data.availability?.[purpose] || data.purposes.includes(purpose));
  }
  return !data.indexGeneration && !data.availability && !data.entityCount && !data.chunkCount && !data.publishedAt
    && indicatorPurposes.every(purpose => data.purposeStatus?.[purpose] !== "configured");
});

export type IndicatorAuthorization = z.infer<typeof authorization>;
const decision = z.strictObject({ preview, users: subjects, purposes })
  .refine(data => !!data.users.length === !!data.purposes.length);

export function parseIndicatorAuthorization(response: unknown) {
  return z.object({ data: authorization }).parse(response).data;
}

export function canConfirmAuthorization(data: IndicatorAuthorization): boolean {
  return ["pending", "authorized", "published"].includes(data.status)
    && !!data.preview && !!data.serviceUrl && !!data.catalogId && data.metrics.length > 0;
}

export function canRevokeAuthorization(data: IndicatorAuthorization): boolean {
  if (!data.preview || !data.users.length || !data.purposes.length) return false;
  return canConfirmAuthorization(data)
    || (data.status === "unavailable" && !data.metrics.length && !data.tables.length);
}

export function parseIndicatorUsers(value: string): string[] | null {
  const users = value.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  const result = subjects.safeParse(users);
  return result.success && result.data.length ? result.data : null;
}

export async function readIndicatorAuthorization(signal: AbortSignal) {
  if (API_MODE !== "remote") throw new Error("Remote authorization required.");
  return parseIndicatorAuthorization(await requestRemote(endpoint, {
    signal, cache: "no-store", redirect: "error",
  }));
}

export async function updateIndicatorAuthorization(value: z.infer<typeof decision>, signal: AbortSignal) {
  if (API_MODE !== "remote") throw new Error("Remote authorization required.");
  return parseIndicatorAuthorization(await requestRemote(endpoint, {
    method: "PUT", signal, body: decision.parse(value), redirect: "error", suppressTimeoutPayloadLogging: true,
  }));
}
