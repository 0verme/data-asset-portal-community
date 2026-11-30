# Copyright 2025 Jearhe
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Product-level generic synonym and alias expansion for catalog keyword search.

Rules live here as domain-agnostic data-warehouse vocabulary so deployments do
not hardcode demo entities into the core search path.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SynonymGroup:
    kind: str  # "synonym" | "alias"
    terms: tuple[str, ...]


# Generic data-warehouse vocabulary groups (Chinese business terms <-> English aliases/abbreviations).
GENERIC_SEARCH_VOCABULARY: tuple[SynonymGroup, ...] = (
    SynonymGroup("synonym", ("用户", "会员", "客户", "顾客", "member", "customer", "user")),
    SynonymGroup("alias", ("gmv", "销售额", "销售总额", "成交额", "gross_sales_amount", "sales_amount")),
    SynonymGroup("alias", ("aov", "客单价", "平均客单价", "avg_order_amount")),
    SynonymGroup("alias", ("cvr", "转化率", "活动转化率", "conversion_rate")),
    SynonymGroup("alias", ("sku", "spu", "商品", "货品", "product")),
    SynonymGroup("synonym", ("库存", "存货", "可售库存", "stock", "inventory")),
    SynonymGroup("synonym", ("订单", "交易单", "order", "trade")),
    SynonymGroup("synonym", ("门店", "店铺", "商铺", "store", "pos")),
    SynonymGroup("synonym", ("履约", "物流", "配送", "包裹", "fulfillment", "delivery", "package")),
    SynonymGroup("synonym", ("售后", "退货", "退款", "return", "refund", "service")),
    SynonymGroup("synonym", ("营销", "活动", "促销", "优惠券", "marketing", "campaign")),
)

MAX_EXPANDED_TERMS = 6


@dataclass(frozen=True)
class SearchExpansion:
    original: str
    kind: str  # "synonym" | "alias"
    terms: tuple[str, ...]

    @property
    def label(self) -> str:
        return "别名扩展" if self.kind == "alias" else "同义词扩展"


def expand_search_query(raw_query: str) -> SearchExpansion | None:
    """Return synonym/alias expansion terms for a query, or None if not in vocabulary."""
    normalized = str(raw_query or "").strip()
    if not normalized:
        return None
    lowered = normalized.lower()

    matched_kind: str | None = None
    expanded: list[str] = []
    seen = {lowered}

    for group in GENERIC_SEARCH_VOCABULARY:
        group_lowered = [term.lower() for term in group.terms]
        if lowered not in group_lowered:
            continue
        if matched_kind is None:
            matched_kind = group.kind
        for term in group.terms:
            term_lower = term.lower()
            if term_lower in seen:
                continue
            seen.add(term_lower)
            expanded.append(term)
            if len(expanded) >= MAX_EXPANDED_TERMS:
                break
        if len(expanded) >= MAX_EXPANDED_TERMS:
            break

    if not expanded:
        return None
    return SearchExpansion(
        original=normalized,
        kind=matched_kind or "synonym",
        terms=tuple(expanded),
    )
