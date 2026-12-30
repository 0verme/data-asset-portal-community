import { useState } from "react";
import { ArrowsLeftRight, ArrowUpRight, CaretDown } from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";
import { Button, Select } from "../ui/index.ts";
import type { MockIndicatorItem } from "../data/indicators.ts";

// Comparison intentionally uses only records already visible on the current page.
export function MetricDefinitionCompare({ indicators, onView }: {
  indicators: readonly MockIndicatorItem[];
  onView: (id: string, buttonId?: string) => void;
}) {
  const { t } = useTranslation("indicator");
  const [leftId, setLeft] = useState("");
  const [rightId, setRight] = useState("");
  const [differentOnly, setDifferentOnly] = useState(false);
  const left = indicators.find(item => item.id === leftId) ?? indicators[0];
  const right = indicators.find(item => item.id === rightId && item !== left)
    ?? indicators.find(item => item !== left);
  if (!left || !right) return null;
  const rows = [
    [t("fields.meaning"), left.meaning, right.meaning],
    [t("fields.definition"), left.caliber, right.caliber],
    [t("fields.formula"), left.caliberFormula, right.caliberFormula],
    [t("fields.aggregation"), left.aggregation, right.aggregation],
    [t("fields.path"), left.path, right.path],
  ] as const;
  const shown = rows.filter(([, a, b]) => !differentOnly || (a ?? "") !== (b ?? ""));
  const incomplete = rows.some(([, a, b]) => !a || !b);
  return <details className="metric-compare">
    <summary>
      <ArrowsLeftRight size={17} aria-hidden />{t("workspace.compare")}
      <span>{t("workspace.selection")}</span><CaretDown size={15} aria-hidden />
    </summary>
    <div className="mc-selectors">
      {([["left", left, right, setLeft], ["right", right, left, setRight]] as const).map(([side, item, other, select]) =>
        <div key={side}>
          <Select<string> className="inp" aria-label={t(`workspace.${side}`)}
            items={indicators.filter(i => i.id !== other.id).map(i => ({ value: i.id, label: i.name + " · " + i.id }))}
            placeholder={t("workspace.choose")} value={item.id} onValueChange={value => value && select(value)} />
          <Button id={"metric-" + side} variant="tertiary" type="button" size="sm"
            aria-label={item.name + " · " + t("detail.title")}
            onClick={event => onView(item.id, event.currentTarget.id)}><ArrowUpRight size={16} aria-hidden /></Button>
        </div>
      )}
    </div>
    <div className="mc-filter">
      <Button type="button" size="sm" variant="secondary" onClick={() => {
        setLeft(right.id);
        setRight(left.id);
      }}><ArrowsLeftRight size={15} aria-hidden />{t("workspace.swap")}</Button>
      <Button variant="secondary" size="sm" type="button" aria-pressed={differentOnly}
        onClick={() => setDifferentOnly(!differentOnly)}>{t("workspace.differences")}</Button>
      {incomplete && <span>{t("workspace.missing")}</span>}
    </div>
    {shown.map(([label, a, b]) => <div className="mc-row" key={label} data-different={(a ?? "") !== (b ?? "")}>
      <b>{label}</b><span>{a || "—"}</span><span>{b || "—"}</span>
    </div>)}
    {!shown.length && <p role="status">{t(incomplete ? "workspace.unknown" : "workspace.same")}</p>}
  </details>;
}
