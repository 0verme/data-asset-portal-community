import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  getFieldReferencePage, getSelectedFields, getSelectedTables, getTableReferencePage, MAX_REFERENCE_IDS,
  type FieldOption, type TableOption,
} from "../api/assets.ts";
import { API_MODE } from "../config/apiMode.ts";
import type { IndicatorSource } from "../data/indicators.ts";
import { type CatalogId, positiveCatalogId } from "../utils/catalogId.ts";
import { useReferencePage } from "./useReferencePage.ts";

type FieldKey = Pick<FieldOption<CatalogId>, "assetId" | "fieldId">;
type SelectionKey = CatalogId | FieldKey;
const idOf = (key: SelectionKey) => typeof key === "object" ? key.fieldId : key;

interface Selection<T> {
  saved: IndicatorSource[];
  items: T[];
  resolved: Set<CatalogId>;
  failure?: { ids: Set<CatalogId>; error: unknown } | undefined;
}

// Fetch only still-selected, unresolved IDs. Changing another row cannot
// restart an in-flight batch. A later failure keeps all completed batches.
function useSelection<K extends SelectionKey, T>(
  saved: IndicatorSource[], remaining: K[], load: (ids: K[], signal: AbortSignal) => Promise<T[]>,
) {
  const [result, setResult] = useState<Selection<T>>();
  const current = result?.saved === saved ? result : undefined;
  const pending = remaining.filter(key => !current?.resolved.has(idOf(key)));
  const failure = current?.failure;
  const blocked = failure && pending.some(key => failure.ids.has(idOf(key)));
  const needed = pending.length > 0 && !blocked;
  const latest = useRef(pending);
  useLayoutEffect(() => { latest.current = pending; }, [pending]);

  useEffect(() => {
    if (!needed) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(async () => {
      const ids = new Set([...new Set(latest.current.map(idOf))].slice(0, MAX_REFERENCE_IDS));
      const batch = latest.current.filter(key => ids.has(idOf(key)));
      const items = current?.items ?? [];
      const resolved = current?.resolved ?? new Set<CatalogId>();
      try {
        const rows = await load(batch, signal);
        if (!signal.aborted) setResult({ saved, items: items.concat(rows), resolved: new Set([...resolved, ...ids]) });
      } catch (error) {
        if (!signal.aborted) setResult({ saved, items, resolved, failure: { ids, error } });
      }
    }, 0);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [saved, load, needed, current]);

  return {
    items: current?.items,
    resolved: current?.resolved,
    error: blocked ? failure.error : undefined,
    retry: () => { if (current) setResult({ ...current, failure: undefined }); },
  };
}

function savedFieldKeys(saved: IndicatorSource[]) {
  const pairs = new Map<IndicatorSource, FieldKey>();
  for (const row of saved) {
    const assetId = positiveCatalogId(row.assetId);
    const fieldId = positiveCatalogId(row.fieldId);
    if (!assetId || !fieldId) continue;
    // Remote detail joins active fields. Mock detail contains a saved snapshot only.
    if (API_MODE === "remote" && row.availability === "available" && row.fieldName && row.fieldCn) continue;
    pairs.set(row, { assetId, fieldId });
  }
  return pairs;
}

/** Resolve saved labels once. Only an active row owns the table or field page. */
export function useIndicatorSources(saved: IndicatorSource[], sources: IndicatorSource[]) {
  const [tableRow, setTableRow] = useState<number | null>(null);
  const [fieldRow, setFieldRow] = useState<{ index: number; assetId: CatalogId } | null>(null);
  const [picked, setPicked] = useState(new Map<number, TableOption>());
  const fieldKeys = useMemo(() => savedFieldKeys(saved), [saved]);
  // Changing a table or field replaces that source object. A new choice already
  // carries its label, even when it has the same ID as an older snapshot.
  const remainingTables = sources.flatMap((s, index) => {
    const id = positiveCatalogId(s.assetId);
    return id && !picked.has(index) ? [id] : [];
  });
  const remainingFields = sources.flatMap(s => fieldKeys.get(s) ?? []);
  const selectedTables = useSelection(saved, remainingTables, getSelectedTables);
  const selectedFields = useSelection(saved, remainingFields, getSelectedFields);

  const tables = useReferencePage(tableRow === null ? null : getTableReferencePage);
  const parent = fieldRow?.assetId;
  const fields = useReferencePage(useMemo(() => parent ? getFieldReferencePage.bind(null, parent) : null, [parent]));
  const tableLabels = useMemo(() => new Map(selectedTables.items?.map(t => [t.assetId, t])), [selectedTables.items]);
  const fieldLabels = useMemo(() => new Map(selectedFields.items?.map(f => [f.fieldId, f])), [selectedFields.items]);

  function showFields(index: number, assetId: CatalogId | null) {
    if (parent !== assetId) fields.setKeyword("");
    setFieldRow(assetId ? { index, assetId } : null);
  }

  function remove(index: number) {
    setPicked(prev => {
      const next = new Map<number, TableOption>();
      for (const [row, table] of prev) if (row !== index) next.set(row > index ? row - 1 : row, table);
      return next;
    });
    if (tableRow !== null && tableRow >= index) setTableRow(tableRow === index ? null : tableRow - 1);
    if (fieldRow && fieldRow.index >= index) {
      setFieldRow(fieldRow.index === index ? null : { ...fieldRow, index: fieldRow.index - 1 });
    }
  }

  function chooseTable(index: number, choice: TableOption | undefined) {
    setPicked(prev => {
      const next = new Map(prev);
      if (choice) next.set(index, choice);
      else next.delete(index);
      return next;
    });
    showFields(index, choice?.assetId ?? null);
  }

  function selectedField(source: IndicatorSource): FieldOption<CatalogId> | undefined {
    if (!fieldKeys.has(source)) return undefined;
    const field = source.fieldId ? fieldLabels.get(source.fieldId) : undefined;
    return field && field.assetId === source.assetId ? field : undefined;
  }

  function missingField(source: IndicatorSource) {
    return fieldKeys.has(source) && !!source.fieldId && selectedFields.resolved?.has(source.fieldId) && !selectedField(source);
  }

  return { tables, fields, selectedTables, selectedFields, tableLabels, picked, selectedField, missingField,
    tableRow, fieldRow, showTables: setTableRow, showFields, chooseTable, remove };
}
