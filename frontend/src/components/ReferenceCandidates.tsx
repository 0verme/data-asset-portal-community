import { useCallback, useEffect, useRef, useState } from "react";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import { i18n } from "../i18n/index.ts";
import { governanceErrorMessage, type GovernanceError } from "./manualGovernanceError.ts";
import {
  candidateDetail, candidateHistory, candidatePageSize, candidates, classifications, reviewCandidate,
  reviewEvidence,
} from "../api/referenceCandidates.ts";
import type { Candidate, CandidateDetail, Classification, Relation } from "../api/referenceCandidates.ts";
import "./referenceCandidates.css";
import { Button, Select, TablePagination, Textarea } from "../ui/index.ts";
import { EmptyState, ErrorState, FormModal, LoadingState, PageHeader, toast } from "./common/index.ts";

type Action = "confirm" | "revoke";

const classificationCodes = Object.keys(classifications) as Classification[];

function classificationLabel(t: TFunction<"manualGovernance">, code: Classification) {
  return classificationCodes.includes(code) ? t(`classification.${code}`) : code;
}

function useResource<T>(request: () => Promise<T>) {
  const { t } = useTranslation("manualGovernance");
  const [state, setState] = useState<{ data?: T; failure?: GovernanceError }>({});
  useEffect(() => {
    let active = true;
    void request().then(data => {
      if (active) setState({ data });
    }, error => {
      if (active) setState({ failure: { cause: error } });
    });
    return () => { active = false; };
  }, [request]);
  return { data: state.data, error: state.failure && governanceErrorMessage(state.failure, t) };
}

function Pager({ page, total, label, onPageChange }: {
  page: number; total: number; label: string; onPageChange: (page: number) => void;
}) {
  return total > candidatePageSize ? (
    <TablePagination page={page} pageSize={candidatePageSize} total={total} ariaLabel={label} onPageChange={onPageChange}
      pageSizeOptions={[candidatePageSize]} onPageSizeChange={() => {}} />
  ) : null;
}

function RelationCard({ item }: { item: Relation }) {
  const { t } = useTranslation("manualGovernance");
  return (
    <details className="reference-candidate-evidence">
      <summary><strong>{item.targetTable}</strong> · {t(`evidence.${item.state}`)} · {t("relation.programs", { count: item.sqlProgramCount })}</summary>
      <dl>
        <dt>{t("relation.target")}</dt><dd>{item.targetAssetId ? "#" + item.targetAssetId : t("relation.unbound")}</dd>
        <dt>{t("relation.coverage")}</dt><dd>{item.coverage === "FULL" ? t("relation.full") : t("relation.targets")}</dd>
        <dt>{t("relation.original")}</dt><dd className="mono">{item.relationId}</dd>
        <dt>{t("relation.publication")}</dt><dd className="mono">{item.publicationId} · {item.batchKey}</dd>
        <dt>{t("relation.sql")}</dt><dd className="mono">{item.sql.batch_id} · {item.sql.observed_at}</dd>
        <dt>{t("relation.schedule")}</dt><dd className="mono">{item.schedule.batch_id} · {item.schedule.observed_at}</dd>
        <dt>{t("relation.reason")}</dt><dd className="mono">{item.reason}</dd>
      </dl>
      {item.programs.length ? <ul>{item.programs.map(program => (
        <li key={program.factId}>
          {program.programName} <div className="mono">{t("relation.programId", { id: program.programId })}</div>
          <div className="mono">{t("relation.factId", { id: program.factId })}</div>
        </li>
      ))}</ul> : null}
    </details>
  );
}

function ReviewForm({ item, action, close, saved }: {
  item: CandidateDetail; action: Action; close: () => void; saved: () => void;
}) {
  const { t } = useTranslation("manualGovernance");
  const [classification, setClassification] = useState<Classification | null>(item.classification);
  const choices = item.classification && !classificationCodes.includes(item.classification)
    ? [...classificationCodes, item.classification] : classificationCodes;
  const [reason, setReason] = useState("");
  const [failure, setFailure] = useState<GovernanceError | null>(null);
  const error = failure && governanceErrorMessage(failure, t);
  const attempt = useRef({ payload: "", id: "" });

  async function submit() {
    setFailure(null);
    if (!reason.trim() || (action === "confirm" && !classification)) {
      setFailure({ key: "error.review" });
      return;
    }
    const body = {
      action, reason: reason.trim(), expectedVersion: item.version,
      ...(action === "confirm" ? { classification, evidenceRevision: item.evidenceRevision } : {}),
    };
    const payload = JSON.stringify(body);
    if (attempt.current.payload !== payload) {
      const id = Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8, "0")).join("");
      attempt.current = { payload, id };
    }
    try {
      await reviewCandidate(item.key, body, attempt.current.id);
      toast.localized("success", () => i18n.t(action === "confirm" ? "manualGovernance:decision.confirmed" : "manualGovernance:decision.revoked"));
      saved();
    } catch (failure) {
      setFailure({ cause: failure });
    }
  }

  return (
    <FormModal open title={action === "confirm" ? t("decision.confirm") : t("decision.revoke")}
      subtitle={item.sourceTable} onClose={close} onSubmit={submit} submitText={t("form.save")}>
      {action === "confirm" ? <label className="form-field">
        {t("decision.classification")}
        <Select<Classification> aria-label={t("decision.classification")} placeholder={t("decision.select")} value={classification}
          onValueChange={setClassification}
          items={choices.map(value => ({ value, label: classificationLabel(t, value) }))} />
      </label> : null}
      <label className="form-field">{t("decision.reason")}
        <Textarea aria-label={t("decision.reason")} value={reason} maxLength={512} onChange={event => setReason(event.target.value)} />
      </label>
      {error ? <p role="alert">{error}</p> : null}
    </FormModal>
  );
}

function SavedEvidence({ candidateKey, version }: { candidateKey: string; version: number }) {
  const { t } = useTranslation("manualGovernance");
  const [page, onPageChange] = useState(1);
  const query = useCallback(() => reviewEvidence(candidateKey, version, page), [candidateKey, version, page]);
  const { data, error } = useResource(query);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">{t("history.loadingEvidence")}</p>;
  return <>
    <ul>{data.items.map(item => <li key={item.relationId + item.factId}>
      <strong>{item.targetTable}</strong> · {item.programName || item.programId}
      <div className="mono">{t("history.publication", { id: item.publication?.publication_id || item.batchKey })}</div>
      <div className="mono">{t("history.relation", { id: item.relationId })}</div>
      <div className="mono">{t("relation.factId", { id: item.factId })}</div>
    </li>)}</ul>
    <Pager page={page} total={data.total} label={t("history.evidencePages")} onPageChange={onPageChange} />
  </>;
}

function HistoryPage({ candidateKey, page, onPageChange }: {
  candidateKey: string; page: number; onPageChange: (page: number) => void;
}) {
  const { t } = useTranslation("manualGovernance");
  const query = useCallback(() => candidateHistory(candidateKey, page), [candidateKey, page]);
  const { data, error } = useResource(query);
  const [selected, setSelected] = useState<number | null>(null);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">{t("history.loading")}</p>;
  return <>
    <ul>{data.items.map(item => <li key={item.version}>
      <Button variant="secondary" aria-expanded={selected === item.version}
        onClick={() => setSelected(selected === item.version ? null : item.version)}>
        {t("history.version", { version: item.version })} · {item.classification ? classificationLabel(t, item.classification) : t("history.revoked")}
      </Button>
      <div>{item.actor} · {item.decidedAt} · {t("assetNumber", { id: item.assetId })}</div>
      <p>{item.reason}</p>
      {selected === item.version ? <SavedEvidence candidateKey={candidateKey} version={item.version} /> : null}
    </li>)}</ul>
    <Pager page={page} total={data.total} label={t("history.pages")} onPageChange={onPageChange} />
  </>;
}

function DetailPage({ keyValue, canEdit, canReadHistory, back, page, onPageChange, reload }: {
  keyValue: string; canEdit: boolean; canReadHistory: boolean; back: () => void;
  page: number; onPageChange: (page: number) => void; reload: () => void;
}) {
  const { t } = useTranslation("manualGovernance");
  const query = useCallback(() => candidateDetail(keyValue, page), [keyValue, page]);
  const { data, error } = useResource(query);
  const [action, setAction] = useState<Action | null>(null);
  const [historyPage, setHistoryPage] = useState(0);
  return <>
    <PageHeader title={data?.sourceTable || t("candidate.detail")} icon="table"
      back={{ onClick: back, text: t("candidate.back") }} />
    {error ? <ErrorState title={t("candidate.error")} desc={error} onRetry={reload} /> : null}
    {!data && !error ? <LoadingState title={t("candidate.loading")} desc={t("candidate.loadingHint")} /> : null}
    {data ? <>
      <div className="reference-candidate-actions">
        <p>{t(`review.${data.reviewState}`)}{data.classification ? " · " + classificationLabel(t, data.classification) : ""}
           · {data.sourceAssetId ? t("assetNumber", { id: data.sourceAssetId }) : t("candidate.unbound")}</p>
        <Button variant="secondary" onClick={reload}>{t("candidate.refresh")}</Button>
        {canEdit && data.canConfirm ? <Button variant="primary" onClick={() => setAction("confirm")}>{t("candidate.confirm")}</Button> : null}
        {canEdit && data.classification ? <Button variant="secondary" onClick={() => setAction("revoke")}>{t("candidate.revoke")}</Button> : null}
        {canReadHistory && data.version ? <Button variant="secondary" aria-expanded={historyPage > 0}
          onClick={() => setHistoryPage(historyPage > 0 ? 0 : 1)}>{t("candidate.history")}</Button> : null}
      </div>
      {historyPage > 0 ? <section className="reference-candidate-evidence" aria-label={t("candidate.history")}>
        <HistoryPage key={historyPage} page={historyPage} candidateKey={data.key} onPageChange={setHistoryPage} />
      </section> : null}
      <section aria-label={t("candidate.evidence")}>
        {data.evidence.length ? <p className="page-sub">{t("candidate.evidenceHint")}</p> : null}
        {data.evidence.length ? data.evidence.map(item => <RelationCard key={item.batchKey + item.relationId} item={item} />) :
          <p>{t("candidate.noRelations")}</p>}
      </section>
      <Pager page={page} total={data.relationCount} label={t("candidate.pages")} onPageChange={onPageChange} />
      {action ? <ReviewForm item={data} action={action} close={() => setAction(null)} saved={reload} /> : null}
    </> : null}
  </>;
}

function ListPage({ page, onPageChange, onSelect, back, reload }: {
  page: number; onPageChange: (page: number) => void; onSelect: (key: string) => void; back: () => void; reload: () => void;
}) {
  const { t } = useTranslation("manualGovernance");
  const query = useCallback(() => candidates(page), [page]);
  const { data, error } = useResource(query);
  return <>
    <PageHeader title={t("list.title")} icon="table" back={{ onClick: back, text: t("list.back") }} />
    {error ? <ErrorState title={t("list.error")} desc={error} onRetry={reload} /> : null}
    {!data && !error ? <LoadingState title={t("list.loading")} desc={t("list.loadingHint")} /> : null}
    {data?.scope ? <p className="page-sub">
      {data.scope.environment} · {data.scope.sqlProfile} / {data.scope.scheduleProfile} · {data.scope.schemas.join(t("list.separator"))}
    </p> : null}
    {data?.state === "UNAVAILABLE" ? <p role="status">{t("list.unavailable")}</p> : null}
    {data?.items.length ? <ul className="reference-candidate-list">{data.items.map((item: Candidate) => (
      <li key={item.key} className="reference-candidate-evidence">
        <Button variant="secondary" onClick={() => onSelect(item.key)}>{item.sourceTable}</Button>
        <span>{t(`review.${item.reviewState}`)} · {t("list.relations", { count: item.relationCount })}</span>
        {item.sourceAssetId ? <span className="mono">{t("assetNumber", { id: item.sourceAssetId })}</span> : null}
      </li>
    ))}</ul> : null}
    {data && !data.total ? <EmptyState title={
      data.state === "NOT_CONFIGURED" ? t("list.noScope") :
        data.state === "NOT_CONNECTED" ? t("list.noConnection") : t("list.empty")
    } /> : null}
    {data ? <Pager page={page} total={data.total} label={t("list.pages")} onPageChange={onPageChange} /> : null}
  </>;
}

export function ReferenceCandidates({ canEdit, canReadHistory, back }: {
  canEdit: boolean; canReadHistory: boolean; back: () => void;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [evidencePage, setEvidencePage] = useState(1);
  const [revision, setRevision] = useState(0);
  const reload = () => setRevision(value => value + 1);
  return (
    <div className="asset-page code-table-page reference-candidates">
      {selected ? <DetailPage key={selected + ":" + evidencePage + ":" + revision} keyValue={selected}
        page={evidencePage} onPageChange={setEvidencePage} canEdit={canEdit} canReadHistory={canReadHistory}
        back={() => setSelected(null)} reload={reload} /> :
        <ListPage key={page + ":" + revision} page={page} onPageChange={setPage}
          onSelect={key => { setEvidencePage(1); setSelected(key); }} back={back} reload={reload} />}
    </div>
  );
}
