import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import type { CoverageReport } from "../../api/lineageCoverage.ts";
import { useGovernanceQuery } from "../../api/governance.ts";
import { Button, Input } from "../../ui/index.ts";
import { LineageSnapshotTime } from "./LineageSnapshotTime.tsx";
import "./lineageCoverage.css";

function Report({ report }: { report: CoverageReport }) {
  const { t, i18n } = useTranslation("lineage", { keyPrefix: "parserCoverage" });
  const { source, stages, reasons, diagnostics } = report;
  const format = (n: number | null | undefined) => (n == null ? t("na") : n.toLocaleString(i18n.language));
  const rate =
    report.ratio === null
      ? t("na")
      : Intl.NumberFormat(i18n.language, {
          style: "percent",
          maximumFractionDigits: 2,
        }).format(report.ratio);
  const rebuilt = source.coverage_scope === "REBUILT_PROGRAMS";
  const scope = t(rebuilt ? "rebuilt" : source.coverage_scope === "ALL_PROGRAMS" ? "all" : "unknown");
  const positive = reasons.filter((row) => row.count > 0);
  const boundary = diagnostics.find((row) => row.metric === "programs_with_business_boundary_only");
  return (
    <>
      <p className="cov-provenance">
        <strong>{scope}</strong> · {source.environment} / {source.source_profile}
        {" · "}
        {t("batch")} {source.batch_id ?? t("na")} · <LineageSnapshotTime value={source.observed_at} />
      </p>
      {rebuilt && <p className="cov-notice">{t("incremental")}</p>}
      {report.unavailable_reason && <p className="cov-notice">{t(`errors.${report.unavailable_reason}`)}</p>}
      <div className="cov-summary">
        <div className="cov-rate">
          <span>{t("coverage")}</span>
          <strong>{rate}</strong>
          <small>{t("formula")}</small>
        </div>
        <dl>
          {(
            [
              ["observed", report.denominator],
              ["candidate", stages.find((stage) => stage.stage === "sql_candidates")?.programs],
              ["formal", report.numerator],
            ] as const
          ).map(([key, value]) => (
            <div key={key}>
              <dt>{t(key)}</dt>
              <dd>{format(value)}</dd>
            </div>
          ))}
        </dl>
      </div>
      <section>
        <h3>{t("output")}</h3>
        <table>
          <thead>
            <tr>
              <th>{t("stage")}</th>
              <th>{t("program")}</th>
              <th>{t("count")}</th>
              <th>{t("unit")}</th>
            </tr>
          </thead>
          <tbody>
            {stages.map((row) => (
              <tr key={row.stage}>
                <th scope="row">{t(`stages.${row.stage}`)}</th>
                <td>{format(row.programs)}</td>
                <td>{format(row.count)}</td>
                <td>{t(`units.${row.unit}`)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <section>
        <h3>{t("reason")}</h3>
        <p>{t("reasonScope")}</p>
        {positive.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>{t("code")}</th>
                <th>{t("stage")}</th>
                <th>{t("program")}</th>
              </tr>
            </thead>
            <tbody>
              {positive.map((row) => (
                <tr key={row.code}>
                  <th scope="row">
                    {t(`reasons.${row.code}`)}
                    <code>{row.code}</code>
                  </th>
                  <td>{t(row.group === "failure_reasons" ? "physical" : "business")}</td>
                  <td>{format(row.count)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>{t(source.complete ? "noReasons" : "missingReasons")}</p>
        )}
        {boundary?.count != null && (
          <p>
            {t("boundary")} · {format(boundary.count)} {t("noBoundaryFailure")}
          </p>
        )}
      </section>
      <details>
        <summary>{t("advanced")}</summary>
        <dl className="cov-fields">
          {diagnostics
            .filter((row) => row.metric !== "programs_with_business_boundary_only")
            .map((row) => (
              <div key={row.metric}>
                <dt>{t(`diagnostics.${row.metric}`)}</dt>
                <dd>
                  {format(row.count)} {t(`units.${row.unit}`)}
                </dd>
              </div>
            ))}
        </dl>
      </details>
      <section>
        <h3>{t("source")}</h3>
        <dl className="cov-fields">
          {(
            [
              ["environment", source.environment],
              ["profile", source.source_profile],
              ["scope", scope],
              ["inventory", format(report.source_program_count)],
              ["batch", source.batch_id],
              ["snapshot", report.business_snapshot_id],
              ["pipeline", source.pipeline_version],
              ["status", t(source.complete ? "complete" : "partial")],
              ["at", <LineageSnapshotTime value={source.observed_at} />],
              ["generated", <LineageSnapshotTime value={source.generated_at} />],
            ] as const
          ).map(([key, value]) => (
            <div key={key}>
              <dt>{t(key)}</dt>
              <dd>{value ?? t("na")}</dd>
            </div>
          ))}
        </dl>
      </section>
    </>
  );
}

export default function LineageCoveragePanel({ back }: { back: React.ReactNode }) {
  const { t } = useTranslation("lineage", { keyPrefix: "parserCoverage" });
  const [attempt, retry] = useState(0);
  const [environment, setEnvironment] = useState("");
  const [profile, setProfile] = useState("");
  const [scope, setScope] = useState<Record<string, string>>({});
  useEffect(() => {
    const refresh = () => retry((n) => n + 1);
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, []);
  const result = useGovernanceQuery<CoverageReport | { state: "not_connected" }>(
    "coverage/current",
    scope,
    attempt,
  );
  const data = result?.data;
  const status = !result ? "loading" : result.error === "denied" ? "denied" : result.error ? "error" : "none";
  return (
    <article className="lineage-coverage" aria-label={t("title")}>
      <header>
        <h2>{t("title")}</h2>
        {back}
        <Button size="sm" onClick={() => retry((n) => n + 1)}>
          {t("retry")}
        </Button>
      </header>
      <details className="cov-select">
        <summary>{t("selectSource")}</summary>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            setScope(environment && profile ? { environment, source_profile: profile } : {});
          }}
        >
          <label>
            {t("environment")}
            <Input
              aria-label={t("environment")}
              value={environment}
              maxLength={128}
              onChange={(event) => setEnvironment(event.target.value)}
            />
          </label>
          <label>
            {t("profile")}
            <Input
              aria-label={t("profile")}
              value={profile}
              maxLength={128}
              onChange={(event) => setProfile(event.target.value)}
            />
          </label>
          <Button type="submit" disabled={Boolean(environment) !== Boolean(profile)}>
            {t("apply")}
          </Button>
        </form>
      </details>
      {data && data.state !== "not_connected" ? <Report report={data} /> : <p role="status">{t(status)}</p>}
    </article>
  );
}
