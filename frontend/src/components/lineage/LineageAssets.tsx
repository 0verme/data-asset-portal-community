import React from "react";
import { useTranslation } from "react-i18next";
import type { LineageSubgraph } from "../../api/lineage.ts";
import { Input } from "../../ui/index.ts";
import { Icon } from "../ui.tsx";
import { describeLineageNode, lineageNodeKindKey, retailTaskLabels } from "./lineageNodePresentation.ts";

interface AssetProps {
  graph: LineageSubgraph;
  selectedId: string | null;
  listView: boolean;
  filter: { query: string; kind: string };
  onFilter: (filter: AssetProps["filter"]) => void;
  onSelect: (id: string, trigger: HTMLButtonElement | null) => void;
}

// Both views search the returned nodes only. Never change the snapshot query or infer a path.
export function LineageAssets({ graph, selectedId, listView, filter, onFilter, onSelect }: AssetProps) {
  const { t, i18n } = useTranslation("lineage");
  const { query, kind } = filter;
  const [open, setOpen] = React.useState(false);
  const input = React.useRef<HTMLInputElement>(null);
  const results = React.useRef<HTMLUListElement>(null);
  const language = i18n.resolvedLanguage ?? "zh-CN";
  const visible = listView || open;
  const assets = React.useMemo(() => {
    if (!visible) return [];
    const jobs = retailTaskLabels(graph.nodes, language);
    return graph.nodes.map(node => {
      const label = describeLineageNode(node);
      const name = jobs.get(node.id) || label.subtitle || label.title;
      const identity = [label.namespace, label.title].filter(Boolean).join(" · ");
      return { node, name, identity, terms: [name, identity, node.displayName, node.id, node.name] };
    });
  }, [graph.nodes, language, visible]);
  const kinds = [...new Set(assets.map(({ node }) => node.kind))];
  const term = query.trim().toLowerCase();
  const matches = assets.filter(({ node, terms }) => (!kind || kind === node.kind)
    && (!term || terms.some(value => value?.toLowerCase().includes(term))));
  const choose = (id: string, trigger: HTMLButtonElement | null) => {
    if (!listView) input.current?.focus({ preventScroll: true });
    setOpen(false);
    onSelect(id, trigger);
  };
  const placeholder = t("explore.find");

  return <div className="lineage-finder" data-list={listView}
    onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
    }}
    onKeyDown={event => {
      if (event.key === "Escape" && open && !listView) {
        event.preventDefault();
        event.stopPropagation();
        input.current?.focus();
        setOpen(false);
      }
    }}>
    <div className="lineage-find-input">
      <Icon name="search" size={15} />
      <Input ref={input} size="sm" type="search" placeholder={placeholder} aria-label={placeholder}
        value={query} onFocus={() => setOpen(true)} onClick={() => setOpen(true)}
        onChange={event => { onFilter({ query: event.target.value, kind }); setOpen(true); }}
        onKeyDown={event => {
          if (event.nativeEvent.isComposing) return;
          if (event.key === "ArrowDown" || event.key === "Enter") {
            event.preventDefault();
            if (!visible) setOpen(true);
            else if (event.key === "Enter" && matches.length === 1) choose(matches[0]!.node.id, results.current?.querySelector("button") ?? null);
            else results.current?.querySelector("button")?.focus();
          }
        }} />
    </div>
    {visible && <div className="lineage-find-results">
      <div className="lineage-find-meta">
        {kinds.length > 1 && <select aria-label={t("assetType")} value={kind} onChange={event => onFilter({ query, kind: event.target.value })}>
          <option value="">{t("explore.all")}</option>
          {kinds.map(key => <option key={key} value={key}>{t(lineageNodeKindKey(key))}</option>)}
        </select>}
        <span role="status">{matches.length ? t("explore.results", { visible: matches.length, total: assets.length }) : t("explore.none")}</span>
      </div>
      <ul ref={results} className="lineage-node-list" aria-label={t("assetInGraph")}>
        {matches.map(({ node, name, identity }) => <li key={node.id}>
          <button type="button" aria-pressed={node.id === selectedId} onClick={event => choose(node.id, event.currentTarget)}
            // Safari blurs the input before click without moving focus to a button.
            onMouseDown={event => { if (!listView) event.preventDefault(); }}
            onKeyDown={event => {
              if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
              event.preventDefault();
              const item = event.currentTarget.closest("li");
              const next = event.key === "ArrowDown" ? item?.nextElementSibling : item?.previousElementSibling;
              if (next) next.querySelector("button")?.focus();
              else if (event.key === "ArrowUp") input.current?.focus();
            }}>
            <span>{t(lineageNodeKindKey(node.kind))}</span>
            <strong>{name}{node.id === graph.rootId && <em>{t("explore.root")}</em>}</strong>
            {identity !== name && <small>{identity}</small>}
          </button>
        </li>)}
      </ul>
    </div>}
  </div>;
}
