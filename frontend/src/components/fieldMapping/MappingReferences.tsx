import "./mappingReferences.css";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Trans, useTranslation } from "react-i18next";
import { type CatalogId, positiveCatalogId, warehouseReferencePath } from "../../utils/catalogId.ts";
import { getAssetFieldPage, type FieldOption } from "../../api/assets.ts";
import { ReferencePageError, type ReferenceQuery } from "../../api/referenceOptions.ts";
import { useReferencePage } from "../../hooks/useReferencePage.ts";
import type { Edition, Registration } from "../../api/manualGovernance.ts";
import { useCatalogDetail } from "../../hooks/useCatalogPage.ts";
import { useEditionPage } from "../../hooks/useEditionPage.ts";
import { EditionPages } from "../EditionPages.tsx";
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
} from "../../api/mappingReferences.ts";
import { Button, Input, Select, Textarea } from "../../ui/index.ts";
import { ConfirmDialog, FormModal, FormSection } from "../common/index.ts";
import { mappingErrorMessage } from "./mappingErrorMessage.ts";

function Pages({ page, more, change, disabled = false }: {
  page: number; more: boolean; change: (p: number) => void; disabled?: boolean;
}) {
  const { t } = useTranslation("common");
  return page > 1 || more ? (
    <div className="head-actions">
      <Button disabled={disabled || page === 1} onClick={() => change(page - 1)}>
        {t("pagination.previous")}
      </Button>
      <Button disabled={disabled || !more} onClick={() => change(page + 1)}>
        {t("pagination.next")}
      </Button>
    </div>
  ) : null;
}

function ended(item: Reference) {
  return item.status === "REVOKED" || item.status === "UNBOUND";
}

function ReferenceRow({ item, onRevoke }: { item: Reference; onRevoke?: (id: string) => void }) {
  const { t } = useTranslation("fieldMapping");
  const { mapping } = item;
  const asset = [item.sourceKey, item.schema, item.assetName, item.fieldName].filter(Boolean).join(" / ");
  const link = item.assetAvailable ? warehouseReferencePath(item.assetName, item.assetId, item.fieldId) : null;
  return (
    <article className="mapping-reference-row">
      <strong>{t(`references.roles.${item.sourceRole}`)}</strong> · {t(`references.states.${item.status}`)}
      <p>
        {link ? <a href={link}>{asset}</a> : asset}{" "}
        {item.fieldId != null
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
      {item.standardVersionId != null && (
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
      {onRevoke && !ended(item) && (
        <Button onClick={() => onRevoke(item.id)}>{t("references.revoke")}</Button>
      )}
    </article>
  );
}

export function RegisteredReferences({ table, canLineage }: { table: string; canLineage: boolean }) {
  const { t } = useTranslation("fieldMapping");
  const [page, setPage] = useState(1);
  const { data: result, failure, retry } = useCatalogDetail(
    JSON.stringify([table, page]), signal => reverseReferences(table, page, signal),
  );
  return (
    <>
      <h3>{t("references.title")}</h3>
      {failure && <p role="alert">{(failure.cause instanceof Error && mappingErrorMessage(failure.cause, t)) || t("references.requestError")}{" "}
        <Button size="sm" type="button" onClick={retry}>{t("action.retry", { ns: "common" })}</Button>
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
  const { data: result, failure, retry } = useCatalogDetail(table, signal => lineageLinks(table, signal));
  return (
    <section>
      <h3>{t("references.factsTitle")}</h3>
      {failure && <p role="alert">{(failure.cause instanceof Error && mappingErrorMessage(failure.cause, t)) || t("references.requestError")}{" "}
        <Button size="sm" type="button" onClick={retry}>{t("action.retry", { ns: "common" })}</Button>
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

function ReferenceForm({
  field, revision, enabled, writing, saved, setWriting, revokedId, references, failedRevokeId, onRevoke,
}: {
  field: CatalogId;
  revokedId: string | null;
  failedRevokeId: string | null;
  onRevoke: (id: string) => void;
  references: Reference[];
  revision: string;
  enabled: boolean;
  writing: boolean;
  saved: () => void;
  setWriting: (value: boolean) => void;
}) {
  const { t } = useTranslation("fieldMapping");
  const choices = useReferencePage(registrationChoices);
  const [selected, select] = useState<Registration | null>(null);
  const versions = useEditionPage(selected?.identity ? String(selected.tableId) : null, true);
  const [column, setColumn] = useState<FieldOption<CatalogId> | null>(null);
  const [fieldsReady, setFieldsReady] = useState(false);
  const [edition, setEdition] = useState<Edition | null>(null);
  const [role, setRole] = useState<keyof typeof roles>("AUX_LOOKUP");
  const [join, setJoin] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<Error | null>(null);
  const attempt = useRef({ payload: "", id: "" });
  const [pendingRevoke, setPendingRevoke] = useState<string | null>(null);

  // A lost PUT response can leave a saved row and a retryable draft. After
  // revocation or unbinding, its original receipt cannot register it again.
  useLayoutEffect(() => {
    const { id } = attempt.current;
    if (!id) return;
    const row = references.find(item => item.id === id);
    if (id === revokedId || (row && ended(row))) {
      attempt.current = { payload: "", id: "" };
      setPendingRevoke(null);
      setError(null);
    } else if (row) {
      setPendingRevoke(null);
    } else if (failedRevokeId === id) {
      // A concurrent insert can push the row onto another page. Neither
      // success nor failure can be inferred from its absence on this page.
      setPendingRevoke(id);
      setError(null);
    }
  }, [revokedId, failedRevokeId, references]);
  function choose(registration: Registration | null) {
    if (registration === selected) return;
    setEdition(null);
    setColumn(null);
    setFieldsReady(false);
    setError(null);
    select(registration);
  }

  const items = versions.data?.items ?? [];
  const options = edition && !items.some(item => item.id === edition.id) ? [edition, ...items] : items;
  const ready = enabled && !writing && !pendingRevoke && fieldsReady && !!versions.data && !!selected?.identity
    && positiveCatalogId(selected.tableId) !== null && positiveCatalogId(selected.identity.assetId) !== null
    && (!edition || positiveCatalogId(edition.id) !== null)
    && (!column || (column.assetId === selected.identity.assetId && positiveCatalogId(column.fieldId) !== null));
  function message(cause: unknown) {
    return (cause instanceof Error && !(cause instanceof ReferencePageError) && mappingErrorMessage(cause, t))
      || t("references.requestError");
  }
  async function save() {
    if (!selected?.identity || !ready || !note.trim()) return;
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
    setWriting(true);
    setError(null);
    try {
      await putReference(field, attempt.current.id, body);
      saved();
    } catch (err) {
      setError(err instanceof Error ? err : new Error());
    } finally {
      setWriting(false);
    }
  }
  return (
    <FormSection title={t("references.new")}>
      <fieldset className="form-grid mapping-reference-inputs" disabled={writing}>
        <label>
          {t("references.search")}
          <Input
            className="inp"
            aria-label={t("references.search")}
            value={choices.keyword}
            onChange={(e) => {
              choices.setKeyword(e.target.value);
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
            items={choices.items.map((r) => ({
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
            onValueChange={(v) => choose(choices.items.find((r) => String(r.tableId) === v) ?? null)}
          />
        </label>
        {choices.total !== null && <Pages
          page={choices.page}
          more={choices.page * choices.pageSize < choices.total}
          change={(p) => {
            choices.onPageChange(p);
            choose(null);
          }}
        />}
        {choices.total === 0 && <p role="status">{t("inspection.noChoices")}</p>}
        {selected?.identity && <AuxiliaryFields key={selected.tableId} assetId={selected.identity.assetId}
          value={column} change={setColumn} setReady={setFieldsReady} />}
        <label>
          {t("references.edition")}
          <Select<string>
            className="inp"
            aria-label={t("references.edition")}
            value={edition ? String(edition.id) : "none"}
            items={[
              { value: "none", label: t("references.unspecified") },
              ...options.map((v) => ({
                value: String(v.id),
                label: [v.authority, v.standardCode, v.scheme, v.edition].join(" / "),
              })),
            ]}
            onValueChange={v => setEdition(options.find(item => String(item.id) === v) ?? null)}
          />
        </label>
        {versions.data && <EditionPages {...versions} />}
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
      </fieldset>
      {selected?.identity && <dl className="std-reference-identity">
        <div><dt>{t("inspection.registration")}</dt><dd>{String(selected.tableId)}</dd></div>
        {column && <div><dt>{t("inspection.column")}</dt><dd>{String(column.fieldId)}</dd></div>}
        {edition && <div><dt>{t("inspection.edition")}</dt><dd>{String(edition.id)}</dd></div>}
      </dl>}
      {(choices.loading || versions.loading) && <p role="status">{t("action.loading", { ns: "common" })}</p>}
      {choices.error != null && <p role="alert">{message(choices.error)}{" "}
        <Button type="button" size="sm" onClick={choices.retry}>{t("inspection.retryChoices")}</Button>
      </p>}
      {versions.failure && <p role="alert">{message(versions.failure.cause)}{" "}
        <Button type="button" size="sm" onClick={versions.retry}>{t("inspection.retryEditions")}</Button>
      </p>}
      {error && <p role="alert">{message(error)}</p>}
      {pendingRevoke && <p role="alert">
        {t("references.pendingRevoke", { id: pendingRevoke })}{" "}
        <Button type="button" size="sm" disabled={!enabled || writing} onClick={() => onRevoke(pendingRevoke)}>
          {t("references.retryRevoke")}
        </Button>
      </p>}
      <Button variant="primary" disabled={!ready || !note.trim()} onClick={save}>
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
  const [request, setRequest] = useState<{
    page: number;
    failedRevoke?: { id: string; cause: Error };
  }>({ page: 1 });
  const [result, setResult] = useState<{ request: typeof request; data: ForwardPage } | null>(null);
  const [revokeTarget, setRevokeTarget] = useState<string | null>(null);
  const [revokedId, setRevokedId] = useState<string | null>(null);
  const [writing, setWriting] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  // Keep the form and its idempotency key across read retries and paging,
  // but only accept writes against a successfully read current revision.
  const data = result?.request === request ? result.data : null;
  function load(page: number) {
    setError(null);
    setRequest({ page });
  }
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    queueMicrotask(async () => {
      if (signal.aborted) return;
      try {
        const next = await getReferences(field, request.page, signal);
        if (signal.aborted) return;
        const failure = request.failedRevoke;
        if (failure && !next.items.some(row => row.id === failure.id && ended(row))) {
          setError(failure.cause);
        }
        setResult({ request, data: next });
      } catch (err) {
        if (!signal.aborted) setError(err instanceof Error ? err : new Error());
      }
    });
    return () => controller.abort();
  }, [field, request]);
  async function revoke(id: string) {
    if (!data || writing) return;
    setRevokeTarget(null);
    setWriting(true);
    try {
      await revokeReference(field, id);
      setRevokedId(id);
      load(request.page);
    } catch (err) {
      // A lost DELETE response may hide a successful revocation. Recheck
      // this page before accepting another write against the draft.
      setError(null);
      setRequest({ page: request.page, failedRevoke: { id, cause: err instanceof Error ? err : new Error() } });
    } finally {
      setWriting(false);
    }
  }
  return (
    <>
    <FormModal open busy={writing} title={t("references.title")} onClose={close} cancelText={t("common:action.close")} showSubmit={false}>
      {!error && !data && <p role="status">{t("common:action.loading")}</p>}
      {error !== null && <p role="alert">{mappingErrorMessage(error, t) || t("references.requestError")}{" "}
        {!data && <Button type="button" size="sm" onClick={() => { setError(null); setRequest({ ...request }); }}>{t("inspection.retryReferences")}</Button>}
      </p>}
      {data && (
        <>
          <p>
            {data.mapping.sourceTable}.{data.mapping.sourceField} → {data.mapping.targetTable}.
            {data.mapping.targetField} (#{field})
          </p>
          {data.items.map((r) => (
            <ReferenceRow key={r.id} item={r} {...(canWrite && !writing ? { onRevoke: setRevokeTarget } : {})} />
          ))}
          {!data.items.length && <p>{t("references.empty")}</p>}
          <Pages page={request.page} more={data.hasMore} change={load} disabled={writing} />
        </>
      )}
      {canWrite && result && (
        <ReferenceForm
          key={result.data.mappingRevision}
          field={field}
          revision={result.data.mappingRevision}
          revokedId={revokedId}
          failedRevokeId={data ? request.failedRevoke?.id ?? null : null}
          onRevoke={setRevokeTarget}
          references={result.data.items}
          enabled={!!data}
          writing={writing}
          setWriting={setWriting}
          saved={() => {
            setResult(null);
            load(1);
          }}
        />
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
