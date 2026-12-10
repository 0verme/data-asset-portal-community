import { i18n } from "../../i18n/index.ts";
import type { ParseKeys } from "i18next";
import { formatFreq, type PushJobLike } from "./pushUtils.ts";

export type PushJobTableColumnKey = "job" | "frequency" | "status" | "action";

export interface PushJobTableColumn {
  key: PushJobTableColumnKey;
  label: ParseKeys<["push", "common"]>;
  mobileLabel: ParseKeys<["push", "common"]> | "";
  width?: string | number | undefined;
  align?: string | undefined;
  className?: string | undefined;
}

export const PUSH_JOB_TABLE_COLUMNS: readonly PushJobTableColumn[] = [
  { key: "job", label: "table.jobFile", mobileLabel: "table.job", width: "42%" },
  { key: "frequency", label: "job.frequency", mobileLabel: "job.frequency", width: 140 },
  { key: "status", label: "common:shared.status", mobileLabel: "common:shared.status", width: 100 },
  {
    key: "action",
    label: "table.actions",
    mobileLabel: "",
    width: 100,
    align: "right",
    className: "mobile-card-actions",
  },
];

export interface PushJobTableValues {
  job: {
    name: string;
    sourceFileName: string;
    targetFileName: string;
  };
  frequency: string;
  status: string;
  action: string;
}

export function getPushJobTableValues(
  job: PushJobLike = {},
  t = i18n.getFixedT(null, "push"),
): PushJobTableValues {
  return {
    job: {
      name: job.cn || "",
      sourceFileName: job.sourceFileName || job.targetFileName || "",
      targetFileName: job.targetFileName || job.sourceFileName || "",
    },
    frequency: formatFreq(job, t),
    status: t(job.enabled ? "shared.enabled" : "shared.disabled", { ns: "common" }),
    action: t("shared.edit", { ns: "common" }),
  };
}
