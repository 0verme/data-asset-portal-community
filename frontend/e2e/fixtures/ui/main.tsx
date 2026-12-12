import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { I18nextProvider } from "react-i18next";
import { AppearanceProvider } from "../../../src/appearance/AppearanceProvider.tsx";
import { i18n, i18nReady } from "../../../src/i18n/index.ts";
import "../../../src/styles/global.ts";

const fixtures = {
  appearance: () => import("./AppearanceFixture.tsx"),
  vendor: () => import("./KumoCompatibilityFixture.tsx"),
  adapters: () => import("./KumoPrimitiveFixture.tsx"),
  overlays: () => import("./KumoOverlayFixture.tsx"),
  fallback: () => import("./KumoToastFallbackFixture.tsx"),
  errors: () => import("./FormErrorPresenterFixture.tsx"),
  pagination: () => import("./TablePaginationFixture.tsx"),
};

const name = new URLSearchParams(location.search).get("case");
if (!name || !Object.hasOwn(fixtures, name)) throw new Error("Unknown UI test fixture");
const [{ default: Fixture }] = await Promise.all([fixtures[name as keyof typeof fixtures](), i18nReady]);

// The appearance test mounts and unmounts its own provider.
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <I18nextProvider i18n={i18n}>
      {name === "appearance" ? <Fixture /> : <AppearanceProvider><Fixture /></AppearanceProvider>}
    </I18nextProvider>
  </StrictMode>,
);
