import { useState } from "react";
import { useTranslation } from "react-i18next";
import { GithubLogo, Monitor } from "@phosphor-icons/react";

import type { BrandingConfig } from "../../api/branding.ts";
import { APP_RELEASE_METADATA } from "../../config/releaseMetadata.ts";
import { normalizeLanguage, type SupportedLanguage } from "../../i18n/locale.ts";
import { Button } from "../../ui/index.ts";
import { BrandLogo } from "../BrandLogo.tsx";
import { Icon } from "../ui.tsx";

export function BrandingPreview({ config }: { config: BrandingConfig }) {
  const { t, i18n } = useTranslation("common");
  const [language, setLanguage] = useState<SupportedLanguage | null>(null);
  const locale = language ?? normalizeLanguage(i18n.language);
  const { site, hero, login } = config;
  const name = site.display_name[locale];

  return (
    <section className="admin-brand-preview" aria-label={t("branding.preview")}>
      <div className="admin-preview-toolbar">
        <strong><Monitor size={17} aria-hidden />{t("branding.preview")}</strong>
        <div>
          {(["zh-CN", "en-US"] as const).map((value) => (
            <Button key={value} variant="tertiary" type="button" size="sm"
              aria-pressed={locale === value} onClick={() => setLanguage(value)}>
              {t(value === "zh-CN" ? "branding.chinese" : "branding.english")}
            </Button>
          ))}
        </div>
      </div>
      <div className="admin-brand-sample" data-color={site.default_accent} lang={locale} translate="no">
        <div className="admin-browser-tab">
          <BrandLogo src={site.favicon_url} alt="" />{site.title[locale]}
        </div>
        <div className="admin-brand-bar">
          <BrandLogo src={site.logo_url} alt="" />
          <b>{name}</b>
          <span>{t("systemManagement.login", { lng: locale })}</span>
        </div>
        {site.announcement[locale] && <div className="admin-announcement">{site.announcement[locale]}</div>}
        <div className="admin-brand-hero">
          <BrandLogo src={site.logo_url} alt="" />
          <strong>{hero.title[locale]}</strong>
          {hero.subtitle[locale] && <span>{hero.subtitle[locale]}</span>}
          <div><Icon name="search" size={15} />{hero.search_placeholder[locale]}</div>
        </div>
        <div className="admin-brand-footer">
          {name} {APP_RELEASE_METADATA.version}
          {site.show_footer_external_links && <GithubLogo size={14} aria-hidden />}
        </div>
        <div className="admin-brand-login">
          <BrandLogo src={site.logo_url} alt="" />
          <strong>{t("systemManagement.login", { lng: locale })}</strong>
          <span>{login.hint[locale]}</span>
        </div>
      </div>
    </section>
  );
}
