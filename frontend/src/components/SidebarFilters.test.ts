import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const commonSidebarPath = fileURLToPath(
	new URL("./sidebar/common/SidebarFilterGroup.tsx", import.meta.url),
);
const statusSidebarPath = fileURLToPath(
	new URL("./sidebar/common/StatusFilterGroup.tsx", import.meta.url),
);
const assetSidebarPath = fileURLToPath(
	new URL("./sidebar/AssetSidebar.tsx", import.meta.url),
);
const upstreamSidebarPath = fileURLToPath(
	new URL("./sidebar/UpstreamSidebar.tsx", import.meta.url),
);
const reportSidebarPath = fileURLToPath(
	new URL("./sidebar/ReportSidebar.tsx", import.meta.url),
);
const apiSidebarPath = fileURLToPath(
	new URL("./sidebar/ApiAssetSidebar.tsx", import.meta.url),
);
const pushSidebarPath = fileURLToPath(
	new URL("./sidebar/PushSidebar.tsx", import.meta.url),
);
const stylesPath = fileURLToPath(new URL("../styles/app.css", import.meta.url));

const readSources = async (...paths: string[]) =>
	(await Promise.all(paths.map((path) => readFile(path, "utf8")))).join("\n");

test("shared sidebar groups prepend an all option and expose accessible button semantics", async () => {
	const [common, status, styles] = await Promise.all([
		readFile(commonSidebarPath, "utf8"),
		readFile(statusSidebarPath, "utf8"),
		readFile(stylesPath, "utf8"),
	]);

	assert.match(
		common,
		/export function SidebarFilterGroup\(\{[\s\S]*?title,[\s\S]*?items = \[\],[\s\S]*?allOption,[\s\S]*?\}: SidebarFilterGroupProps\)/,
	);
	assert.match(
		common,
		/\{allOption && <SidebarFilterItem item=\{allOption\}[^>]+\/>\}\s*\{items\.map\([\s\S]*?key=\{item\.key\}/,
	);
	assert.match(common, /<button\s+type="button"/);
	assert.match(common, /disabled=\{item\.disabled\}/);
	assert.match(
		common,
		/aria-pressed=\{typeof item\.active === "boolean" \? item\.active : undefined\}/,
	);
	assert.match(status, /allOption=\{/);
	assert.match(styles, /\.side-item:focus-visible/);
});

test("all target asset sidebar dimensions have an explicit reset entry", async () => {
	const [asset, upstream, report, api, push] = await Promise.all([
		readFile(assetSidebarPath, "utf8"),
		readFile(upstreamSidebarPath, "utf8"),
		readFile(reportSidebarPath, "utf8"),
		readFile(apiSidebarPath, "utf8"),
		readFile(pushSidebarPath, "utf8"),
	]);

	assert.match(asset, /label: t\("allLayers"\)/);
	assert.match(asset, /label: t\("allDomains"\)/);
	assert.match(asset, /active: !selectedLayer/);
	assert.match(asset, /active: !domain/);
	assert.match(asset, /setSelectedLayer\(null\)/);
	assert.match(asset, /setDomain\(null\)/);
	assert.match(upstream, /allOption=\{\{\s*key: "all-db-types",\s*label: t\("sidebar\.allTypes"\)/);
	assert.match(report, /allOption=\{\{\s*key: "all-report-types",\s*label: t\("sidebar\.allTypes"\)/);
	assert.match(report, /allOption=\{\{\s*key: "all-owner-depts",\s*label: t\("sidebar\.allDepartments"\)/);
	assert.match(api, /group\(\s*t\("fields\.method"\),\s*"method",\s*t\("sidebar\.methods"\)/);
	assert.match(
		api,
		/group\(\s*t\("sidebar\.system"\),\s*"downstreamSystemId",\s*t\("sidebar\.systems"\)/,
	);
	assert.match(push, /allOption=\{\{\s*key: "all-protocols",\s*label: t\("nav\.allProtocols"\)/);
	assert.match(push, /allOption=\{\{\s*key: "all-importance-levels",\s*label: t\("nav\.allImportance"\)/);
});

test("sidebar all entries clear only their own dimension while preserving peer filters", async () => {
	const [upstream, report, api, push] = await Promise.all([
		readFile(upstreamSidebarPath, "utf8"),
		readFile(reportSidebarPath, "utf8"),
		readFile(apiSidebarPath, "utf8"),
		readFile(pushSidebarPath, "utf8"),
	]);

	assert.match(
		upstream,
		/onClick: \(\) => setUpFilter\(\(prev\) => \(\{ \.\.\.prev, dbType: null \}\)\)/,
	);
	assert.match(
		report,
		/onClick: \(\) => setReportFilter\(\(prev\) => \(\{ \.\.\.prev, type: null \}\)\)/,
	);
	assert.match(
		report,
		/onClick: \(\) => setReportFilter\(\(prev\) => \(\{ \.\.\.prev, ownerDept: null \}\)\)/,
	);
	assert.match(
		api,
		/onClick: \(\) => setFilter\(\(previous\) => \(\{ \.\.\.previous, \[key\]: null \}\)\)/,
	);
	assert.match(
		push,
		/onClick: \(\) => setPushFilter\(\(prev\) => \(\{ \.\.\.prev, protocol: null \}\)\)/,
	);
	assert.match(
		push,
		/onClick:\s*\(\)\s*=>\s*setPushFilter\(\(prev\)\s*=>\s*\(\{\s*\.\.\.prev,\s*importanceLevel:\s*null\s*\}\)\)/,
	);

	assert.match(upstream, /active: !upFilter\.dbType/);
	assert.match(report, /active: !reportFilter\.type/);
	assert.match(
		api,
		/active:\s*filter\[key\]\s*===\s*null\s*\|\|\s*filter\[key\]\s*===\s*undefined\s*\|\|\s*filter\[key\]\s*===\s*""/,
	);
	assert.match(push, /active: !pushFilter\.protocol/);
	assert.match(push, /active: !pushFilter\.importanceLevel/);
});

test("all entries retain global facet counts rather than current-page lengths", async () => {
	const source = await readSources(
		assetSidebarPath,
		upstreamSidebarPath,
		reportSidebarPath,
		apiSidebarPath,
		pushSidebarPath,
	);

	assert.match(source, /count: homeLoading \|\| homeError \? "—" : Object\.values\(layerCounts\)\.reduce/);
	assert.match(source, /count: homeLoading \|\| homeError \? "—" : Object\.values\(domainCounts\)\.reduce/);
	assert.match(source, /count: upstreamSystemCount/);
	assert.doesNotMatch(source, /count: upstreamSystems\.length/);
	assert.match(source, /count: reportCount/);
	assert.match(source, /count: reportFacets\.type\[item\.value\] \|\| 0/);
	assert.doesNotMatch(source, /count: reports\.length/);
	assert.match(source, /count: apiAsset\.globalTotal/);
	assert.doesNotMatch(source, /count: apiAsset\.items\.length/);
	assert.match(source, /count: pushSystemCount/);
	assert.doesNotMatch(source, /count: pushSystems\.length/);
});
