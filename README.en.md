<div align="center">

<img src="./docs/images/readme/nebula-logo.svg" alt="DAP" width="84" height="84">

# Data Asset Portal

An open-source metadata catalog, lineage workbench and catalog-grounded AI assistant for warehouse teams

[简体中文](./README.md) · English

[Live demo](https://data.overme.cn/) · [Website](https://dap.overme.cn/en/) · [Documentation](./docs/README.md) · [Quick start](#quick-start) · [Releases](https://github.com/0verme/data-asset-portal-community/releases)

[![CI](https://github.com/0verme/data-asset-portal-community/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/0verme/data-asset-portal-community/actions/workflows/ci.yml) [![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](./LICENSE)

</div>

![Catalog search, Ask AI and metric development on the DAP home page](./docs/images/readme/portal-home.png)

## What you can do with DAP

Before changing a warehouse table, trace which jobs consume it, which metrics reference it and who owns its definition. DAP brings those records together in a self-hosted catalog.

- **Explore the catalog.** Look up table and column dictionaries, field mappings and DDL alongside metrics, reports, APIs, reference data, and upstream and downstream systems. [Catalog modules](./docs/modules.md)
- **Review lineage.** Switch between a table-level business view and a detailed job graph. Follow downstream dependencies, compare SQL-derived edges with scheduler declarations, and inspect imported audit findings and parser coverage. The workbench supports a minimap, path tracing and SVG/PNG export. [Lineage workbench](./docs/lineage-workbench.md)
- **Ask a question or design a metric.** Ask AI verifies candidates against the catalog your session can read. Answers can link directly to a column, ask you to disambiguate two assets, or identify missing evidence. Metric Development breaks down a proposed formula and checks whether registered metrics satisfy its conditions. [AI capabilities](./docs/ai-ask-mvp.md)
- **Connect a collector and control access.** Validate versioned JSON, preview batches and import idempotently while preserving portal-curated metadata. Choose the anonymous catalog projection independently of the permissions that govern writes, ingestion and administration. [Ingestion example](./examples/metadata_ingestion/README.md) · [Access model](./docs/rbac/authenticated-read-model.md)

**Out of scope** · A built-in vector engine, NL2SQL against business records, and job scheduling. External tools collect metadata, parse SQL and schedule jobs.

## Inside the product

**Trace a retail sale.** The job graph follows online orders and store receipts into a shared sales aggregate. Processing edges and catalog references show how metrics and reports relate to the result.

![Retail orders and receipts feeding transformation jobs, an aggregate and downstream assets](./docs/images/readme/lineage-sales-showcase.png)

**Resolve an ambiguous field.** Two tables in the demo contain an on-time rate. Ask AI returns a partial answer with a verified citation for each field so you can compare their definitions.

![A partial catalog answer with two clickable field citations](./docs/images/readme/ai-ask.png)

<details>
<summary>Explore a table dictionary and an API record</summary>

![Column definitions and DDL access in a table detail view](./docs/images/readme/table-fields.png)

![An API record with its consumer, related tables and metrics](./docs/images/readme/api-asset.png)

</details>

## Quick start

[Open the public demo](https://data.overme.cn/) to explore a retail warehouse without signing in. Its data is rebuilt daily at 04:00 Beijing time (UTC+8). Live answers depend on enabled services, catalog access and the site's remaining quota.

To run it locally, install Python 3.10+, Node.js 22.13+ and npm 10+. Clone this repository and run the launcher from its root.

```bash
# Linux or macOS
./scripts/demo.sh
```

```powershell
# Windows PowerShell
.\scripts\demo.ps1
```

The launcher creates an isolated SQLite catalog, seeds the retail example and starts the backend and frontend. Open the frontend address printed in the terminal. The local demo login is `admin` / `123456`. Create your own administrator for a self-hosted deployment. [Community demo guide](./docs/community-demo.md)

## Deployment and integration

| Use case | Data source | RAG service | LLM service |
| --- | --- | --- | --- |
| Keyword search | Relational database | None required | None required |
| [Public demo](https://data.overme.cn/) · `remote` | DAP backend | Optional | Live Q&A |
| Static preview · `VITE_API_MODE=mock` | Bundled frontend data | No calls | No calls |

- **Hosting.** Serve the React, TypeScript and Vite frontend behind Nginx and run the FastAPI service against a relational database. SQLite supports a local installation. CI exercises PostgreSQL 16 and MySQL 8.0 on real engines. GaussDB/DWS coverage in this repository is offline. [Deployment guide](./DEPLOYMENT.md) · [Database support](./docs/database-support.md)
- **AI setup.** On first installation, the database setting defaults to `enabled=false`. In **System management → AI management**, configure an OpenAI-compatible model and enable Ask AI. Supply its API key as a server-side secret. Local retrieval uses the DAP catalog. External RAG is optional. Metric Development also requires its own switch and permission to read metrics. [Configuration reference](./docs/configuration.md#optional-single-turn-ai-asset-qa)
- **Static preview.** Use Mock for local UI development. An isolated static demo build requires an additional explicit build flag. [Mock build instructions](./docs/ai-ask-static-mock.md)

## Documentation and community

[Documentation index (Chinese)](./docs/README.md) · [Development guide](./DEVELOPMENT.md) · [Contributing](./CONTRIBUTING.md) · [Support](./SUPPORT.md)

Report vulnerabilities privately through the [security policy](./SECURITY.md). Copyright 2025 Jearhe · [Apache License 2.0](./LICENSE) · [Third-party notices](./NOTICE)
