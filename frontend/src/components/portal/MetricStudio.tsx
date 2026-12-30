import { useState } from "react";
import { ArrowLeft, ArrowUpRight, ChartBar, Flask, Function as Formula, ListChecks, Plus, SlidersHorizontal } from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";
import { askTextLength } from "../../api/aiAsk.ts";
import { Button, Input } from "../../ui/index.ts";
import "./metricStudio.css";

export function MetricStudioHeader({ onExit, onCatalog }: {
  onExit: () => void;
  onCatalog: (() => void) | undefined;
}) {
  const { t } = useTranslation();
  return <header className="ms-header">
    <span className="ms-symbol"><Flask size={26} aria-hidden="true" /></span>
    <div>
      <h1>{t("development.mode")}</h1>
      <p>{t("metricStudio.subtitle")}</p>
    </div>
    <div className="ms-actions">
      <Button type="button" variant="tertiary" onClick={onExit}>
        <ArrowLeft size={15} aria-hidden="true" />{t("metricStudio.home")}
      </Button>
      {onCatalog && <Button type="button" variant="secondary" onClick={onCatalog}>
        {t("metricStudio.catalog")}<ArrowUpRight size={15} aria-hidden="true" />
      </Button>}
    </div>
  </header>;
}

const fields = ["object", "window", "definition"] as const;
const stages = [["plan", Formula], ["verify", ChartBar], ["decide", ListChecks]] as const;

export function MetricGoalGuide({ query, apply }: { query: string; apply: (next: string) => void }) {
  const { t } = useTranslation();
  const [details, setDetails] = useState({ object: "", window: "", definition: "" });
  const parts = fields.flatMap(key => details[key].trim()
    ? [t("metricStudio.detail", { name: t(`metricStudio.${key}`), value: details[key].trim() })] : []);
  const combined = [query.trim(), ...parts].filter(Boolean).join(t("metricStudio.join"));
  const overflow = askTextLength(combined) > 500;
  return <div className="ms-guide">
    <div className="ms-guide-head">
      <SlidersHorizontal size={18} aria-hidden="true" />
      <h2>{t("metricStudio.guide")}</h2>
      <p>{t("metricStudio.guideHint")}</p>
    </div>
    <div className="ms-fields">
      {fields.map(key => <label key={key}>
        {t(`metricStudio.${key}`)}
        <Input aria-label={t(`metricStudio.${key}`)} value={details[key]} placeholder={t(`metricStudio.${key}Hint`)}
          onChange={event => setDetails({ ...details, [key]: event.target.value })} />
      </label>)}
      <Button type="button" variant="secondary" disabled={!parts.length || overflow} onClick={() => {
        apply(combined);
        setDetails({ object: "", window: "", definition: "" });
      }}><Plus size={15} aria-hidden="true" />{t("metricStudio.apply")}</Button>
    </div>
    {overflow && <p role="status">{t("metricStudio.limit")}</p>}
  </div>;
}

export function MetricStages() {
  const { t } = useTranslation();
  return <ol className="ms-stages" aria-label={t("metricStudio.journey")}>
    {stages.map(([key, Symbol], index) => <li key={key}>
      <span className="ms-symbol"><Symbol size={22} aria-hidden="true" /></span>
      <div>
        <h3>{t(`metricStudio.${key}`)}</h3>
        <p>{t(`metricStudio.${key}Hint`)}</p>
      </div>
      <span className="ms-number" aria-hidden="true">{String(index + 1).padStart(2, "0")}</span>
    </li>)}
  </ol>;
}
