import { useCallback, useEffect, useRef, useState } from "react";
import {
  candidateDetail, candidateHistory, candidatePageSize, candidates, classifications, reviewCandidate,
  reviewEvidence,
} from "../api/referenceCandidates.ts";
import type { Candidate, CandidateDetail, Classification, Relation } from "../api/referenceCandidates.ts";
import "./referenceCandidates.css";
import { Button, Select, TablePagination, Textarea } from "../ui/index.ts";
import { EmptyState, ErrorState, FormModal, LoadingState, PageHeader, toast } from "./common/index.ts";

const reviewLabels = {
  PENDING: "待人工确认", CONFIRMED: "已确认", NEEDS_REVIEW: "待复核", REVOKED: "已撤销",
};
const evidenceLabels = {
  READY: "有效", CONFLICT: "发布冲突", AMBIGUOUS_ASSET: "资产身份有歧义",
  ASSET_UNAVAILABLE: "资产不可用", UNAVAILABLE: "对账暂不可用", EXPIRED: "已过期", UNPAIRED: "同批次程序证据不全",
};
type Action = "confirm" | "revoke";

function errorText(error: unknown) {
  return error instanceof Error ? error.message : "读取失败，请重试。";
}

function useResource<T>(request: () => Promise<T>) {
  const [state, setState] = useState<{ data?: T; error?: string }>({});
  useEffect(() => {
    let active = true;
    void request().then(data => {
      if (active) setState({ data });
    }, error => {
      if (active) setState({ error: errorText(error) });
    });
    return () => { active = false; };
  }, [request]);
  return state;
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
  return (
    <details className="reference-candidate-evidence">
      <summary><strong>{item.targetTable}</strong> · {evidenceLabels[item.state]} · {item.sqlProgramCount} 个程序</summary>
      <dl>
        <dt>目标资产</dt><dd>{item.targetAssetId ? "#" + item.targetAssetId : "未绑定"}</dd>
        <dt>发布范围</dt><dd>{item.coverage === "FULL" ? "全量" : "指定目标"}</dd>
        <dt>原始关系</dt><dd className="mono">{item.relationId}</dd>
        <dt>发布标识</dt><dd className="mono">{item.publicationId} · {item.batchKey}</dd>
        <dt>SQL 批次</dt><dd className="mono">{item.sql.batch_id} · {item.sql.observed_at}</dd>
        <dt>Schedule 批次</dt><dd className="mono">{item.schedule.batch_id} · {item.schedule.observed_at}</dd>
        <dt>抑制原因</dt><dd className="mono">{item.reason}</dd>
      </dl>
      {item.programs.length ? <ul>{item.programs.map(program => (
        <li key={program.factId}>
          {program.programName} <div className="mono">程序 {program.programId}</div>
          <div className="mono">事实 {program.factId}</div>
        </li>
      ))}</ul> : null}
    </details>
  );
}

function ReviewForm({ item, action, close, saved }: {
  item: CandidateDetail; action: Action; close: () => void; saved: () => void;
}) {
  const [classification, setClassification] = useState<Classification | null>(item.classification);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const attempt = useRef({ payload: "", id: "" });

  async function submit() {
    setError("");
    if (!reason.trim() || (action === "confirm" && !classification)) {
      setError("请填写操作所需的分类和理由。");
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
      toast.success(action === "confirm" ? "已确认来源分类" : "已撤销来源分类");
      saved();
    } catch (failure) {
      setError(errorText(failure));
    }
  }

  return (
    <FormModal open title={action === "confirm" ? "确认来源分类" : "撤销来源分类"}
      subtitle={item.sourceTable} onClose={close} onSubmit={submit} submitText="确认保存">
      {action === "confirm" ? <label className="form-field">
        来源分类
        <Select<Classification> aria-label="来源分类" placeholder="请选择来源分类" value={classification}
          onValueChange={setClassification}
          items={(Object.keys(classifications) as Classification[]).map(value => ({ value, label: classifications[value] }))} />
      </label> : null}
      <label className="form-field">操作理由
        <Textarea aria-label="操作理由" value={reason} maxLength={512} onChange={event => setReason(event.target.value)} />
      </label>
      {error ? <p role="alert">{error}</p> : null}
    </FormModal>
  );
}

function SavedEvidence({ candidateKey, version }: { candidateKey: string; version: number }) {
  const [page, onPageChange] = useState(1);
  const query = useCallback(() => reviewEvidence(candidateKey, version, page), [candidateKey, version, page]);
  const { data, error } = useResource(query);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">正在读取决策证据</p>;
  return <>
    <ul>{data.items.map(item => <li key={item.relationId + item.factId}>
      <strong>{item.targetTable}</strong> · {item.programName || item.programId}
      <div className="mono">发布 {item.publication?.publication_id || item.batchKey}</div>
      <div className="mono">关系 {item.relationId}</div>
      <div className="mono">事实 {item.factId}</div>
    </li>)}</ul>
    <Pager page={page} total={data.total} label="历史证据分页" onPageChange={onPageChange} />
  </>;
}

function HistoryPage({ candidateKey, page, onPageChange }: {
  candidateKey: string; page: number; onPageChange: (page: number) => void;
}) {
  const query = useCallback(() => candidateHistory(candidateKey, page), [candidateKey, page]);
  const { data, error } = useResource(query);
  const [selected, setSelected] = useState<number | null>(null);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">正在读取治理历史</p>;
  return <>
    <ul>{data.items.map(item => <li key={item.version}>
      <Button variant="secondary" aria-expanded={selected === item.version}
        onClick={() => setSelected(selected === item.version ? null : item.version)}>
        版本 {item.version} · {item.classification ? classifications[item.classification] : "撤销"}
      </Button>
      <div>{item.actor} · {item.decidedAt} · 资产 #{item.assetId}</div>
      <p>{item.reason}</p>
      {selected === item.version ? <SavedEvidence candidateKey={candidateKey} version={item.version} /> : null}
    </li>)}</ul>
    <Pager page={page} total={data.total} label="治理历史分页" onPageChange={onPageChange} />
  </>;
}

function DetailPage({ keyValue, canEdit, canReadHistory, back, page, onPageChange, reload }: {
  keyValue: string; canEdit: boolean; canReadHistory: boolean; back: () => void;
  page: number; onPageChange: (page: number) => void; reload: () => void;
}) {
  const query = useCallback(() => candidateDetail(keyValue, page), [keyValue, page]);
  const { data, error } = useResource(query);
  const [action, setAction] = useState<Action | null>(null);
  const [historyPage, setHistoryPage] = useState(0);
  return <>
    <PageHeader title={data?.sourceTable || "候选详情"} icon="table"
      back={{ onClick: back, text: "返回静态来源候选" }} />
    {error ? <ErrorState title="候选读取失败" desc={error} onRetry={reload} /> : null}
    {!data && !error ? <LoadingState title="正在读取候选详情" desc="读取当前发布的逐关系证据。" /> : null}
    {data ? <>
      <div className="reference-candidate-actions">
        <p>{reviewLabels[data.reviewState]}{data.classification ? " · " + classifications[data.classification] : ""}
          {data.sourceAssetId ? " · 资产 #" + data.sourceAssetId : " · 资产未绑定"}</p>
        <Button variant="secondary" onClick={reload}>刷新证据</Button>
        {canEdit && data.canConfirm ? <Button variant="primary" onClick={() => setAction("confirm")}>确认分类</Button> : null}
        {canEdit && data.classification ? <Button variant="secondary" onClick={() => setAction("revoke")}>撤销分类</Button> : null}
        {canReadHistory && data.version ? <Button variant="secondary" aria-expanded={historyPage > 0}
          onClick={() => setHistoryPage(historyPage > 0 ? 0 : 1)}>治理历史</Button> : null}
      </div>
      {historyPage > 0 ? <section className="reference-candidate-evidence" aria-label="治理历史">
        <HistoryPage key={historyPage} page={historyPage} candidateKey={data.key} onPageChange={setHistoryPage} />
      </section> : null}
      <section aria-label="当前关系证据">
        {data.evidence.length ? <p className="page-sub">对账在本作用域未观察到来源表的内部加工程序。请根据资产用途人工判定。</p> : null}
        {data.evidence.length ? data.evidence.map(item => <RelationCard key={item.batchKey + item.relationId} item={item} />) :
          <p>当前覆盖范围内无候选关系。</p>}
      </section>
      <Pager page={page} total={data.relationCount} label="关系证据分页" onPageChange={onPageChange} />
      {action ? <ReviewForm item={data} action={action} close={() => setAction(null)} saved={reload} /> : null}
    </> : null}
  </>;
}

function ListPage({ page, onPageChange, onSelect, back, reload }: {
  page: number; onPageChange: (page: number) => void; onSelect: (key: string) => void; back: () => void; reload: () => void;
}) {
  const query = useCallback(() => candidates(page), [page]);
  const { data, error } = useResource(query);
  return <>
    <PageHeader title="静态来源候选" icon="table" back={{ onClick: back, text: "返回手工码表管理" }} />
    {error ? <ErrorState title="候选列表读取失败" desc={error} onRetry={reload} /> : null}
    {!data && !error ? <LoadingState title="正在读取候选列表" desc="核对试点作用域的有效发布。" /> : null}
    {data?.scope ? <p className="page-sub">
      {data.scope.environment} · {data.scope.sqlProfile} / {data.scope.scheduleProfile} · {data.scope.schemas.join("、")}
    </p> : null}
    {data?.state === "UNAVAILABLE" ? <p role="status">最近一次对账不可用，暂缓确认。历史决策仍可查看。</p> : null}
    {data?.items.length ? <ul className="reference-candidate-list">{data.items.map((item: Candidate) => (
      <li key={item.key} className="reference-candidate-evidence">
        <Button variant="secondary" onClick={() => onSelect(item.key)}>{item.sourceTable}</Button>
        <span>{reviewLabels[item.reviewState]} · {item.relationCount} 条关系</span>
        {item.sourceAssetId ? <span className="mono">资产 #{item.sourceAssetId}</span> : null}
      </li>
    ))}</ul> : null}
    {data && !data.total ? <EmptyState title={
      data.state === "NOT_CONFIGURED" ? "尚未配置试点作用域" :
        data.state === "NOT_CONNECTED" ? "当前作用域未接入对账发布" : "当前没有来源候选"
    } /> : null}
    {data ? <Pager page={page} total={data.total} label="来源候选分页" onPageChange={onPageChange} /> : null}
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
