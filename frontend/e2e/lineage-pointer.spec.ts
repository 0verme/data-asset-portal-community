import { expect, test, type Locator, type Page } from "@playwright/test";
import type { LineageEdgeClickEventDetail, LineageViewerElement, ViewportTransform } from "lineage-viewer";
import type { LineageInitialViewResult } from "../src/api/lineage";
import type { ImpactResult } from "../src/api/lineageImpact";

test.skip(process.env["DAP_LINEAGE_REMOTE_E2E"] !== "1", "Requires the disposable DAP SQLite server");
const root = "table:DEMO:DEMO.A";
const target = "table:DEMO:DEMO.X";
const location = "/lineage?view=table&depth=1&direction=downstream&rootId=" + encodeURIComponent(root);

// Check the rendered layout independently of the query direction and camera zoom.
async function expectFlow(viewer: Locator, direction: "LR" | "TB", links: { source: string; target: string }[]) {
  const nodes = await viewer.evaluate(el => (el as LineageViewerElement).getSceneOverview()!.nodes);
  const byId = new Map(nodes.map(node => [node.id, node]));
  for (const link of links) {
    const from = byId.get(link.source)!;
    const to = byId.get(link.target)!;
    const gap = direction === "LR" ? to.x - from.x - from.width : to.y - from.y - from.height;
    expect(gap, `${link.source} → ${link.target} (${direction})`).toBeGreaterThan(0);
  }
}

async function point(path: Locator, offset = 0) {
  return path.evaluate((element, distance) => {
    const curve = element as SVGPathElement;
    const middle = curve.getTotalLength() / 2;
    const p = curve.getPointAtLength(middle);
    const next = curve.getPointAtLength(middle + 1);
    const dx = next.x - p.x, dy = next.y - p.y;
    const length = Math.hypot(dx, dy);
    const screen = new DOMPoint(p.x - distance * dy / length, p.y + distance * dx / length)
      .matrixTransform(curve.getScreenCTM()!);
    const hit = (curve.getRootNode() as ShadowRoot).elementFromPoint(screen.x, screen.y);
    return { x: screen.x, y: screen.y, hit: hit?.getAttribute("class"), key: hit?.getAttribute("data-edge-key") };
  }, offset);
}

async function clickCurve(page: Page, path: Locator, offset = 0) {
  const p = await point(path, offset);
  expect(p.key).toBe(await path.getAttribute("data-edge-key"));
  expect(p.hit).toContain(offset ? "edge-hit-area" : "table-edge");
  await page.mouse.click(p.x, p.y);
}

declare global {
  interface Window {
    pointerLog: { key: string; id: string | undefined; source: string; target: string }[];
    viewportEvent?: ViewportTransform;
    observeViewerSize: () => void;
  }
}

test("Remote SVG clicks identify parallel facts, preserve zoom on inspect and ignore slow pans", async ({ page }, info) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.addInitScript(() => {
    localStorage.setItem("dap-language", "en-US");
    window.pointerLog = [];
    document.addEventListener("lineage-edge-click", event => {
      const { edgeKey, edge, source, target } = (event as CustomEvent<LineageEdgeClickEventDetail>).detail;
      window.pointerLog.push({ key: edgeKey, id: edge.id, source: source.nodeId, target: target.nodeId });
    });
    document.addEventListener("lineage-viewport-change", event => {
      window.viewportEvent = (event as CustomEvent<ViewportTransform>).detail;
    });
  });
  const request = page.waitForResponse(r => r.url().includes("/api/lineage/initial-view?"));
  await page.goto(location);
  const response = await request;
  expect(new URL(response.url()).searchParams.get("maxNodes")).toBe("100");
  const { graph, bootstrap } = (await response.json()).data as LineageInitialViewResult;
  expect(bootstrap.mode).toBe("persistent");
  expect(graph?.businessFactStatus).toBe("explicit");
  const facts = graph!.edges.filter(edge => edge.sourceId === root && edge.targetId === target);
  expect(facts).toHaveLength(2);
  const viewer = page.locator("lineage-viewer");
  const paths = viewer.locator(`.edge[data-edge-target="${target}"]`);
  await expect(paths).toHaveCount(2);
  await expectFlow(viewer, "LR", graph!.edges.map(edge => ({ source: edge.sourceId, target: edge.targetId })));
  for (const id of [root, target]) {
    await expect(viewer.locator(`[data-node-id="${id}"] circle[part~="node-port"]`).first()).toBeVisible();
  }
  const log = () => page.evaluate(() => window.pointerLog);
  const viewport = () => viewer.evaluate(el => (el as LineageViewerElement).getViewportTransform()!);

  await page.getByRole("button", { name: "Zoom in", exact: true }).click();
  const before = await viewport();
  const p = await point(paths.first());
  await page.mouse.move(p.x, p.y);
  await page.mouse.down();
  await page.mouse.move(p.x + 24, p.y, { steps: 32 });
  await page.mouse.up();
  await expect.poll(async () => (await viewport()).translateX).toBeCloseTo(before.translateX + 24, 1);
  expect(await log()).toEqual([]);
  const panel = page.locator(".lineage-relation");
  for (const [index, offset] of [[0, 0], [1, 4]] as const) {
    await clickCurve(page, paths.nth(index), offset);
    const events = await log();
    expect(events).toHaveLength(index + 1);
    const fact = facts.find(edge => edge.id === events[index]!.id)!;
    expect(events[index]).toEqual({ key: await paths.nth(index).getAttribute("data-edge-key"), id: fact.id, source: root, target });
    await expect(panel).toHaveAttribute("data-relation-id", fact.id);
    for (const text of [fact.sourceId, fact.targetId, fact.kind, fact.programId!, ...fact.viaJobs!]) {
      await expect(panel).toContainText(text);
    }
    const confidenceLabels = new Map([["high", "High"], ["medium", "Medium"], ["low", "Low"], ["unknown", "Unknown"]]);
    await expect(panel.getByText("Confidence", { exact: true }).locator("xpath=following-sibling::dd[1]"))
      .toHaveText(confidenceLabels.get(fact.confidence.toLowerCase()) ?? fact.confidence);
    if (fact.evidence.description) await expect(panel).toContainText(fact.evidence.description);
    // Opening the inspector narrows the canvas. The next screen-space click
    // needs the SVG projection for that width, after the resize notification.
    await expect.poll(() => paths.first().evaluate(el => {
      const svg = (el as SVGPathElement).ownerSVGElement!;
      const box = svg.viewBox.baseVal;
      return Math.round(box.width) === svg.clientWidth && Math.round(box.height) === svg.clientHeight;
    }), { message: "The rendered graph fits the current canvas dimensions" }).toBe(true);
    const { camera, notified } = await viewer.evaluate(el => ({
      camera: (el as LineageViewerElement).getViewportTransform(),
      notified: window.viewportEvent,
    }));
    expect(camera).toEqual(notified);
    expect((await viewport()).scale).toBeCloseTo(before.scale, 5);
    await expect(viewer.locator(".edge[data-inspected]")).toHaveCount(1);
    const projection = await viewer.evaluate(async element => {
      const graph = element as LineageViewerElement;
      const snapshot = await (await graph.exportSvg({ scope: "scene" })).text();
      const xml = new DOMParser().parseFromString(snapshot, "image/svg+xml");
      return Array.from(xml.querySelectorAll("path[marker-end]"), path => path.getAttribute("d"));
    });
    const livePaths = await paths.evaluateAll(edges => edges.map(edge => edge.getAttribute("d")));
    expect(new Set(livePaths).size).toBe(2);
    for (const path of livePaths) expect(projection.filter(d => d === path)).toHaveLength(1);
  }
  const events = await log();
  expect(new Set(events.map(e => e.id))).toEqual(new Set(facts.map(e => e.id)));
  await info.attach("pointer-events.json", { body: JSON.stringify(events, null, 2), contentType: "application/json" });
  await panel.getByRole("button", { name: "DEMO.X" }).click();
  await expect(page.locator(".lineage-picker select")).toHaveValue(target);
  await expect(viewer.locator(".edge[data-inspected]")).toHaveCount(0);
  const keyboard = page.getByRole("button", { name: /ALT_JOB/ });
  await keyboard.focus();
  await page.keyboard.press("Enter");
  await expect(panel).toHaveAttribute("data-relation-id", facts.find(e => e.viaJobs?.includes("ALT_JOB"))!.id);
  await page.keyboard.press("Escape");
  await expect(page.locator("[aria-controls=lineage-inspector]")).toBeFocused();
  expect(await log()).toEqual(events);
});

const highFanOut = "/lineage?view=table&depth=5&direction=downstream&rootId=table:DEMO:DEMO.B";

test.describe("Lineage views on a touch screen", () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });

  for (const width of [390, 481]) {
    test(`lineage actions remain fully visible at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 844 });
      await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
      await page.goto(location);
      await expect(page.locator(".lineage-node-list")).toContainText("DEMO.A");
      await page.evaluate(() => document.fonts.ready);
      // Scroll each group once. Scrolling individual buttons could mask clipping.
      const checkGroup = async (group: Locator, labels: string[]) => {
        await group.scrollIntoViewIfNeeded();
        for (const name of labels) {
          await expect(group.getByRole("button", { name, exact: true })).toBeVisible();
        }
        for (const button of await group.getByRole("button").all()) {
          await expect(button).toBeInViewport({ ratio: 1 });
        }
      };
      await checkGroup(page.locator(".lineage-toolbar"), ["Downstream impact"]);
      await checkGroup(page.locator(".lineage-modes"), ["Show graph"]);
      const header = page.locator(".lineage-card .lineage-card-head");
      const labels = ["Node details"];
      if (await page.evaluate(() => document.fullscreenEnabled)) labels.push("Full screen");
      await checkGroup(header, labels);
      await header.getByRole("button", { name: "Node details", exact: true }).tap();
      await expect(page.locator("#lineage-inspector")).toBeVisible();
    });
  }

  test("tapping the button labels switches from the asset list to the graph and back", async ({ page }) => {
    await page.goto(location);
    const list = page.locator(".lineage-node-list");
    const graph = page.locator("lineage-viewer");
    await expect(list).toContainText("DEMO.A");
    await page.getByRole("button", { name: "查看图谱", exact: true }).tap();
    await expect(graph).toBeVisible();
    await expect(graph.locator(`[data-node-id="${target}"]`)).toBeAttached();
    const links = [{ source: root, target }, { source: root, target: "table:DEMO:DEMO.Y" }];
    await expectFlow(graph, "TB", links);
    // Crossing the breakpoint must reflow the open graph, even on a touch device.
    for (const [width, height, direction] of [[2560, 1440, "LR"], [390, 844, "TB"]] as const) {
      await page.setViewportSize({ width, height });
      await expect.poll(() => graph.evaluate(el => (el as LineageViewerElement).options.direction)).toBe(direction);
      await expectFlow(graph, direction, links);
    }
    await expect(list).toHaveCount(0);
    await page.getByRole("button", { name: "资产清单", exact: true }).tap();
    await expect(list).toContainText("DEMO.A");
    await expect(graph).toHaveCount(0);
  });
});

for (const viewport of [{ width: 390, height: 844 }, { width: 1440, height: 900 }]) {
  test(`downstream impact pages remain visible and navigable at ${viewport.width}px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
    await page.goto(highFanOut);
    const pending = page.waitForResponse(r => new URL(r.url()).pathname === "/api/lineage/impact");
    await page.getByRole("button", { name: "Downstream impact", exact: true }).click();
    const response = await pending;
    expect(response.ok()).toBe(true);
    const data: ImpactResult = (await response.json()).data;
    expect(data.items.length).toBeGreaterThan(20);
    const titles = new Map(data.assets.map(asset => [asset.id, asset.title]));
    const inventory = page.locator(".impact-inventory");
    const pager = inventory.getByRole("navigation");
    const next = pager.getByRole("button", { name: "Next", exact: true });
    const previous = pager.getByRole("button", { name: "Previous", exact: true });
    const verifyPage = async (index: number) => {
      const ids = data.items.slice((index - 1) * 10, index * 10);
      await expect(pager.locator(".dap-table-pagination__page-index"))
        .toHaveText(`${index} / ${Math.ceil(data.items.length / 10)}`);
      await expect(inventory.locator(".impact-list li b")).toHaveText(ids.map(id => titles.get(id)!));
      await pager.scrollIntoViewIfNeeded();
      await expect(previous).toBeInViewport({ ratio: 1 });
      await expect(next).toBeInViewport({ ratio: 1 });
      expect(await inventory.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    };
    await verifyPage(1);
    await expect(previous).toBeDisabled();
    await next.press("Enter");
    await verifyPage(2);
    await next.click();
    await verifyPage(3);
    await previous.click();
    await verifyPage(2);
    await previous.press("Enter");
    await verifyPage(1);
    await expect(previous).toBeDisabled();

    const direction = viewport.width === 390 ? "TB" : "LR";
    const viewer = inventory.locator("lineage-viewer");
    await inventory.locator(".impact-list button").first().click();
    await inventory.getByRole("button", { name: "Show graph", exact: true }).click();
    await expect(viewer.locator(".node")).toHaveCount(data.assets.length);
    await expectFlow(viewer, direction, data.paths);
    await page.getByRole("button", { name: "Show this path", exact: true }).click();
    await expect(viewer.locator(".node")).toHaveCount(2);
    await expectFlow(viewer, direction, [{ source: data.root.id, target: data.items[0]! }]);
  });
}

test("the Remote workbench renders only its bounded result for a high fan-out root", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
  const pending = page.waitForResponse(r => r.url().includes("/api/lineage/initial-view?"));
  await page.goto(highFanOut);
  const response = await pending;
  expect(new URL(response.url()).searchParams.get("maxNodes")).toBe("100");
  const { graph, bootstrap } = (await response.json()).data as LineageInitialViewResult;
  expect(bootstrap.nodeCount).toBeGreaterThan(100);
  expect(graph?.truncated).toBe(true);
  expect(graph?.nodes).toHaveLength(100);
  await expect(page.locator("lineage-viewer .node")).toHaveCount(100);
  await expect(page.locator(".lineage-notice")).toContainText("Results were truncated");
  const viewer = page.locator("lineage-viewer");
  await page.getByRole("button", { name: "Fit entire graph" }).click();
  const scale = () => viewer.evaluate(el => (el as LineageViewerElement).getViewportTransform()!.scale);
  const fitted = await scale();
  expect(fitted).toBeGreaterThan(0);
  expect(fitted).toBeLessThan(0.1);
  await page.getByRole("button", { name: "Zoom in", exact: true }).click();
  expect(await scale()).toBeCloseTo(fitted * 1.2, 5);
  await page.getByRole("button", { name: "Fit entire graph" }).click();
  expect(await scale()).toBeCloseTo(fitted, 5);
  const map = page.getByRole("application", { name: "MiniMap" });
  await expect(map).toBeVisible();
  await map.press("+");
  expect(await scale()).toBeGreaterThan(fitted);
  await map.press("Home");
  expect(await scale()).toBeCloseTo(fitted, 5);
  await expect(viewer.locator('.node[data-node-id="table:DEMO:LEAF_0"] .node-title')).toHaveText("LEAF_0");
  const detail = await viewer.evaluate(el => {
    const v = el as LineageViewerElement;
    const signature = JSON.stringify(v.getSceneOverview()?.nodes);
    const subtitle = v.shadowRoot!.querySelector(".node-subtitle")!;
    const far = getComputedStyle(subtitle).display;
    const selected = v.selectedNodeId;
    v.zoomBy(1 / v.getViewportTransform()!.scale);
    return { far, near: getComputedStyle(subtitle).display, sameSelection: v.selectedNodeId === selected,
      sameGeometry: JSON.stringify(v.getSceneOverview()?.nodes) === signature };
  });
  expect(detail.far).toBe("none");
  expect(detail.near).not.toBe("none");
  expect(detail.sameSelection && detail.sameGeometry).toBe(true);
});

test("a painted curve wins inside an adjacent halo, and field and node clicks stay distinct", async ({ page }) => {
  await page.goto(location);
  const host = page.locator("lineage-viewer");
  await expect(host.locator(".edge").first()).toBeAttached();
  // The production contract has no field rows. Exercise the installed public component
  // independently, without adding any fields to the persisted DAP graph.
  await host.evaluate(() => {
    const probe = document.createElement("lineage-viewer") as LineageViewerElement;
    probe.id = "field-probe";
    probe.style.cssText = "position:fixed;inset:0;width:800px;height:500px;z-index:9999";
    document.body.append(probe);
    const fields = [{ id: "amount" }, { id: "total" }];
    probe.data = {
      nodes: ["a", "b"].map(id => ({ id, label: id, fields })),
      edges: [
        { id: "sum", source: "a", target: "b", sourceField: "amount", targetField: "total" },
        { id: "copy", source: "a", target: "b", sourceField: "total", targetField: "amount" },
      ],
    };
    for (const name of ["lineage-node-click", "lineage-field-click", "lineage-edge-click"]) {
      probe.addEventListener(name, event => {
        const detail = (event as CustomEvent).detail;
        probe.dataset["events"] = JSON.stringify([
          ...JSON.parse(probe.dataset["events"] || "[]"), detail.edge?.id || detail.fieldId || detail.nodeId,
        ]);
      });
    }
  });
  const probe = page.locator("#field-probe");
  for (const field of ["amount", "total"]) {
    const path = probe.locator(`.edge[data-edge-source-field="${field}"]`);
    const p = await path.evaluate(el => {
      const curve = el as SVGPathElement;
      const pt = curve.getPointAtLength(curve.getTotalLength() * 0.45);
      const halo = Array.from((curve.getRootNode() as ShadowRoot).querySelectorAll<SVGPathElement>(".edge-hit-area"))
        .find(hit => hit.dataset["edgeKey"] !== curve.dataset["edgeKey"]);
      const screen = pt.matrixTransform(curve.getScreenCTM()!);
      return { x: screen.x, y: screen.y, overlaps: halo?.isPointInStroke(pt) };
    });
    expect(p.overlaps).toBe(true);
    await page.mouse.click(p.x, p.y);
  }
  const node = probe.locator('.node[data-node-id="a"]');
  await node.locator(".node-title").click();
  await node.locator('.field-row[data-field-id="amount"]').click();
  await expect(probe).toHaveAttribute("data-events", JSON.stringify(["sum", "copy", "a", "amount"]));
});

test("MiniMap zoom survives the first viewer size notification", async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem("dap-language", "en-US");
    const firstSize = new Promise<void>(resolve => { window.observeViewerSize = resolve; });
    const observe = ResizeObserver.prototype.observe;
    ResizeObserver.prototype.observe = function (target, options) {
      if (!target.matches("lineage-viewer")) return observe.call(this, target, options);
      void firstSize.then(() => {
        if (target.isConnected) observe.call(this, target, options);
      });
    };
  });
  await page.goto(location);
  const map = page.getByRole("application", { name: "MiniMap" });
  await expect(map).toBeVisible();
  const viewer = page.locator("lineage-viewer");
  const scale = () => viewer.evaluate(el => (el as LineageViewerElement).getViewportTransform()!.scale);
  const fitted = await scale();
  await map.press("+");
  const zoomed = await scale();
  expect(zoomed).toBeGreaterThan(fitted);
  await viewer.evaluate(el => new Promise<void>(resolve => {
    el.addEventListener("lineage-ready", () => resolve(), { once: true });
    window.observeViewerSize();
  }));
  expect(await scale()).toBe(zoomed);
  await map.press("Home");
  expect(await scale()).toBeCloseTo(fitted, 5);
});

for (const motion of ["reduce", "no-preference"] as const) {
  test(`Viewer host controls, exports and cleanup (${motion})`, async ({ page }) => {
    await page.emulateMedia({ reducedMotion: motion });
    await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
    await page.goto(location);
    const canvas = page.locator("lineage-viewer");
    const map = page.getByRole("application", { name: "MiniMap" });
    await expect(map).toBeVisible();
    const transform = () => canvas.evaluate(el => (el as LineageViewerElement).getViewportTransform()!);
    const fit = await transform();
    await map.press("+");
    await expect.poll(async () => (await transform()).scale).toBeGreaterThan(fit.scale);
    await map.press("Home");
    await map.press("Escape");
    await expect(map).toBeHidden();
    await page.keyboard.press("Enter");
    await expect(map).toBeVisible();
    await canvas.evaluate((el, id) => (el as LineageViewerElement).selectNode(id), root);
    expect(await canvas.evaluate(el => (el as LineageViewerElement).options.semanticZoom)).toBe(true);
    const play = page.getByRole("button", { name: "Trace path", exact: true });
    await play.click();
    if (motion === "reduce") {
      await expect(page.getByText("Showing the static path highlight.")).toBeVisible();
    } else {
      await page.getByRole("button", { name: "Stop trace" }).click();
    }
    await page.getByRole("button", { name: "Replay trace" }).click();
    for (const format of ["SVG", "PNG"]) {
      await page.getByRole("button", { name: "Export", exact: true }).click();
      const download = page.waitForEvent("download");
      await page.getByRole("menuitem", { name: `Loaded graph · ${format}` }).click();
      const file = await download;
      expect(file.suggestedFilename()).toContain("lineage-table_DEMO_DEMO.A-table-loaded-");
      const stream = await file.createReadStream();
      const chunks = [];
      for await (const chunk of stream!) chunks.push(chunk);
      const bytes = Buffer.concat(chunks);
      const result = await page.evaluate(async ({ content, format }) => {
        const image = new Image();
        image.src = `data:image/${format === "PNG" ? "png" : "svg+xml"};base64,${content}`;
        await image.decode();
        return image.width * image.height;
      }, { content: bytes.toString("base64"), format });
      expect(result).toBeGreaterThan(0);
      if (format === "SVG") {
        expect(bytes.toString()).toContain("<path");
        expect(bytes.toString()).toContain("DEMO.A");
      }
    }
    await page.getByRole("button", { name: "Asset list", exact: true }).click();
    await expect(page.locator(".lineage-minimap-slot")).toHaveCount(0);
    await page.getByRole("button", { name: "Show graph" }).click();
    await expect(map).toHaveCount(1);
    expect(await canvas.evaluate(el => (el as LineageViewerElement).options.flowAnimation)).toBe("off");
  });
}

test("pending, forbidden and empty subgraphs have no image or map controls", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
  const refresh = page.getByRole("button", { name: "Refresh", exact: true });
  await page.goto(location);
  await expect(page.getByRole("application", { name: "MiniMap" })).toBeVisible();
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/lineage/initial-view?*", async route => {
    await pending;
    await route.fulfill({ status: 403, json: { detail: "Forbidden" } });
  });
  await refresh.click();
  await expect(page.locator(".lineage-minimap-slot")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Export", exact: true })).toHaveCount(0);
  release();
  await expect(page.locator("lineage-viewer")).toHaveCount(0);
  await page.unroute("**/api/lineage/initial-view?*");
  await page.route("**/api/lineage/initial-view?*", async route => {
    const original = await route.fetch();
    const body = await original.json();
    body.data.graph = null;
    body.data.bootstrap.status = "empty_snapshot";
    await route.fulfill({ json: body });
  });
  await page.reload();
  await expect(page.getByText(/active snapshot has no nodes/i)).toBeVisible();
  await expect(page.locator(".lineage-minimap-slot")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Export", exact: true })).toHaveCount(0);
});

test("switching assets from the stacked inspector keeps its picker visible and moves the graph camera", async ({ page }) => {
  await page.setViewportSize({ width: 820, height: 620 });
  await page.goto(highFanOut);
  const viewer = page.locator("lineage-viewer");
  await expect(viewer.locator(".node")).toHaveCount(100);
  await page.locator("[aria-controls=lineage-inspector]").click();
  const picker = page.locator(".lineage-picker select");
  await expect(picker).toBeInViewport({ ratio: 1 });
  await picker.focus();
  const initialTop = (await picker.boundingBox())!.y;
  for (const id of ["table:DEMO:LEAF_10", "table:DEMO:LEAF_11"]) {
    await picker.selectOption(id);
    await expect(page.locator(".lineage-detail h2")).toContainText(id.split(":").at(-1)!);
    await expect.poll(() => viewer.evaluate(el => (el as LineageViewerElement).selectedNodeId)).toBe(id);
    await expect.poll(() => viewer.evaluate(el => (el as LineageViewerElement).getViewportTransform()?.scale)).toBe(1);
    const offset = await viewer.locator(`.node[data-node-id="${id}"] .node-surface`).evaluate(el => {
      const node = el.getBoundingClientRect();
      const canvas = (el.getRootNode() as ShadowRoot).host.getBoundingClientRect();
      return node.y + node.height / 2 - canvas.y - canvas.height / 2;
    });
    expect(Math.abs(offset)).toBeLessThan(2);
    await expect(picker).toBeFocused();
    await expect(picker).toBeInViewport({ ratio: 1 });
    expect((await picker.boundingBox())!.y).toBeCloseTo(initialTop, 0);
  }
});

test("explicit finder and sidebar navigation keep the selected node visible above a stacked inspector", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 620 });
  await page.goto(highFanOut);
  const viewer = page.locator("lineage-viewer");
  await expect(viewer.locator(".node")).toHaveCount(100);
  const field = page.locator(".lineage-finder input");
  await field.fill("LEAF_10");
  await field.press("ArrowDown");
  await page.keyboard.press("Enter");
  const visible = async (leaf: string) => {
    const id = "table:DEMO:" + leaf;
    await expect.poll(() => viewer.evaluate(el => (el as LineageViewerElement).selectedNodeId)).toBe(id);
    await expect(viewer.locator(`.node[data-node-id="${id}"] .node-surface`)).toBeInViewport({ ratio: 1 });
  };
  await visible("LEAF_10");
  await page.locator('[aria-controls="lineage-inspector"]').click();
  await expect(page.locator(".lineage-picker select")).toBeInViewport();
  await page.locator(".lineage-schema-group button").filter({ hasText: /LEAF_11$/ }).first().click();
  await visible("LEAF_11");
});

test("full screen keeps the truncation notice and uses the entire graph surface", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
  await page.goto(highFanOut);
  const viewer = page.locator("lineage-viewer");
  await expect(viewer.locator(".node")).toHaveCount(100);
  test.skip(!await page.evaluate(() => document.fullscreenEnabled), "Fullscreen API unavailable");
  await page.getByRole("button", { name: "Full screen", exact: true }).click();
  const exit = page.getByRole("button", { name: "Exit full screen", exact: true });
  await expect(exit).toBeVisible();
  await expect(page.locator(".lineage-fullscreen-status")).toContainText(/truncated/i);
  await expect.poll(() => viewer.evaluate(el =>
    Math.abs(el.getBoundingClientRect().bottom - el.closest(".lineage-card")!.getBoundingClientRect().bottom),
  )).toBeLessThan(3);
  await exit.click();
  await expect(page.locator(".lineage-fullscreen-status")).toHaveCount(0);
});

test("find a loaded leaf, focus it at reading size and explore it without losing the original graph", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
  const queries: string[] = [];
  let documents = 0;
  page.on("request", request => {
    if (request.isNavigationRequest() && request.frame() === page.mainFrame()) documents++;
    const path = new URL(request.url()).pathname;
    if (path === "/api/lineage/assets" || path === "/api/lineage/initial-view") queries.push(path);
  });
  await page.goto(highFanOut);
  const viewer = page.locator("lineage-viewer");
  await expect(viewer.locator(".node")).toHaveCount(100);
  const field = page.getByRole("searchbox", { name: "Find in graph" });
  await field.fill("no-such-node");
  await expect(page.getByText("No matches in this graph")).toBeVisible();
  await field.fill("leaf_10");
  await field.press("ArrowDown");
  const match = page.locator(".lineage-node-list button").first();
  await expect(match).toBeFocused();
  await match.press("Enter");
  await expect(page.locator(".lineage-detail h2")).toContainText("LEAF_10");
  const id = await page.locator(".lineage-picker select").inputValue();
  await expect.poll(() => viewer.evaluate(el => (el as LineageViewerElement).selectedNodeId)).toBe(id);
  await expect.poll(() => viewer.evaluate(el => (el as LineageViewerElement).getViewportTransform()?.scale)).toBe(1);
  await expect(viewer.locator(`.node[data-node-id="${id}"] .node-surface`)).toBeInViewport({ ratio: 1 });
  await expect(page.locator(".lineage-neighbors")).toContainText("Truncated");
  await page.getByRole("button", { name: "Asset list", exact: true }).click();
  await expect(field).toHaveValue("leaf_10");
  await page.getByRole("button", { name: "Show graph", exact: true }).click();
  await expect.poll(() => viewer.evaluate(el => (el as LineageViewerElement).getViewportTransform()?.scale)).toBe(1);
  expect(queries).toEqual(["/api/lineage/initial-view"]);
  const previous = page.url();
  await page.getByRole("link", { name: "Set as root" }).click();
  await expect(page.locator(".lineage-card-head").first()).toContainText("LEAF_10");
  expect(new URL(page.url()).searchParams.get("rootId")).toBe(id);
  await page.goBack();
  await expect(page).toHaveURL(previous);
  await expect(viewer.locator(".node")).toHaveCount(100);
  expect(documents).toBe(1);
  expect(queries).toEqual(Array(3).fill("/api/lineage/initial-view"));
});

test("back and forward during a pending root change always check the current publication", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  const roots: string[] = [];
  const versions: (string | null)[] = [];
  let delivered = false;
  await page.route("**/api/lineage/initial-view?*", async route => {
    const response = await route.fetch();
    const body = await response.json();
    const data = body.data;
    const id = data.graph.rootId;
    const params = new URL(route.request().url()).searchParams;
    roots.push(id);
    const first = id === target && versions.length === 0;
    if (id === target) versions.push(params.get("bootstrapVersion"));
    // The graph was read before Back. Simulate a new publication after
    // returning to the original root, so Forward has the same request URL.
    data.bootstrapVersion = "a".repeat(64);
    if (first) {
      await held;
    } else if (id === target) {
      data.bootstrapVersion = "b".repeat(64);
      data.bootstrap.snapshotId = data.graph.snapshot.snapshotId = "next-publication";
      const node = data.graph.nodes.find((n: { id: string }) => n.id === target);
      node.name = node.displayName = "NEXT_PUBLICATION_X";
    }
    await route.fulfill({ json: body });
    if (first) delivered = true;
  });

  await page.goto(location);
  await page.locator("[aria-controls=lineage-inspector]").click();
  await page.locator(".lineage-picker select").selectOption(target);
  const heading = page.locator(".lineage-card-head").first();
  try {
    await page.getByRole("link", { name: "Set as root" }).click();
    await expect.poll(() => versions.length).toBe(1);
    await page.goBack();
    await expect.poll(() => new URL(page.url()).searchParams.get("rootId")).toBe(root);
    await expect.poll(() => roots.length).toBe(3);
    await expect(page.getByRole("button", { name: "Refresh", exact: true })).toBeEnabled();
    await page.goForward();
    await expect.poll(() => roots).toEqual([root, target, root, target]);
    await expect(heading).toContainText("NEXT_PUBLICATION_X");
  } finally {
    release();
  }
  await expect.poll(() => delivered).toBe(true);
  expect(versions).toEqual(["a".repeat(64), "a".repeat(64)]);
  await expect(heading).toContainText("NEXT_PUBLICATION_X");
});

test("parallel evidence belongs to one neighbor and can return to its node", async ({ page }) => {
  await page.goto(location);
  await page.getByRole("searchbox", { name: "在图中查找资产" }).fill("DEMO.A");
  await page.locator(".lineage-node-list button").click();
  const peers = page.locator(".lineage-peer");
  await expect(peers).toHaveCount(2);
  const x = peers.filter({ hasText: "DEMO.X" });
  await expect(x.locator(".lineage-evidence")).toHaveCount(2);
  await x.getByRole("button", { name: /ALT_JOB/ }).click();
  await expect(page.locator(".lineage-relation")).toContainText("ALT_JOB");
  await page.getByRole("button", { name: "返回节点详情" }).click();
  await expect(page.locator(".lineage-picker select")).toHaveValue(root);
  await x.locator(".lineage-peer-name").click();
  await expect(page.locator(".lineage-picker select")).toHaveValue(target);
  await expect(page.locator(".lineage-neighbors")).toContainText("直接上游 · 1");
});

test("only a confirmed catalog identity exposes columns and the target-name mapping filter", async ({ page }) => {
  // The pointer snapshot replaces retail lineage. Supply a single node while keeping the real seeded catalog.
  const name = "DWD_TRADE_ORDER";
  let schema = "other";
  let catalogReads = 0;
  const pages: URL[] = [];
  const expanded: string[] = [];
  page.on("request", r => {
    const url = new URL(r.url());
    if (url.pathname === "/api/assets/tables/" + name + "/catalog") catalogReads++;
    else if (/^\/api\/assets\/\d+\/catalog$/.test(url.pathname)) pages.push(url);
    else if (/^\/api\/assets\/(?:tables\/[^/]+|\d+)(?:\/fields)?$/.test(url.pathname)) expanded.push(url.pathname);
  });
  await page.route("**/api/lineage/initial-view?*", async route => {
    const response = await route.fetch();
    const body = await response.json();
    const graph = body.data.graph;
    graph.nodes[0] = { ...graph.nodes[0], name, schema, displayName: name, attributes: {} };
    await route.fulfill({ json: body });
  });
  await page.goto(location);
  await page.locator("[aria-controls=lineage-inspector]").click();
  await expect(page.locator(".lineage-detail")).toContainText("未关联可确认的目录资产");
  await expect(page.locator(".lineage-catalog")).toHaveCount(0);
  schema = "dwd";
  await page.getByRole("button", { name: "刷新", exact: true }).click();
  const summary = page.locator(".lineage-catalog summary");
  await expect(summary).toBeVisible();
  await page.getByRole("button", { name: "刷新", exact: true }).click();
  await expect.poll(() => catalogReads).toBe(3);
  expect(pages).toHaveLength(0);
  const title = await summary.innerText();
  await summary.click();
  await expect(page.locator(".lineage-catalog li").first()).toBeVisible();
  const input = page.locator(".lineage-catalog input");
  await input.fill("NO_SUCH_COLUMN");
  await expect(page.locator(".lineage-catalog")).toContainText("没有匹配的字段");
  await expect(summary).toHaveText(title);
  await input.fill("ORDER_ID");
  await expect(page.locator(".lineage-catalog li")).toHaveCount(1);
  await expect(page.locator(".lineage-catalog li")).toContainText("order_id");
  await page.locator(".lineage-evidence").first().click();
  await page.getByRole("button", { name: "返回节点详情" }).click();
  await expect(input).toHaveValue("ORDER_ID");
  await expect(page.locator(".lineage-evidence").first()).toBeFocused();
  expect(catalogReads).toBe(3);
  expect(expanded).toEqual([]);
  expect(pages.map(url => url.searchParams.get("keyword") ?? "")).toEqual(["", "NO_SUCH_COLUMN", "ORDER_ID"]);
  for (const { searchParams } of pages) {
    expect(searchParams.get("view")).toBe("lineage");
    expect(searchParams.get("pageSize")).toBe("25");
    expect(searchParams.get("page")).toBe("1");
  }
  const mappings = page.waitForResponse(r => new URL(r.url()).pathname === "/api/field-mappings/fields");
  await page.getByRole("link", { name: "按目标表名查登记映射" }).click();
  expect(new URL((await mappings).url()).searchParams.get("targetTable")).toBe(name);
  await expect(page.locator(".fm-context-bar")).toContainText(name);
  await expect(page.locator(".fm-context-bar")).not.toContainText("指定源系统");
  const filter = page.getByRole("region", { name: "查询条件" });
  const targetName = filter.getByLabel("目标表", { exact: true });
  if (!await targetName.isVisible()) await filter.getByRole("button", { name: "展开" }).click();
  await targetName.fill("DWD_MEMBER");
  await filter.getByRole("button", { name: "查询", exact: true }).click();
  await expect(page.locator(".fm-context-bar")).toContainText("DWD_MEMBER");
  await expect(page).toHaveURL(/dwfTable=DWD_MEMBER/);
  await targetName.fill("");
  await filter.getByRole("button", { name: "查询", exact: true }).click();
  await expect(page.locator(".fm-context-bar")).toHaveCount(0);
});

test("a denied snapshot search clears the visible graph and sidebar, unlike a transient error", async ({ page }) => {
  await page.goto(location);
  await page.locator("[aria-controls=lineage-inspector]").click();
  const input = page.locator("#lineage-node-name");
  let status = 503;
  await page.route("**/api/lineage/assets?*", route => route.fulfill({ status, json: { message: "Fixture failure" } }));
  await input.fill("DEMO.A");
  await input.press("Enter");
  await expect(page.locator("#lineage-query-status")).toContainText("Fixture failure");
  await expect(page.locator("lineage-viewer")).toBeVisible();
  status = 403;
  await input.press("Enter");
  await expect(page.locator("lineage-viewer, .lineage-detail, .lineage-schema-group, .lineage-snapshot-info dd[title]")).toHaveCount(0);
  await expect(page.getByRole("alert")).toContainText("Fixture failure");
});

test("field catalog retries from the first page after a changed binding or overlapping append", async ({ page }) => {
  const asset = { assetId: 42, name: "DIM_EXAMPLE", schema: "sales" };
  await page.route("**/api/lineage/initial-view?*", async route => {
    const body = await (await route.fetch()).json();
    const graph = body.data.graph;
    graph.nodes[0] = { ...graph.nodes[0], name: asset.name, schema: asset.schema,
      displayName: asset.name, attributes: { assetId: asset.assetId } };
    await route.fulfill({ json: body });
  });
  const pages: number[] = [];
  await page.route(url => url.pathname === "/api/assets/42/catalog", route => {
    const query = new URL(route.request().url()).searchParams;
    if (!query.has("view")) return route.fulfill({ json: { ...asset, fieldCount: 27 } });
    const number = Number(query.get("page"));
    pages.push(number);
    const items = Array.from({ length: number === 1 ? 25 : 1 }, (_, i) => {
      const fieldId = number === 1 ? i + 1 : pages.length === 4 ? 25 : 26;
      return { assetId: 42, fieldId, name: "column_" + fieldId, type: "INTEGER", cn: "", description: "" };
    });
    return route.fulfill({ json: {
      ...asset, schema: pages.length === 2 ? "other" : asset.schema, items, total: 26, pageSize: 25, page: number,
    } });
  });
  await page.goto(location);
  await page.locator("[aria-controls=lineage-inspector]").click();
  const catalog = page.locator(".lineage-catalog");
  await expect(catalog.locator("summary")).toContainText("27");
  await catalog.locator("summary").click();
  await expect(catalog.locator("summary")).toContainText("26");
  for (let attempt = 0; attempt < 2; attempt++) {
    await expect(catalog.locator("li strong")).toHaveCount(25);
    await catalog.getByRole("button", { name: "显示更多字段" }).click();
    await expect(catalog.getByRole("alert")).toContainText("资产目录查询失败");
    await expect(catalog.locator("li")).toHaveCount(0);
    await catalog.getByRole("button", { name: "重新加载" }).click();
  }
  await catalog.getByRole("button", { name: "显示更多字段" }).click();
  await expect(catalog.locator("li strong")).toHaveCount(26);
  await expect(catalog.locator("li strong").last()).toHaveText("column_26");
  expect(pages).toEqual([1, 2, 1, 2, 1, 2]);
});


test("snapshot details distinguish current graph from totals and confirmed wide catalog links survive retries", async ({ page }) => {
  const assetId = "9007199254740993";
  const fieldId = "9007199254740995";
  const asset = { name: "DIM_WIDE", schema: "sales", assetId };
  let reads = 0;
  await page.route("**/api/lineage/initial-view?*", async route => {
    const body = await (await route.fetch()).json();
    const { graph, bootstrap } = body.data;
    bootstrap.snapshotName = "Fixture-wide-snapshot";
    bootstrap.nodeCount = 327;
    graph.nodes[0] = { ...graph.nodes[0], name: asset.name, schema: asset.schema,
      displayName: asset.name, attributes: { assetId } };
    await route.fulfill({ json: body });
  });
  await page.route(url => url.pathname === "/api/assets/" + assetId + "/catalog", route => {
    if (++reads === 1) return route.fulfill({ status: 503, json: { error: { message: "retry fixture" } } });
    const fields = new URL(route.request().url()).searchParams.get("view") === "lineage";
    const data = fields ? { ...asset, page: 1, pageSize: 25, total: 1, items: [
      { assetId, fieldId, name: "sku", cn: "商品", type: "INTEGER" },
    ] } : { ...asset, fieldCount: 1 };
    return route.fulfill({ contentType: "application/json", body: JSON.stringify(data).replace(/"(9\d{15})"/g, "$1") });
  });
  await page.goto(location);
  await page.locator(".lineage-snapshot-trigger").click();
  const dialog = page.getByRole("dialog", { name: "快照信息" });
  await expect(dialog).toContainText("Fixture-wide-snapshot");
  await expect(dialog.locator(".lineage-snapshot-facts")).toContainText("327");
  await expect(dialog.locator(".lineage-snapshot-scope")).toContainText("当前子图");
  await page.keyboard.press("Escape");
  await page.locator("[aria-controls=lineage-inspector]").click();
  await page.locator(".lineage-detail").getByRole("button", { name: "重新加载" }).click();
  const catalog = page.locator(".lineage-catalog");
  await catalog.locator("summary").click();
  await expect(catalog.getByRole("link", { name: "sku", exact: true })).toHaveAttribute(
    "href", "/data-warehouse/DIM_WIDE?assetId=" + assetId + "&fieldId=" + fieldId);
  expect(reads).toBe(3);
});
