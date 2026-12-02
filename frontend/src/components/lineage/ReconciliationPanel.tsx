import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  categories,
  useComparison,
  type Evidence,
  type Filter,
  type Overview,
  type Rows,
} from "../../api/reconciliation.ts";
import { Button, Input, Select, TablePagination } from "../../ui/index.ts";
import { WideTableScroll } from "../common/WideTableScroll.tsx";
import { LineageCanvas } from "./LineageCanvas.tsx";
import { LineageSnapshotTime } from "./LineageSnapshotTime.tsx";
import "./lineageImpact.css";
import "./reconciliation.css";

type Origin = { table: string; environment: string; sql_profile: string };
type PanelProps = { origin: Origin | null; onBack: () => void };

function Results({
  overview,
  origin,
  attempt,
  refresh,
}: {
  overview: Overview;
  origin: Origin | null;
  attempt: number;
  refresh: () => void;
}) {
  const { t } = useTranslation("lineage");
  const [target, setTarget] = useState(origin?.table || "");
  const [search, setSearch] = useState("");
  const [source, setSource] = useState("");
  const [schema, setSchema] = useState("");
  const [filter, setFilter] = useState<Filter>(origin ? "NORMAL" : "DIFFERENCES");
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(10);
  const [graph, setGraph] = useState(false);
  const [selected, select] = useState("");
  const batch = overview.batch;
  const rows = useComparison<Rows>(
    "rows",
    {
      batch,
      target_table: target || undefined,
      target_search: search,
      source_search: source,
      schema,
      status: filter,
      page,
      size,
    },
    attempt,
  );
  const overlay = useComparison<Rows>(
    graph && target ? "overlay" : null,
    { batch, target_table: target, status: filter, source_search: source, schema, size: 50 },
    attempt,
  );
  const evidence = useComparison<Evidence>(selected ? "relations/" + selected : null, { batch }, attempt);
  const model = useMemo(() => {
    const edges = overlay?.data?.items || [];
    return {
      rootId: target,
      nodes: [...new Set(edges.flatMap((r) => [r.source_table, r.target_table]))].map((id) => ({
        id,
        kind: "table",
        name: id,
        displayName: id === target ? overlay?.data?.target?.name || "" : "",
        namespace: id.split(".")[0]!,
        attributes: { schema: id.split(".")[0] },
      })),
      edges: edges.map((r) => ({
        id: r.relation_id,
        sourceId: r.source_table,
        targetId: r.target_table,
        kind: r.category === "NORMAL" ? r.raw_status : r.category,
      })),
    };
  }, [overlay, target]);
  const reset = () => {
    setPage(1);
    select("");
  };
  const choose = (name: string) => {
    setTarget(name);
    setSearch("");
    setSource("");
    setSchema("");
    setFilter("NORMAL");
    reset();
  };
  const failure = rows?.error || evidence?.error || overlay?.error;
  const filters = ["DIFFERENCES", "NORMAL", ...categories, "ALL"] as const;
  const metrics = [
    "sql_actual",
    "configured",
    "MATCH",
    "SQL_ONLY",
    "SCHEDULE_ONLY",
    "consistent_targets",
    "different_targets",
  ] as const;
  const snapshots = overview.snapshots;
  return (
    <>
      <div className="impact-summary">
        {metrics.map((key) => (
          <div key={key}>
            <span>{t(`rec.${key}`)}</span>
            <strong>{overview.summary[key]}</strong>
          </div>
        ))}
      </div>
      <p className="impact-scope">
        {t(`rec.${overview.coverage}`)} · {t(`rec.${overview.visibility}`)} · {t("rec.exclusions")}
      </p>
      <details className="rec-snapshots">
        <summary>{t("rec.snapshots")}</summary>
        {snapshots ? (
          <dl>
            <dt>{t("rec.scope")}</dt>
            <dd>{snapshots.environment}</dd>
            {(["sql", "schedule"] as const).map((side) => (
              <div key={side}>
                <dt>{side === "sql" ? "SQL" : "Schedule"} · ACTIVE</dt>
                <dd>
                  {snapshots[`${side}_source_profile`]} · {snapshots[`${side}_snapshot`].batch_id} ·{" "}
                  <LineageSnapshotTime value={snapshots[`${side}_snapshot`].observed_at} />
                </dd>
              </div>
            ))}
            <dt>{t("rec.generated")}</dt>
            <dd>
              <LineageSnapshotTime value={snapshots.generated_at} />
            </dd>
          </dl>
        ) : (
          <p>{t("rec.restricted")}</p>
        )}
      </details>
      {failure ? (
        <div role="alert">
          {t(`rec.${failure}`)} <Button onClick={refresh}>{t("retry")}</Button>
        </div>
      ) : (
        <section className="impact-inventory">
          <div className="impact-toolbar">
            <h3>
              {rows?.data?.target?.name && rows.data.target.name + " · "}
              {target || t("rec.relations")}
            </h3>
            {target && (
              <Button
                size="sm"
                onClick={() => {
                  choose("");
                  setFilter("DIFFERENCES");
                  setGraph(false);
                }}
              >
                {t("rec.allTargets")}
              </Button>
            )}
            <Button
              size="sm"
              aria-pressed={graph}
              disabled={!target && !rows?.data?.items.length}
              onClick={() => {
                if (!graph && !target) choose(rows?.data?.items[0]?.target_table || "");
                setGraph(!graph);
              }}
            >
              {t(graph ? "showList" : "rec.overlay")}
            </Button>
          </div>
          <div className="impact-filters rec-filters">
            <label>
              {t("rec.target")}
              <Input
                value={search}
                onChange={(e) => {
                  setTarget("");
                  setGraph(false);
                  setSearch(e.target.value);
                  reset();
                }}
              />
            </label>
            <label>
              {t("rec.upstream")}
              <Input
                value={source}
                onChange={(e) => {
                  setSource(e.target.value);
                  setGraph(false);
                  reset();
                }}
              />
            </label>
            <label>
              Schema
              <Input
                value={schema}
                onChange={(e) => {
                  setSchema(e.target.value);
                  setGraph(false);
                  reset();
                }}
              />
            </label>
            <label>
              {t("rec.status")}
              <Select<Filter>
                aria-label={t("rec.status")}
                value={filter}
                items={filters.map((value) => ({ value, label: t(`rec.${value}`) }))}
                onValueChange={(value) => {
                  if (value) {
                    setFilter(value);
                    reset();
                  }
                }}
              />
            </label>
          </div>
          <div className="rec-evidence-tabs">
            {(["SUPPRESSED", "SELF_REFERENCE"] as const).map((k) => (
              <Button
                key={k}
                size="sm"
                aria-pressed={filter === k}
                onClick={() => {
                  setFilter(k);
                  reset();
                }}
              >
                {t(`rec.${k}`)} · {overview.summary[k]}
              </Button>
            ))}
          </div>
          {graph && (
            <div className="impact-graph">
              <div className="rec-legend">
                {categories.map((k) => (
                  <span key={k} data-kind={k}>
                    {t(`rec.${k}`)}
                  </span>
                ))}
              </div>
              {overlay?.data ? (
                model.nodes.length ? (
                  <LineageCanvas
                    comparison
                    graph={model}
                    selectedNodeId={null}
                    inspectedEdgeId={selected || null}
                    direction="upstream"
                    onInspectEdge={select}
                    onSelect={() => {}}
                    focusRequest={null}
                    onFocusRequestHandled={() => {}}
                  />
                ) : (
                  <p>{t("rec.empty")}</p>
                )
              ) : (
                <p>{t("loadingTitle")}</p>
              )}
              {overlay?.data?.truncated && (
                <p>{t("rec.bounded", { count: overlay.data.items.length, total: overlay.data.total })}</p>
              )}
            </div>
          )}
          {selected && (
            <aside className="impact-witness rec-witness" aria-live="polite">
              <div className="impact-toolbar">
                <h3>{t("rec.evidence")}</h3>
                <Button size="sm" onClick={() => select("")}>
                  {t("close")}
                </Button>
              </div>
              {evidence?.data ? (
                <>
                  <h4>
                    {evidence.data.target.name} {evidence.data.target.identity}
                  </h4>
                  <p>
                    {evidence.data.source_table} → {evidence.data.target.identity}
                  </p>
                  <p>
                    {t("rec.raw")} {evidence.data.raw_status} · {t("rec.final")} {evidence.data.final_status}{" "}
                    · {evidence.data.category}
                  </p>
                  {evidence.data.provenance ? (
                    <>
                      <p>{t("rec.provenance", evidence.data.provenance)}</p>
                      {evidence.data.provenance.suppression_reason && (
                        <p>
                          NO_INTERNAL_PROGRAM · {t("rec.reason")} · {snapshots?.classifier_version}
                        </p>
                      )}
                    </>
                  ) : (
                    <p>{t("rec.restricted")}</p>
                  )}
                  {evidence.data.target.detail && (
                    <a href={evidence.data.target.detail}>{t("rec.openAsset")}</a>
                  )}
                </>
              ) : (
                t("loadingTitle")
              )}
            </aside>
          )}
          <WideTableScroll ariaLabel={t("rec.relations")}>
            <table className="rec-table">
              <thead>
                <tr>
                  {(["target", "upstream", "sql_actual", "configured", "status", "evidence"] as const).map(
                    (k) => (
                      <th key={k}>{t(`rec.${k}`)}</th>
                    ),
                  )}
                </tr>
              </thead>
              <tbody>
                {rows?.data?.items.map((r) => (
                  <tr key={r.relation_id}>
                    <td>
                      <button onClick={() => choose(r.target_table)}>{r.target_table}</button>
                    </td>
                    <td>{r.source_table}</td>
                    <td>{t(r.sql_present ? "rec.yes" : "rec.no")}</td>
                    <td>{t(r.schedule_present ? "rec.yes" : "rec.no")}</td>
                    <td>{t(`rec.${r.category === "NORMAL" ? r.raw_status : r.category}`)}</td>
                    <td>
                      <Button size="sm" onClick={() => select(r.relation_id)}>
                        {t("rec.evidence")}
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </WideTableScroll>
          {!rows?.data?.items.length && <p role="status">{t(rows?.data ? "rec.empty" : "loadingTitle")}</p>}
          <TablePagination
            page={page}
            pageSize={size}
            total={rows?.data?.total ?? null}
            onPageChange={(p) => {
              setPage(p);
              select("");
            }}
            onPageSizeChange={(n) => {
              setSize(n);
              reset();
            }}
            loading={!rows}
          />
        </section>
      )}
    </>
  );
}

export function ReconciliationPanel({ origin, onBack }: PanelProps) {
  const { t } = useTranslation("lineage");
  const [attempt, setAttempt] = useState(0);
  const refresh = () => setAttempt((n) => n + 1);
  useEffect(() => {
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, []);
  const current = useComparison<Overview>(
    "current",
    { environment: origin?.environment, sql_profile: origin?.sql_profile },
    attempt,
  );
  const info = current?.data;
  return (
    <section className="impact-panel rec-panel">
      <header className="impact-header">
        <div>
          <h2>{t("rec.title")}</h2>
          <p>{t("rec.description")}</p>
        </div>
        <Button size="sm" onClick={onBack}>
          {t("rec.back")}
        </Button>
      </header>
      {info?.state === "ready" ? (
        <Results key={info.batch} overview={info} origin={origin} attempt={attempt} refresh={refresh} />
      ) : (
        <div role="status">
          <p>
            {current?.error
              ? t(`rec.${current.error}`)
              : info
                ? t(`rec.${info.error || info.state}`)
                : t("loadingTitle")}
          </p>
          {current && <Button onClick={refresh}>{t("retry")}</Button>}
        </div>
      )}
    </section>
  );
}
