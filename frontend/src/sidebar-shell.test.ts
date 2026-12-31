import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (relativePath: string) => readFileSync(new URL(relativePath, import.meta.url), "utf8");
const app = read("./App.tsx");
const appHeader = read("./components/app/AppHeader.tsx");

test("sidebar shell trigger uses the frozen DAP IconButton adapter", () => {
  assert.match(appHeader, /import \{ Button, DropdownMenu, IconButton, Input \} from "\.\.\/\.\.\/ui\/index\.ts"/);
  assert.match(
    appHeader,
    /<IconButton[\s\S]*?ref=\{hamburgerRef\}[\s\S]*?className="hamburger"[\s\S]*?variant="tertiary"[\s\S]*?size="sm"[\s\S]*?aria-controls="mobile-sidebar"[\s\S]*?aria-expanded=\{sidebarOpen\}[\s\S]*?aria-label=\{showFilterLabel[\s\S]*?icon=\{showFilterLabel \?/,
  );
  assert.match(appHeader, /tCommon\(sidebarOpen \? "navigation\.closeWithFilters" : "navigation\.openWithFilters"\)/);
  assert.match(appHeader, /tCommon\(sidebarOpen \? "navigation\.close" : "navigation\.open"\)/);
  assert.match(
    appHeader,
    /<Icon name="menu" size=\{15\} \/>[\s\S]*?tCommon\("navigation\.filters"\)[\s\S]*?: <Icon name="menu" size=\{18\} \/>\}/,
  );
  assert.doesNotMatch(appHeader, /<button[\s\S]{0,80}?ref=\{hamburgerRef\}/);
  assert.doesNotMatch(app, /<button[\s\S]{0,80}?ref=\{hamburgerRef\}/);
});

test("mobile module navigation entries use DAP Buttons and keep the existing classes", () => {
  const navStart = app.indexOf('<nav className="mobile-module-nav"');
  const navEnd = app.indexOf("</nav>", navStart);
  assert.ok(navStart >= 0 && navEnd > navStart, "mobile module nav should exist");
  const nav = app.slice(navStart, navEnd);

  assert.equal((nav.match(/<Button/g) ?? []).length, 4);
  assert.equal((nav.match(/variant="tertiary"/g) ?? []).length, 4);
  assert.equal((nav.match(/mobile-module-link/g) ?? []).length, 4);
  assert.match(nav, /developmentVisible && \(\s*<Button className="mobile-module-link"/);
  assert.ok(nav.includes("visibleNavMenus.map((item) => ("));
  assert.ok(nav.includes("switchModuleFromMenu(item.code)"));
  assert.doesNotMatch(nav, /<button/);
});

test("responsive sidebar shell keeps overlay, scroll-lock, focus and aria contracts", () => {
  assert.match(app, /const \[sidebarOpen, setSidebarOpen\] = useState\(false\)/);
  assert.match(app, /document\.body\.style\.overflow = "hidden"/);
  assert.match(app, /document\.body\.style\.overflow = previousOverflow/);
  assert.match(app, /event\.key !== "Escape"/);
  assert.match(app, /setSidebarOpen\(false\)/);
  assert.match(app, /const opener = hamburgerRef\.current;/);
  assert.match(app, /opener\?\.focus\(\)/);
  assert.match(app, /requestAnimationFrame\(\(\) => sidebarRef\.current\?\.focus\(\)\)/);
  assert.match(app, /id="mobile-sidebar"/);
  assert.match(app, /aria-label=\{tCommon\(isHome \? "navigation\.module" : "navigation\.moduleAndFilters"\)\}/);
  assert.match(app, /tabIndex=\{-1\}/);
  assert.match(app, /closest\("\[data-sidebar-dismiss\]"\)/);
  assert.doesNotMatch(app, /closest\("\.side-item"\)/);
  assert.match(app, /className=\{`sidebar-overlay\$\{sidebarOpen \? " open" : ""\}`\}/);
  assert.match(app, /className=\{`sidebar \$\{isHome \? "sidebar--portal" : "sidebar--workspace"\}\$\{sidebarOpen \? " open" : ""\}`\}/);
});

test("sidebar shell does not bypass the DAP adapter boundary", () => {
  assert.doesNotMatch(app, /from "@cloudflare\/kumo\//);
});
