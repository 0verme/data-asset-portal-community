import "./mappingReferences.css";
import { useCallback, useEffect, useRef, useState } from "react";
import { Trans, useTranslation } from "react-i18next";
import { type CatalogId, warehouseReferencePath } from "../../utils/catalogId.ts";
import { getAssetFieldPage, type FieldOption } from "../../api/assets.ts";
import { ReferencePageError, type ReferenceQuery } from "../../api/referenceOptions.ts";
import { useReferencePage } from "../../hooks/useReferencePage.ts";
import { editions, type Edition, type Registration } from "../../api/manualGovernance.ts";
import {
  getReferences,
  lineageLinks,
  putReference,
  registrationChoices,
  reverseReferences,
  revokeReference,
  roles,
  type ForwardPage,
  type Reference,
  type ReferencePage,
} from "../../api/mappingReferences.ts";
import { Button, Input, Select, Textarea } from "../../ui/index.ts";
import { ConfirmDialog, FormModal, FormSection } from "../common/index.ts";
import { mappingErrorMessage } from "./mappingErrorMessage.ts";

function Pages({ page, more, change }: { page: number; more: boolean; change: (p: number) => void }) {
  const { t } = useTranslation("common");
  return page > 1 || more ? (
    <div className="head-actions">
      <Button disabled={page === 1} onClick={() => change(page - 1)}>
        {t("pagination.previous")}
      </Button>
      <Button disabled={!more} onClick={() => change(page + 1)}>
        {t("pagination.next")}
      </Button>
    </div>
  ) : null;
}

function ReferenceRow({ item, onRevoke }: { item: Reference; onRevoke?: (r: Reference) => void }) {
  const { t } = useTranslation("fieldMapping");
  const { mapping } = item;
  const asset = [item.sourceKey, item.schema, item.assetName, item.fieldName].filter(Boolean).join(" / ");
  const link = item.assetAvailable ? warehouseReferencePath(item.assetName, item.assetId, item.fieldId) : null;
  return (
    <article className="mapping-reference-row">
      <strong>{t(`references.roles.${item.sourceRole}`)}</strong> · {t(`references.states.${item.status}`)}
      <p>
        {link ? <a href={link}>{asset}</a> : asset}{" "}
        {item.fieldId
          ? t("references.assetAndFieldIds", { assetId: item.assetId, fieldId: item.fieldId })
          : t("references.assetId", { assetId: item.assetId })}
      </p>
      <p>
        {mapping.sourceTable}.{mapping.sourceField} → {mapping.targetTable || t("cells.pending")}.
        {mapping.targetField || t("cells.pending")}
        {" · "}
        {item.mappingAvailable ? (
          <a href={"/field-mapping?tab=field&tablePk=" + mapping.tablePk}>
            {t("references.mappingId", { id: item.fieldPk })}
          </a>
        ) : (
          t("references.mappingUnavailable")
        )}
      </p>
      {item.standardVersionId && (
        <p>
          {t("references.editionId", { edition: item.edition ?? t("references.unavailable"), id: item.standardVersionId })}
          {item.editionStatus === "retired" && ` · ${t("references.retired")}`}
        </p>
      )}
      {item.joinCondition && (
        <p>
          {t("references.joinCondition")} <code>{item.joinCondition}</code>
        </p>
      )}
      <p>{t("references.processingNote", { note: item.processingNote })}</p>
      {onRevoke && item.status !== "REVOKED" && item.status !== "UNBOUND" && (
        <Button onClick={() => onRevoke(item)}>{t("references.revoke")}</Button>
      )}
    </article>
  );
}

export function RegisteredReferences({ table, canLineage }: { table: string; canLineage: boolean }) {
  const { t } = useTranslation("fieldMapping");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<ReferencePage | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    let active = true;
    setResult(null);
    setError(null);
    reverseReferences(table, page)
      .then((r) => {
        if (active) setResult(r);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err : new Error());
      });
    return () => {
      active = false;
    };
  }, [table, page, reload]);
  return (
    <>
      <h3>{t("references.title")}</h3>
      {error !== null && <p role="alert">{mappingErrorMessage(error, t) || t("references.requestError")}{" "}
        <Button size="sm" type="button" onClick={() => setReload(n => n + 1)}>{t("action.retry", { ns: "common" })}</Button>
      </p>}
      {result?.items.map((r) => (
        <ReferenceRow key={r.id} item={r} />
      ))}
      {result && !result.items.length && <p>{t("references.empty")}</p>}
      {result && <Pages page={page} more={result.hasMore} change={setPage} />}
      {canLineage && <CollectedFacts table={table} />}
    </>
  );
}

function CollectedFacts({ table }: { table: string }) {
  const { t } = useTranslation("fieldMapping");
  const [result, setResult] = useState<Awaited<ReturnType<typeof lineageLinks>> | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    let active = true;
    setResult(null);
    setError(null);
    lineageLinks(table)
      .then((r) => {
        if (active) setResult(r);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err : new Error());
      });
    return () => {
      active = false;
    };
  }, [table, reload]);
  return (
    <section>
      <h3>{t("references.factsTitle")}</h3>
      {error !== null && <p role="alert">{mappingErrorMessage(error, t) || t("references.requestError")}{" "}
        <Button size="sm" type="button" onClick={() => setReload(n => n + 1)}>{t("action.retry", { ns: "common" })}</Button>
      </p>}
      {result && !result.hasMore && !result.items.length && <p>{t("references.factsEmpty")}</p>}
      {result?.items.map((r) => (
        <p key={r.factId} className="mapping-reference-row">
          {r.program} → {r.target} · {r.factId} · {t("references.snapshot", { id: r.snapshotId })}
          {" · "}
          <a href={"/lineage?direction=downstream&depth=2&rootId=" + encodeURIComponent(r.rootId)}>
            {t("references.viewLineage")}
          </a>
        </p>
      ))}
      {result?.hasMore && (
        <p>
          <Trans ns="fieldMapping" i18nKey="references.lineageLimit" components={{ lineage: <a href="/lineage" /> }} />
        </p>
      )}
    </section>
  );
}

function AuxiliaryFields({ assetId, value, change, setReady }: {
  assetId: CatalogId;
  value: FieldOption<CatalogId> | null;
  change: (value: FieldOption<CatalogId> | null) => void;
  setReady: (ready: boolean) => void;
}) {
  const { t } = useTranslation("fieldMapping");
  const load = useCallback((query: ReferenceQuery, signal: AbortSignal) =>
    getAssetFieldPage(assetId, "mapping", query, signal), [assetId]);
  const fields = useReferencePage(load);
  useEffect(() => { setReady(fields.total !== null); }, [fields.total, setReady]);
  const errorMessage = fields.error instanceof Error && !(fields.error instanceof ReferencePageError)
    ? mappingErrorMessage(fields.error, t) : "";
  const choices = value && !fields.items.some(item => item.fieldId === value.fieldId)
    ? [value, ...fields.items] : fields.items;
  return <>
    <label>
      {t("references.searchFields")}
      <Input className="inp" type="search" aria-label={t("references.searchFields")} value={fields.keyword}
        onChange={event => fields.setKeyword(event.target.value)} />
    </label>
    <label>
      {t("references.field")}
      <Select<string>
        className="inp"
        aria-label={t("references.field")}
        value={value ? String(value.fieldId) : "all"}
        items={[
          { value: "all", label: t("references.wholeTable") },
          ...choices.map(f => ({ value: String(f.fieldId), label: f.name + " #" + f.fieldId })),
        ]}
        onValueChange={id => change(choices.find(f => String(f.fieldId) === id) ?? null)}
      />
    </label>
    {fields.loading && <p role="status">{t("action.loading", { ns: "common" })}</p>}
    {fields.total === 0 && <p role="status">{t("action.noResults", { ns: "common" })}</p>}
    {fields.error != null && <p role="alert">{errorMessage || t("references.requestError")}
      <Button onClick={fields.retry}>{t("action.retry", { ns: "common" })}</Button>
    </p>}
    {fields.total !== null && <Pages page={fields.page}
      more={fields.page * fields.pageSize < fields.total} change={fields.onPageChange} />}
  </>;
}

function ReferenceForm({ field, revision, saved }: { field: CatalogId; revision: string; saved: () => void }) {
  const { t } = useTranslation("fieldMapping");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [choices, setChoices] = useState<Awaited<ReturnType<typeof registrationChoices>> | null>(null);
  const [selected, select] = useState<Registration | null>(null);
  const [versions, setVersions] = useState<Edition[] | null>(null);
  const [column, setColumn] = useState<FieldOption<CatalogId> | null>(null);
  const [fieldsReady, setFieldsReady] = useState(false);
  const [version, setVersion] = useState("");
  const [role, setRole] = useState<keyof typeof roles>("AUX_LOOKUP");
  const [join, setJoin] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const [reloadChoices, setReloadChoices] = useState(0);
  const [reloadVersions, setReloadVersions] = useState(0);
  const attempt = useRef({ payload: "", id: "" });
  useEffect(() => {
    let active = true;
    setChoices(null);
    setError(null);
    registrationChoices(q, page)
      .then((r) => {
        if (active) setChoices(r);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err : new Error());
      });
    return () => {
      active = false;
    };
  }, [q, page, reloadChoices]);
  useEffect(() => {
    let active = true;
    if (selected?.identity) {
      setError(null);
      editions(String(selected.tableId))
        .then(({ items }) => {
          if (active) setVersions(items.filter(v => v.status === "active"));
        })
        .catch((err) => {
          if (active) setError(err instanceof Error ? err : new Error());
        });
    }
    return () => {
      active = false;
    };
  }, [selected, reloadVersions]);
  function choose(registration: Registration | null) {
    if (registration === selected) return;
    setVersions(null);
    setVersion("");
    setColumn(null);
    setFieldsReady(false);
    setError(null);
    select(registration);
  }

  const edition = versions?.find(item => String(item.id) === version);
  const ready = fieldsReady && versions !== null && (!version || !!edition)
    && (!column || column.assetId === selected?.identity?.assetId);
  async function save() {
    if (!selected?.identity || !ready || !note.trim() || busy) return;
    const body = {
      tableId: selected.tableId,
      registrationVersion: selected.version,
      assetId: selected.identity.assetId,
      fieldId: column?.fieldId ?? null,
      standardVersionId: edition?.id ?? null,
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
    setError(null);
    try {
      await putReference(field, attempt.current.id, body);
      saved();
    } catch (err) {
      setError(err instanceof Error ? err : new Error());
    } finally {
      setBusy(false);
    }
  }
  return (
    <FormSection title={t("references.new")}>
      <div className="form-grid">
        <label>
          {t("references.search")}
          <Input
            className="inp"
            aria-label={t("references.search")}
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setPage(1);
              choose(null);
            }}
          />
        </label>
        <label>
          {t("references.asset")}
          <Select<string>
            className="inp"
            aria-label={t("references.asset")}
            value={selected ? String(selected.tableId) : ""}
            placeholder={t("references.selectIdentity")}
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
            onValueChange={(v) => choose(choices?.items.find((r) => String(r.tableId) === v) ?? null)}
          />
        </label>
        <Pages
          page={page}
          more={page * 20 < (choices?.total ?? 0)}
          change={(p) => {
            setPage(p);
            choose(null);
          }}
        />
        {choices?.items.length === 0 && <p role="status">{t("inspection.noChoices")}</p>}
        {selected?.identity && <AuxiliaryFields key={selected.tableId} assetId={selected.identity.assetId}
          value={column} change={setColumn} setReady={setFieldsReady} />}
        <label>
          {t("references.edition")}
          <Select<string>
            className="inp"
            aria-label={t("references.edition")}
            value={version || "none"}
            items={[
              { value: "none", label: t("references.unspecified") },
              ...(versions ?? []).map((v) => ({
                value: String(v.id),
                label: [v.authority, v.standardCode, v.scheme, v.edition].join(" / "),
              })),
            ]}
            onValueChange={(v) => setVersion(v === "none" ? "" : v || "")}
          />
        </label>
        <label>
          {t("references.role")}
          <Select<keyof typeof roles>
            className="inp"
            aria-label={t("references.role")}
            value={role}
            items={(Object.keys(roles) as (keyof typeof roles)[]).map((value) => ({
              value,
              label: t(`references.roles.${value}`),
            }))}
            onValueChange={(v) => setRole(v ?? "AUX_LOOKUP")}
          />
        </label>
        <label>
          {t("references.joinOptional")}
          <Textarea className="inp" maxLength={8192} value={join} onChange={(e) => setJoin(e.target.value)} />
        </label>
        <label>
          {t("references.note")}
          <Textarea
            className="inp"
            maxLength={16384}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
      </div>
      {selected?.identity && <dl className="std-reference-identity">
        <div><dt>{t("inspection.registration")}</dt><dd>{String(selected.tableId)}</dd></div>
        {column && <div><dt>{t("inspection.column")}</dt><dd>{String(column.fieldId)}</dd></div>}
        {edition && <div><dt>{t("inspection.edition")}</dt><dd>{String(edition.id)}</dd></div>}
      </dl>}
      {!error && (!choices || (selected?.identity && !versions)) && <p role="status">{t("action.loading", { ns: "common" })}</p>}
      {error !== null && <p role="alert">{mappingErrorMessage(error, t) || t("references.requestError")}{" "}
        {!choices && <Button type="button" size="sm" onClick={() => setReloadChoices(n => n + 1)}>{t("inspection.retryChoices")}</Button>}
        {selected?.identity && !versions &&
          <Button type="button" size="sm" onClick={() => setReloadVersions(n => n + 1)}>{t("inspection.retryEditions")}</Button>}
      </p>}
      <Button variant="primary" disabled={busy || !ready || !selected || !note.trim()} onClick={save}>
        {t("references.save")}
      </Button>
    </FormSection>
  );
}

export function MappingReferences({
  field,
  canWrite,
  close,
}: {
  field: CatalogId;
  canWrite: boolean;
  close: () => void;
}) {
  const { t } = useTranslation(["fieldMapping", "common"]);
  const [page, setPage] = useState(1);
  const [refresh, setRefresh] = useState(0);
  const [revokeTarget, setRevokeTarget] = useState<Reference | null>(null);
  const [data, setData] = useState<ForwardPage | null>(null);
  const [error, setError] = useState<Error | null>(null);
  useEffect(() => {
    let active = true;
    setData(null);
    setError(null);
    getReferences(field, page)
      .then((r) => {
        if (active) setData(r);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err : new Error());
      });
    return () => {
      active = false;
    };
  }, [field, page, refresh]);
  async function revoke(r: Reference) {
    setRevokeTarget(null);
    try {
      await revokeReference(field, r.id);
      setRefresh((n) => n + 1);
    } catch (err) {
      setError(err instanceof Error ? err : new Error());
    }
  }
  return (
    <>
    <FormModal open title={t("references.title")} onClose={close} cancelText={t("common:action.close")} showSubmit={false}>
      {!error && !data && <p role="status">{t("common:action.loading")}</p>}
      {error !== null && <p role="alert">{mappingErrorMessage(error, t) || t("references.requestError")}{" "}
        {!data && <Button type="button" size="sm" onClick={() => setRefresh(n => n + 1)}>{t("inspection.retryReferences")}</Button>}
      </p>}
      {data && (
        <>
          <p>
            {data.mapping.sourceTable}.{data.mapping.sourceField} → {data.mapping.targetTable}.
            {data.mapping.targetField} (#{field})
          </p>
          {data.items.map((r) => (
            <ReferenceRow key={r.id} item={r} {...(canWrite ? { onRevoke: setRevokeTarget } : {})} />
          ))}
          {!data.items.length && <p>{t("references.empty")}</p>}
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
    <ConfirmDialog
      open={canWrite && revokeTarget !== null}
      title={t("references.revokeTitle")}
      content={t("references.revokeDescription")}
      confirmText={t("references.confirmRevoke")}
      onCancel={() => setRevokeTarget(null)}
      onConfirm={() => revokeTarget && canWrite ? revoke(revokeTarget) : undefined}
    />
    </>
  );
}
