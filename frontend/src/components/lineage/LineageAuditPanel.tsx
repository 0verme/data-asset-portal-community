import { useEffect, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
import { useGovernanceQuery } from "../../api/governance.ts";
import type { LineageSubgraph } from "../../api/lineage.ts";
import { Button, Input, Select, TablePagination } from "../../ui/index.ts";
import { WideTableScroll } from "../common/WideTableScroll.tsx";
import { LineageSnapshotTime } from "./LineageSnapshotTime.tsx";
import { lineageLevelLabel } from "./lineageLevelLabel.ts";
import { isRetailDemoScope, retailProgramDisplayName } from "./retailLineagePresentation.ts";
import "./lineageImpact.css";
import "./reconciliation.css";
import "./lineageAudit.css";

const types = [
  "ORPHAN_BRANCH",
  "MULTI_SINK_CANDIDATE",
  "TARGET_NOT_FOUND",
  "TARGET_MISMATCH",
  "CYCLE_DETECTED",
  "SELF_REFERENCE",
  "LINEAGE_BRANCH_BROKEN",
  "STATIC_EMPTY_QUERY",
  "UNCLASSIFIED_FORMAL_SOURCE",
  "UNCLASSIFIED_FORMAL_SINK",
  "DYNAMIC_WRITE_TARGET_UNRESOLVED",
];
const dispositions = ["OPEN", "ACCEPTED", "FALSE_POSITIVE", "RESOLVED"];
type Props = { graph: LineageSubgraph | null; onLocate: (id: string) => void };
type Binding = { node_id: string; snapshot: string };
type Snapshot = { batch_id: string; observed_at: string };
type Overview = {
  state: string;
  batch: string;
  snapshot: Snapshot;
  error: string | null;
  source_profile: string;
  environment: string;
  visibility: string;
  coverage: string;
  program_scope?: string;
  summary: Record<string, number>;
};
type Fact = {
  stable_key: string;
  issue_type: string;
  program: string;
  target_table: string | null;
  severity: string;
  confidence: string;
  disposition: string;
};
type Detail = Fact & {
  rule_version: string;
  policy_version: string;
  evidence: Record<string, number>;
  locator: Record<string, string | string[]> | null;
  program_node: Binding | null;
  table_node: Binding | null;
  snapshot: Snapshot;
  asset: { name: string; detail: string } | null;
};
type Listing = {
  items: Fact[];
  total: number;
  accessible: number;
  truncated: boolean;
};

// The severity textbox matches the exact policy token, including its casing.
function severityLabel(value: string, t: TFunction<"lineage">): string {
  const label = lineageLevelLabel(value, t);
  return label === value ? value : t("audit.severityWithCode", { label, code: value });
}

function Witness({ item, programName, graph, onLocate }: Props & { item: Detail; programName: string }) {
  const { t } = useTranslation("lineage");
  const binding = [item.table_node, item.program_node].find(
    (b) =>
      b &&
      graph?.snapshot.snapshotId === b.snapshot &&
      graph.nodes.some((n) => n.id === b.node_id),
  );
  return (
    <section className="impact-witness audit-witness" aria-live="polite">
      <h3>
        {t("audit.evidence")} ·{" "}
        {t("audit.types." + item.issue_type, item.issue_type)}
      </h3>
      <p>{t("audit.meanings." + item.issue_type, item.issue_type)}</p>
      <dl>
        <dt>{t("audit.program")}</dt>
        <dd>
          {programName} ·{" "}
          {t(item.program_node ? "audit.bound" : "audit.unbound")}
        </dd>
        {programName !== item.program && <>
          <dt>{t("audit.programKey")}</dt>
          <dd><code>{item.program}</code></dd>
        </>}
        <dt>{t("audit.target_table")}</dt>
        <dd>
          {item.target_table || "—"} ·{" "}
          {item.asset ? (
            <a href={item.asset.detail}>
              {item.asset.name || t("rec.openAsset")}
            </a>
          ) : (
            t("audit.unbound")
          )}
        </dd>
        <dt>{t("audit.rule")}</dt>
        <dd>{item.rule_version}</dd>
        <dt>{t("audit.policy")}</dt>
        <dd>
          {item.policy_version} · {severityLabel(item.severity, t)}
        </dd>
        <dt>{t("audit.confidence")}</dt>
        <dd>{lineageLevelLabel(item.confidence, t)}</dd>
        <dt>{t("audit.disposition")}</dt>
        <dd>{t("audit." + item.disposition, item.disposition)}</dd>
        <dt>{t("audit.snapshot")}</dt>
        <dd>
          {item.snapshot.batch_id} ·{" "}
          <LineageSnapshotTime value={item.snapshot.observed_at} />
        </dd>
        <dt>{t("audit.identity")}</dt>
        <dd>
          <code>{item.stable_key}</code>
        </dd>
        {Object.entries({ ...item.evidence, ...item.locator }).map(
          ([key, value]) => (
            <div className="audit-field" key={key}>
              <dt>{t("audit." + key, key)}</dt>
              <dd>{Array.isArray(value) ? value.join(", ") : value}</dd>
            </div>
          ),
        )}
      </dl>
      {binding ? (
        <Button size="sm" onClick={() => onLocate(binding.node_id)}>
          {t("audit.locate")}
        </Button>
      ) : (
        <p>{t("audit.noLocation")}</p>
      )}
    </section>
  );
}

function Results({
  info,
  attempt,
  refresh,
  ...props
}: Props & { info: Overview; attempt: number; refresh: () => void }) {
  const { t, i18n } = useTranslation("lineage");
  const retail = isRetailDemoScope(info.environment, info.source_profile);
  const programName = (program: string) => retail
    ? retailProgramDisplayName(program, i18n.resolvedLanguage ?? "zh-CN") ?? program
    : program;
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [selected, select] = useState("");
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(10);
  function filter(key: string, value: string) {
    setFilters((old) => {
      const next = { ...old };
      if (value) next[key] = value;
      else delete next[key];
      return next;
    });
    setPage(1);
    select("");
  }
  const rows = useGovernanceQuery<Listing>(
    "audit/issues",
    { batch: info.batch, page, size, ...filters },
    attempt,
  );
  const witness = useGovernanceQuery<Detail>(
    selected ? "audit/issues/" + selected : null,
    { batch: info.batch },
    attempt,
  );
  const failure = rows?.error || witness?.error;
  const cols = [
    "issue_type",
    "program",
    "severity",
    "confidence",
    "disposition",
    "snapshot",
    "evidence",
  ];
  return (
    <>
      {!failure && (
        <>
          <div className="impact-summary audit-summary">
            {[
              "total",
              "OPEN",
              "highRisk",
              "ACCEPTED",
              "FALSE_POSITIVE",
              "RESOLVED",
            ].map((key) => (
              <div key={key}>
                <span>{t("audit." + key, key)}</span>
                <strong>{info.summary[key === "highRisk" ? "HIGH" : key]}</strong>
              </div>
            ))}
          </div>
          <p className="impact-scope">
            {retail ? t("audit.retailScope") : `${info.environment} / ${info.source_profile}`} ·{" "}

            {t("audit." + info.coverage, info.coverage)} {info.program_scope} ·{" "}
            {t("rec." + info.visibility, info.visibility)} · {t("audit.active")}
          </p>
        </>
      )}
      <section className="impact-inventory">
        <h3>{t("audit.issues")}</h3>
        <details className="audit-filter-group" open={!window.matchMedia("(max-width: 600px)").matches}>
          <summary>{t("audit.filters")}</summary>
        <div className="rec-filters audit-filters">
          {["search", "schema", "severity"].map((key) => (
            <label key={key}>
              {t("audit." + key, key)}
              <Input
                value={filters[key] || ""}
                aria-label={t("audit." + key, key)}
                maxLength={key === "severity" ? 128 : 250}
                onChange={(e) => filter(key, e.target.value)}
              />
            </label>
          ))}
          {Object.entries({
            issue_type: types,
            confidence: ["HIGH", "MEDIUM", "LOW", "UNKNOWN"],
            disposition: dispositions,
          }).map(([key, values]) => (
            <label key={key}>
              {t("audit." + key, key)}
              <Select<string>
                value={filters[key] || "ALL"}
                aria-label={t("audit." + key, key)}
                items={["ALL", ...values].map((v) => ({
                  value: v,
                  label:
                    v === "ALL"
                      ? t("audit.all")
                      : key === "issue_type"
                        ? t("audit.types." + v, v)
                        : key === "disposition"
                          ? t("audit." + v, v)
                          : lineageLevelLabel(v, t),
                }))}
                onValueChange={(v) => filter(key, v === "ALL" ? "" : v || "")}
              />
            </label>
          ))}
        </div>
        </details>
        {failure ? (
          <p role="alert">
            {t("audit." + failure, failure)}{" "}
            <Button onClick={refresh}>{t("retry")}</Button>
          </p>
        ) : (
          <>
            <WideTableScroll ariaLabel={t("audit.issues")}>
              <table className="rec-table">
                <thead>
                  <tr>
                    {cols.map((k) => (
                      <th key={k}>{t("audit." + k, k)}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows?.data?.items.map((r) => (
                    <tr key={r.stable_key}>
                      <td>{t("audit.types." + r.issue_type, r.issue_type)}</td>
                      <td>
                        <span title={r.program}>{programName(r.program)}</span>
                        <small>{r.target_table}</small>
                      </td>
                      <td>
                        <span
                          className={r.severity === "HIGH" ? "tag tag-warn" : "tag"}
                        >
                          {severityLabel(r.severity, t)}
                        </span>
                      </td>
                      <td>{lineageLevelLabel(r.confidence, t)}</td>
                      <td>{t("audit." + r.disposition, r.disposition)}</td>
                      <td>{info.snapshot.batch_id}</td>
                      <td>
                        <Button
                          size="sm"
                          aria-pressed={selected === r.stable_key}
                          onClick={() => select(r.stable_key)}
                        >
                          {t("audit.evidence")}
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </WideTableScroll>
            {!rows && <p role="status">{t("loadingTitle")}</p>}
            {rows?.data?.total === 0 && (
              <p role="status">
                {t(
                  Object.keys(filters).length
                    ? "audit.filteredEmpty"
                    : info.visibility === "catalog"
                      ? "audit.catalogEmpty"
                      : info.coverage === "PROGRAM"
                        ? "audit.partialEmpty"
                        : "audit.empty",
                )}
              </p>
            )}
            {rows?.data?.truncated && (
              <p>{t("audit.budget", { count: rows.data.accessible })}</p>
            )}
            <TablePagination
              page={page}
              pageSize={size}
              total={rows?.data?.accessible ?? null}
              loading={!rows}
              onPageChange={(p) => {
                setPage(p);
                select("");
              }}
              onPageSizeChange={(n) => {
                setSize(n);
                setPage(1);
                select("");
              }}
            />
          </>
        )}
      </section>
      {!failure && witness?.data && <Witness item={witness.data} programName={programName(witness.data.program)} {...props} />}
    </>
  );
}

export function LineageAuditPanel({
  coveragePanel,
  ...props
}: Props & { coveragePanel?: ReactNode }) {
  const { t } = useTranslation("lineage");
  const [coverage, setCoverage] = useState(false);
  return (
    <>
      {coveragePanel && (
        <nav className="impact-toolbar" aria-label={t("audit.title")}>
          <Button
            size="sm"
            aria-pressed={!coverage}
            onClick={() => setCoverage(false)}
          >
            {t("audit.issues")}
          </Button>
          <Button
            size="sm"
            aria-pressed={coverage}
            onClick={() => setCoverage(true)}
          >
            {t("audit.coverage")}
          </Button>
        </nav>
      )}
      {coverage && coveragePanel ? coveragePanel : <AuditFindings {...props} />}
    </>
  );
}

function AuditFindings(props: Props) {
  const { t } = useTranslation("lineage");
  const [attempt, update] = useState(0);
  const [scope, setScope] = useState<Record<string, string>>({});
  const [env, setEnv] = useState("");
  const [profile, setProfile] = useState("");
  const refresh = () => update((n) => n + 1);
  useEffect(() => {
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, []);
  const current = useGovernanceQuery<Overview>("audit/current", scope, attempt);
  const info = current?.data;
  return (
    <section className="impact-panel audit-panel">
      <header className="impact-header">
        <div>
          <h2>{t("audit.title")}</h2>
          <p>{t("audit.description")}</p>
        </div>
        <Button size="sm" onClick={refresh}>
          {t("refresh")}
        </Button>
      </header>
      <details className="rec-snapshots">
        <summary>{t("audit.scope")}</summary>
        {info?.state === "ready" && <p><code>{info.environment} / {info.source_profile}</code></p>}
        <form
          className="impact-toolbar"
          onSubmit={(e) => {
            e.preventDefault();
            setScope(
              env && profile
                ? { environment: env, source_profile: profile }
                : {},
            );
          }}
        >
          <label>
            {t("rec.scope")}{" "}
            <Input aria-label={t("rec.scope")} value={env} onChange={(e) => setEnv(e.target.value)} />
          </label>
          <label>
            {t("audit.profile")}{" "}
            <Input
              aria-label={t("audit.profile")}
              value={profile}
              onChange={(e) => setProfile(e.target.value)}
            />
          </label>
          <Button type="submit" disabled={Boolean(env) !== Boolean(profile)}>
            {t("audit.apply")}
          </Button>
        </form>
      </details>
      {info?.state === "ready" ? (
        <Results
          key={info.batch}
          info={info}
          attempt={attempt}
          refresh={refresh}
          {...props}
        />
      ) : (
        <p role="status">
          {current
            ? t(
                "audit." + (current.error || info?.error || info?.state),
                t("audit.failed"),
              )
            : t("loadingTitle")}
        </p>
      )}
    </section>
  );
}
