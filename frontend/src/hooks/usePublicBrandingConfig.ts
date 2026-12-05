import { useCallback, useEffect, useRef, useState } from 'react';

import {
  getDefaultPublicBranding,
  getPublicBrandingConfig,
  isBrandingRemoteMode,
  type PublicBrandingConfig,
} from '../api/branding.ts';
import { normalizeLanguage, type SupportedLanguage } from '../i18n/locale.ts';

export const BRANDING_CONFIG_CHANGED_EVENT = 'dap:branding-config-changed';
const REFRESH_INTERVAL_MS = 60_000;

export interface UsePublicBrandingConfigResult {
  config: PublicBrandingConfig;
  showFooterExternalLinks: boolean;
  refresh: () => Promise<void>;
}

export function usePublicBrandingConfig(language: unknown): UsePublicBrandingConfigResult {
  const locale = normalizeLanguage(language);
  const [loaded, setLoaded] = useState<{ locale: SupportedLanguage; config: PublicBrandingConfig } | null>(null);
  const config = loaded?.locale === locale ? loaded.config : getDefaultPublicBranding(locale);
  // Keep the link policy across language changes. On first Remote load, show
  // the plain version until public branding confirms the policy.
  const [showFooterExternalLinks, setShowFooterExternalLinks] = useState(
    () => !isBrandingRemoteMode() && config.site.show_footer_external_links,
  );
  const activeRequest = useRef<AbortController | null>(null);
  const lastRefreshAt = useRef(0);

  const refresh = useCallback(async (): Promise<void> => {
    // A refresh after saving needs a fresh GET even if a previous read is pending.
    activeRequest.current?.abort();
    const controller = new AbortController();
    activeRequest.current = controller;
    try {
      const next = await getPublicBrandingConfig(locale, controller.signal);
      if (controller.signal.aborted) return;
      setLoaded({ locale, config: next });
      setShowFooterExternalLinks(next.site.show_footer_external_links);
      lastRefreshAt.current = Date.now();
    } catch (error: unknown) {
      if (controller.signal.aborted) return;
      // Preserve the last good settings. A temporary network failure is not a
      // signal that an administrator cleared a configured value.
      console.warn('Failed to refresh public site branding.', error);
    }
  }, [locale]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), REFRESH_INTERVAL_MS);
    const refreshWhenVisible = (): void => {
      if (document.visibilityState === 'visible' && Date.now() - lastRefreshAt.current >= REFRESH_INTERVAL_MS) {
        void refresh();
      }
    };
    const refreshAfterUpdate = (event: Event): void => {
      if (event instanceof CustomEvent && typeof event.detail === 'boolean') {
        setShowFooterExternalLinks(event.detail);
      }
      void refresh();
    };
    window.addEventListener(BRANDING_CONFIG_CHANGED_EVENT, refreshAfterUpdate);
    window.addEventListener('focus', refreshWhenVisible);
    return () => {
      activeRequest.current?.abort();
      window.clearInterval(timer);
      window.removeEventListener(BRANDING_CONFIG_CHANGED_EVENT, refreshAfterUpdate);
      window.removeEventListener('focus', refreshWhenVisible);
    };
  }, [refresh]);

  return { config, showFooterExternalLinks, refresh };
}
