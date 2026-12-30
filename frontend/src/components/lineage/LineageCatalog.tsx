import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { catalogComment, getAssetCatalog, getAssetFieldPage, type AssetCatalog, type CatalogColumn } from "../../api/assets.ts";
import type { LineageNode } from "../../api/lineage.ts";
import { buildNavigationLocation } from "../../routing/location.ts";
import { positiveCatalogId, warehouseReferencePath, type CatalogId } from "../../utils/catalogId.ts";
import { Button, Input } from "../../ui/index.ts";
import { resolveLineageNodeSchema } from "./lineageAssetNavigation.ts";
import { describeLineageNode } from "./lineageNodePresentation.ts";
import "./lineageCatalog.css";

const FIELD_BATCH = 25;

function validAssetId(value: unknown): value is CatalogId {
  // Only accept canonical, exact identities. A rounded JSON number must never
  // be used as a fallback to another table or a name-only lookup.
  return value != null && positiveCatalogId(value) === value;
}

interface LoadedFields {
  fields: CatalogColumn[];
  total: number;
}

interface CatalogFieldProps {
  asset: AssetCatalog;
  onTotal: (count: number) => void;
}

function CatalogMatches({ asset, keyword, onTotal }: CatalogFieldProps & { keyword: string }) {
  const { t } = useTranslation("lineage");
  const [request, setRequest] = useState<{ page: number; previous?: LoadedFields }>({ page: 1 });
  const [result, setResult] = useState<LoadedFields>();
  const [error, setError] = useState(false);
  const [pending, setPending] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(async () => {
      try {
        const query = { page: request.page, pageSize: FIELD_BATCH, keyword };
        const data = await getAssetFieldPage(asset.assetId, "lineage", query, signal);
        if (signal.aborted) return;
        if (asset.name !== data.name || asset.schema !== data.schema) throw new Error("Asset binding changed");
        const previous = request.previous;
        if (previous) {
          const ids = new Set(previous.fields.map(f => f.fieldId));
          if (previous.total !== data.total || previous.fields.length !== (data.page - 1) * data.pageSize ||
              data.items.some(f => ids.has(f.fieldId))) {
            throw new Error("Field catalog changed between pages");
          }
        }
        if (!keyword && data.page === 1) onTotal(data.total);
        setResult({ fields: previous ? [...previous.fields, ...data.items] : data.items, total: data.total });
      } catch {
        if (signal.aborted) return;
        // Never join a later page to a stale identity or inconsistent total.
        setResult(undefined);
        setError(true);
      } finally {
        if (!signal.aborted) setPending(false);
      }
    }, keyword && request.page === 1 ? 220 : 0);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [asset, keyword, request, onTotal]);

  function load(previous?: LoadedFields) {
    setPending(true);
    setError(false);
    setRequest(previous ? { page: request.page + 1, previous } : { page: 1 });
  }

  return <>
    {result && (result.fields.length ? (
      <ul aria-label={t("catalog.title")} tabIndex={0}>
        {result.fields.map(field => {
          const link = field.assetId === asset.assetId && warehouseReferencePath(asset.name, asset.assetId, field.fieldId);
          return <li key={field.fieldId}>
            <strong className="mono">
              {link ? <a href={link} className="lineage-catalog-field">{field.name}</a> : field.name}
            </strong>
            {field.type && <code>{field.type}</code>}
            {catalogComment(field) && <span>{catalogComment(field)}</span>}
          </li>;
        })}
        {result.fields.length < result.total && <li>
          <Button size="sm" disabled={pending} onClick={() => load(result)}>{t("catalog.more")}</Button>
        </li>}
      </ul>
    ) : <p role="status">{t(keyword ? "catalog.noMatch" : "catalog.empty")}</p>)}
    {pending && <p role="status">{t("loading")}</p>}
    {error && <p role="alert">{t("catalogError")} <Button size="sm" onClick={() => load()}>{t("retry")}</Button></p>}
  </>;
}

function CatalogFields({ asset, count, onTotal }: CatalogFieldProps & { count: number }) {
  const { t } = useTranslation("lineage");
  const [query, setQuery] = useState("");
  return <>
    {count > 0 && <Input type="search" size="sm" aria-label={t("catalog.search")}
      placeholder={t("catalog.search")} value={query} onChange={event => setQuery(event.target.value)} />}
    <CatalogMatches key={query.trim()} asset={asset} keyword={query.trim()} onTotal={onTotal} />
  </>;
}

interface TableProps {
  tableName: string;
  schema: string | null;
  assetId: CatalogId | undefined;
  showMapping: boolean;
}

function TableCatalog({ tableName, schema, assetId, showMapping }: TableProps) {
  const { t } = useTranslation("lineage");
  const [result, setResult] = useState<AssetCatalog | "catalogError" | "ambiguousBinding" | "noBinding" | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [fieldCount, setFieldCount] = useState<number>();
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    // Do not reuse a pending catalog read from a previous graph revision.
    Promise.resolve().then(() => {
      if (!signal.aborted) return getAssetCatalog(assetId === undefined ? tableName : { assetId }, signal);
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
  }, [assetId, schema, tableName, retry]);

  if (result === "catalogError") return <p role="alert">
    {t("catalogError")}{" "}
    <Button size="sm" type="button" onClick={() => { setResult(null); setRetry(n => n + 1); }}>{t("retry")}</Button>
  </p>;
  if (!result || typeof result === "string") return <p role="status">{t(result ?? "catalog.loading")}</p>;
  const name = encodeURIComponent(result.name);
  const count = fieldCount ?? result.fieldCount;
  return <div className="lineage-catalog">
    <a className="lineage-catalog-link" href={`/data-warehouse/${name}?assetId=${result.assetId}`}>{t("openAsset")} ↗</a>
    <details onToggle={event => setExpanded(event.currentTarget.open)}>
      <summary>{t("catalog.title")} · {count}</summary>
      {expanded && <>
        <p>{t(assetId ? "catalog.byId" : "catalog.byName")}</p>
        <CatalogFields asset={result} count={count} onTotal={setFieldCount} />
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
