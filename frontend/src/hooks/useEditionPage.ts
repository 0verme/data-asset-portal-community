import { useMemo, useState } from "react";
import { editionPage } from "../api/manualGovernance.ts";
import { useCatalogDetail } from "./useCatalogPage.ts";

/** Edition history and active choices share hasMore, without a separate count. */
export function useEditionPage(id: string | null, choices: boolean, revision = 0) {
  const scope = useMemo(() => ({ id, choices, revision }), [id, choices, revision]);
  const [position, setPosition] = useState({ scope, page: 1, pageSize: 20 });
  const { page, pageSize } = position.scope === scope ? position : { page: 1, pageSize: 20 };
  const result = useCatalogDetail(
    id === null ? null : JSON.stringify([scope, page, pageSize]),
    signal => editionPage(id!, page, pageSize, choices, signal),
  );
  return {
    ...result,
    page,
    more: result.data?.hasMore ?? false,
    change: (next: number) => setPosition({ scope, page: next, pageSize: result.data?.pageSize ?? pageSize }),
  };
}
