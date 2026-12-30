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

const MOCK_SEARCH_SYNONYM_GROUPS: ReadonlyArray<{ kind: 'synonym' | 'alias'; terms: readonly string[] }> = [
  { kind: 'synonym', terms: ['用户', '会员', '客户', '顾客', 'member', 'customer', 'user'] },
  { kind: 'alias', terms: ['gmv', '销售额', '销售总额', '成交额', 'gross_sales_amount', 'sales_amount'] },
  { kind: 'alias', terms: ['aov', '客单价', '平均客单价', 'avg_order_amount'] },
  { kind: 'alias', terms: ['cvr', '转化率', '活动转化率', 'conversion_rate'] },
  { kind: 'alias', terms: ['sku', 'spu', '商品', '货品', 'product'] },
  { kind: 'synonym', terms: ['库存', '存货', '可售库存', 'stock', 'inventory'] },
  { kind: 'synonym', terms: ['订单', '交易单', 'order', 'trade'] },
  { kind: 'synonym', terms: ['门店', '店铺', '商铺', 'store', 'pos'] },
  { kind: 'synonym', terms: ['履约', '物流', '配送', '包裹', 'fulfillment', 'delivery', 'package'] },
  { kind: 'synonym', terms: ['售后', '退货', '退款', 'return', 'refund', 'service'] },
  { kind: 'synonym', terms: ['营销', '活动', '促销', '优惠券', 'marketing', 'campaign'] },
];

export function expandMockQuery(raw: string): { kind: 'synonym' | 'alias'; label: string; terms: string[] } | null {
  const lowered = raw.toLowerCase();
  if (!lowered) return null;
  let kind: 'synonym' | 'alias' | null = null;
  const seen = new Set<string>([lowered]);
  const terms: string[] = [];
  for (const group of MOCK_SEARCH_SYNONYM_GROUPS) {
    if (!group.terms.some((term) => term.toLowerCase() === lowered)) continue;
    if (!kind) kind = group.kind;
    for (const term of group.terms) {
      const key = term.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      terms.push(term);
      if (terms.length >= 6) break;
    }
    if (terms.length >= 6) break;
  }
  if (!terms.length) return null;
  const resolvedKind = kind || 'synonym';
  return {
    kind: resolvedKind,
    label: resolvedKind === 'alias' ? '别名扩展' : '同义词扩展',
    terms,
  };
}
