import { useState } from "react";
import { useTranslation } from "react-i18next";
import { ShieldCheck } from "@phosphor-icons/react";

import { API_MODE } from "../../config/apiMode.ts";
import type { RagSearchDiagnostics } from "../../api/ragSearchConfig.ts";
import { AiReadiness } from "./AiReadiness.tsx";
import { IndicatorAuthorizationPanel, type IndicatorSummary } from "./IndicatorAuthorizationPanel.tsx";
import { AiLlmDailyQuotaPanel } from "./AiLlmDailyQuotaPanel.tsx";
import { RagSearchConfigPanel } from "./RagSearchConfigPanel.tsx";
import "./aiManagement.css";

export function AiManagementPage({ canEdit }: { canEdit: boolean }) {
  const { t } = useTranslation("common");

  const [catalog, setCatalog] = useState<RagSearchDiagnostics>();
  const [indicators, setIndicators] = useState<IndicatorSummary>();
  const [modelRevision, setModelRevision] = useState(0);

  return (
    <div className="system-page ai-management-page">
      <div className="page-head">
        <div>
          <div className="page-title">{t("aiManagement.title")}</div>
          <div className="page-sub">{t("aiManagement.description")}</div>
        </div>
      </div>
      {!canEdit && (
        <div className="rag-config-message ai-readonly" role="status">
          <ShieldCheck size={17} aria-hidden />{t("aiManagement.readOnly")}
        </div>
      )}
      <div className="ai-settings-grid">
        {API_MODE === "remote" && <AiReadiness catalog={catalog} indicators={indicators} />}
        <RagSearchConfigPanel canEdit={canEdit} onDiagnostic={setCatalog} modelRevision={modelRevision} />
        <AiLlmDailyQuotaPanel canEdit={canEdit} onSaved={() => setModelRevision(value => value + 1)} />
        {API_MODE === "remote" && <IndicatorAuthorizationPanel canEdit={canEdit} onDiagnostic={setIndicators} />}
      </div>
    </div>
  );
}
