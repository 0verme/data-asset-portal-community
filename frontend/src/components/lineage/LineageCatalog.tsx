import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { getAssetDetail, type AssetTableField, type AssetTableItem } from "../../api/assets.ts";
import type { LineageNode } from "../../api/lineage.ts";
import { buildNavigationLocation } from "../../routing/location.ts";
import { Button, Input } from "../../ui/index.ts";
import { resolveLineageNodeSchema } from "./lineageAssetNavigation.ts";
import { describeLineageNode } from "./lineageNodePresentation.ts";
import "./lineageCatalog.css";

const FIELD_BATCH = 25;

function validAssetId(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

function comment(field: AssetTableField) {
  const title = field.cn !== field.name && field.cn;
  const description = "description" in field && typeof field.description === "string" && field.description;
  return [title, description !== title && description].filter(Boolean).join(" · ");
}

function CatalogFields({ fields }: { fields: AssetTableField[] }) {
  const { t } = useTranslation("lineage");
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(FIELD_BATCH);
  const text = query.trim().toLowerCase();
  const matches = text ? fields.filter(field =>
    [field.name, field.type, comment(field)].some(value => typeof value === "string" && value.toLowerCase().includes(text)),
  ) : fields;
  return <>
    {fields.length > 0 && <Input type="search" size="sm" aria-label={t("catalog.search")}
      placeholder={t("catalog.search")} value={query}
      onChange={event => { setQuery(event.target.value); setLimit(FIELD_BATCH); }} />}
    {matches.length ? (
      <ul key={text} aria-label={t("catalog.title")} tabIndex={0}>
        {matches.slice(0, limit).map((field, index) => <li key={field.fieldId ?? field.name + index}>
          <strong className="mono">{field.name}</strong>
          {typeof field.type === "string" && field.type && <code>{field.type}</code>}
          {comment(field) && <span>{comment(field)}</span>}
        </li>)}
        {matches.length > limit && <li>
          <Button size="sm" onClick={() => setLimit(current => current + FIELD_BATCH)}>{t("catalog.more")}</Button>
        </li>}
      </ul>
    ) : <p role="status">{t(fields.length ? "catalog.noMatch" : "catalog.empty")}</p>}
  </>;
}

interface TableProps {
  tableName: string;
  schema: string | null;
  assetId: number | undefined;
  showMapping: boolean;
}

function TableCatalog({ tableName, schema, assetId, showMapping }: TableProps) {
  const { t } = useTranslation("lineage");
  const [result, setResult] = useState<AssetTableItem | "catalogError" | "ambiguousBinding" | "noBinding" | null>(null);
  const [expanded, setExpanded] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    // Do not reuse a pending catalog read from a previous graph revision.
    Promise.resolve().then(() => {
      if (!signal.aborted) return getAssetDetail(assetId === undefined ? tableName : { assetId }, signal);
      return undefined;
    }).then(asset => {
      if (signal.aborted || !asset) return;
      const matches = validAssetId(asset.assetId)
        && (assetId === undefined || asset.assetId === assetId)
        && asset.name === tableName && (!schema || asset.schema === schema);
      setResult(matches ? asset : "noBinding");
    }).catch((error: unknown) => {
      if (signal.aborted) return;
      const code = error && typeof error === "object" && "status" in error ? error.status : null;
      setResult(code === 404 ? "noBinding" : code === 409 ? "ambiguousBinding" : "catalogError");
    });
    return () => controller.abort();
  }, [assetId, schema, tableName]);

  if (!result || typeof result === "string") return <p role="status">{t(result ?? "catalog.loading")}</p>;
  const fields = result.fields.filter(field => field.assetId === result.assetId && typeof field.name === "string" && field.name.trim());
  const name = encodeURIComponent(result.name);
  return <div className="lineage-catalog">
    <a className="lineage-catalog-link" href={`/data-warehouse/${name}?assetId=${result.assetId}`}>{t("openAsset")} ↗</a>
    <details onToggle={event => setExpanded(event.currentTarget.open)}>
      <summary>{t("catalog.title")} · {fields.length}</summary>
      {expanded && <>
        <p>{t(assetId ? "catalog.byId" : "catalog.byName")}</p>
        <CatalogFields fields={fields} />
      </>}
      {showMapping && <>
        <a className="lineage-catalog-link" href={buildNavigationLocation({
          module: "mapping", routes: { mapping: { tab: "field", dwfTable: result.name, sourceTable: "", sourceSystemId: "" } },
        }).url}>{t("catalog.mapping")} ↗</a>
        <p>{t("catalog.scope")}</p>
      </>}
    </details>
  </div>;
}

export function LineageCatalog({ node, modules }: { node: LineageNode; modules: string[] }) {
  const { t } = useTranslation("lineage");
  const { reportCode, indicatorId, assetId } = node.attributes || {};
  if (node.kind === "table" && modules.includes("dwm")) {
    const schema = resolveLineageNodeSchema(node);
    const { tableName } = describeLineageNode(node);
    if (!tableName || (assetId == null && !schema) || (assetId != null && !validAssetId(assetId))) {
      return <p role="status">{t("noBinding")}</p>;
    }
    return <TableCatalog key={JSON.stringify([node.id, tableName, schema, assetId])} tableName={tableName}
      assetId={assetId ?? undefined} schema={schema} showMapping={modules.includes("mapping")} />;
  }
  let href = "";
  if (node.kind === "report" && modules.includes("report") && typeof reportCode === "string" && reportCode) href = "/report-assets/" + encodeURIComponent(reportCode);
  if (node.kind === "indicator" && modules.includes("indicator") && typeof indicatorId === "string" && indicatorId) href = "/indicator-maintenance/" + encodeURIComponent(indicatorId);
  return href ? <a className="lineage-catalog-link" href={href}>{t("openAsset")} ↗</a> : null;
}
