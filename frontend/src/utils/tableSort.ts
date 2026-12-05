export interface TableSort<Key extends string = string> {
  key: Key | "";
  direction: "asc" | "desc";
}

export function nextTableSort<Key extends string>(current: TableSort<Key>, key: Key): TableSort<Key> {
  if (current.key !== key) return { key, direction: "asc" };
  if (current.direction === "asc") return { key, direction: "desc" };
  return { key: "", direction: "asc" };
}

export function sortMarker(sort: TableSort, key: string): string {
  if (sort.key !== key) return "";
  return sort.direction === "asc" ? " ↑" : " ↓";
}
