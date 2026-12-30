import { useTranslation } from "react-i18next";
import { ShieldCheck } from "@phosphor-icons/react";

import { AiLlmDailyQuotaPanel } from "./AiLlmDailyQuotaPanel.tsx";
import { RagSearchConfigPanel } from "./RagSearchConfigPanel.tsx";
import "./aiManagement.css";

export function AiManagementPage({ canEdit }: { canEdit: boolean }) {
  const { t } = useTranslation("common");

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
        <RagSearchConfigPanel canEdit={canEdit} />
        <AiLlmDailyQuotaPanel canEdit={canEdit} />
      </div>
    </div>
  );
}
