import { useEffect, useMemo, useState } from "react";
import {
  getFieldReferencePage, getSelectedFields, getSelectedTables, getTableReferencePage,
  type FieldOption, type TableOption,
} from "../api/assets.ts";
import type { IndicatorSource } from "../data/indicators.ts";
import { useReferencePage } from "./useReferencePage.ts";

function useSelection<T>(load: (signal: AbortSignal) => Promise<T[]>) {
  const [revision, retry] = useState(0);
  const [result, setResult] = useState<{ load: typeof load; items?: T[]; error?: unknown }>();
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(async () => {
      try {
        const items = await load(signal);
        if (!signal.aborted) setResult({ load, items });
      } catch (error) {
        if (!signal.aborted) setResult({ load, error });
      }
    }, 0);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [load, revision]);
  return {
    ...(result?.load === load ? result : {}),
    retry: () => { setResult(undefined); retry(n => n + 1); },
  };
}

/** Resolve saved labels once. Only an active row owns the table or field page. */
export function useIndicatorSources(saved: IndicatorSource[]) {
  const [tableRow, setTableRow] = useState<number | null>(null);
  const [fieldRow, setFieldRow] = useState<{ index: number; assetId: number } | null>(null);
  const [picked, setPicked] = useState(new Map<number, TableOption>());
  const selectedTables = useSelection(useMemo(() => (signal: AbortSignal) => getSelectedTables(
    saved.flatMap(s => s.assetId ? [s.assetId] : []), signal,
  ), [saved]));
  const selectedFields = useSelection(useMemo(() => (signal: AbortSignal) => getSelectedFields(
    saved.flatMap(s => s.assetId && s.fieldId && !(s.availability === "available" && s.fieldName && s.fieldCn)
      ? [{ assetId: s.assetId, fieldId: s.fieldId }] : []), signal,
  ), [saved]));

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
    const field = source.fieldId ? fieldLabels.get(source.fieldId) : undefined;
    return field && field.assetId === source.assetId ? field : undefined;
  }

  return { tables, fields, selectedTables, selectedFields, tableLabels, picked, selectedField,
    tableRow, fieldRow, showTables: setTableRow, showFields, chooseTable, remove };
}
