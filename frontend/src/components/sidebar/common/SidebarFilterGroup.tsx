import type { ReactNode } from "react";

export interface SidebarFilterItem {
  key: string;
  label?: ReactNode;
  leading?: ReactNode;
  count?: ReactNode;
  active?: boolean | undefined;
  disabled?: boolean | undefined;
  onClick?: (() => void) | undefined;
  content?: ReactNode;
}

export interface SidebarFilterGroupProps {
  title: ReactNode;
  controls?: ReactNode;
  items?: readonly SidebarFilterItem[] | undefined;
  allOption?: SidebarFilterItem | undefined;
  loading?: boolean | undefined;
}

function SidebarFilterItem({ item, loading = false }: { item: SidebarFilterItem; loading?: boolean }) {
  const className = [
    "side-item",
    item.active ? "active" : "",
    item.disabled ? "disabled" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <button
      type="button"
      className={className}
      data-sidebar-dismiss
      onClick={item.disabled ? undefined : item.onClick}
      disabled={item.disabled}
      aria-pressed={typeof item.active === "boolean" ? item.active : undefined}
    >
      {item.content || (
        <>
          {item.leading}
          {item.label}
          {loading ? (
            <span className="count count-skeleton" aria-hidden="true">…</span>
          ) : item.count !== undefined && item.count !== null ? (
            <span className="count">{item.count}</span>
          ) : null}
        </>
      )}
    </button>
  );
}

export function SidebarFilterGroup({
  title,
  controls,
  items = [],
  allOption,
  loading = false,
}: SidebarFilterGroupProps) {
  return (
    <div className="side-group sidebar-filter-group" aria-busy={loading || undefined}>
      <div className="side-title">{title}</div>
      {controls}
      {allOption && <SidebarFilterItem item={allOption} loading={loading} />}
      {items.map((item) => (
        <SidebarFilterItem key={item.key} item={item} loading={loading} />
      ))}
    </div>
  );
}
