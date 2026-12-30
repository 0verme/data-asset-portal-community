import { Button } from "../../ui/index.ts";
import { Trans, useTranslation } from "react-i18next";
import type { PublicPushSystem } from "../../api/push.ts";
import { getSystemBadgeText } from "../../utils/push.ts";
import { EmptyState, StatusBadge, WideTableScroll } from "../common/index.ts";
import { Highlight, Icon } from "../ui.tsx";

export interface ProtocolTagProps {
  protocol: string;
}

export function ProtocolTag({ protocol }: ProtocolTagProps) {
  return <span className="tag tag-neutral">{protocol}</span>;
}

function getSystemText(
  system: PublicPushSystem,
  key: "downstreamContact" | "dataDeveloperContact",
): string {
  return system[key] || "";
}

export interface PushSystemListProps {
  systems: readonly PublicPushSystem[];
  query: string;
  view: string;
  onOpen: (systemId: string) => void;
}

export function PushSystemList({ systems, query, view, onOpen }: PushSystemListProps) {
  const { t } = useTranslation("push");
  const showContactDetails = systems.some((system) => (
    getSystemText(system, "downstreamContact") || getSystemText(system, "dataDeveloperContact")
  ));

  if (!systems.length) {
    return <EmptyState title={t("system.empty")} desc={t("system.emptyHint")} />;
  }

  if (view === "list") {
    return (
      <div className="tbl-wrap">
        <WideTableScroll ariaLabel={t("system.table")} className="push-systems-wide-scroll">
          <table className="dt mobile-card-table push-systems-wide-table">
          <thead>
            <tr>
              <th style={{ width: "26%" }}>{t("system.system")}</th>
              <th>{t("system.protocol")}</th>
              <th>{t("system.dept")}</th>
              <th>{t("system.deadline")}</th>
              {showContactDetails ? <>
                <th style={{ width: 140 }}>{t("system.downstreamContact")}</th>
                <th style={{ width: 140 }}>{t("system.dataDeveloperContact")}</th>
              </> : null}
              <th style={{ width: 96, textAlign: "center" }}>{t("system.jobCount")}</th>
              <th style={{ width: 96 }}>{t("shared.status", { ns: "common" })}</th>
            </tr>
          </thead>
          <tbody>
            {systems.map((system) => {
              const badgeText = getSystemBadgeText(system.abbr);
              const isImportant = system.importanceLevel === "important";
              const downstreamContact = getSystemText(system, "downstreamContact");
              const dataDeveloperContact = getSystemText(system, "dataDeveloperContact");
              return (
                <tr className={isImportant ? "sys-row-important" : undefined} key={system.id} onClick={() => onOpen(system.id)}>
                  <td data-label="">
                    <div className="sys-cell">
                      <span className="sys-logo compact" title={system.abbr || ""}>{badgeText}</span>
                      <div>
                        <div className="sys-name-line">
                          <Button type="button" variant="tertiary" className="sys-name push-open"><Highlight text={system.name} q={query} /></Button>
                          {isImportant ? <span className="tag tag-danger">{t("system.important")}</span> : null}
                        </div>
                        <div className="sys-id"><Highlight text={system.id} q={query} /></div>
                      </div>
                    </div>
                  </td>
                  <td data-label={t("system.connectionShort")}><span className="path-txt"><ProtocolTag protocol={system.protocol} /></span></td>
                  <td data-label={t("system.dept")}><Highlight text={system.dept || "—"} q={query} /></td>
                  <td data-label={t("system.deadline")} className="mono">{isImportant ? (system.latestOutputTime || t("system.unconfigured")) : "—"}</td>
                  {showContactDetails ? <>
                    <td data-label={t("system.downstreamContact")} style={{ color: "var(--ink-2)" }}>{downstreamContact || t("system.unassigned")}</td>
                    <td data-label={t("system.dataDeveloperContact")} style={{ color: "var(--ink-2)" }}>{dataDeveloperContact || t("system.unassigned")}</td>
                  </> : null}
                  <td data-label={t("system.jobCount")} style={{ textAlign: "center" }}><span className="t-num">{system.jobCount ?? system.jobs.length}</span></td>
                  <td data-label={t("shared.status", { ns: "common" })}><StatusBadge status={system.status} /></td>
                </tr>
              );
            })}
          </tbody>
          </table>
        </WideTableScroll>
      </div>
    );
  }

  return (
    <div className="sys-grid">
      {systems.map((system) => {
        const badgeText = getSystemBadgeText(system.abbr);
        const isImportant = system.importanceLevel === "important";
        const downstreamContact = getSystemText(system, "downstreamContact");
        const dataDeveloperContact = getSystemText(system, "dataDeveloperContact");
        return (
          <div
            className={`sys-card${isImportant ? " important" : ""}`}
            key={system.id}
            role="button"
            tabIndex={0}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                onOpen(system.id);
              }
            }}
            onClick={() => onOpen(system.id)}
          >
            <div className="sys-card-top">
              <div className="sys-card-main">
                <div className="sys-logo" title={system.abbr || ""}>{badgeText}</div>
                <div className="sys-card-title">
                  <div className="sn"><Highlight text={system.name} q={query} /></div>
                  <div className="sa"><Highlight text={system.id} q={query} /></div>
                </div>
              </div>
              <div className="sys-card-statuses">
                {isImportant ? <span className="tag tag-danger">{t("system.important")}</span> : null}
                <StatusBadge status={system.status} />
              </div>
            </div>
            <div className="push-summary-line">
              <ProtocolTag protocol={system.protocol} />
              {system.dept ? <span><Highlight text={system.dept} q={query} /></span> : null}
            </div>
            {system.desc ? <div className="sys-desc"><Highlight text={system.desc} q={query} /></div> : null}
            {isImportant ? (
              <div className="sys-conn sys-deadline">
                <span className="ck">{t("system.deadline")}</span>
                <span className="cv mono">{system.latestOutputTime || t("system.unconfigured")}</span>
              </div>
            ) : null}
            {downstreamContact ? <div className="sys-conn">
              <span className="ck">{t("system.downstreamContact")}</span>
              <span className="cv">{downstreamContact}</span>
            </div> : null}
            {dataDeveloperContact ? <div className="sys-conn">
              <span className="ck">{t("system.developerShort")}</span>
              <span className="cv">{dataDeveloperContact}</span>
            </div> : null}
            <div className="sys-card-foot">
              <span className="jobs-n"><Icon name="push" size={14} color="var(--ink-3)" /><Trans t={t} i18nKey="system.jobs" count={system.jobCount ?? system.jobs.length} components={{ strong: <b /> }} /></span>
              <span className="enter-link">{t("system.enter")} <Icon name="arrow" size={14} /></span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
