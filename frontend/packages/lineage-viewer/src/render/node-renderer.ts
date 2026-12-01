import type { RenderNode } from "./types.js";
import { assetPresentation, metadataString } from "./asset-icon.js";
import { FieldRenderer } from "./field-renderer.js";
import { nodeHeaderHeight } from "./node-metrics.js";
import { createSvgElement, textBox } from "./svg-dom.js";

const statusMarks = {
  success: "m3 8 3.2 3.3L13 4.8",
  warning: "m8 2 6.2 11H1.8z M8 6v3 M8 11v.1",
  error: "M4 4l8 8 M12 4l-8 8",
  muted: "M3 8h10",
};

export class NodeRenderer {
  private readonly fieldRenderer = new FieldRenderer();

  render(item: RenderNode): SVGGElement {
    const { node, width, height } = item;
    const group = createSvgElement("g");
    group.setAttribute("class", "node");
    group.setAttribute("transform", `translate(${item.x} ${item.y})`);
    group.setAttribute("data-node-id", item.id);
    if (item.rank !== undefined) group.setAttribute("data-node-layer", String(item.rank));
    if (node.type) group.setAttribute("data-node-type", node.type);
    if (node.status) group.setAttribute("data-node-status", node.status);

    const surface = createSvgElement("rect");
    surface.setAttribute("class", "node-surface");
    surface.setAttribute("width", String(width));
    surface.setAttribute("height", String(height));
    const { name, glyph } = assetPresentation(node);
    const context = [
      ...new Set([name, metadataString(node, "schema"), node.layer].filter(Boolean)),
    ].join(" · ");
    const fullTitle = [
      metadataString(node, "fullLabel") ?? node.label,
      metadataString(node, "fullSubtitle") ?? node.subtitle,
      context,
      node.status !== "default" ? node.status : undefined,
    ]
      .filter(Boolean)
      .join("\n");
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", fullTitle);
    const headerHeight = node.fields?.length ? nodeHeaderHeight(node) : height;
    const header = textBox(0, width, headerHeight);
    const copy = document.createElement("div");
    copy.className = context ? "node-heading" : "node-heading inline-icon";
    copy.title = fullTitle;
    if (context) copy.dataset["context"] = context;
    copy.append(textLine("node-title", node.label));
    if (node.subtitle) copy.append(textLine("node-subtitle", node.subtitle));
    header.append(copy);
    group.append(surface, header);

    // Keep glyphs centered on their text line even for a custom minimum height.
    const contentHeight = (context ? 16 : 0) + 20 + (node.subtitle ? 16 : 0);
    const iconY = (headerHeight - contentHeight) / 2 + (context ? 1 : 3);
    if (width >= 36 && iconY >= 0) {
      group.append(mark("asset-icon", glyph, 12, iconY));
      if (node.status && node.status !== "default") {
        const disc = createSvgElement("circle");
        disc.setAttribute("class", "status-disc");
        disc.setAttribute("cx", String(width - 19));
        disc.setAttribute("cy", String(iconY + 7));
        disc.setAttribute("r", "8");
        group.append(disc, mark("status-mark", statusMarks[node.status], width - 26, iconY));
      }
    }
    this.fieldRenderer.render(group, item);
    return group;
  }
}

function textLine(className: string, value: string): HTMLDivElement {
  const line = document.createElement("div");
  line.className = className;
  line.textContent = value;
  return line;
}

function mark(className: string, path: string, x: number, y: number): SVGPathElement {
  const icon = createSvgElement("path");
  icon.setAttribute("class", className);
  icon.setAttribute("d", path);
  icon.setAttribute("transform", `translate(${x} ${y}) scale(.875)`);
  icon.setAttribute("aria-hidden", "true");
  return icon;
}
