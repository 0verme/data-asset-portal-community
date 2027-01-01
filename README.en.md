<div align="center">

<img src="./docs/images/readme/nebula-logo.svg" alt="DAP Logo" width="84" height="84">

# Data Asset Portal (DAP)

An open-source data asset portal for metadata discovery, lineage governance, AI Q&A, and metric development.

[简体中文](./README.md) · English

[Live Demo](https://data.overme.cn/) · [Product Overview](./docs/overview.en.md) · [Website](https://dap.overme.cn/en/) · [Documentation](./docs/README.en.md) · [Quick Start](#-live-demo--local-quick-start) · [Releases](https://github.com/0verme/data-asset-portal-community/releases)

[![CI](https://github.com/0verme/data-asset-portal-community/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/0verme/data-asset-portal-community/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](./LICENSE)

</div>

![DAP Portal Home: unified catalog search, catalog-grounded Ask AI, metric development entry, and asset overview](./docs/images/readme/portal-home.png)

## Why DAP

As a data warehouse grows, table schemas, metric definitions, report inventories, API contracts, and job dependencies often scatter across SQL repositories, schedulers, and ad-hoc spreadsheets. DAP provides a lightweight, self-hosted portal for warehouse and analytics teams to discover data assets, align business metric definitions, evaluate downstream change impact, and assist metric design with catalog-verified evidence.

Who it is built for:

- **Data Warehouse & Analytics Engineers** — Maintain table/column dictionaries, field-level transformation mappings, and upstream/downstream contracts; inspect lineage impact, SQL-vs-schedule reconciliation, and parser coverage before shipping schema changes.
- **Analysts & Business Teams** — Search across tables, columns, metrics, reports, and data APIs from a single entry point to confirm metric formulas, certification status, and asset owners.
- **Data Platform & Governance Teams** — Automate metadata ingestion via versioned JSON contracts, enforce permission-based RBAC, expose redacted read-only catalogs when needed, and retain auditable change logs.

**Scope by design:** DAP focuses on metadata discovery, lineage governance, and catalog-grounded AI workflows. It does not store or query business row data, does not include a built-in inference engine, vector engine, job scheduler or ETL execution engine, and does not execute black-box NL2SQL queries against production warehouses.

## Key Capabilities

- **Unified Data Asset Catalog** — Manage warehouse tables and column dictionaries (layers, domains, DDL, and field mappings), business metrics with hierarchical paths, BI reports, data APIs, physical reference tables with stewardship, standard editions, legacy record binding, mapping references and collected lineage, naming roots, and upstream/downstream system registries. Portal parameters and manual code tables have distinct ownership and write permissions. [Parameter dictionary](./docs/parameter-dictionary.md) · [Static-source review](./docs/reference-candidates.md)
- **Lineage Exploration & Governance Workbench** — Switch between concise business-fact table graphs and job-level detail graphs with minimap navigation, path highlighting, and SVG/PNG export. Analyze evidence-backed downstream impact, reconcile SQL dependencies against scheduler declarations, review lineage audit findings, and inspect script parsing coverage.
- **Governance To-Dos** — Sign in and open **Asset Governance → Governance To-Dos**. Record an issue before you know which assets it affects, or link up to 30 tables, metrics, reports and APIs. Assign an owner and a due date, record the fix, then submit for review. A reviewer can return the item or confirm completion. Use **Trash** to restore a deleted item. The local SQLite demo includes two examples. Remote mode keeps a versioned history across sign-ins. Access, bulk edits, deletion and CSV downloads follow the [role permissions](./docs/rbac/README.md#治理待办). This feature works with AI, RAG and MCP turned off.
- **[Read-only asset health via MCP](./adapters/mcp/README.en.md#optional-asset-health-assessment)** — On an isolated test instance, authorize an external agent to summarize findings, page through issues and check evidence. The optional [skill](./adapters/mcp/skills/dap-asset-health/SKILL.md) produces a report in the client. Disabled by default.
- **[Health reports and follow-up](./adapters/mcp/README.en.md#optional-governance-operations)** — In Governance To-Dos, open Health reports to review scope, evidence and past observations by issue or asset. On an isolated test instance, separately authorized clients can submit reports and create linked to-dos. Repeated checks preserve human decisions. Write access is off by default.
- **Catalog-Grounded AI Q&A & Metric Development** — Query your authorized catalog in natural language to locate tables, columns, metric definitions, or exact asset counts. In Metric Development mode, decompose candidate formulas into operands and compare them against registered metrics to evaluate reuse. Returned asset citations are verified against the user's visible catalog; when multiple assets share a name, conditions require confirmation, or catalog evidence is insufficient, DAP surfaces explicit disambiguation prompts, partial answers, or insufficient-evidence notices.
- **Chinese and English UI** — Switch languages for homepage statistics, search states, Ask AI and Metric Development progress, lineage audit labels, and other fixed interface text. Built-in recommendation labels follow the interface language; clicking one still uses the original search term or question. Custom text, catalog metadata, unsaved edits, DDL, and AI answers stay unchanged.
- **Versioned Ingestion & Access Control** — Publish external metadata and lineage snapshots through idempotent HTTP contracts with `dryRun` validation and column-level ownership rules that protect portal-curated business attributes during re-imports. Includes fine-grained RBAC, configurable public-catalog redaction (`disabled` / `internal` / `strict`), and bilingual (`zh-CN` / `en-US`) UI and custom branding.
- **Personal workspace** — Sign in to revisit favorites and recent assets across devices, follow assigned tasks in Notifications, and change your own password. [Usage](docs/modules.md#12-门户首页与统一搜索)

## Product Highlights

Screenshots use an isolated Remote instance. The AI examples use a local model stand-in and synthetic data. [Capture setup and scenarios](./docs/screenshots.md#本轮-remote-取图说明)

**End-to-End Lineage & Impact Analysis** — Trace data flows from source tables and ETL jobs to summary tables, metrics, reports, and downstream deliveries while distinguishing physical transformation edges from catalog reference links.

![Table-level sales lineage from order sources through detail and intermediate tables to the daily summary](./docs/images/readme/lineage-table.png)

**Catalog-Verified AI Q&A** — Candidate tables, columns, and metrics are checked against the current user's visible catalog; ambiguous matches return explicit partial-answer guidance and clickable citation cards.

![Ask AI identifying the gross sales column and showing its verified catalog citation](./docs/images/readme/ai-ask.png)

<details>
<summary>More screenshots: Metric Development, Table Column Dictionary & Data API Registry</summary>

**Metric Development** — Compare formula branches, registered metrics, and reuse conditions.

![Metric development results comparing two denominators against the registered metric and its reuse conditions](./docs/images/readme/indicator-development.png)

**Table Metadata & Column Dictionary** — Inspect table grain, refresh cadence, ownership, primary keys, data types, descriptions, and DDL in a single view.

![Table detail view showing table metadata, column dictionary, and DDL entry](./docs/images/readme/table-fields.png)

**Data API Registry & Cross-Asset Links** — Document API endpoints, consumers, parameters, and the underlying warehouse tables and metrics they depend on.

![API asset detail view showing request contract and linked tables and metrics](./docs/images/readme/api-asset.png)

</details>

## 🚀 Live Demo & Local Quick Start

### Try Online

Open the **[Live Demo](https://data.overme.cn/)** to explore the omnichannel retail warehouse. Online Q&A and metric development depend on the site's settings, session permissions and available quota. The routine rebuild window is daily at `04:00` Beijing time (UTC+8), subject to the site’s maintenance schedule.

### Docker Compose (empty catalog)

From the repository root (Docker Engine 28+, Docker Compose v2.24+, OpenSSL):

```bash
sh deploy/compose/init-secrets.sh     # First run only: generate local secrets
docker compose up -d --wait
docker compose exec backend dap-backend python -m backend.scripts.create_admin
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080), sign in with the account you just created, and open the table catalog. The catalog uses persistent PostgreSQL. RAG is optional and there is no default account. [Import your first table](./DEPLOYMENT.md#从空目录到首次同步) or see [operations, upgrades and rollback](./DEPLOYMENT.md#docker-compose).

### Local SQLite Demo (without Docker)

Prerequisites: **Python 3.11+**, **Node.js 22.13+**, and **npm 10+**. Clone the repository and run the launcher from the project root:

```bash
# Linux / macOS
git clone https://github.com/0verme/data-asset-portal-community.git
cd data-asset-portal-community
./scripts/demo.sh
```

```powershell
# Windows PowerShell
git clone https://github.com/0verme/data-asset-portal-community.git
cd data-asset-portal-community
.\scripts\demo.ps1
```

The launcher initializes an isolated local SQLite database, loads the retail catalog and lineage governance showcase datasets, and starts both the FastAPI backend and Vite frontend.

- Default local demo administrator: `admin` / `123456` (for local demo evaluation only; create your own administrator account in self-hosted deployments).

## Deployment & Integration Overview

| Use case | Data source | RAG service | LLM service |
| --- | --- | --- | --- |
| Keyword search | Relational database | None required | None required |
| [Public demo](https://data.overme.cn/) · `remote` | DAP backend | Optional | Live Q&A |
| Static preview · `VITE_API_MODE=mock` | Bundled frontend data (no backend calls) | No calls | No calls |

- **Self-Hosted Architecture & Databases** — Built with a React + TypeScript + Vite SPA frontend and a Python FastAPI backend behind Nginx and `systemd`. SQLite is intended for local development and lightweight demos; PostgreSQL and MySQL 8.0 are backed by live database instance regression tests in CI; GaussDB / DWS is supported at the dialect-compatibility and offline static-validation level (not verified against a live cluster instance in public CI). [Database support](./docs/database-support.md) · [Architecture](./docs/architecture.md)
- **Import PostgreSQL / MySQL metadata** — Configure [Lakehouse Toolkit](https://github.com/0verme/lakehouse-toolkit/blob/2d4e83a5cea7dbc947febd09acd940ad71dfa1d6/docs/dev/dap_catalog.md), then run `check`, `preview`, and `sync`. The external collector reads only database catalogs and sends metadata through the versioned DAP API; no JSON scripting is needed.
- **Import prepared files** — Use the [file import examples](./examples/metadata_ingestion/README.md) for asset and lineage JSON. Governance packages use the [lineage audit](./docs/lineage-audit.md) and [lineage reconciliation](./docs/lineage-reconciliation.md) APIs.
- **Static UI preview** — An isolated static demo build requires `DAP_STATIC_MOCK_BUILD=1`. [Build instructions](./docs/ai-ask-static-mock.md)

### Self-hosted AI settings

The quick-start Compose backend disables AI even when an administrator enables it in the UI. These settings apply to a [separately configured AI environment](./DEPLOYMENT.md#从空目录到首次同步).

| Setting | Configured through | Default or source |
| --- | --- | --- |
| Enable Ask AI | Administrator · AI management | Database · `enabled=false` |
| Model parameters | Administrator · AI management | OpenAI-compatible model |
| Model API key | Administrator · AI management | Encrypted by the backend |
| External RAG token | Administrator · AI management | Encrypted by the backend |

Save model settings with or without a key. Add the key, test the connection and enable Ask AI separately. Once enabled, use local catalog retrieval or optional external RAG. Under System management → AI management, check the publication status and last update for tables, fields and metrics, along with your account’s access to Ask AI and Metric Development. Metric Development requires its own switch and permission to read metrics. External metric retrieval requires an authorized, published index. The [demo setup](./deploy/demo/README.md#合成演示初始化) applies only to the bundled synthetic catalog. [Configuration reference](./docs/configuration.md)

## Documentation, Contributing & License

- **Documentation** — [Product Website (English)](https://dap.overme.cn/en/) · [Documentation Index](./docs/README.en.md) · [Deployment Guide](./DEPLOYMENT.md) · [Development Guide](./DEVELOPMENT.md)
- **Contributing & Support** — See [CONTRIBUTING.md](./CONTRIBUTING.md) for contribution and documentation guidelines, and [SUPPORT.md](./SUPPORT.md) / [GitHub Discussions](https://github.com/0verme/data-asset-portal-community/discussions) for questions.
- **Security** — Please report security vulnerabilities privately via [SECURITY.md](./SECURITY.md).
- **License** — Copyright 2025 Jearhe · Licensed under the [Apache License 2.0](./LICENSE). Third-party attributions are listed in [NOTICE](./NOTICE).
