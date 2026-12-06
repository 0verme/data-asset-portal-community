// Copyright 2025 Jearhe
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

import commonCodes from "./commonCodes.ts";

export interface ParamDictCategory {
  code: string;
  name: string;
  desc: string;
  status: string;
  usage?: string;
  configured?: boolean;
  readOnlyReason?: string | null;
}

export interface ParamDictItem {
  id: string;
  categoryCode: string;
  code: string;
  name: string;
  value: string;
  status: string;
  desc: string;
  updatedAt: string;
}

const portalCategories = [
  ["UPSTREAM_DB_TYPE", "上游数据库类型", "上游卸数 · 数据库类型编辑、筛选及校验"],
  ["UPSTREAM_DEPT", "归属部门", "上游卸数、下游推送、报表管理 · 归属部门选项"],
  ["PUSH_PROTOCOL", "推送协议", "下游推送 · 推送系统协议选项及校验"],
  ["PUSH_AUTH_TYPE", "推送认证方式", "下游推送 · 推送系统认证方式选项及校验"],
  ["PUSH_DELIMITER", "字段分隔符", "下游推送 · 作业分隔符选项及校验"],
  ["FILE_ENCODING", "文件编码", "下游推送 · 作业文件编码选项及校验"],
  ["FREQ_TYPE", "推送频率", "下游推送 · 作业频率选项及校验"],
  ["SYSTEM_STATUS", "系统状态", "上游卸数、下游推送、报表管理、指标管理 · 写入状态校验"],
  ["REPORT_TYPE", "报表类型", "报表管理 · 报表类型选项"],
  ["REPORT_STAT_PERIOD", "统计周期", "报表管理 · 统计周期选项"],
  ["REPORT_DATE_CALIBER", "统计口径", "报表管理 · 统计口径选项"],
  ["REPORT_DATA_TIMELINESS", "数据延迟", "报表管理 · 数据延迟选项"],
  ["INDICATOR_DIMENSION", "指标维度标签", "指标管理 · 覆盖维度标签"],
] as const;

export const PARAM_DICT_CATEGORIES: readonly ParamDictCategory[] = portalCategories.map(([code, name, usage]) => {
  const category = commonCodes.categories.find((row) => row.code === code);
  return {
    code, name: category?.name ?? name, desc: category?.desc ?? "", usage,
    configured: Boolean(category), status: category?.active ? "enabled" : "disabled",
  };
});

export const PARAM_DICT_ITEMS: readonly ParamDictItem[] = commonCodes.categories.flatMap((category) =>
  category.items.map((item) => ({
    id: `${category.code}-${item.order}`,
    categoryCode: category.code,
    code: item.code,
    name: item.name,
    value: item.value,
    status: item.active ? "enabled" : "disabled",
    desc: item.desc,
    updatedAt: "",
  })),
);
