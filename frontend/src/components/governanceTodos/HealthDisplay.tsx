import { useTranslation } from "react-i18next";
import type { HealthAsset } from "../../api/governanceTodos.ts";
import { healthDestination, type TodoDestination } from "../../routing/todoAssetTarget.ts";
import { formatDateTime } from "../../utils/date.ts";
import { Icon } from "../ui.tsx";

// Health observations are ISO instants. Keep the original offset available
// while displaying the observation in the browser's local time.
export function HealthTime({ value }: { value: string }) {
  return <time dateTime={value} title={value}>{formatDateTime(new Date(value))}</time>;
}

const warehouseRules = ["MISSING_OWNER", "MISSING_DESCRIPTION", "MISSING_LAYER", "MISSING_DOMAIN",
  "FIELD_DESCRIPTION_GAPS", "DELETED_FIELD_REFERENCE", "AUDIT_OPEN"] as const;
const otherRules = ["METRIC_DEFINITION_GAPS", "ROOT_DEFINITION_GAPS", "PUSH_JOB_GAPS", "CODE_TABLE_GAPS",
  "REPORT_LINK_MISSING", "API_LINK_MISSING", "MAPPING_FIELDS_MISSING", "FIELD_MAPPING_GAPS"] as const;

export function HealthRule({ code, module }: { code: string; module: HealthAsset["module"] }) {
  const { t } = useTranslation("governanceTodos");
  const { t: warehouse } = useTranslation("warehouse");
  const key = warehouseRules.find(value => value === code || (value === "AUDIT_OPEN" && code.startsWith("AUDIT_OPEN_")));
  const other = otherRules.find(value => value === code);
  const title = code === "MISSING_DESCRIPTION" && module === "upstream" ? t("reports.rules.systemDescription")
    : key ? warehouse(`risk.checks.${key}.title`) : other ? t(`reports.rules.${other}`) : null;
  return <>{title && <>{title} · </>}<code>{code}</code></>;
}

export function HealthAssetLink({ asset, onOpen }: { asset: HealthAsset; onOpen?: (asset: TodoDestination) => void }) {
  const { t } = useTranslation("governanceTodos");
  const { module, assetId, name } = asset;
  const target = healthDestination(asset);
  const text = <>
    <small>{t(`reports.module.${module}`)}</small><span>{name}</span><span className="todo-id">{assetId}</span>
  </>;
  return target && onOpen
    ? <button type="button" className="todo-asset" onClick={() => onOpen(target)}>
        {text}<Icon name="arrow" size={14} />
      </button>
    : <span className="todo-asset">{text}</span>;
}
