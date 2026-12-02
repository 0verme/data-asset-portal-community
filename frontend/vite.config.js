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

import { fileURLToPath } from "node:url";

import { defineConfig, loadEnv, searchForWorkspaceRoot } from "vite";
import react from "@vitejs/plugin-react";
import { appearanceBootstrap } from "./appearance-bootstrap.js";
import { resolveBuildInfo } from "./scripts/build-info.mjs";

export function resolveFrontendApiMode(env, command) {
  const explicit = env.VITE_API_MODE?.trim().toLowerCase();
  const mode = command === "build" ? (explicit ?? "remote") : (explicit || "mock");
  if (mode !== "remote" && mode !== "mock") {
    throw new Error("VITE_API_MODE must be remote or mock");
  }
  if (command === "build" && mode === "mock" && env.DAP_STATIC_MOCK_BUILD !== "1") {
    throw new Error("Static Mock builds require VITE_API_MODE=mock and DAP_STATIC_MOCK_BUILD=1");
  }
  return mode;
}

function resolveFrontendApiBaseUrl(env) {
  return (env.VITE_API_BASE_URL?.trim() || "/api").replace(/\/$/, "") || "/api";
}

function resolveBackendTarget(env) {
  return (env.VITE_BACKEND_URL?.trim() || "http://127.0.0.1:15099").replace(/\/$/, "");
}

function buildApiProxyKey(apiBaseUrl) {
  const escapedBaseUrl = apiBaseUrl.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return `^${escapedBaseUrl}(?:/|$)`;
}

function buildBrandingProxyKey() {
  return "^/static/branding/[0-9a-f]{64}\\.(?:png|svg)$";
}

// Kumo uses data-mode for its resolved color scheme. Map DAP's resolved
// root attribute while preserving Kumo's own nested mode selectors.
function kumoResolvedTheme() {
  return {
    name: "dap-kumo-resolved-theme",
    enforce: "pre",
    transform(source, id) {
      if (!id.endsWith("/@cloudflare/kumo/dist/styles/kumo-standalone.css")) return;
      return source.replaceAll("[data-mode=dark]", ":is([data-mode=dark], :where(html)[data-theme=dark])");
    },
  };
}

function appManifestLink() {
  let href;
  return {
    name: "dap-app-manifest",
    configResolved({ base }) {
      // The manifest and its root start URL must share the application origin.
      const manifestBase = /^(?:https?:)?\/\//i.test(base) ? "/" : base;
      href = `${manifestBase}brand/manifest.webmanifest`;
    },
    transformIndexHtml: {
      order: "post",
      handler() {
        return [{ tag: "link", attrs: { rel: "manifest", href }, injectTo: "head" }];
      },
    },
  };
}

export default defineConfig(async ({ mode, command }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const apiMode = resolveFrontendApiMode(env, command);
  const apiBaseUrl = resolveFrontendApiBaseUrl(env);
  const backendTarget = resolveBackendTarget(env);
  const { release: releaseMetadata, buildInfo } = await resolveBuildInfo({ ...env, ...process.env });

  return {
    plugins: [
      react(), appearanceBootstrap(), kumoResolvedTheme(), appManifestLink(),
      {
        name: "dap-build-info",
        generateBundle() {
          this.emitFile({ type: "asset", fileName: "build-info.json", source: JSON.stringify(buildInfo) + "\n" });
        },
      },
    ],
    server: {
      fs: {
        allow: [
          searchForWorkspaceRoot(process.cwd()),
          fileURLToPath(new URL("../config", import.meta.url)),
          fileURLToPath(new URL("../demo", import.meta.url)),
        ],
      },
      proxy: apiMode === "remote" ? {
        [buildApiProxyKey(apiBaseUrl)]: {
          target: backendTarget,
          changeOrigin: true,
        },
        [buildBrandingProxyKey()]: {
          target: backendTarget,
          changeOrigin: true,
        },
      } : undefined,
    },
    define: {
      "import.meta.env.VITE_API_MODE": JSON.stringify(apiMode),
      "import.meta.env.VITE_API_BASE_URL": JSON.stringify(apiBaseUrl),
      __DAP_RELEASE_METADATA__: JSON.stringify({
        version: releaseMetadata.version,
        releaseUrl: releaseMetadata.releaseUrl,
        repositoryUrl: releaseMetadata.repositoryUrl,
      }),
    },
  };
});
