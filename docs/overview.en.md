# Data Asset Portal overview

[简体中文](overview.md) · English · [Live demo](https://data.overme.cn/?lang=en-US) · [Documentation](README.en.md)

Data Asset Portal (DAP) is an open-source, self-hosted catalog for data warehouse teams. It connects column definitions, metric formulas, report references, and data lineage. Analysts can trace a number in a report back to its source columns. Engineers can start with a table they plan to change and find reports that need review.

**AI uses the same catalog.** When DAP suggests reusing a metric, you can open the cited record to check its formula, scope, and sources before making a decision.

## A question from a daily retail report

> Why does dividing sales by valid orders give a different figure from the reported average order value?

Open the [daily retail report](https://data.overme.cn/report-assets/RPT_RETAIL_DAILY?lang=en-US). It uses two definitions of sales. Suppose 100 valid orders total ¥10,000 before discounts, with ¥1,000 in discounts. Dividing gross sales by the order count gives ¥100 per order. Using the amount customers paid gives **¥90 per order**.

The figures illustrate the calculation. You can verify the definitions in the demo catalog by hand, even with AI turned off. The demo uses Chinese names for the business assets, so the examples include their identifiers.

### 1. Check which sales column to use

Open the [daily sales summary](https://data.overme.cn/data-warehouse/DWS_TRADE_SALES_STAT_1D?assetId=22&fieldId=180&lang=en-US) and compare two adjacent columns.

| Column | Meaning in this report | Use |
| --- | --- | --- |
| `gross_sales_amount` | Value of valid orders before discounts | [Gross sales (GMV)](https://data.overme.cn/indicator-maintenance/ORD00001?lang=en-US) |
| `sales_amount` | Amount paid after discounts | Check the numerator for average order value |

These definitions belong to the retail example. For your own warehouse, ask the business owner how discounts, refunds, and cancellations affect each measure.

### 2. Decide whether to reuse a metric

Open [average order value (ORD00004)](https://data.overme.cn/indicator-maintenance/ORD00004?lang=en-US). The registered metric filters for valid orders, then divides the total amount paid by the number of distinct orders. Its formula is `SUM(paid_amount) / NULLIF(COUNT(DISTINCT order_id), 0)`. For the same set of valid orders, the sum of `paid_amount` in the order detail table `DWS_TRADE_ORDER_DETAIL_DI` matches the total of `sales_amount` in the daily summary.

Suppose the operations team wants the average order value **before discounts**. The existing numerator would give the wrong answer. With [Metric Development](ai-indicator-development.md#首页使用与权限) enabled, you can ask AI to compare the proposed numerator, denominator, and filters with registered metrics. DAP shows proposed formulas separately from registered definitions so the business owner can decide whether a new metric is warranted.

### 3. Find the reports to review before a change

An engineer plans to change how the warehouse handles payment status. Open the [downstream lineage of the unified orders table](https://data.overme.cn/lineage?rootId=DWD_TRADE_ORDER&direction=downstream&depth=2&lang=en-US). Start a downstream impact analysis from `DWD_TRADE_ORDER`, filter for reports, and locate `RPT_RETAIL_DAILY`.

Orders flow through `DWM_TRADE_ORDER_DETAIL_DI` into both the daily sales summary and the order detail table. The report lists both tables as sources. Before release, review gross sales, valid orders, and average order value together. Check that the numerator and denominator still cover the same orders.

[Impact analysis](lineage-impact.md) distinguishes table transformations from cataloged report references. The paths tell you what to review. To establish whether a column change actually alters a reported value, inspect the transformation and test the result. An empty list is inconclusive when lineage coverage is incomplete.

## Where DAP fits in your data platform

```mermaid
flowchart TB
    source["Collectors and parsers<br/>Schemas and lineage"] --> catalog
    owners["Business and data teams<br/>Metrics and reports"] --> catalog
    catalog["DAP asset catalog<br/>Permission-based access"]
    catalog --> portal["Search and lineage<br/>Assess change impact"]
    catalog --> ai["Optional AI assistance<br/>Check sources and metrics"]
    catalog --> agent["Local MCP pilot<br/>Read-only agent access"]
    classDef core fill:#4938a8,stroke:#4938a8,color:#ffffff
    class catalog core
```

**Your data platform runs the workloads.** The warehouse and scheduler run jobs. BI tools query and display business results. External tools supply DAP with metadata such as schemas, columns, and lineage. DAP does not store or query business records, run ETL jobs, or execute SQL against your production warehouse.

**Your team maintains the catalog.** Platform engineers can sync metadata with [Lakehouse Toolkit or existing collectors](metadata-ingestion.md). They can preview changes before importing. Field ownership rules protect curated business descriptions during subsequent syncs. Search and lineage exploration work independently of AI.

**AI citations respect catalog permissions.** Ask AI requires a model service and can use local catalog retrieval or an optional external RAG service. Ambiguous names or gaps in the evidence can lead to a request for clarification or a partial answer. The optional [local MCP adapter](../adapters/mcp/README.en.md) supports a single workload on a dedicated Linux instance. In this pilot, authorized agents can search for tables and read schemas, metric definitions, and table lineage.

## Evaluate DAP with one of your reports

Choose a report whose definitions frequently come up in conversation. [Import metadata for its source tables](../DEPLOYMENT.md#从空目录到首次同步), register a key metric and the report's references, then bring in the relevant lineage. Ask two people to work through the catalog independently.

- **Analyst** — Can you explain how one number is calculated, which filters apply, and who can confirm the definition?
- **Warehouse engineer** — Can you find that report from a table you plan to change and identify which dependencies still need verification?

Once both people can check their findings against the same records, try the same questions with AI. Open the citations, compare the definitions, and check whether the answer makes any gaps in the evidence clear.

[Run the retail demo locally](community-demo.md) · [Import metadata](metadata-ingestion.md) · [Review access controls](rbac/README.md) · [Explore the architecture](architecture.md)
