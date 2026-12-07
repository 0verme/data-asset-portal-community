import "./mappingReferences.css";
import { useEffect, useRef, useState } from "react";
import { getAssetFields, type AssetTableField } from "../../api/assets.ts";
import { editions, type Edition, type Registration } from "../../api/manualGovernance.ts";
import {
  getReferences,
  lineageLinks,
  putReference,
  registrationChoices,
  reverseReferences,
  revokeReference,
  roles,
  states,
  type ForwardPage,
  type Reference,
  type ReferencePage,
} from "../../api/mappingReferences.ts";
import { Button, Input, Select, Textarea } from "../../ui/index.ts";
import { confirmAction, FormModal, FormSection } from "../common/index.ts";

const message = (err: unknown) => (err instanceof Error ? err.message : "读取失败，请重试。");

function Pages({ page, more, change }: { page: number; more: boolean; change: (p: number) => void }) {
  return page > 1 || more ? (
    <div className="head-actions">
      <Button disabled={page === 1} onClick={() => change(page - 1)}>
        上一页
      </Button>
      <Button disabled={!more} onClick={() => change(page + 1)}>
        下一页
      </Button>
    </div>
  ) : null;
}

function ReferenceRow({ item, onRevoke }: { item: Reference; onRevoke?: (r: Reference) => void }) {
  const { mapping } = item;
  const asset = [item.sourceKey, item.schema, item.assetName, item.fieldName].filter(Boolean).join(" / ");
  const link =
    "/data-warehouse/" +
    encodeURIComponent(item.assetName ?? "") +
    "?assetId=" +
    item.assetId +
    (item.fieldId ? "&fieldId=" + item.fieldId : "");
  return (
    <article className="mapping-reference-row">
      <strong>{roles[item.sourceRole]}</strong> · {states[item.status]}
      <p>
        {item.assetAvailable && item.assetName ? <a href={link}>{asset}</a> : asset}（资产 #{item.assetId}
        {item.fieldId ? "，字段 #" + item.fieldId : ""}）
      </p>
      <p>
        {mapping.sourceTable}.{mapping.sourceField} → {mapping.targetTable || "待补充"}.
        {mapping.targetField || "待补充"}
        {" · "}
        {item.mappingAvailable ? (
          <a href={"/field-mapping?tab=field&tablePk=" + mapping.tablePk}>字段映射 #{item.fieldPk}</a>
        ) : (
          "原映射已不可用"
        )}
      </p>
      {item.standardVersionId && (
        <p>
          标准版次 {item.edition ?? "不可用"}（#{item.standardVersionId}）
          {item.editionStatus === "retired" && " · 已退役"}
        </p>
      )}
      {item.joinCondition && (
        <p>
          连接条件 <code>{item.joinCondition}</code>
        </p>
      )}
      <p>加工说明 {item.processingNote}</p>
      {onRevoke && item.status !== "REVOKED" && item.status !== "UNBOUND" && (
        <Button onClick={() => onRevoke(item)}>撤销引用</Button>
      )}
    </article>
  );
}

export function RegisteredReferences({ table, canLineage }: { table: string; canLineage: boolean }) {
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<ReferencePage | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setResult(null);
    setError("");
    reverseReferences(table, page)
      .then((r) => {
        if (active) setResult(r);
      })
      .catch((err) => {
        if (active) setError(message(err));
      });
    return () => {
      active = false;
    };
  }, [table, page]);
  return (
    <>
      <h3>人工登记的字段映射引用</h3>
      {error && <p role="alert">{error}</p>}
      {result?.items.map((r) => (
        <ReferenceRow key={r.id} item={r} />
      ))}
      {result && !result.items.length && <p>尚无人工登记的引用。</p>}
      {result && <Pages page={page} more={result.hasMore} change={setPage} />}
      {canLineage && <CollectedFacts table={table} />}
    </>
  );
}

function CollectedFacts({ table }: { table: string }) {
  const [result, setResult] = useState<Awaited<ReturnType<typeof lineageLinks>> | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    lineageLinks(table)
      .then((r) => {
        if (active) setResult(r);
      })
      .catch((err) => {
        if (active) setError(message(err));
      });
    return () => {
      active = false;
    };
  }, [table]);
  return (
    <section>
      <h3>实际采集的下游加工血缘</h3>
      {error && <p role="alert">{error}</p>}
      {result && !result.hasMore && !result.items.length && <p>当前快照无可验证的下游加工事实。</p>}
      {result?.items.map((r) => (
        <p key={r.factId} className="mapping-reference-row">
          {r.program} → {r.target} · {r.factId} · 快照 {r.snapshotId}
          {" · "}
          <a href={"/lineage?direction=downstream&depth=2&rootId=" + encodeURIComponent(r.rootId)}>
            查看正式血缘
          </a>
        </p>
      ))}
      {result?.hasMore && (
        <p>
          查询达到展示上限，请到<a href="/lineage">正式血缘</a>继续核对。
        </p>
      )}
    </section>
  );
}

function ReferenceForm({ field, revision, saved }: { field: number; revision: string; saved: () => void }) {
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [choices, setChoices] = useState<Awaited<ReturnType<typeof registrationChoices>> | null>(null);
  const [selected, select] = useState<Registration | null>(null);
  const [options, setOptions] = useState<{ fields: AssetTableField[]; versions: Edition[] } | null>(null);
  const [fieldId, setFieldId] = useState("");
  const [version, setVersion] = useState("");
  const [role, setRole] = useState<keyof typeof roles>("AUX_LOOKUP");
  const [join, setJoin] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const attempt = useRef({ payload: "", id: "" });
  useEffect(() => {
    let active = true;
    setChoices(null);
    setError("");
    registrationChoices(q, page)
      .then((r) => {
        if (active) setChoices(r);
      })
      .catch((err) => {
        if (active) setError(message(err));
      });
    return () => {
      active = false;
    };
  }, [q, page]);
  useEffect(() => {
    let active = true;
    setOptions(null);
    setFieldId("");
    setVersion("");
    if (selected?.identity) {
      Promise.all([
        getAssetFields({ assetId: selected.identity.assetId }),
        editions(String(selected.tableId)),
      ])
        .then(([fields, versions]) => {
          if (active) setOptions({ fields, versions: versions.items.filter((v) => v.status === "active") });
        })
        .catch((err) => {
          if (active) setError(message(err));
        });
    }
    return () => {
      active = false;
    };
  }, [selected]);
  async function save() {
    if (!selected?.identity || !options || !note.trim() || busy) return;
    const body = {
      tableId: selected.tableId,
      registrationVersion: selected.version,
      assetId: selected.identity.assetId,
      fieldId: Number(fieldId) || null,
      standardVersionId: Number(version) || null,
      sourceRole: role,
      joinCondition: join,
      processingNote: note,
      mappingRevision: revision,
    };
    const payload = JSON.stringify(body);
    if (attempt.current.payload !== payload) {
      // getRandomValues is also available on HTTP installations.
      const hex = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
        b.toString(16).padStart(2, "0"),
      ).join("");
      attempt.current = {
        payload,
        id: [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join(
          "-",
        ),
      };
    }
    setBusy(true);
    setError("");
    try {
      await putReference(field, attempt.current.id, body);
      saved();
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
    }
  }
  return (
    <FormSection title="登记辅助引用">
      <div className="form-grid">
        <label>
          搜索已登记资产
          <Input
            className="inp"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setPage(1);
              select(null);
            }}
          />
        </label>
        <label>
          已登记资产
          <Select<string>
            className="inp"
            aria-label="已登记资产"
            value={selected ? String(selected.tableId) : ""}
            placeholder="选择物理身份"
            items={(choices?.items ?? []).map((r) => ({
              value: String(r.tableId),
              label: [
                r.identity?.sourceKey,
                r.identity?.catalog,
                r.identity?.database,
                r.identity?.schema,
                r.identity?.tableName,
                "#" + r.identity?.assetId,
              ]
                .filter(Boolean)
                .join(" / "),
            }))}
            onValueChange={(v) => select(choices?.items.find((r) => String(r.tableId) === v) ?? null)}
          />
        </label>
        <Pages
          page={page}
          more={page * 20 < (choices?.total ?? 0)}
          change={(p) => {
            setPage(p);
            select(null);
          }}
        />
        <label>
          辅助字段
          <Select<string>
            className="inp"
            aria-label="辅助字段"
            value={fieldId || "all"}
            items={[
              { value: "all", label: "整表引用" },
              ...(options?.fields ?? [])
                .filter((f) => f.fieldId)
                .map((f) => ({ value: String(f.fieldId), label: f.name + " #" + f.fieldId })),
            ]}
            onValueChange={(v) => setFieldId(v === "all" ? "" : v || "")}
          />
        </label>
        <label>
          标准版次
          <Select<string>
            className="inp"
            aria-label="标准版次"
            value={version || "none"}
            items={[
              { value: "none", label: "未指定" },
              ...(options?.versions ?? []).map((v) => ({
                value: String(v.id),
                label: [v.authority, v.standardCode, v.scheme, v.edition].join(" / "),
              })),
            ]}
            onValueChange={(v) => setVersion(v === "none" ? "" : v || "")}
          />
        </label>
        <label>
          来源角色
          <Select<keyof typeof roles>
            className="inp"
            aria-label="来源角色"
            value={role}
            items={(Object.keys(roles) as (keyof typeof roles)[]).map((value) => ({
              value,
              label: roles[value],
            }))}
            onValueChange={(v) => setRole(v ?? "AUX_LOOKUP")}
          />
        </label>
        <label>
          连接条件（选填）
          <Textarea className="inp" maxLength={8192} value={join} onChange={(e) => setJoin(e.target.value)} />
        </label>
        <label>
          加工说明
          <Textarea
            className="inp"
            maxLength={16384}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
      </div>
      {error && <p role="alert">{error}</p>}
      <Button variant="primary" disabled={busy || !options || !selected || !note.trim()} onClick={save}>
        保存辅助引用
      </Button>
    </FormSection>
  );
}

export function MappingReferences({
  field,
  canWrite,
  close,
}: {
  field: number;
  canWrite: boolean;
  close: () => void;
}) {
  const [page, setPage] = useState(1);
  const [refresh, setRefresh] = useState(0);
  const [data, setData] = useState<ForwardPage | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setData(null);
    setError("");
    getReferences(field, page)
      .then((r) => {
        if (active) setData(r);
      })
      .catch((err) => {
        if (active) setError(message(err));
      });
    return () => {
      active = false;
    };
  }, [field, page, refresh]);
  async function revoke(r: Reference) {
    const confirmed = await confirmAction({
      title: "撤销辅助引用",
      content: "撤销后仍可查看本次登记的字段和版次。",
      confirmText: "确认撤销",
    });
    if (!confirmed) return;
    try {
      await revokeReference(field, r.id);
      setRefresh((n) => n + 1);
    } catch (err) {
      setError(message(err));
    }
  }
  return (
    <FormModal open title="人工登记的字段映射引用" onClose={close} cancelText="关闭" showSubmit={false}>
      {error && <p role="alert">{error}</p>}
      {data && (
        <>
          <p>
            {data.mapping.sourceTable}.{data.mapping.sourceField} → {data.mapping.targetTable}.
            {data.mapping.targetField}（#{field}）
          </p>
          {data.items.map((r) => (
            <ReferenceRow key={r.id} item={r} {...(canWrite ? { onRevoke: revoke } : {})} />
          ))}
          {!data.items.length && <p>尚无人工登记的引用。</p>}
          <Pages page={page} more={data.hasMore} change={setPage} />
          {canWrite && (
            <ReferenceForm
              field={field}
              revision={data.mappingRevision}
              saved={() => {
                setPage(1);
                setRefresh((n) => n + 1);
              }}
            />
          )}
        </>
      )}
    </FormModal>
  );
}
