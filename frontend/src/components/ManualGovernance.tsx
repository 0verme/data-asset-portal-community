import { useCallback, useEffect, useRef, useState } from "react";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import { governanceErrorMessage, type GovernanceError } from "./manualGovernanceError.ts";
import { RegisteredReferences } from "./fieldMapping/MappingReferences.tsx";
import { type CatalogId, warehouseReferencePath } from "../utils/catalogId.ts";
import { getAssetFieldPage } from "../api/assets.ts";
import type { ReferenceQuery } from "../api/referenceOptions.ts";
import { useReferencePage } from "../hooks/useReferencePage.ts";
import {
  assetChoices,
  changeRegistration,
  editions,
  history,
  kinds,
  registration,
  sources,
  type Edition,
  type PhysicalIdentity,
  type Registration,
} from "../api/manualGovernance.ts";
import { Button, Input, Select, Textarea } from "../ui/index.ts";
import { ErrorState, FormModal, FormSection, LoadingState, WideTableScroll } from "./common/index.ts";

type Action = "register" | "bind" | "update" | "unbind" | "standards";

function governanceLabels(t: TFunction<"manualGovernance">) {
  const kindCodes = Object.keys(kinds) as (keyof typeof kinds)[];
  const sourceCodes = Object.keys(sources) as (keyof typeof sources)[];
  return {
    governanceKind: new Map<string, string>(kindCodes.map(code => [code, t(`kind.${code}`)])),
    maintenanceSourceKind: new Map<string, string>(sourceCodes.map(code => [code, t(`source.${code}`)])),
    status: new Map([["enabled", t("form.enabled")], ["disabled", t("form.disabled")]]),
  };
}

function Identity({ asset }: { asset: PhysicalIdentity }) {
  const { t } = useTranslation("manualGovernance");
  return (
    <dl className="indicator-detail-grid">
      {(["assetId", "sourceKey", "assetType", "externalId", "catalog", "database", "schema", "tableName", "qualifiedName"] as const).map((name) => (
        <div className="indicator-detail-item" key={name}>
          <dt className="indicator-detail-label">{t(`identity.${name}`)}</dt>
          <dd className="indicator-detail-value mono">{asset[name] ?? t("notProvided")}</dd>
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
  const { t } = useTranslation("manualGovernance");
  const [q, setQuery] = useState("");
  const [reload, setReload] = useState(0);
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<Awaited<ReturnType<typeof assetChoices>> | null>(null);
  const [error, setError] = useState<GovernanceError | null>(null);
  useEffect(() => {
    let active = true;
    setResult(null);
    setError(null);
    assetChoices(q, page)
      .then((data) => {
        if (active) setResult(data);
      })
      .catch((err) => {
        if (active) setError({ cause: err });
      });
    return () => {
      active = false;
    };
  }, [q, page, reload]);
  return (
    <FormSection title={t("picker.title")}>
      <Input
        className="inp"
        aria-label={t("picker.search")}
        placeholder={t("picker.searchHint")}
        value={q}
        onChange={(e) => {
          setQuery(e.target.value);
          setPage(1);
          onSelect(null);
        }}
      />
      <Select<string>
        className="inp"
        aria-label={t("physicalAsset")}
        placeholder={t("picker.selectHint")}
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
        <p role="alert">
          {governanceErrorMessage(error, t)}{" "}
          <Button type="button" size="sm" onClick={() => setReload(n => n + 1)}>{t("action.retry", { ns: "common" })}</Button>
        </p>
      ) : !result ? (
        <p role="status">{t("action.loading", { ns: "common" })}</p>
      ) : result.items.length === 0 ? (
        <p>{t("picker.noMatches")}</p>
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
            {t("picker.previous")}
          </Button>
          <Button
            disabled={!result?.hasMore}
            onClick={() => {
              setPage(page + 1);
              onSelect(null);
            }}
          >
            {t("picker.next")}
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
  const { t } = useTranslation("manualGovernance");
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
  const [error, setError] = useState<GovernanceError | null>(null);
  const set = (key: keyof typeof form, value: string) => setForm((prev) => ({ ...prev, [key]: value }));
  const field = (label: string, key: keyof typeof form) => (
    <label className="form-field" key={key}>
      {label}
      <Input aria-label={label} className="inp" value={form[key]} onChange={(e) => set(key, e.target.value)} />
    </label>
  );
  const labels = governanceLabels(t);
  const select = (label: string, key: keyof typeof labels) => {
    const options = labels[key];
    const current = form[key];
    const items = Array.from(options, ([value, label]) => ({ value, label }));
    if (current && !options.has(current)) items.push({ value: current, label: current });
    return (
      <label className="form-field">
        {label}
        <Select<string>
          className="inp"
          aria-label={label}
          placeholder={t("form.select")}
          items={items}
          value={form[key]}
          onValueChange={(v) => set(key, v || "")}
        />
      </label>
    );
  };
  const binding = action === "register" || action === "bind";
  const attempt = useRef({ payload: "", key: "" });
  async function save() {
    setError(null);
    const { reason, authority, standardCode, scheme, edition, evidenceRef, ...governance } = form;
    if (!reason.trim()) {
      setError({ key: "error.reason" });
      return;
    }
    if (binding && !asset) {
      setError({ key: "error.asset" });
      return;
    }
    const body =
      action === "unbind"
        ? { reason }
        : action === "standards"
          ? { reason, authority, standardCode, scheme, edition, evidenceRef }
          : { ...governance, reason, ...(binding ? { assetId: asset?.assetId } : {}) };
    if (Object.entries(body).some(([k, v]) => k !== "maintenanceRef" && typeof v === "string" && !v.trim())) {
      setError({ key: "error.incomplete" });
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
      setError({ cause: err });
    }
  }
  return (
    <FormModal
      open
      title={t(`action.${action}`)}
      subtitle={item?.tableName}
      onClose={onClose}
      onSubmit={save}
      submitText={t("form.save")}
    >
      {binding ? <Picker selected={asset} onSelect={setAsset} /> : null}
      {binding || action === "update" ? (
        <FormSection title={t("form.governance")}>
          {select(t("form.kind"), "governanceKind")}
          {field(t("form.purpose"), "purpose")}
          {select(t("form.source"), "maintenanceSourceKind")}
          {field(t("form.sourceNote"), "maintenanceRef")}
          {field(t("form.maintainer"), "maintainer")}
          {select(t("form.status"), "status")}
        </FormSection>
      ) : null}
      {action === "standards" ? (
        <FormSection title={t("standards")}>
          {field(t("form.authority"), "authority")}
          {field(t("form.standardCode"), "standardCode")}
          {field(t("form.scheme"), "scheme")}
          {field(t("form.edition"), "edition")}
          {field(t("form.evidence"), "evidenceRef")}
        </FormSection>
      ) : null}
      {action === "unbind" ? <p>{t("form.unbindHint")}</p> : null}
      <label className="form-field">
        {t("form.reason")}
        <Textarea aria-label={t("form.reason")} className="inp" value={form.reason} onChange={(e) => set("reason", e.target.value)} />
      </label>
      {error ? <p role="alert">{governanceErrorMessage(error, t)}</p> : null}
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
  const { t } = useTranslation("manualGovernance");
  const [rev, refresh] = useState(0);
  const [data, setData] = useState<{ item: Registration; standards: Edition[] } | null>(null);
  const [error, setError] = useState<GovernanceError | null>(null);
  const [action, setAction] = useState<Action | null>(null);
  useEffect(() => {
    let active = true;
    setData(null);
    setError(null);
    async function load() {
      const [{ data: item }, versions] = await Promise.all([registration(id), editions(id)]);
      if (active) setData({ item, standards: versions.items });
    }
    load().catch((err) => {
      if (active) setError({ cause: err });
    });
    return () => {
      active = false;
    };
  }, [id, rev]);
  if (error) return <ErrorState title={t("detail.loadError")} desc={governanceErrorMessage(error, t)} onRetry={() => refresh(rev + 1)} />;
  if (!data) return <LoadingState title={t("detail.loading")} desc={t("detail.loadingHint")} />;
  const { item, standards } = data;
  const assetLink = item.identity && warehouseReferencePath(item.identity.tableName, item.identity.assetId);
  const labels = governanceLabels(t);
  const button = (a: Action) => (
    <Button variant="secondary" onClick={() => setAction(a)}>
      {t(`action.${a}`)}
    </Button>
  );
  return (
    <section>
      <div className="page-head">
        <h2>{t("detail.title")}</h2>
        <div className="head-actions">
          {canEdit && item.bindingState === "UNBOUND" ? button("bind") : null}
          {canEdit && item.version > 0 ? button("update") : null}
          {canEdit && item.bindingState !== "UNBOUND" ? button("unbind") : null}
        </div>
      </div>
      {item.version ? (
        <dl className="indicator-detail-grid">
          {([
            ["form.kind", item.governanceKind && (labels.governanceKind.get(item.governanceKind) ?? item.governanceKind)],
            ["detail.purpose", item.purpose],
            ["form.status", labels.status.get(item.status) ?? item.status],
            ["form.source", item.maintenanceSourceKind && (labels.maintenanceSourceKind.get(item.maintenanceSourceKind) ?? item.maintenanceSourceKind)],
            ["form.maintainer", item.maintainer],
            ["detail.sourceNote", item.maintenanceRef],
          ] as const).map(([k, v]) => (
            <div className="indicator-detail-item" key={k}>
              <dt className="indicator-detail-label">{t(k)}</dt>
              <dd>{v || t("detail.notEntered")}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      <h3>{t("physicalAsset")}</h3>
      {item.bindingState === "UNBOUND" ? (
        <p>
          {item.version ? t("detail.unbound") : t("detail.legacy")} {t("detail.claimHint")}
        </p>
      ) : null}
      {item.identity ? <Identity asset={item.identity} /> : null}
      {item.bindingState === "UNAVAILABLE" ? <p>{t("detail.inactive")}</p> : null}
      {item.bindingState === "BOUND" && item.identity && assetLink ? (
        <>
          <a href={assetLink}>{t("detail.viewAsset")}</a>
          <RegisteredFields key={item.identity.assetId} assetId={item.identity.assetId} />
        </>
      ) : null}
      {standards.length || (item.bindingState === "BOUND" && canEdit) ? (
        <section>
          <div className="page-head">
            <h3>{t("standards")}</h3>
            {canEdit && item.bindingState === "BOUND" ? button("standards") : null}
          </div>
          {standards.map((s) => (
            <p key={s.id}>
              {s.authority} · {s.standardCode} · {s.scheme} · {s.edition} · {s.evidenceRef} {s.effectiveFrom && " · " + s.effectiveFrom} {s.status === "retired" && t("detail.retired")}
            </p>
          ))}
        </section>
      ) : null}
      {canReadMappings && item.version > 0 && <RegisteredReferences key={item.version} table={id} canLineage={canReadLineage} />}
      {item.version > 0 && <RegistrationHistory id={id} />}
      {action ? (
        <GovernanceForm
          action={action}
          item={item}
          onClose={() => setAction(null)}
          onSaved={() => {
            setAction(null);
            refresh(rev + 1);
            onChanged();
          }}
        />
      ) : null}
    </section>
  );
}

function RegisteredFields({ assetId }: { assetId: CatalogId }) {
  const { t } = useTranslation("manualGovernance");
  const load = useCallback((query: ReferenceQuery, signal: AbortSignal) =>
    getAssetFieldPage(assetId, "manual", query, signal), [assetId]);
  const fields = useReferencePage(load);
  if (fields.loading) return <p role="status">{t("action.loading", { ns: "common" })}</p>;
  if (fields.error) return <ErrorState title={t("detail.loadError")}
    desc={governanceErrorMessage({ cause: fields.error }, t)} onRetry={fields.retry} />;
  return <>
    <h3>{t("detail.fields", { count: fields.total ?? 0 })}</h3>
    <WideTableScroll ariaLabel={t("detail.fieldTable")}>
      <table className="dt">
        <thead>
          <tr>
            {(["id", "name", "chineseName", "type", "nullable", "primaryKey", "partition"] as const).map((k) => (
              <th key={k}>{t(`columns.${k}`)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {fields.items.map((f) => (
            <tr key={f.fieldId}>
              <td>{f.fieldId}</td>
              <td>{f.name}</td>
              <td>{f.cn}</td>
              <td>{f.type}</td>
              <td>{f.nullable ? t("yes") : t("no")}</td>
              <td>{f.pk ? t("yes") : t("no")}</td>
              <td>{f.part ? t("yes") : t("no")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </WideTableScroll>
    <p className="page-sub">{t("detail.fieldsHint")}</p>
    {fields.total !== null && fields.total > fields.pageSize && (
      <nav className="head-actions" aria-label={t("detail.fieldTable")}>
        <Button disabled={fields.page === 1} onClick={() => fields.onPageChange(fields.page - 1)}>
          {t("pagination.previous", { ns: "common" })}
        </Button>
        <span>{t("pagination.range", { ns: "common", first: (fields.page - 1) * fields.pageSize + 1,
          last: Math.min(fields.total, fields.page * fields.pageSize), total: fields.total })}</span>
        <Button disabled={fields.page * fields.pageSize >= fields.total} onClick={() => fields.onPageChange(fields.page + 1)}>
          {t("pagination.next", { ns: "common" })}
        </Button>
      </nav>
    )}
  </>;
}

function RegistrationHistory({ id }: { id: string }) {
  const { t } = useTranslation("manualGovernance");
  const [request, setRequest] = useState({ page: 1 });
  const [data, setData] = useState<Awaited<ReturnType<typeof history>>>();
  const [error, setError] = useState<GovernanceError | null>(null);
  function load(page: number) {
    setData(undefined);
    setError(null);
    setRequest({ page });
  }
  useEffect(() => {
    let active = true;
    history(id, request.page).then(result => {
      if (active) setData(result);
    }).catch(cause => {
      if (active) setError({ cause });
    });
    return () => { active = false; };
  }, [id, request]);
  if (error) return <ErrorState title={t("detail.loadError")} desc={governanceErrorMessage(error, t)}
    onRetry={() => load(request.page)} />;
  if (!data) return <p role="status">{t("history.loading")}</p>;
  return (
    <section>
      <h3>{t("detail.history")}</h3>
      {data.items.map(e => (
        <p key={e.id}>
          <time>{e.at}</time> · {e.summary}{e.version ? " · " + t("detail.version", { version: e.version }) : ""}{e.author && " · " + e.author}{e.reason && " · " + e.reason}
        </p>
      ))}
      {request.page > 1 && <Button onClick={() => load(request.page - 1)}>{t("detail.newer")}</Button>}
      {data.hasMore && <Button onClick={() => load(request.page + 1)}>{t("detail.older")}</Button>}
    </section>
  );
}
