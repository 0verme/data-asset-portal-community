// Copyright 2025 Jearhe
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

/**
 * The upstream system field contract is the shared vocabulary for the edit
 * surface and the detail surface. Business metadata is always readable in the
 * public detail. Connection locator metadata (host/db/schema) is
 * profile-dependent: `internal` returns it and it renders under metadata;
 * `strict` omits it and the detail simply does not render the field.
 */
type DetailLocation = "metadata" | "hero" | "schedule";
type UpstreamFieldVisibility = "business" | "connection";
export type UpstreamFieldKey =
 | "id"
 | "abbr"
 | "name"
 | "dbType"
 | "owner"
 | "dept"
 | "status"
 | "desc"
 | "host"
 | "db"
 | "schema"
 | "unloadTimes"
 | "unloadInterval";

export interface UpstreamFieldDefinition {
 key: UpstreamFieldKey;
 editable: boolean;
 detailLocations: readonly DetailLocation[];
 mono?: boolean | undefined;
 visibility?: UpstreamFieldVisibility | undefined;
}

const fieldDefinitions = [
 {
  key: "id",
  editable: true,
  detailLocations: ["metadata"],
  mono: true,
 },
 {
  key: "abbr",
  editable: true,
  detailLocations: ["hero", "metadata"],
  mono: true,
 },
 { key: "name", editable: true, detailLocations: ["hero"] },
 {
  key: "dbType",
  editable: true,
  detailLocations: ["metadata"],
 },
 {
  key: "owner",
  editable: true,
  detailLocations: ["metadata"],
 },
 {
  key: "dept",
  editable: true,
  detailLocations: ["metadata"],
 },
 { key: "status", editable: true, detailLocations: ["hero"] },
 { key: "desc", editable: true, detailLocations: ["hero"] },
 {
  key: "host",
  editable: true,
  detailLocations: ["metadata"],
  visibility: "connection",
  mono: true,
 },
 {
  key: "db",
  editable: false,
  detailLocations: ["metadata"],
  visibility: "connection",
  mono: true,
 },
 {
  key: "schema",
  editable: true,
  detailLocations: ["metadata"],
  visibility: "connection",
  mono: true,
 },
 {
  key: "unloadTimes",
  editable: true,
  detailLocations: ["schedule"],
  mono: true,
 },
 {
  key: "unloadInterval",
  editable: true,
  detailLocations: ["schedule"],
 },
] satisfies readonly UpstreamFieldDefinition[];

const fieldContract: readonly UpstreamFieldDefinition[] = fieldDefinitions.map(
 (definition) =>
  Object.freeze({
   ...definition,
   detailLocations: Object.freeze(definition.detailLocations),
  }),
);

export const UPSTREAM_SYSTEM_FIELD_CONTRACT = Object.freeze(fieldContract);

export const UPSTREAM_EDITABLE_BUSINESS_FIELDS = Object.freeze(
 UPSTREAM_SYSTEM_FIELD_CONTRACT.filter(
  ({ editable, visibility, detailLocations }) =>
   editable && visibility !== "connection" && !detailLocations.includes("schedule"),
 ),
);

export const UPSTREAM_DETAIL_FIELDS = Object.freeze(
 UPSTREAM_SYSTEM_FIELD_CONTRACT.filter(
  ({ detailLocations }) => detailLocations.length > 0,
 ),
);

export const UPSTREAM_DETAIL_METADATA_FIELDS = Object.freeze(
 UPSTREAM_DETAIL_FIELDS.filter(({ detailLocations }) =>
  detailLocations.includes("metadata"),
 ),
);

export const EMPTY_UPSTREAM_VALUE = "—";

export function displayUpstreamValue(value: unknown): string {
 if (value === null || value === undefined) return EMPTY_UPSTREAM_VALUE;
 if (typeof value === "string" && !value.trim()) return EMPTY_UPSTREAM_VALUE;
 return String(value);
}

function isRecord(value: unknown): value is Record<string, unknown> {
 return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function getUpstreamDetailMetadata(
 system: unknown,
): Array<UpstreamFieldDefinition & { value: string }> {
 const source = isRecord(system) ? system : {};
 return UPSTREAM_DETAIL_METADATA_FIELDS.filter((definition) => {
  // Connection metadata is profile-dependent: strict responses omit the
  // field entirely, so the detail must not render an empty placeholder.
  if (definition.visibility !== "connection") return true;
  const raw = source[definition.key];
  return raw !== null && raw !== undefined && String(raw).trim() !== "";
 }).map((definition) => ({
  ...definition,
  value: displayUpstreamValue(source[definition.key]),
 }));
}
