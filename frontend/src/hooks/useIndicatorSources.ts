import { useEffect, useMemo, useState } from "react";
import {
  getFieldReferencePage, getSelectedFields, getSelectedTables, getTableReferencePage,
  type FieldOption, type TableOption,
} from "../api/assets.ts";
import type { IndicatorSource } from "../data/indicators.ts";
import { useReferencePage } from "./useReferencePage.ts";

// Edits can only shrink the set of saved IDs that still need labels. Keep the
// in-flight batch for the remaining rows, and use their current subset on retry.
function useSelection<K, T>(initial: K[], remaining: K[], load: (ids: K[], signal: AbortSignal) => Promise<T[]>) {
  const [retry, setRetry] = useState<{ initial: K[]; ids: K[] }>();
  const ids = retry?.initial === initial ? retry.ids : initial;
  const needed = remaining.length > 0;
  const [result, setResult] = useState<{ ids: K[]; items?: T[]; error?: unknown }>();
  useEffect(() => {
    if (!needed) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(async () => {
      try {
        const items = await load(ids, signal);
        if (!signal.aborted) setResult({ ids, items });
      } catch (error) {
        if (!signal.aborted) setResult({ ids, error });
      }
    }, 0);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [ids, load, needed]);
  const current = needed && result?.ids === ids ? result : undefined;
  return {
    items: current?.items,
    error: current?.error,
    retry: () => setRetry({ initial, ids: [...remaining] }),
  };
}

function savedFieldKeys(saved: IndicatorSource[]) {
  const pairs = new Map<IndicatorSource, Pick<FieldOption, "assetId" | "fieldId">>();
  for (const row of saved) {
    if (!row.assetId || !row.fieldId) continue;
    if (row.availability === "available" && row.fieldName && row.fieldCn) continue;
    pairs.set(row, { assetId: row.assetId, fieldId: row.fieldId });
  }
  return pairs;
}

/** Resolve saved labels once. Only an active row owns the table or field page. */
export function useIndicatorSources(saved: IndicatorSource[], sources: IndicatorSource[]) {
  const [tableRow, setTableRow] = useState<number | null>(null);
  const [fieldRow, setFieldRow] = useState<{ index: number; assetId: number } | null>(null);
  const [picked, setPicked] = useState(new Map<number, TableOption>());
  const initialTables = useMemo(() => saved.flatMap(s => s.assetId ? [s.assetId] : []), [saved]);
  const fieldKeys = useMemo(() => savedFieldKeys(saved), [saved]);
  const initialFields = useMemo(() => [...fieldKeys.values()], [fieldKeys]);
  // Changing a table or field replaces that source object. A new choice already
  // carries its label, even when it has the same ID as an older snapshot.
  const remainingTables = sources.flatMap((s, index) => s.assetId && !picked.has(index) ? [s.assetId] : []);
  const remainingFields = sources.flatMap(s => fieldKeys.get(s) ?? []);
  const selectedTables = useSelection(initialTables, remainingTables, getSelectedTables);
  const selectedFields = useSelection(initialFields, remainingFields, getSelectedFields);

  const tables = useReferencePage(tableRow === null ? null : getTableReferencePage);
  const parent = fieldRow?.assetId;
  const fields = useReferencePage(useMemo(() => parent ? getFieldReferencePage.bind(null, parent) : null, [parent]));
  const tableLabels = useMemo(() => new Map(selectedTables.items?.map(t => [t.assetId, t])), [selectedTables.items]);
  const fieldLabels = useMemo(() => new Map(selectedFields.items?.map(f => [f.fieldId, f])), [selectedFields.items]);

  function showFields(index: number, assetId: number | null) {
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

  function selectedField(source: IndicatorSource): FieldOption | undefined {
    if (!fieldKeys.has(source)) return undefined;
    const field = source.fieldId ? fieldLabels.get(source.fieldId) : undefined;
    return field && field.assetId === source.assetId ? field : undefined;
  }

  function missingField(source: IndicatorSource) {
    return fieldKeys.has(source) && !!selectedFields.items && !selectedField(source);
  }

  return { tables, fields, selectedTables, selectedFields, tableLabels, picked, selectedField, missingField,
    tableRow, fieldRow, showTables: setTableRow, showFields, chooseTable, remove };
}
