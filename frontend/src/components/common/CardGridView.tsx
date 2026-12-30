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

import type { KeyboardEvent, Key, ReactNode } from "react";

import type { SupportedIconName } from "../iconRegistry.ts";
import { Icon } from "../ui.tsx";

/**
 * 通用卡片网格视图（纯展示 + 配置驱动）。
 * 不内置任何业务字段，所有内容由调用方通过 render-* props 提供。
 */
export interface CardGridViewProps<T> {
  items: readonly T[];
  icon?: SupportedIconName;
  titleButton?: boolean;
  getKey: (item: T) => Key;
  getAccessibleLabel?: ((item: T) => string) | undefined;
  onItemClick: (item: T) => void;
  renderBadges: (item: T) => ReactNode;
  renderTitle: (item: T) => ReactNode;
  renderSubtitle: (item: T) => ReactNode;
  renderDesc: (item: T) => ReactNode;
  renderFootLeft: (item: T) => ReactNode;
  renderFootMeta: (item: T) => ReactNode;
  renderFootActions?: ((item: T) => ReactNode) | undefined;
}

export function CardGridView<T>({
  items,
  icon,
  titleButton,
  getKey,
  getAccessibleLabel,
  onItemClick,
  renderBadges,
  renderTitle,
  renderSubtitle,
  renderDesc,
  renderFootLeft,
  renderFootMeta,
  renderFootActions,
}: CardGridViewProps<T>) {
  return (
    <div className="card-grid">
      {items.map((item) => (
        <div
          key={getKey(item)}
          className="tcard"
          role={getAccessibleLabel ? "button" : undefined}
          tabIndex={getAccessibleLabel ? 0 : undefined}
          aria-label={getAccessibleLabel?.(item)}
          onClick={() => onItemClick(item)}
          onKeyDown={getAccessibleLabel ? (event: KeyboardEvent<HTMLDivElement>) => {
            if (event.target !== event.currentTarget) return;
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              onItemClick(item);
            }
          } : undefined}
        >
          <div className="tcard-top">
            {icon && <span aria-hidden="true" className="catalog-kind" data-kind={icon}><Icon name={icon} size={18} /></span>}
            <div className="tcard-badges">{renderBadges(item)}</div>
            <Icon name="arrow" size={15} color="var(--ink-3)" />
          </div>
          <div>
            <div className="tcard-cn">
              {titleButton ? <button type="button" className="catalog-open">{renderTitle(item)}</button> : renderTitle(item)}
            </div>
            <div className="tcard-name" style={{ marginTop: 4 }}>{renderSubtitle(item)}</div>
          </div>
          <div className="tcard-desc">{renderDesc(item)}</div>
          <div className="tcard-foot">
            {renderFootLeft(item)}
            <div className="tcard-meta">{renderFootMeta(item)}</div>
            {renderFootActions ? <div onClick={(event) => event.stopPropagation()}>{renderFootActions(item)}</div> : null}
          </div>
        </div>
      ))}
    </div>
  );
}
