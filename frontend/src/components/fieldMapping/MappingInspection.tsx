import { useTranslation } from "react-i18next";
import type { EnrichedFieldMappingRow } from "../../api/fieldMapping.ts";
import { hasConfiguredFieldMappingValue } from "../../api/fieldMappingModel.ts";
import { Button } from "../../ui/index.ts";
import { FormModal } from "../common/index.ts";
import { Icon } from "../ui.tsx";
import { formatSystemLabel } from "./fieldMappingUtils.ts";

interface InspectionTriggerProps {
  field?: string | undefined;
  onClick: () => void;
  children: React.ReactNode;
}

export function MappingInspectionTrigger({ field, onClick, children }: InspectionTriggerProps) {
  const { t } = useTranslation("fieldMapping");
  return <Button type="button" size="sm" variant="tertiary" className="std-mapping-open"
    aria-label={t("inspection.open", { field: field || t("cells.notFilled") })} onClick={onClick}>
    {field ? children : t("cells.notFilled")}
  </Button>;
}

interface InspectionProps {
  row: EnrichedFieldMappingRow;
  loadMode: React.ReactNode;
  close: () => void;
  references?: (() => void) | undefined;
}

export function MappingInspection({ row, loadMode, close, references }: InspectionProps) {
  const { t } = useTranslation("fieldMapping");
  const target = hasConfiguredFieldMappingValue(row.targetTable) ? row.targetTable?.trim() : "";
  const value = (text?: string) => hasConfiguredFieldMappingValue(text) ? text : t("cells.notFilled");
  return <FormModal open title={t("inspection.title")} icon="link" showSubmit={false} onClose={close}
    cancelText={t("action.close", { ns: "common" })}>
    <div className="std-mapping-inspection">
      <div className="std-mapping-endpoints">
        <section>
          <h3>{t("groups.source")}</h3>
          <strong>{formatSystemLabel(row)}</strong>
          <code>{value(row.srcTable)}.{value(row.srcField)}</code>
          <p>{value(row.srcTableCn)}</p>
        </section>
        <Icon name="arrow" size={18} />
        <section>
          <h3>{t("groups.target")}</h3>
          <strong>{value(row.targetLayer)}</strong>
          <code>{target || t("cells.pending")}.{value(row.targetField)}</code>
          {/* Mapping primary keys do not identify warehouse assets. Search by
              table name and let the portal enforce the user's catalog scope. */}
          {target && <a className="std-catalog-search" href={`/?q=${encodeURIComponent(target)}&scope=asset`}>
            <Icon name="search" size={14} />{t("inspection.search")}
          </a>}
        </section>
      </div>
      <dl>
        <dt>{t("columns.srcType")}</dt><dd>{value(row.srcType)}</dd>
        <dt>{t("columns.srcComment")}</dt><dd>{value(row.srcComment)}</dd>
        <dt>{t("columns.loadMode")}</dt><dd>{loadMode}</dd>
        <dt>{t("columns.mappingRule")}</dt><dd><code>{value(row.mappingRule)}</code></dd>
        {row.tablePk != null && <><dt>{t("inspection.tableId")}</dt><dd className="mono">{String(row.tablePk)}</dd></>}
        {row.fieldPk != null && <><dt>{t("inspection.fieldId")}</dt><dd className="mono">{String(row.fieldPk)}</dd></>}
      </dl>
      {references && <Button size="sm" onClick={references}>{t("inspection.openReferences")}<Icon name="arrow" size={14} /></Button>}
    </div>
  </FormModal>;
}
