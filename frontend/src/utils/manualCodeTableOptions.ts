import type { TFunction } from "i18next";
import { kinds } from "../api/manualGovernance.ts";

export const MANUAL_CODE_TABLE_STYLES = [
  { value: 'enum', label: '标准枚举' },
  { value: 'dim', label: '维度字典' },
  { value: 'status', label: '状态流转' },
  { value: 'map', label: '业务映射' },
  { value: 'custom', label: '自定义结构' },
] as const;

const categories = [...Object.keys(kinds) as (keyof typeof kinds)[], "LEGACY"] as const;

export function manualCodeTableOptions(t: TFunction<"dictionary">) {
  const styleOptions = MANUAL_CODE_TABLE_STYLES.map(({ value }) => ({ value, label: t(`manualCodeTable.styles.${value}`) }));
  const kindOptions = categories.map(value => ({ value, label: t(`manualCodeTable.kinds.${value}`) }));
  return {
    styles: styleOptions,
    kinds: kindOptions,
    styleLabel: (code: string) => styleOptions.find(item => item.value === code)?.label ?? code,
    kindLabelFor: (code: string) => kindOptions.find(item => item.value === code)?.label ?? code,
  };
}
