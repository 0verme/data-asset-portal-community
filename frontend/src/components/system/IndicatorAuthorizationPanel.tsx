import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ArrowsClockwise, CaretRight, ShieldCheck } from "@phosphor-icons/react";

import {
  canConfirmAuthorization, canRevokeAuthorization, indicatorPurposes, parseIndicatorUsers, readIndicatorAuthorization,
  updateIndicatorAuthorization, type IndicatorAuthorization, type IndicatorPurpose,
} from "../../api/indicatorAuthorization.ts";
import type { ApiHttpError } from "../../api/http.ts";
import { Button, ConfirmDialog, Textarea } from "../../ui/index.ts";
import { AiPanelHeader, AiToggle } from "./AiSettingsControls.tsx";

const settingsChanged = "app:refresh-ai-availability";
type Failure = "denied" | "unavailable" | "stale" | "invalid" | "unknown";

function refreshAvailability() {
  window.dispatchEvent(new CustomEvent(settingsChanged, { detail: "authorization" }));
}

function dependencyCount(scope: IndicatorAuthorization) {
  return { tables: scope.tables.length, fields: scope.tables.reduce((sum, table) => sum + table.fields.length, 0) };
}

function ScopeDetails({ scope }: { scope: IndicatorAuthorization }) {
  const { t } = useTranslation("common", { keyPrefix: "aiManagement.authorization" });
  return (
    <div className="ia-preview">
      <div><strong>{t("service")}</strong><code>{scope.serviceUrl}</code></div>
      <div><strong>{t("catalog")}</strong><code>{scope.catalogId}</code></div>
      <details>
        <summary><CaretRight size={14} aria-hidden />{t("metrics", { total: scope.metrics.length })}</summary>
        <ul>
          {scope.metrics.map(metric => (
            <li key={metric.code}><strong>{metric.name}</strong> <code>{metric.code}</code>
              <small>{metric.attributes.map(attribute => t(`attribute.${attribute}`)).join(t("separator"))}</small>
            </li>
          ))}
        </ul>
      </details>
      <details>
        <summary><CaretRight size={14} aria-hidden />{t("dependencies", dependencyCount(scope))}</summary>
        <ul>
          {scope.tables.map(table => (
            <li key={table.name}><strong>{table.name}</strong>
              <small>{table.fields.join(t("separator")) || t("tableOnly")}</small>
            </li>
          ))}
        </ul>
      </details>
      <small>{t("scopeRule")}</small>
    </div>
  );
}

function PublicationStatus({ scope }: { scope: IndicatorAuthorization }) {
  const { t } = useTranslation("common", { keyPrefix: "aiManagement.authorization" });
  const published = scope.status === "published";
  return (
    <div className="ai-diagnostics ia-diagnostics">
      <div className="ai-line">
        <strong>{t("index")}</strong>
        <span data-tone={published ? "success" : "muted"}>{t(published ? "verified" : "unpublished")}</span>
      </div>
      {scope.indexGeneration && <small>{t("generation")} <code>{scope.indexGeneration}</code></small>}
      <div className="ai-probes">
        <strong>{t("thisAccount")}</strong>
        {scope.accountListed !== undefined && <span>{t(scope.accountListed ? "listed" : "notListed")}</span>}
        {indicatorPurposes.map(purpose => {
          const allowed = scope.purposes.includes(purpose);
          const available = scope.availability?.[purpose];
          return <span key={purpose}>{t(`purpose.${purpose}`)}
            <span className="ai-pill" data-tone={available ? "success" : "muted"}>
              {t(!allowed || scope.purposeStatus?.[purpose] === "unauthorized" ? "outside" : !published ? "inactive" : available === undefined ? "unchecked"
                : available ? "ready" : "inactive")}
            </span>
          </span>;
        })}
      </div>
      {published && !indicatorPurposes.every(purpose => scope.availability?.[purpose]) && <small>{t("recheckHint")}</small>}
    </div>
  );
}

function sameMembers(left: string[], right: string[]) {
  return left.length === right.length && left.every(value => right.includes(value));
}

export type IndicatorSummary = IndicatorAuthorization | "denied" | "unavailable" | undefined;

export function IndicatorAuthorizationPanel({ canEdit, onDiagnostic }: {
  canEdit: boolean;
  onDiagnostic?: (value: IndicatorSummary) => void;
}) {
  const { t } = useTranslation("common", { keyPrefix: "aiManagement.authorization" });
  const [scope, setScope] = useState<IndicatorAuthorization>();
  const [failure, setFailure] = useState<Failure>();
  useEffect(() => {
    onDiagnostic?.(scope ?? (failure ? failure === "denied" ? "denied" : "unavailable" : undefined));
  }, [onDiagnostic, scope, failure]);
  const [revision, setRevision] = useState(0);
  const [confirm, setConfirm] = useState<"grant" | "revoke">();
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<"saved" | "revoked">();
  const [accounts, setAccounts] = useState("");
  const [selected, setSelected] = useState<IndicatorPurpose[]>([]);
  const session = useRef<AbortController | null>(null);
  const apply = (data: IndicatorAuthorization) => {
    setScope(data);
    setAccounts(data.users.join("\n"));
    setSelected(data.purposes);
    setFailure(undefined);
  };

  useEffect(() => {
    const request = new AbortController();
    session.current = request;
    setScope(undefined);
    setFailure(undefined);
    setNotice(undefined);
    setConfirm(undefined);
    setSaving(false);
    setAccounts("");
    setSelected([]);
    void readIndicatorAuthorization(request.signal).then(data => {
      if (!request.signal.aborted) apply(data);
    }).catch((error: ApiHttpError) => {
      if (!request.signal.aborted) setFailure(error.status === 403 ? "denied" : "unavailable");
    });
    const onSettingsChanged = (event: Event) => {
      if (event instanceof CustomEvent && event.detail === "authorization") return;
      request.abort();
      setConfirm(undefined);
      setRevision(current => current + 1);
    };
    window.addEventListener(settingsChanged, onSettingsChanged);
    return () => {
      request.abort();
      window.removeEventListener(settingsChanged, onSettingsChanged);
    };
  }, [revision]);

  const users = parseIndicatorUsers(accounts);
  const editable = canEdit && !!scope && canConfirmAuthorization(scope);
  const revocable = !!scope && canRevokeAuthorization(scope);
  const dirty = !!scope && (!sameMembers(scope.users, users ?? []) || !sameMembers(scope.purposes, selected));
  const loading = !scope && !failure;
  const status = scope?.status ?? (loading ? "loading" : failure === "denied" ? "denied" : "unavailable");
  const clearFeedback = () => {
    setNotice(undefined);
    setFailure(undefined);
  };

  const revoke = confirm === "revoke";
  async function save() {
    const request = session.current;
    if (!confirm || !request || request.signal.aborted || saving || !scope?.preview || !canEdit) return;
    if (revoke ? !revocable : !editable) return;
    const audience = revoke ? [] : users;
    const purposes = revoke ? [] : selected;
    if (!audience || (!revoke && (!dirty || !purposes.length)) || (revoke && !scope.users.length)) return;
    setConfirm(undefined);
    setSaving(true);
    clearFeedback();
    try {
      const result = await updateIndicatorAuthorization({ preview: scope.preview, users: audience, purposes }, request.signal);
      if (request.signal.aborted) return;
      if (!sameMembers(result.users, audience) || !sameMembers(result.purposes, purposes)
        || !(revoke ? ["pending", "unavailable"] : ["authorized", "published"]).includes(result.status)) {
        throw new Error("Unverified authorization response.");
      }
      apply(result);
      setNotice(revoke ? "revoked" : "saved");
      refreshAvailability();
    } catch (error: unknown) {
      if (request.signal.aborted) return;
      const code = (error as ApiHttpError)?.status;
      if (code === 422) {
        setFailure("invalid");
      } else {
        // A conflict, loss of permission or ambiguous write invalidates the preview.
        // The next action is an explicit read, never a replay of the decision.
        setScope(undefined);
        setAccounts("");
        setSelected([]);
        setFailure(code === 409 ? "stale" : code === 403 ? "denied" : "unknown");
        refreshAvailability();
      }
    } finally {
      if (!request.signal.aborted) setSaving(false);
    }
  }

  return (
    <details className="indicator-authorization" open>
      <AiPanelHeader title={t("title")} icon={<ShieldCheck size={20} />} state={
        <span className="ai-pill" data-tone={status === "published" ? "success" : status === "unavailable" ? "warn" : "muted"}>
          {t(`status.${status}`)}
        </span>
      } />
      <div className="ai-form">
        <div className="ai-line">
          {scope && <span>{t(`hint.${scope.status}`)}</span>}
          <Button type="button" variant="tertiary" size="sm" disabled={loading || saving}
            onClick={() => {
              setRevision(current => current + 1);
              refreshAvailability();
            }}>
            <ArrowsClockwise size={15} aria-hidden />{t("refresh")}
          </Button>
        </div>
        {scope && ["pending", "authorized", "published"].includes(scope.status) && <>
          <PublicationStatus scope={scope} />
          {canConfirmAuthorization(scope) ? (
            <div className="ia-columns">
              <ScopeDetails scope={scope} />
              <div className="ia-controls">
                <label>
                  <strong>{t("users")}</strong>
                  <Textarea className="ta" rows={3} aria-label={t("users")} autoComplete="off" spellCheck={false}
                    disabled={!editable || saving} value={accounts} onChange={event => {
                      clearFeedback();
                      setAccounts(event.target.value);
                    }} />
                  <small>{t("userHint")}</small>
                </label>
                {accounts.trim() && !users && <small role="alert" className="ai-field-error">{t("userInvalid")}</small>}
                {indicatorPurposes.map(purpose => (
                  <AiToggle key={purpose} label={t(`purpose.${purpose}`)} help={t(`usage.${purpose}`)}
                    checked={selected.includes(purpose)} disabled={!editable || saving} onChange={checked => {
                      clearFeedback();
                      setSelected(values => checked ? [...values, purpose] : values.filter(value => value !== purpose));
                    }} />
                ))}
              </div>
            </div>
          ) : <p>{t("refreshHint")}</p>}
        </>}
        {scope?.status === "unavailable" && revocable && (
          <div className="ai-diagnostics">
            <strong>{t("revokeOnly")}</strong>
            <p>{t("users")} · {scope.users.join(t("separator"))}</p>
            <p>{scope.purposes.map(key => t(`purpose.${key}`)).join(t("separator"))}</p>
          </div>
        )}
        {failure && <p role="alert" className="rag-config-error">{t(`error.${failure}`)}</p>}
        {notice && <p role="status" className="rag-config-message ai-saved">{t(notice)}</p>}
        {canEdit && (editable || revocable) && <div className="ai-actions">
          {revocable && <Button variant="secondary" type="button" onClick={() => setConfirm("revoke")}
            disabled={saving}>{t("revoke")}</Button>}
          {editable && <Button variant="primary" type="button" onClick={() => setConfirm("grant")}
            disabled={saving || !dirty || !users || !selected.length}>{t("confirm")}</Button>}
        </div>}
        {confirm && canEdit && scope && (revoke ? revocable : editable) && <ConfirmDialog open danger={revoke} onCancel={() => setConfirm(undefined)} onConfirm={save}
          title={t(revoke ? "revokeTitle" : "title")} content={t(revoke ? "revokeHint" : "confirmHint")}
          details={[
            ...(editable ? [scope.serviceUrl ?? "", scope.catalogId ?? "",
              t("metrics", { total: scope.metrics.length }), t("dependencies", dependencyCount(scope))] : []),
            (revoke ? scope.users : users ?? []).join(", "),
            (revoke ? scope.purposes : selected).map(key => t(`purpose.${key}`)).join(t("separator")),
          ]}
          confirmText={t(revoke ? "revoke" : "confirm")} />}
      </div>
    </details>
  );
}
