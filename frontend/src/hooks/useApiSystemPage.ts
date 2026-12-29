import { useCallback } from 'react';
import { getApiSystemPage } from '../api/apiAssets.ts';
import { usePagedOptions, type OptionQuery } from './usePagedOptions.ts';

export function useApiSystemPage(active: boolean, selectedId: string, usedOnly = false, revision = 0) {
  const load = useCallback((query: OptionQuery, signal: AbortSignal) =>
    getApiSystemPage({ ...query, usedOnly }, signal), [usedOnly]);
  return usePagedOptions({
    active, selectedId, load, scope: JSON.stringify([usedOnly, revision]), identify: item => String(item.id),
  });
}

export type ApiSystemChoices = ReturnType<typeof useApiSystemPage>;
