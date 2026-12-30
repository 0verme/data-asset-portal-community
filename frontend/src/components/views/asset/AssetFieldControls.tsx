import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import type { AssetTableField, AssetTableItem } from "../../../api/assets.ts";
import { Button, Dialog, IconButton, Select, toast } from "../../../ui/index.ts";
import { positiveCatalogId, warehouseReferencePath } from "../../../utils/catalogId.ts";
import { getQualifiedAssetTableName } from "../../../utils/assetTableName.ts";
import { Icon } from "../../ui.tsx";

interface CopyValueButtonProps {
  value: string;
  label: string;
  link?: boolean;
  small?: boolean;
}

export function CopyValueButton({ value, label, link, small }: CopyValueButtonProps) {
  const { t } = useTranslation("warehouse");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1600);
    return () => window.clearTimeout(timer);
  }, [copied]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch {
      setCopied(false);
      toast.error(t("detail.copyError"));
    }
  }

  return (
    <Button className={copied ? "btn copied" : "btn"} size={small ? "sm" : "md"} type="button"
      variant="secondary" disabled={!value} onClick={() => void copy()}>
      <Icon name={copied ? "check" : link ? "link" : "copy"} size={15} />
      {copied ? t("copied") : label}
    </Button>
  );
}

export function FieldTypeFilter({ types, value, onChange }: {
  types: readonly string[];
  value: string;
  onChange: (type: string) => void;
}) {
  const { t } = useTranslation("warehouse");
  return (
    <Select
      className="warehouse-type-filter"
      aria-label={t("detail.filterType")}
      value={value}
      onValueChange={(next) => onChange(next ?? "")}
      items={[{ value: "", label: t("detail.allTypes") }, ...types.map(type => ({ value: type, label: type }))]}
      size="sm"
    />
  );
}

function fieldPermalink(asset: AssetTableItem, field: AssetTableField) {
  const assetId = positiveCatalogId(asset.assetId);
  const fieldId = positiveCatalogId(field.fieldId);
  if (!assetId || !fieldId || positiveCatalogId(field.assetId) !== assetId) return null;
  const path = warehouseReferencePath(asset.name, assetId, fieldId);
  return path ? new URL(path, window.location.origin).href : null;
}

export function FieldInspector({ asset, field, close }: {
  asset: AssetTableItem;
  field: AssetTableField;
  close: () => void;
}) {
  const { t } = useTranslation("warehouse");
  const url = fieldPermalink(asset, field);
  return (
    <Dialog open title={t("detail.fieldDetails")} className="warehouse-inspector" size="md"
      titleAdornment={<Icon name="columns" size={18} />}
      titleAction={<IconButton type="button" variant="tertiary" size="sm" aria-label={t("detail.close")}
        icon={<Icon name="close" size={16} />} onClick={close} />}
      onOpenChange={open => { if (!open) close(); }}>
      <div className="warehouse-inspector-name">
        <strong className="mono">{field.name}</strong>
        <span>{field.cn || t("notSpecified")}</span>
      </div>
      <dl>
        <dt>{t("storageTable")}</dt>
        <dd className="mono">{getQualifiedAssetTableName(asset.name, asset.schema)}</dd>
        <dt>{t("fieldType")}</dt>
        <dd className="mono">{field.type || t("unknown")}</dd>
        <dt>{t("detail.constraints")}</dt>
        <dd>{[field.pk && t("primaryKeyTag"), field.part && t("partition"),
          field.nullable ? t("nullable") : t("notNullable")].filter(Boolean).join(" / ")}</dd>
        <dt>{t("enumDescription")}</dt>
        <dd>{field.enum || t("notSpecified")}</dd>
      </dl>
      <div className="warehouse-inspector-actions">
        <CopyValueButton label={t("detail.copyName")} value={field.name} />
        {url && <CopyValueButton label={t("detail.copyLink")} value={url} link />}
      </div>
    </Dialog>
  );
}
