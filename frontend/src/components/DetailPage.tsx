// Copyright 2025 Jearhe
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

import React, { type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { AssetPin } from "./app/SessionLibrary.tsx";
import { getAssetDDL, type AssetTableField, type AssetTableItem } from "../api/assets.ts";
import type { DDLNormalizedResult } from "../utils/ddlDialect.ts";
import { getErrorMessage } from "../utils/ui.ts";
import { Button, ErrorState, Input, LoadingState, Tabs } from "../ui/index.ts";
import { getAssetFieldCount } from "../utils/assetFieldCount.ts";
import { getQualifiedAssetTableName } from "../utils/assetTableName.ts";
import { getWarehouseDomainLabel } from "./warehouseLabels.ts";
import { AssetRisksPanel } from "./AssetRisksPanel.tsx";
import { MetaItem, PageHeader } from "./common/index.ts";
import { DomainBadge, Highlight, Icon, LayerBadge, initial } from "./ui.tsx";
import { CopyValueButton, FieldInspector, FieldTypeFilter } from "./views/asset/AssetFieldControls.tsx";
import "./views/asset/detail.css";

const DDL_KEYWORDS = new Set([
  "CREATE",
  "TABLE",
  "IF",
  "NOT",
  "EXISTS",
  "COMMENT",
  "BY",
  "ON",
  "IS",
  "DISTRIBUTE",
  "HASH",
]);

const DDL_TYPES = new Set([
  "VARCHAR",
  "TEXT",
  "BIGINT",
  "INT",
  "INTEGER",
  "DECIMAL",
  "NUMERIC",
  "TIMESTAMP",
  "DATE",
  "DOUBLE",
  "FLOAT",
  "BOOLEAN",
  "SMALLINT",
  "TINYINT",
]);

function renderDDLLine(line: string, index: number): ReactNode {
  const fieldMatch = line.match(/^(\s*)([a-zA-Z_][\w]*)(\s+)([A-Z]+(?:\(\d+(?:,\s*\d+)?\))?)(\s+)(COMMENT)(\s+)('.*?')(,?)$/);
  if (fieldMatch) {
    const [, indent, fieldName, gap1, fieldType, gap2, commentKeyword, gap3, commentText, trailingComma] = fieldMatch;
    return (
      <React.Fragment key={index}>
        <span>{indent}</span>
        <span className="ddl-field">{fieldName}</span>
        <span>{gap1}</span>
        <span className="ddl-type">{fieldType}</span>
        <span>{gap2}</span>
        <span className="ddl-keyword">{commentKeyword}</span>
        <span>{gap3}</span>
        <span className="ddl-comment">{commentText}</span>
        <span>{trailingComma}</span>
      </React.Fragment>
    );
  }

  const tokens: ReactNode[] = [];
  const regex = /('(?:[^'\\]|\\.)*'|[A-Z_]+(?:\(\d+(?:,\s*\d+)?\))?|[a-zA-Z_][\w.]*|\s+|[(),;=])/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(line)) !== null) {
    if (match.index > lastIndex) {
      tokens.push(<span key={`${index}-raw-${lastIndex}`}>{line.slice(lastIndex, match.index)}</span>);
    }

    const token = match[0];
    let className = "";
    if (token.startsWith("'") && token.endsWith("'")) {
      className = "ddl-comment";
    } else if (DDL_KEYWORDS.has(token)) {
      className = "ddl-keyword";
    } else if (DDL_TYPES.has(token.replace(/\(.+$/, ""))) {
      className = "ddl-type";
    } else if (/^[a-zA-Z_][\w.]*$/.test(token) && token === token.toLowerCase()) {
      className = "ddl-field";
    }

    tokens.push(<span key={`${index}-${match.index}`} className={className || undefined}>{token}</span>);
    lastIndex = regex.lastIndex;
  }

  if (lastIndex < line.length) {
    tokens.push(<span key={`${index}-tail`}>{line.slice(lastIndex)}</span>);
  }

  return <React.Fragment key={index}>{tokens}</React.Fragment>;
}

function renderDDL(ddl: string): ReactNode {
  return ddl.split("\n").map((line, index, lines) => (
    <React.Fragment key={`line-${index}`}>
      {renderDDLLine(line, index)}
      {index < lines.length - 1 ? "\n" : null}
    </React.Fragment>
  ));
}

interface DDLViewProps {
  asset: AssetTableItem;
  ddl: string;
  ddlDialectLabel: string;
}

function DDLView({ asset, ddl, ddlDialectLabel }: DDLViewProps) {
  const { t } = useTranslation("warehouse");
  return (
    <div className="ddl-wrap">
      <div className="ddl-bar">
        <span className="ddl-lang"><span className="d"></span>{ddlDialectLabel} · {t("createTableStatement")}</span>
        <CopyValueButton value={ddl} label={t("copyDdl")} small />
      </div>
      {ddl ? (
        <pre className="ddl" aria-label={t("ddlForTable", { tableName: asset.name })}>
          <code className="ddl-code">{renderDDL(ddl)}</code>
        </pre>
      ) : <div className="ddl">{t("ddlEmpty")}</div>}
    </div>
  );
}

type DDLResponse =
  | { asset: AssetTableItem; ok: true; data: DDLNormalizedResult }
  | { asset: AssetTableItem; ok: false; error: unknown };

function AssetDDL({ asset, active }: { asset: AssetTableItem; active: boolean }) {
  const { t } = useTranslation("warehouse");
  // A reload (including a viewer change) produces a different detail object.
  const [response, setResponse] = React.useState<DDLResponse | null>(null);
  const current = response?.asset === asset ? response : null;
  React.useEffect(() => {
    if (!active || current) return;
    const controller = new AbortController();
    const { signal } = controller;
    // Let a discarded mount (including StrictMode replay) cancel before dispatch.
    queueMicrotask(() => {
      if (signal.aborted) return;
      void getAssetDDL({ assetId: asset.assetId, tableName: asset.name }, signal).then(
        (data) => { if (!signal.aborted) setResponse({ asset, ok: true, data }); },
        (error: unknown) => { if (!signal.aborted) setResponse({ asset, ok: false, error }); },
      );
    });
    return () => controller.abort();
  }, [active, asset, current]);

  if (!active) return null;
  if (!current) return <LoadingState title={t("ddlLoading")} desc={getQualifiedAssetTableName(asset.name, asset.schema)} />;
  if (!current.ok) {
    return (
      <ErrorState
        title={t("ddlError")}
        desc={getErrorMessage(current.error)}
        retryText={t("retry")}
        onRetry={() => setResponse(null)}
      />
    );
  }
  return <DDLView asset={asset} ddl={current.data.ddl} ddlDialectLabel={current.data.ddlDialectLabel} />;
}

function EnumCell({ field, query }: { field: AssetTableField; query: string }) {
  if (!field.enum) return <span className="dash" style={{ color: "var(--ink-3)" }}>-</span>;
  if (/\s\/\s/.test(field.enum) && /-/.test(field.enum)) {
    return (
      <div>
        {field.enum.split("/").map((segment, index) => (
          <span className="ev" key={index}><Highlight text={segment.trim()} q={query} /></span>
        ))}
      </div>
    );
  }
  return <Highlight text={field.enum} q={query} />;
}

const fieldGroups = [
  { key: "primary", icon: "key", match: (field: AssetTableField) => field.pk },
  { key: "partition", icon: "layers", match: (field: AssetTableField) => field.part },
  { key: "nullable", icon: "columns", match: (field: AssetTableField) => field.nullable },
  { key: "enumerated", icon: "list", match: (field: AssetTableField) => !!field.enum?.trim() },
] as const;

type FieldGroup = typeof fieldGroups[number];
type DetailContentProps = Pick<DetailPageProps, "asset" | "fields" | "targetField" | "tab" | "onTabChange">;

function DetailContent({ asset, fields, targetField, tab, onTabChange }: DetailContentProps) {
  const { t } = useTranslation("warehouse");
  const [group, setGroup] = React.useState<FieldGroup | null>(null);
  const [fieldQuery, setFieldQuery] = React.useState("");
  const [fieldType, setFieldType] = React.useState("");
  const [inspected, setInspected] = React.useState<AssetTableField | null>(null);
  const inputRef = React.useRef<HTMLInputElement>(null);
  const targetRow = React.useRef<HTMLTableRowElement>(null);
  React.useEffect(() => {
    const row = targetRow.current;
    if (!row) return;
    const frame = window.requestAnimationFrame(() => {
      row.scrollIntoView({ block: "center", inline: "nearest" });
      row.focus({ preventScroll: true });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [targetField]);
  const normalizedQuery = fieldQuery.trim().toLowerCase();
  const hasFilters = Boolean(normalizedQuery || fieldType || group);
  const fieldTypes = React.useMemo(() => [...new Set(fields.map(field => field.type).filter(Boolean))], [fields]);
  const counts = React.useMemo(() => fieldGroups.map(item => fields.filter(item.match).length), [fields]);
  const rows = fields.map((field, index) => ({ field, index })).filter(({ field }) =>
    (!group || group.match(field)) && (!fieldType || field.type === fieldType) &&
    (!normalizedQuery || [field.name, field.cn, field.type, field.enum].some(value =>
      typeof value === "string" && value.toLowerCase().includes(normalizedQuery))),
  );
  function resetFilters() {
    setGroup(null);
    setFieldQuery("");
    setFieldType("");
    inputRef.current?.focus();
  }

  return (
    <div className="warehouse-columns">
      <section className="panel asset-detail-panel">
        <Tabs
          aria-label={t("detailTabs")}
          appearance="line"
          className="asset-detail-tabs"
          size="md"
          value={tab}
          onValueChange={onTabChange}
          tabs={[
            {
              value: "fields",
              label: (
                <span className="asset-detail-tab-label">
                  <Icon name="table" size={15} />
                  <span>{t("fieldsTab")}</span>
                  <span className="asset-detail-tab-count" aria-label={t("fieldCountValue", { count: fields.length })}>{fields.length}</span>
                </span>
              ),
            },
            {
              value: "ddl",
              label: (
                <span className="asset-detail-tab-label">
                  <Icon name="code" size={15} />
                  <span>{t("createTableStatement")}</span>
                </span>
              ),
            },
          ]}
        />
        {tab === "fields" && <>
          <div className="field-toolbar">
            <FieldTypeFilter types={fieldTypes} value={fieldType} onChange={setFieldType} />
            <div className="ft-search">
              <span className="ico-search"><Icon name="search" size={14} /></span>
              <Input
                aria-label={t("filterFields")}
                ref={inputRef}
                placeholder={t("detail.searchHint")}
                value={fieldQuery}
                onChange={(event) => setFieldQuery(event.target.value)}
              />
            </div>
            <span className="ft-info" aria-live="polite">
              {group && <span>{t(`detail.groups.${group.key}`)}</span>}
              {hasFilters && t("fieldMatchCount", { count: rows.length })}
            </span>
            {hasFilters && <Button type="button" variant="tertiary" size="sm" onClick={resetFilters}>{t("detail.reset")}</Button>}
          </div>
          <div className="field-table-scroll" role="region" aria-label={t("fieldsTab")} tabIndex={0}>
            <table className="fields">
              <thead>
                <tr>
                  <th className="c-idx">#</th>
                  <th>{t("fieldName")}</th>
                  <th>{t("fieldComment")}</th>
                  <th style={{ width: 130 }}>{t("fieldType")}</th>
                  <th style={{ width: 80 }}>{t("nullable")}</th>
                  <th>{t("enumDescription")}</th>
                </tr>
              </thead>
              <tbody>
                {rows.length ? rows.map(({ field, index }) => (
                  <tr
                    key={field.fieldId != null ? `field:${field.fieldId}` : field.name}
                    id={field.fieldId != null ? `asset-field-${field.fieldId}` : undefined}
                    ref={field === targetField ? targetRow : undefined}
                    aria-current={field === targetField ? true : undefined}
                    tabIndex={field.fieldId != null ? -1 : undefined}
                  >
                    <td className="c-idx">{index + 1}</td>
                    <td className="c-name">
                      <Button className="warehouse-field-open" type="button" size="sm" variant="tertiary"
                        aria-label={t("detail.openField", { field: field.name })} onClick={() => setInspected(field)}>
                        <span><Highlight text={field.name} q={normalizedQuery} /></span>
                        <Icon name="chevron" size={13} />
                      </Button>
                      {(field.pk || field.part) ? (
                        <span className="keys">
                          {field.pk ? <span className="key-tag key-pk">{t("primaryKeyTag")}</span> : null}
                          {field.part ? <span className="key-tag key-part">{t("partition")}</span> : null}
                        </span>
                      ) : null}
                    </td>
                    <td className="c-cn"><Highlight text={field.cn} q={normalizedQuery} /></td>
                    <td className="c-type"><Highlight text={field.type} q={normalizedQuery} /></td>
                    <td className="c-null">{field.nullable ? <span className="null-yes">{t("nullable")}</span> : <span className="null-no">{t("notNullable")}</span>}</td>
                    <td className="c-enum"><EnumCell field={field} query={normalizedQuery} /></td>
                  </tr>
                )) : (
                  <tr className="asset-field-empty-row">
                    <td colSpan={6}>{normalizedQuery ? t("fieldSearchEmpty", { query: fieldQuery }) : hasFilters ? t("detail.noMatches") : t("noFields")}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {inspected && <FieldInspector asset={asset} field={inspected} close={() => setInspected(null)} />}
        </>}
        <AssetDDL asset={asset} active={tab === "ddl"} />
      </section>
      <aside className="warehouse-rail">
        <section className="warehouse-summary" aria-labelledby="warehouse-summary-title">
          <h2 id="warehouse-summary-title"><Icon name="columns" size={16} />{t("detail.summary")}</h2>
          <div className="warehouse-summary-groups">
            {fieldGroups.map((item, index) => (
              <Button type="button" variant="tertiary" key={item.key} aria-pressed={group === item && tab === "fields"}
                disabled={!counts[index]} onClick={() => {
                  setGroup(group === item && tab === "fields" ? null : item);
                  if (tab !== "fields") onTabChange("fields");
                  window.requestAnimationFrame(() => {
                    const input = inputRef.current;
                    if (input && input.getBoundingClientRect().top < 0) input.focus();
                  });
                }}>
                <Icon name={item.icon} size={15} />
                <span>{t(`detail.groups.${item.key}`)}</span>
                <strong>{counts[index]}</strong>
                <Icon name="chevron" size={14} />
              </Button>
            ))}
          </div>
        </section>
        <AssetRisksPanel assetRisks={Array.isArray(asset["assetRisks"]) ? asset["assetRisks"] : null} />
      </aside>
    </div>
  );
}

export interface DetailPageProps {
  targetField: AssetTableField | undefined;
  asset: AssetTableItem;
  fields: readonly AssetTableField[];
  tab: string;
  onTabChange: (tab: string) => void;
  onBack: () => void;
  onBackToList: () => void;
  onEdit?: (() => void) | undefined;
}

export function DetailPage({
  asset,
  fields,
  targetField,
  tab,
  onTabChange,
  onBack,
  onBackToList,
  onEdit,
}: DetailPageProps) {
  const { t } = useTranslation("warehouse");
  const storageTableName = getQualifiedAssetTableName(asset.name, asset.schema);
  const fieldCount = getAssetFieldCount(asset.fieldCount);

  return (
    <div className="asset-detail-page">
      <div className="warehouse-actions">
        <PageHeader
          back={{ onClick: onBack, text: t("backToList") }}
          breadcrumbs={onBack === onBackToList ? [] : [
            { label: t("menus.dwm", { ns: "navigation" }), onClick: onBackToList },
            { label: asset.name },
          ]}
        />
        <div className="dh-actions">
          <AssetPin kind="dwm" title={asset.cn || asset.name} code={asset.name} assetId={asset.assetId} />
          <CopyValueButton key={storageTableName} value={storageTableName} label={t("copyTableName")} />
          {onEdit && <Button className="btn" type="button" variant="secondary" onClick={onEdit}>
            <Icon name="edit" size={15} />{t("editTable")}
          </Button>}
          <Button className="btn primary" type="button" variant="primary" onClick={() => onTabChange("ddl")}>
            <Icon name="code" size={15} />{t("viewDdl")}
          </Button>
        </div>
      </div>
      <section className="detail-head">
        <div className="warehouse-identity">
          <span className="warehouse-icon"><Icon name="table" size={23} /></span>
          <div>
            <div className="dh-title">
              <h1 className={asset.cn ? "dh-cn" : "dh-en"}>{asset.cn || asset.name}</h1>
              {asset.domain && <DomainBadge domain={getWarehouseDomainLabel(asset.domain, t)} />}
              {asset.layer && <LayerBadge layer={asset.layer} />}
            </div>
            {asset.cn && <div className="warehouse-identifier">
              <span>{t("storageTable")}</span>
              <code>{asset.schema && <span>{asset.schema}.</span>}<span className="dh-en">{asset.name}</span></code>
            </div>}
          </div>
        </div>
        {asset.desc && <p className="dh-desc">{asset.desc}</p>}
        <div className="dh-meta">
          <MetaItem label={t("owner")} value={<>{asset.owner && <span className="mini-av" aria-hidden="true">{initial(asset.owner)}</span>}{asset.owner || t("notSpecified")}</>} />
          <MetaItem label={t("grain")} value={<><Icon name="layers" size={14} />{asset.grain || t("notSpecified")}</>} />
          <MetaItem label={t("updateCycle")} value={<><Icon name="clock" size={14} />{asset.cycle || t("notSpecified")}</>} />
          <MetaItem label={t("fieldCount")} value={<><Icon name="columns" size={14} />{fieldCount === null ? t("unknown") : fieldCount}</>} />
          {!asset.cn && <MetaItem label={t("storageTable")} value={storageTableName} mono />}
        </div>
      </section>
      <DetailContent key={JSON.stringify([asset.assetId, asset.name, targetField?.fieldId])}
        asset={asset} fields={fields} targetField={targetField} tab={tab} onTabChange={onTabChange} />
    </div>
  );
}
