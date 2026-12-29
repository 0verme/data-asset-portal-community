// Editor choices are a page or a keyed selection. A full catalog is never a fallback.
export interface ReferenceQuery {
  keyword: string;
  page: number;
  pageSize: number;
}

export interface ReferencePage<T> {
  items: T[];
  page: number;
  pageSize: number;
  total: number;
}

export class ReferencePageError extends Error {
  constructor() { super("Invalid reference page"); }
}

// The catalog reserves this marker for content removed by public_field_policy.
// A projected display string containing it cannot stand in for a stored key.
export function isRedactedReference(value: string): boolean {
  return value.includes("[已隐藏]");
}

export function referenceText(value: unknown): string {
  if (value == null) return "";
  if (typeof value !== "string") throw new ReferencePageError();
  return value;
}

export function parseReferencePage<T>(
  payload: unknown,
  query: ReferenceQuery,
  parseItem: (row: unknown) => T,
): ReferencePage<T> {
  const { items, total, page, pageSize } = (payload ?? {}) as Partial<ReferencePage<unknown>>;
  if (!Array.isArray(items) || typeof total !== "number" || !Number.isSafeInteger(total) || total < 0 ||
      page !== query.page || typeof pageSize !== "number" || !Number.isSafeInteger(pageSize) ||
      pageSize < 1 || pageSize > query.pageSize ||
      items.length !== Math.min(pageSize, Math.max(0, total - (page - 1) * pageSize))) {
    throw new ReferencePageError();
  }
  return { items: items.map(parseItem), total, page, pageSize };
}

export function mockReferencePage<T extends object | string>(
  choices: T[],
  { keyword, page, pageSize }: ReferenceQuery,
): ReferencePage<T> {
  const text = keyword.trim().toLowerCase();
  const matches = text ? choices.filter(row => {
    const values = typeof row === "string" ? [row] : Object.values(row);
    return values.some(value => typeof value === "string" && value.toLowerCase().includes(text));
  }) : choices;
  const start = (page - 1) * pageSize;
  return { items: matches.slice(start, start + pageSize), page, pageSize, total: matches.length };
}
