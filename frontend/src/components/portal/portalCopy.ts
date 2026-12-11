import type { TFunction } from "i18next";
import defaults from "../../../../config/portal-recommendation-defaults.json" with { type: "json" };

// The stats endpoint supplies labels rather than metric keys. Only the twelve
// product labels are fixed; unknown labels and all values pass through.
const statKeys = {
  源系统: "sourceSystems", 源表: "sourceTables", 字段: "fields", 源字段: "sourceFields", 指标: "metrics",
  下游系统: "downstreamSystems", 下游推送: "downstreamPushes", 下游推送文件: "downstreamFiles", 主题域: "subjects",
  主题表: "subjectTables", 报表: "reports", API: "apis", 词根: "roots", 码值表: "codeTables", 手工码表管理: "manualCodeTables",
} as const;

export function portalStatLabel(label: string, t: TFunction<"common">): string {
  return Object.hasOwn(statKeys, label) ? t(`portalStats.labels.${statKeys[label as keyof typeof statKeys]}`) : label;
}

// The wire shape has no provenance flag. Recognize only exact starter copy in
// its original category, not IDs, ordering or text fragments. The original
// keyword remains the value for every action and for administrator editing.
const starterKeys: Record<"ai_example" | "indicator_development" | "all", ReadonlyMap<string, string>> = {
  ai_example: new Map([
    ["我想看每天的销售情况，应该用哪张表哪个指标？", "dailySales"],
    ["销售额怎么算？口径是什么，从哪张表出？", "salesDefinition"],
    ["活动转化率的定义是什么？用哪张表哪几个字段？", "conversion"],
    ["可售库存量怎么算？用哪张表哪几个字段？", "availableStock"],
    ["活跃会员数的定义是什么？用哪张表哪几个字段？", "activeMembers"],
  ]),
  indicator_development: new Map([
    ["研发全渠道每日有效订单率，用已支付未取消的订单数除以含取消和超时的提交订单总数。", "validOrderRate"],
    ["设计会员复购率", "repeatPurchase"],
    ["设计商品动销率", "productSellThrough"],
  ]),
  all: new Map([["订单", "orders"], ["会员", "members"], ["库存", "inventory"], ["销售额", "sales"], ["商品", "products"]]),
};

export function portalRecommendationLabel(category: string, keyword: string, t: TFunction<"common">): string {
  if (category !== "all" && category !== "ai_example" && category !== "indicator_development") return keyword;
  if (!defaults[category === "all" ? "hot_keyword" : category].includes(keyword)) return keyword;
  const key = starterKeys[category].get(keyword);
  return key ? t(`recommendations.starter.${key}`, { defaultValue: keyword }) : keyword;
}
