import type { ParseKeys } from "i18next";

export interface PushOption {
  value: string;
  name: string;
  [key: string]: unknown;
}

export interface FrequencyParamConfig {
  labelKey: ParseKeys<"push">;
  options: readonly ScheduleOption[];
}

export const DEFAULT_PROTOCOL_OPTIONS: readonly string[] = ["HTTP", "OSS"];
export const DEFAULT_AUTH_OPTIONS: readonly string[] = ["密钥认证", "账号密码"];
export const DEFAULT_STATUS_OPTIONS: readonly PushOption[] = [
  { value: "enabled", name: "启用" },
  { value: "disabled", name: "禁用" },
];
export const DEFAULT_FREQ_TYPE_OPTIONS: readonly PushOption[] = [
  { value: "T+1", name: "T+1" },
  { value: "T+0", name: "T+0" },
  { value: "准实时", name: "准实时" },
  { value: "每周", name: "每周" },
  { value: "每月", name: "每月" },
];

interface ScheduleOption {
  value: string;
  labelKey: ParseKeys<"push">;
}
const FREQ_PARAM_CONFIG: Readonly<Record<string, FrequencyParamConfig>> = {
  准实时: {
    labelKey: "schedule.interval",
    options: [
      { value: "5", labelKey: "schedule.everyMinutes" },
      { value: "30", labelKey: "schedule.everyMinutes" },
      { value: "60", labelKey: "schedule.hourly" },
    ],
  },
  每周: {
    labelKey: "schedule.weekday",
    options: [
      { value: "1", labelKey: "schedule.monday" },
      { value: "2", labelKey: "schedule.tuesday" },
      { value: "3", labelKey: "schedule.wednesday" },
      { value: "4", labelKey: "schedule.thursday" },
      { value: "5", labelKey: "schedule.friday" },
      { value: "6", labelKey: "schedule.saturday" },
      { value: "7", labelKey: "schedule.sunday" },
    ],
  },
  每月: {
    labelKey: "schedule.monthDay",
    options: [
      ...Array.from({ length: 28 }, (_, index): ScheduleOption => ({
        value: String(index + 1), labelKey: "schedule.day",
      })),
      { value: "LAST", labelKey: "schedule.lastDay" },
    ],
  },
};

export function getFrequencyParamConfig(type: string): FrequencyParamConfig | undefined {
  return Object.hasOwn(FREQ_PARAM_CONFIG, type) ? FREQ_PARAM_CONFIG[type] : undefined;
}

export const DEFAULT_DELIMITER_OPTIONS: readonly PushOption[] = [
  { value: "|", name: "|" },
  { value: ",", name: "," },
  { value: "\\t", name: "\\t (Tab)" },
  { value: ";", name: ";" },
  { value: "\\u0001", name: "\\u0001 (SOH)" },
];
export const DEFAULT_ENCODING_OPTIONS: readonly PushOption[] = [
  { value: "UTF-8", name: "UTF-8" },
  { value: "GBK", name: "GBK" },
  { value: "GB2312", name: "GB2312" },
  { value: "ISO-8859-1", name: "ISO-8859-1" },
];
export const FIELD_TYPE_OPTIONS: readonly string[] = [
  "string",
  "bigint",
  "int",
  "decimal(18,2)",
  "decimal(10,4)",
  "double",
  "timestamp",
  "date",
  "boolean",
];
export const ID_RE = /^[A-Za-z_][A-Za-z0-9_]*$/;
export const SYSTEM_ID_RE = /^[A-Za-z0-9_]+$/;
