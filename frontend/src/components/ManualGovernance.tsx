import { useEffect, useRef, useState } from "react";
import { RegisteredReferences } from "./fieldMapping/MappingReferences.tsx";
import { getAssetFields, type AssetTableField } from "../api/assets.ts";
import {
  assetChoices,
  changeRegistration,
  editions,
  history,
  kinds,
  registration,
  sources,
  type Edition,
  type HistoryEntry,
  type PhysicalIdentity,
  type Registration,
} from "../api/manualGovernance.ts";
import { Button, Input, Select, Textarea } from "../ui/index.ts";
import { ErrorState, FormModal, FormSection, LoadingState, WideTableScroll } from "./common/index.ts";

type Action = "register" | "bind" | "update" | "unbind" | "standards";
const titles = {
  register: "登记物理资产",
  bind: "认领物理资产",
  update: "编辑治理信息",
  unbind: "解除绑定",
  standards: "添加标准版次",
};
const labelOptions = (values: Record<string, string>) =>
  Object.entries(values).map(([value, label]) => ({ value, label }));
const displayError = (error: unknown) => (error instanceof Error ? error.message : "读取失败，请重试");

function Identity({ asset }: { asset: PhysicalIdentity }) {
  return (
    <dl className="indicator-detail-grid">
      {Object.entries({
        "资产 ID": asset.assetId,
        来源实例: asset.sourceKey,
        资产类型: asset.assetType,
        "外部 ID": asset.externalId,
        Catalog: asset.catalog,
        Database: asset.database,
        Schema: asset.schema,
        物理表名: asset.tableName,
        完整限定名: asset.qualifiedName,
      }).map(([name, value]) => (
        <div className="indicator-detail-item" key={name}>
          <dt className="indicator-detail-label">{name}</dt>
          <dd className="indicator-detail-value mono">{value ?? "未提供"}</dd>
        </div>
      ))}
    </dl>
  );
}

function Picker({
  selected,
  onSelect,
}: {
  selected: PhysicalIdentity | null;
  onSelect: (item: PhysicalIdentity | null) => void;
}) {
  const [q, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<Awaited<ReturnType<typeof assetChoices>> | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setResult(null);
    setError("");
    assetChoices(q, page)
      .then((data) => {
        if (active) setResult(data);
      })
      .catch((err) => {
        if (active) setError(displayError(err));
      });
    return () => {
      active = false;
    };
  }, [q, page]);
  return (
    <FormSection title="选择数仓物理资产">
      <Input
        className="inp"
        aria-label="查找数仓资产"
        placeholder="按物理表名、实例或外部 ID 查找"
        value={q}
        onChange={(e) => {
          setQuery(e.target.value);
          setPage(1);
          onSelect(null);
        }}
      />
      <Select<string>
        className="inp"
        aria-label="物理资产"
        placeholder="选择并核对物理身份"
        value={selected ? String(selected.assetId) : ""}
        items={(result?.items ?? []).map((a) => ({
          value: String(a.assetId),
          label: [a.sourceKey, a.catalog, a.database, a.schema, a.tableName, "#" + a.assetId]
            .filter(Boolean)
            .join(" / "),
        }))}
        onValueChange={(id) => onSelect(result?.items.find((a) => String(a.assetId) === id) ?? null)}
      />
      {error ? (
        <p role="alert">{error}</p>
      ) : result?.items.length === 0 ? (
        <p>没有匹配的完整来源身份。</p>
      ) : null}
      {page > 1 || result?.hasMore ? (
        <div className="head-actions">
          <Button
            disabled={page === 1}
            onClick={() => {
              setPage(page - 1);
              onSelect(null);
            }}
          >
            上一页资产
          </Button>
          <Button
            disabled={!result?.hasMore}
            onClick={() => {
              setPage(page + 1);
              onSelect(null);
            }}
          >
            下一页资产
          </Button>
        </div>
      ) : null}
      {selected ? <Identity asset={selected} /> : null}
    </FormSection>
  );
}

export function GovernanceForm({
  action,
  item,
  onClose,
  onSaved,
}: {
  action: Action;
  item?: Registration;
  onClose: () => void;
  onSaved: (data: Registration) => void;
}) {
  const [asset, setAsset] = useState<PhysicalIdentity | null>(null);
  const [form, setForm] = useState({
    governanceKind: item?.governanceKind || "",
    purpose: item?.purpose || "",
    maintenanceSourceKind: item?.maintenanceSourceKind || "",
    maintenanceRef: item?.maintenanceRef || "",
    maintainer: item?.maintainer || "",
    status: item?.status || "enabled",
    reason: "",
    authority: "",
    standardCode: "",
    scheme: "",
    edition: "",
    evidenceRef: "",
  });
  const [error, setError] = useState("");
  const set = (key: keyof typeof form, value: string) => setForm((prev) => ({ ...prev, [key]: value }));
  const field = (label: string, key: keyof typeof form) => (
    <label className="form-field" key={key}>
      {label}
      <Input aria-label={label} className="inp" value={form[key]} onChange={(e) => set(key, e.target.value)} />
    </label>
  );
  const select = (label: string, key: keyof typeof form, values: Record<string, string>) => (
    <label className="form-field">
      {label}
      <Select<string>
        className="inp"
        aria-label={label}
        placeholder="请选择"
        items={labelOptions(values)}
        value={form[key]}
        onValueChange={(v) => set(key, v || "")}
      />
    </label>
  );
  const binding = action === "register" || action === "bind";
  const attempt = useRef({ payload: "", key: "" });
  async function save() {
    setError("");
    const { reason, authority, standardCode, scheme, edition, evidenceRef, ...governance } = form;
    if (!reason.trim()) {
      setError("请填写操作原因。");
      return;
    }
    if (binding && !asset) {
      setError("请选择并核对物理资产。");
      return;
    }
    const body =
      action === "unbind"
        ? { reason }
        : action === "standards"
          ? { reason, authority, standardCode, scheme, edition, evidenceRef }
          : { ...governance, reason, ...(binding ? { assetId: asset?.assetId } : {}) };
    if (Object.entries(body).some(([k, v]) => k !== "maintenanceRef" && typeof v === "string" && !v.trim())) {
      setError("请补全分类、责任人及本次操作所需的信息。");
      return;
    }
    const path = item ? "/" + item.tableId + (action === "update" ? "" : "/" + action) : "";
    const payload = JSON.stringify(body);
    if (attempt.current.payload !== payload) attempt.current = { payload, key: Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8, "0")).join("") };
    try {
      const result = await changeRegistration(
        path,
        action === "update" ? "PATCH" : "POST",
        body,
        item?.version,
        attempt.current.key,
      );
      onSaved(result.data);
    } catch (err) {
      setError(displayError(err));
    }
  }
  return (
    <FormModal
      open
      title={titles[action]}
      subtitle={item?.tableName}
      onClose={onClose}
      onSubmit={save}
      submitText="确认保存"
    >
      {binding ? <Picker selected={asset} onSelect={setAsset} /> : null}
      {binding || action === "update" ? (
        <FormSection title="治理信息">
          {select("码表分类", "governanceKind", kinds)}
          {field("码表用途", "purpose")}
          {select("维护方式", "maintenanceSourceKind", sources)}
          {field("来源说明（选填）", "maintenanceRef")}
          {field("维护负责人", "maintainer")}
          {select("治理状态", "status", { enabled: "启用", disabled: "禁用" })}
        </FormSection>
      ) : null}
      {action === "standards" ? (
        <FormSection title="标准与版本">
          {field("发布机构", "authority")}
          {field("标准编号", "standardCode")}
          {field("码制", "scheme")}
          {field("版次", "edition")}
          {field("来源凭据说明", "evidenceRef")}
        </FormSection>
      ) : null}
      {action === "unbind" ? <p>解除后保留数仓资产、字段、正式血缘和登记历史。</p> : null}
      <label className="form-field">
        操作原因
        <Textarea aria-label="操作原因" className="inp" value={form.reason} onChange={(e) => set("reason", e.target.value)} />
      </label>
      {error ? <p role="alert">{error}</p> : null}
    </FormModal>
  );
}

export function GovernanceDetail({
  id,
  canEdit, canReadMappings, canReadLineage,
  onChanged,
}: {
  id: string;
  canEdit: boolean;
  canReadMappings: boolean;
  canReadLineage: boolean;
  onChanged: () => void;
}) {
  const [rev, refresh] = useState(0);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<{
    item: Registration;
    standards: Edition[];
    events: HistoryEntry[];
    more: boolean;
    fields: AssetTableField[];
  } | null>(null);
  const [error, setError] = useState("");
  const [action, setAction] = useState<Action | null>(null);
  useEffect(() => {
    let active = true;
    setData(null);
    setError("");
    async function load() {
      const [{ data: item }, versions, events] = await Promise.all([
        registration(id),
        editions(id),
        history(id, page),
      ]);
      const fields =
        item.bindingState === "BOUND" && item.identity
          ? await getAssetFields({ assetId: item.identity.assetId })
          : [];
      if (active)
        setData({ item, standards: versions.items, events: events.items, more: events.hasMore, fields });
    }
    load().catch((err) => {
      if (active) setError(displayError(err));
    });
    return () => {
      active = false;
    };
  }, [id, rev, page]);
  if (error) return <ErrorState title="治理信息读取失败" desc={error} onRetry={() => refresh(rev + 1)} />;
  if (!data) return <LoadingState title="读取治理信息" desc="正在读取登记、标准和字段结构。" />;
  const { item, fields, standards, events } = data;
  const button = (a: Action) => (
    <Button variant="secondary" onClick={() => setAction(a)}>
      {titles[a]}
    </Button>
  );
  return (
    <section>
      <div className="page-head">
        <h2>治理登记</h2>
        <div className="head-actions">
          {canEdit && item.bindingState === "UNBOUND" ? button("bind") : null}
          {canEdit && item.version > 0 ? button("update") : null}
          {canEdit && item.bindingState !== "UNBOUND" ? button("unbind") : null}
        </div>
      </div>
      {item.version ? (
        <dl className="indicator-detail-grid">
          {Object.entries({
            码表分类: item.governanceKind && kinds[item.governanceKind],
            用途: item.purpose,
            治理状态: item.status === "enabled" ? "启用" : "禁用",
            维护方式: item.maintenanceSourceKind && sources[item.maintenanceSourceKind],
            维护负责人: item.maintainer,
            来源说明: item.maintenanceRef,
          }).map(([k, v]) => (
            <div className="indicator-detail-item" key={k}>
              <dt className="indicator-detail-label">{k}</dt>
              <dd>{v || "未填写"}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      <h3>物理资产</h3>
      {item.bindingState === "UNBOUND" ? (
        <p>
          {item.version ? "治理关联已解除。" : "历史码表尚未绑定数仓资产。"} 认领时请核对来源实例和外部 ID。
        </p>
      ) : null}
      {item.identity ? <Identity asset={item.identity} /> : null}
      {item.bindingState === "UNAVAILABLE" ? <p>目录资产已停用，绑定仍保留。</p> : null}
      {item.bindingState === "BOUND" && item.identity ? (
        <>
          <a
            href={
              "/data-warehouse/" +
              encodeURIComponent(item.identity.tableName) +
              "?assetId=" +
              item.identity.assetId
            }
          >
            查看数仓资产详情
          </a>
          <h3>表结构 · {fields.length} 个字段</h3>
          <WideTableScroll ariaLabel="物理字段结构">
            <table className="dt">
              <thead>
                <tr>
                  {["字段 ID", "字段名", "中文名", "类型", "可空", "主键", "分区"].map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {fields.map((f) => (
                  <tr key={f.fieldId ?? f.name}>
                    <td>{f.fieldId}</td>
                    <td>{f.name}</td>
                    <td>{f.cn}</td>
                    <td>{f.type}</td>
                    <td>{f.nullable ? "是" : "否"}</td>
                    <td>{f.pk ? "是" : "否"}</td>
                    <td>{f.part ? "是" : "否"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </WideTableScroll>
          <p className="page-sub">字段来自数仓目录。当前登记仅提供结构读取。</p>
        </>
      ) : null}
      {standards.length || (item.bindingState === "BOUND" && canEdit) ? (
        <section>
          <div className="page-head">
            <h3>标准与版本</h3>
            {canEdit && item.bindingState === "BOUND" ? button("standards") : null}
          </div>
          {standards.map((s) => (
            <p key={s.id}>
              {s.authority} · {s.standardCode} · {s.scheme} · {s.edition} · {s.evidenceRef} {s.effectiveFrom && " · " + s.effectiveFrom} {s.status === "retired" && "（已退役）"}
            </p>
          ))}
        </section>
      ) : null}
      {canReadMappings && item.version > 0 && <RegisteredReferences key={item.version} table={id} canLineage={canReadLineage} />}
      {item.version > 0 ? (
        <section>
          <h3>治理维护历史</h3>
          {events.map((e) => (
            <p key={e.id}>
              <time>{e.at}</time> · {e.summary}{e.version ? " · v" + e.version : ""}{e.author && " · " + e.author}{e.reason && " · " + e.reason}
            </p>
          ))}
          {page > 1 ? <Button onClick={() => setPage(page - 1)}>较新记录</Button> : null}
          {data.more ? <Button onClick={() => setPage(page + 1)}>更早记录</Button> : null}
        </section>
      ) : null}
      {action ? (
        <GovernanceForm
          action={action}
          item={item}
          onClose={() => setAction(null)}
          onSaved={() => {
            setAction(null);
            refresh(rev + 1);
            setPage(1);
            onChanged();
          }}
        />
      ) : null}
    </section>
  );
}
