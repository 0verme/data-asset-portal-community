import { useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { SearchResultGroup } from "../../api/search.ts";
import { Button } from "../../ui/index.ts";
import { searchTypeLabel } from "../keywordSearchCopy.ts";
import { Icon } from "../ui.tsx";

const groupIcons = new Map([
  ["asset", "table"], ["indicator", "columns"], ["system", "server"],
  ["field", "code"], ["report", "file"], ["root", "book"], ["api", "api"],
  ["downstream", "push"], ["codeTable", "list"],
]);

export function ResultSymbol({ type }: { type: string }) {
  return <span className="sp-symbol" aria-hidden="true" data-kind={type}>
    <Icon name={groupIcons.get(type) ?? "grid"} size={18} />
  </span>;
}

// Group selection narrows this response only. A new search replaces the component,
// while switching to an AI tab keeps the selection and never issues a request.
export function PortalResultGroups({ groups, total, children }: {
  groups: SearchResultGroup[];
  total: number;
  children: (group: SearchResultGroup) => ReactNode;
}) {
  const { t } = useTranslation();
  const [active, setActive] = useState<string | null>(null);
  const section = useRef<HTMLDivElement>(null);
  const selectable = groups.filter(group => group.count > 0);
  if (selectable.length < 2) return <>{groups.map(children)}</>;
  const options = [
    { type: null, name: t("portalSearch.allResults"), count: total },
    ...selectable.map(({ type, label, count }) => ({ type, name: searchTypeLabel(label, t), count })),
  ];
  return (
    <div className="sp-group-layout" ref={section}>
      <div role="group" aria-label={t("portalSearch.resultGroups")} className="sp-group-switch">
        <h3>{t("portalSearch.resultGroups")}</h3>
        {options.map(({ type, name, count }) => (
          <Button key={type ?? "all"} variant="tertiary" type="button" className="sp-group-option"
            aria-pressed={active === type} onClick={() => {
              setActive(type);
              const element = section.current;
              if (element && element.getBoundingClientRect().top < (element.closest(".main")?.getBoundingClientRect().top ?? 0)) {
                element.scrollIntoView({ block: "start" });
              }
            }}>
            <ResultSymbol type={type ?? "all"} />
            <span>{name}</span>
            <span className="sp-filter-count">{count}</span>
          </Button>
        ))}
      </div>
      <div className="sp-group-stack">
        {groups.filter(group => active === null || group.type === active).map(children)}
      </div>
    </div>
  );
}
