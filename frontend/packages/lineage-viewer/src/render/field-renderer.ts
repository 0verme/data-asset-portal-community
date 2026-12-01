import type { RenderNode } from "./types.js";
import { fieldRowCenterAt, fieldRowHeight, nodeHeaderHeight } from "./node-metrics.js";
import { createSvgElement, textBox } from "./svg-dom.js";

export class FieldRenderer {
  render(group: SVGGElement, item: RenderNode): void {
    const fields = item.node.fields;
    if (fields === undefined || fields.length === 0) return;
    const header = nodeHeaderHeight(item.node);
    const separator = createSvgElement("line");
    separator.setAttribute("class", "field-separator");
    separator.setAttribute("x1", "0");
    separator.setAttribute("x2", String(item.width));
    separator.setAttribute("y1", String(header));
    separator.setAttribute("y2", String(header));
    group.append(separator);

    const fieldGroup = createSvgElement("g");
    fieldGroup.setAttribute("class", "fields");
    for (const [index, field] of fields.entries()) {
      const row = createSvgElement("g");
      row.setAttribute("class", "field-row");
      row.setAttribute("data-field-id", field.id);
      const center = fieldRowCenterAt(header, index);
      const top = center - fieldRowHeight / 2;
      const box = textBox(top, item.width, fieldRowHeight);
      const columns = document.createElement("div");
      columns.className = "field-columns";
      columns.title = fieldTooltip(field);
      const label = document.createElement("span");
      label.className = "field-name";
      label.textContent = field.label ?? field.id;
      columns.append(label);
      if (field.dataType) {
        const dataType = document.createElement("span");
        dataType.className = "field-data-type";
        dataType.textContent = field.dataType;
        columns.append(dataType);
      }
      box.append(columns);
      row.append(box);
      row.append(
        createAnchor(field.id, "left", 0, center),
        createAnchor(field.id, "right", item.width, center),
      );
      fieldGroup.append(row);
    }
    group.append(fieldGroup);
  }
}

function createAnchor(
  fieldId: string,
  side: "left" | "right",
  x: number,
  y: number,
): SVGCircleElement {
  const anchor = createSvgElement("circle");
  anchor.setAttribute("class", `field-anchor field-anchor-${side}`);
  anchor.setAttribute("data-field-id", fieldId);
  anchor.setAttribute("data-port-side", side);
  anchor.setAttribute("cx", String(x));
  anchor.setAttribute("cy", String(y));
  anchor.setAttribute("r", "2.25");
  return anchor;
}

function fieldTooltip(field: NonNullable<RenderNode["node"]["fields"]>[number]): string {
  const label = field.label ?? field.id;
  const heading = field.dataType === undefined ? label : `${label} (${field.dataType})`;
  return field.description === undefined ? heading : `${heading}\n${field.description}`;
}
