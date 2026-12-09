import type { TFunction } from "i18next";
import { i18n } from "../i18n/index.ts";

export interface ParsedRoot {
  abbr: string;
  en: string;
  cn: string;
  cat: string;
  desc: string;
  example: string;
  missingFields?: readonly ("en" | "cn" | "cat" | "desc" | "example")[];
  _line: number;
}

interface DelimitedRecord {
  cells: string[];
  line: number;
}

interface ParseFailure {
  line: number;
  reason: "afterQuote" | "quoteAtStart" | "unquotedQuote" | "unclosedQuote";
}

type Delimiter = "," | "\t" | "|";
type FieldState = "start" | "unquoted" | "quoted" | "afterQuote";

function detectDelimiter(text: string): Delimiter {
  const counts: Record<Delimiter, number> = { "\t": 0, ",": 0, "|": 0 };
  let quoted = false;
  let recordStarted = false;

  for (let index = 0; index < text.length; index += 1) {
    const character = text[index];
    if (character === '"') {
      if (quoted && text[index + 1] === '"') {
        index += 1;
      } else {
        quoted = !quoted;
      }
      recordStarted = true;
      continue;
    }
    if (quoted) continue;
    if (character === "\r" || character === "\n") {
      if (recordStarted || Object.values(counts).some((count) => count > 0)) break;
      continue;
    }
    if (character === "\t" || character === "," || character === "|") {
      counts[character] += 1;
      continue;
    }
    if (!/\s/.test(character ?? "")) recordStarted = true;
  }

  // Keep the legacy spreadsheet-import preference so commas inside a TSV
  // description (or pipes inside a delimited row) cannot win by sheer count.
  if (counts["\t"] > 0) return "\t";
  if (counts["|"] > 0) return "|";
  return ",";
}

/** Parse RFC-4180-style quoted records while retaining their physical source line. */
function parseRecords(text: string, delimiter: Delimiter): { records: DelimitedRecord[]; failure?: ParseFailure } {
  const records: DelimitedRecord[] = [];
  let cells: string[] = [];
  let field = "";
  let fieldQuoted = false;
  let state: FieldState = "start";
  let line = 1;
  let recordStartLine = 1;
  let quoteStartLine = 1;
  let recordTouched = false;

  const finishField = (): void => {
    cells.push(fieldQuoted ? field : field.trim());
    field = "";
    fieldQuoted = false;
    state = "start";
  };

  const finishRecord = (): void => {
    finishField();
    if (recordTouched) records.push({ cells, line: recordStartLine });
    cells = [];
    recordTouched = false;
  };

  const lineBreakAt = (index: number): string =>
    text[index] === "\r" && text[index + 1] === "\n" ? "\r\n" : (text[index] ?? "");

  for (let index = 0; index < text.length; index += 1) {
    const character = text[index] ?? "";
    if (character === "\r" || character === "\n") {
      const lineBreak = lineBreakAt(index);
      if (state === "quoted") {
        field += lineBreak;
      } else {
        finishRecord();
        recordStartLine = line + 1;
      }
      line += 1;
      if (lineBreak.length === 2) index += 1;
      continue;
    }

    if (state === "quoted") {
      if (character === '"') {
        if (text[index + 1] === '"') {
          field += '"';
          index += 1;
        } else {
          state = "afterQuote";
        }
      } else {
        field += character;
      }
      continue;
    }

    if (state === "afterQuote") {
      if (character === delimiter) {
        finishField();
      } else if (character === " " || (character === "\t" && delimiter !== "\t")) {
        // Permit harmless padding after a closing quote; it is trimmed as before.
      } else {
        return {
          records: [],
          failure: { line, reason: "afterQuote" },
        };
      }
      continue;
    }

    if (state === "start") {
      if (character === delimiter) {
        recordTouched = true;
        finishField();
      } else if (character === '"') {
        if (field.trim()) {
          return {
            records: [],
            failure: { line, reason: "quoteAtStart" },
          };
        }
        field = "";
        fieldQuoted = true;
        state = "quoted";
        quoteStartLine = line;
        recordTouched = true;
      } else if (character === " " || (character === "\t" && delimiter !== "\t")) {
        field += character;
        recordTouched = true;
      } else {
        field += character;
        state = "unquoted";
        recordTouched = true;
      }
      continue;
    }

    if (character === delimiter) {
      finishField();
      recordTouched = true;
    } else if (character === '"') {
      return {
        records: [],
        failure: { line, reason: "unquotedQuote" },
      };
    } else {
      field += character;
      recordTouched = true;
    }
  }

  if (state === "quoted") {
    return {
      records: [],
      failure: { line: quoteStartLine, reason: "unclosedQuote" },
    };
  }

  if (recordTouched || cells.length > 0 || field.length > 0) finishRecord();
  return { records };
}

export function parseRootImport(
  text: string,
  t: TFunction<"dictionary"> = i18n.getFixedT("zh-CN", "dictionary"),
): { items: ParsedRoot[]; error?: string } {
  const content = text.replace(/^\uFEFF/, "");
  if (!content.trim()) return { items: [], error: t("import.errors.empty") };

  const { records, failure } = parseRecords(content, detectDelimiter(content));
  if (failure) {
    return {
      items: [],
      error: t("import.errors.format", { line: failure.line, message: t(`import.errors.${failure.reason}`) }),
    };
  }
  if (!records.length) return { items: [], error: t("import.errors.empty") };

  const firstRow = (records[0]?.cells ?? []).map((cell) => cell.toLowerCase());
  const hasHeader = firstRow.some((cell) => /abbr|root|词根|缩写/.test(cell));
  const startIndex = hasHeader ? 1 : 0;
  const header = hasHeader ? firstRow : [];
  const indexMap: Record<"abbr" | "en" | "cn" | "cat" | "desc" | "example", number> = hasHeader
    ? { abbr: -1, en: -1, cn: -1, cat: -1, desc: -1, example: -1 }
    : { abbr: 0, en: 1, cn: 2, cat: 3, desc: 4, example: 5 };

  header.forEach((cell, index) => {
    if (/abbr|root|词根|缩写/.test(cell)) indexMap.abbr = index;
    if (/en|english|全称/.test(cell)) indexMap.en = index;
    if (/cn|中文|名称/.test(cell)) indexMap.cn = index;
    if (/cat|分类|类别/.test(cell)) indexMap.cat = index;
    if (/example|示例字段|示例/.test(cell)) indexMap.example = index;
    if (/desc|说明|用途|备注/.test(cell)) indexMap.desc = index;
  });

  const missingFields = hasHeader
    ? (["en", "cn", "cat", "desc", "example"] as const).filter(
      (field) => indexMap[field] < 0,
    )
    : [];

  return {
    items: records.slice(startIndex).map(({ cells: row, line: sourceLine }) => ({
      abbr: indexMap.abbr >= 0 ? row[indexMap.abbr] || "" : "",
      en: indexMap.en >= 0 ? row[indexMap.en] || "" : "",
      cn: indexMap.cn >= 0 ? row[indexMap.cn] || "" : "",
      cat: indexMap.cat >= 0 ? row[indexMap.cat] || "" : "",
      desc: indexMap.desc >= 0 ? row[indexMap.desc] || "" : "",
      example: indexMap.example >= 0 ? row[indexMap.example] || "" : "",
      ...(missingFields.length ? { missingFields } : {}),
      _line: sourceLine,
    })),
  };
}

export function preserveOmittedRootImportFields(
  item: ParsedRoot,
  existing?: Pick<ParsedRoot, "en" | "cn" | "cat" | "desc" | "example">,
): ParsedRoot {
  if (!existing || !item.missingFields?.length) return item;
  const missing = new Set(item.missingFields);
  return {
    ...item,
    en: missing.has("en") ? existing.en : item.en,
    cn: missing.has("cn") ? existing.cn : item.cn,
    cat: missing.has("cat") ? existing.cat : item.cat,
    desc: missing.has("desc") ? existing.desc : item.desc,
    example: missing.has("example") ? existing.example : item.example,
  };
}
