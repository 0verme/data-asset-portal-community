import { useEffect, useState } from "react";
import { flushSync } from "react-dom";
import { useTranslation } from "react-i18next";
import { getBusinessEvidence, type AiAskCandidate } from "../api/aiAsk.ts";
import { Button, ErrorState, LoadingState, Surface } from "../ui/index.ts";

export function BusinessEvidencePage({ reference }: { reference: string }) {
  const { t } = useTranslation("common");
  const [item, setItem] = useState<AiAskCandidate | null | undefined>();
  useEffect(() => {
    let pending: AbortController | undefined;
    function discard() {
      pending?.abort();
      setItem(undefined);
    }
    function refresh() {
      discard();
      const controller = new AbortController();
      pending = controller;
      void getBusinessEvidence(reference, controller.signal).then(
        (candidate) => { if (!controller.signal.aborted) setItem(candidate); },
        () => { if (!controller.signal.aborted) setItem(null); },
      );
    }
    function onPageHide() {
      flushSync(discard);
    }
    function restore(event: PageTransitionEvent) {
      if (event.persisted) refresh();
    }
    refresh();
    window.addEventListener("pagehide", onPageHide);
    window.addEventListener("pageshow", restore);
    return () => {
      pending?.abort();
      window.removeEventListener("pagehide", onPageHide);
      window.removeEventListener("pageshow", restore);
    };
  }, [reference]);

  return (
    <Surface render={<section />} className="sp-ai-group sp-business-evidence" aria-label={t("aiAsk.evidence.title")}>
      <header className="sp-ai-answer-head">
        <h2>{t("aiAsk.evidence.title")}</h2>
        <Button variant="secondary" type="button" onClick={() => window.location.assign("/")}>
          {t("aiAsk.evidence.home")}
        </Button>
      </header>
      {item === undefined && <LoadingState title={t("aiAsk.evidence.checking")} desc={t("aiAsk.evidence.scope")} />}
      {item === null && <ErrorState title={t("aiAsk.evidence.unavailable")} desc={t("aiAsk.evidence.retry")} />}
      {item && (
        <div className="sp-ai-answer-content">
          <span className="sp-ai-candidate-type">{t(`aiAsk.citations.types.${item.assetType}`)}</span>
          <h1 className="page-title">{item.displayName}</h1>
          <code className="sp-ai-candidate-name">{item.name}</code>
          {item.description && <p>{item.description}</p>}
          <p className="sp-ai-answer-note">{t("aiAsk.evidence.scope")}</p>
        </div>
      )}
    </Surface>
  );
}
