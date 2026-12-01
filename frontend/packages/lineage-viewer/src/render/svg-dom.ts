const svgNs = "http://www.w3.org/2000/svg";

export function createSvgElement<K extends keyof SVGElementTagNameMap>(
  name: K,
): SVGElementTagNameMap[K] {
  return document.createElementNS(svgNs, name);
}

// Native CSS ellipsis follows the host font, including web fonts loaded after render.
export function textBox(y: number, width: number, height: number): SVGForeignObjectElement {
  const box = createSvgElement("foreignObject");
  box.setAttribute("y", String(y));
  box.setAttribute("width", String(width));
  box.setAttribute("height", String(height));
  return box;
}
