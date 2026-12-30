import { useState } from "react";
import { useTranslation } from "react-i18next";
import type { PushJobField } from "../../data/pushSystems.ts";
import { formatFreq, formatRenameHint, isRenameJob, type PushJobLike } from "./pushUtils.ts";
import { getFrequencyParamConfig } from "./pushConstants.ts";
import { StatusBadge } from "../common/index.ts";
import { Highlight, Icon } from "../ui.tsx";
import { Button, Input } from "../../ui/index.ts";

interface PushJobDisplay extends PushJobLike {
  id: string;
  cn: string;
  sourcePath?: string | undefined;
  sourceFileName: string;
  targetPath?: string | undefined;
  targetFileName: string;
  freqType: string;
  enabled: boolean;
  desc: string;
  fields?: readonly PushJobField[] | undefined;
  rowCnt?: string | undefined;
  delimiter?: string | undefined;
  encoding?: string | undefined;
}

interface PushSystemDisplay {
  id: string;
  name: string;
  abbr: string;
  desc: string;
  protocol: string;
  dept: string;
  status: string;
  jobs: readonly PushJobDisplay[];
  host?: string | undefined;
  port?: number | undefined;
  downstreamContact?: string | undefined;
  dataDeveloperContact?: string | undefined;
}

function isDetailedJob(job: PushJobDisplay): job is PushJobDisplay & { fields: readonly PushJobField[] } {
  return Array.isArray(job.fields);
}

export interface PushJobDetailProps {
  system: PushSystemDisplay;
  job: PushJobDisplay;
  showDetails?: boolean | undefined;
  onBackSystems: () => void;
  onBackJobs: () => void;
  onEdit?: (() => void) | undefined;
}

export function PushJobDetail({ system, job, showDetails = false, onBackSystems, onBackJobs, onEdit }: PushJobDetailProps) {
  const { t } = useTranslation("push");
  return (
    <div className="push-job-detail">
      <div className="crumb"><button type="button" className="crumb-link" onClick={onBackSystems}>{t("system.list")}</button><span className="sep"><Icon name="chevron" size={13} /></span><button type="button" className="crumb-link" onClick={onBackJobs}>{system.id}</button><span className="sep"><Icon name="chevron" size={13} /></span><span className="cur">{job.id}</span></div>
      <div className="detail-head"><div className="dh-top"><div><div className="dh-title"><Icon name="file" size={21} color="var(--ink-2)" /><span className="push-title">{job.cn}</span><StatusBadge on={job.enabled} /></div><div className="dh-cn mono">{job.targetFileName}</div></div>{onEdit ? <div className="dh-actions"><Button className="btn primary" variant="primary" type="button" onClick={onEdit}><Icon name="edit" size={15} />{t("job.edit")}</Button></div> : null}</div></div>
      <div className="file-head-card">
        <h3 className="file-head-title"><Icon name="info" size={16} />{t("job.summary")}</h3>
        <div className="fh-grid">
          <div className="fh-item">
            <div className="k">{t("job.frequency")}</div>
            <div className="v">{job.freqType}{getFrequencyParamConfig(job.freqType) ? ` / ${formatFreq(job, t)}` : ""}</div>
          </div>
          <div className="fh-item">
            <div className="k">{t("system.system")}</div>
            <div className="v"><Button type="button" variant="tertiary" className="push-open" onClick={onBackJobs}>{system.name}</Button></div>
          </div>
          <div className="fh-item fh-full"><div className="k">{t("job.desc")}</div><div className="v file-desc">{job.desc}</div></div>
        </div>
      </div>
      {showDetails && isDetailedJob(job) ? <PushJobDetails key={job.id} system={system} job={job} /> : null}
    </div>
  );
}

interface PushJobDetailsProps {
  system: PushSystemDisplay;
  job: PushJobDisplay & { fields: readonly PushJobField[] };
}

function PushJobDetails({ system, job }: PushJobDetailsProps) {
  const { t } = useTranslation("push");
  const [query, setQuery] = useState("");
  const term = query.trim().toLowerCase();
  const rows = job.fields.map((field, index) => ({ field, index })).filter(({ field }) =>
    !term || [field.name, field.cn, field.meaning, field.src, field.type].some(value => value?.toLowerCase().includes(term)),
  );
  return (
    <div>
      <div className="file-head-card">
        <h3 className="file-head-title"><Icon name="file" size={16} />{t("job.fileHeader")}</h3>
        <div className="fh-grid">
          {job.sourcePath ? <div className="fh-item"><div className="k">{t("job.sourcePath")}</div><div className="v mono">{job.sourcePath}</div></div> : null}
          <div className="fh-item"><div className="k">{t("job.sourceFile")}</div><div className="v mono">{job.sourceFileName}</div></div>
          {job.targetPath || system.host || system.port ? <div className="fh-item"><div className="k">{t("job.targetPath")}</div><div className="v mono">{system.protocol} {"->"} {system.host || ""}{system.port ? `:${system.port}` : ""}{job.targetPath || ""}</div></div> : null}
          <div className="fh-item"><div className="k">{t("job.targetFile")}</div><div className="v mono">{job.targetFileName}</div></div>
          {isRenameJob(job) ? <div className="fh-item fh-full"><div className="k">{t("job.hint")}</div><div className="v mono">{t("job.rename", { files: formatRenameHint(job) })}</div></div> : null}
          {job.delimiter ? <div className="fh-item"><div className="k">{t("job.delimiter")}</div><div className="v mono">{job.delimiter === "\\t" ? t("job.tabDelimiter", { delimiter: job.delimiter }) : job.delimiter}</div></div> : null}
          {job.encoding ? <div className="fh-item"><div className="k">{t("job.encoding")}</div><div className="v mono">{job.encoding}</div></div> : null}
          {job.rowCnt ? <div className="fh-item"><div className="k">{t("job.rows")}</div><div className="v mono">{job.rowCnt}</div></div> : null}
        </div>
      </div>

      <div className="push-field-tools">
        <h3 className="file-head-title">
          <Icon name="columns" size={16} />{t("field.list")}
          <span className="tab-n" aria-live="polite">{term ? `${rows.length} / ` : ""}{job.fields.length}</span>
        </h3>
        {job.fields.length ? (
          <Input type="search" aria-label={t("field.search")} placeholder={t("field.search")}
            value={query} onChange={event => setQuery(event.target.value)} />
        ) : null}
      </div>
      <div className="panel">
        <div style={{ overflowX: "auto" }}>
          <table className="fields" aria-label={t("field.list")}>
            <thead>
              <tr>
                <th className="c-idx">{t("field.index")}</th>
                <th style={{ width: 180 }}>{t("field.name")}</th>
                <th style={{ width: 160 }}>{t("field.cn")}</th>
                <th>{t("field.meaning")}</th>
                <th style={{ width: 140 }}>{t("field.source")}</th>
                <th style={{ width: 130 }}>{t("field.type")}</th>
              </tr>
            </thead>
            <tbody>
              {!rows.length ? (
                <tr><td colSpan={6} className="push-no-fields">{t(term ? "field.noMatch" : "field.empty")}</td></tr>
              ) : null}
              {rows.map(({ field, index }) => (
                <tr key={field.name}>
                  <td className="c-idx">{index + 1}</td>
                  <td className="c-name"><Highlight text={field.name} q={query.trim()} /></td>
                  <td className="c-cn"><Highlight text={field.cn} q={query.trim()} /></td>
                  <td className="field-meaning"><Highlight text={field.meaning} q={query.trim()} /></td>
                  <td><span className="tag tag-neutral"><Highlight text={field.src} q={query.trim()} /></span></td>
                  <td className="c-type"><Highlight text={field.type} q={query.trim()} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
