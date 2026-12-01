import type { LineageNode } from "../schema/types.js";

// Each glyph is a single path on the same 16-unit grid.
const glyphs = {
  table: "M2 3h12v10H2z M2 6.5h12 M6 6.5V13",
  view: "M1 8q7-10 14 0Q8 18 1 8z M10 8a2 2 0 1 0-4 0 2 2 0 0 0 4 0z",
  field: "M4 2.5h8v11H4z M4 6h8 M4 9.5h8",
  dataset: "m1.5 5 6.5-3 6.5 3L8 8z M1.5 8l6.5 3 6.5-3 M1.5 11l6.5 3 6.5-3",
  database:
    "M2.5 4.5a5.5 2.5 0 1 0 11 0 5.5 2.5 0 1 0-11 0z M2.5 4.5v7c0 3.4 11 3.4 11 0v-7 M2.5 8c0 3.4 11 3.4 11 0",
  file: "M3 1.5h6.5L13 5v9.5H3z M9 1.5v4h4",
  job: "M2 3h12v10H2z M5 6l2 2-2 2 M8.5 10H11",
  report: "M2 2.5h12v11H2z M5 10.5V8 M8 10.5v-5 M11 10.5V7",
  metric: "M1.5 9h3l2-6 3 10 2-6h3",
  api: "M5 4 1.5 8 5 12 M11 4l3.5 4-3.5 4 M9.5 2.5l-3 11",
  unknown: "m8 1.5 6 3.25v6.5L8 14.5l-6-3.25v-6.5z M2 4.75 8 8l6-3.25 M8 8v6.5",
};
export function metadataString(node: LineageNode, key: string): string | undefined {
  const value = node.metadata?.[key];
  return typeof value === "string" ? value : undefined;
}
export function assetPresentation(node: LineageNode) {
  const kind = metadataString(node, "kind");
  const name =
    !node.type || node.type === "custom" || node.type === "dataset" ? kind || node.type : node.type;
  const key = name?.trim().toLowerCase() ?? "";
  const glyph = Object.hasOwn(glyphs, key)
    ? glyphs[key as keyof typeof glyphs]
    : node.type === "dataset"
      ? glyphs.dataset
      : glyphs.unknown;
  return { name, glyph };
}
