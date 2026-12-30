import { ArrowUpRight, CaretRight, ClipboardText } from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";
import { getTodos } from "../../api/governanceTodos.ts";
import { useTodoResource } from "../../hooks/useTodoResource.ts";
import { Button } from "../../ui/index.ts";

const load = (signal: AbortSignal) => getTodos({ view: "mine", sort: "updatedAt", order: "desc", page: 1, pageSize: 3 }, signal);

export default function AssignedTasks({ open }: { open: (id?: string) => void }) {
  const { t } = useTranslation("navigation");
  const { t: todo } = useTranslation("governanceTodos");
  const { data, error, loading, reload } = useTodoResource(load);
  return <section className="library library-home" aria-label={t("library.mine")}>
    <div className="library-tabs">
      <h3>{t("library.mine")}{data && <small>{data.total}</small>}</h3>
      <Button type="button" variant="tertiary" size="sm" onClick={() => open()}>
        {t("library.all")}<ArrowUpRight size={15} />
      </Button>
    </div>
    {loading && <p role="status">{t("library.loading")}</p>}
    {error && <p>{t("library.tasksError")} <Button variant="tertiary" size="sm" onClick={reload}>{t("library.retry")}</Button></p>}
    {data && !data.items.length && <p>{t("library.emptyTasks")}</p>}
    {data?.items.map(item => (
      <div className="library-row" key={item.id}>
        <button type="button" onClick={() => open(item.id)}>
          <span className="library-icon"><ClipboardText size={18} /></span>
          <span><strong>{item.title}</strong>
            <span className="library-status" data-overdue={item.overdue}>{todo(`status.${item.status}`)}{item.dueDate && ` · ${item.dueDate}`}</span>
          </span>
          <CaretRight size={14} />
        </button>
      </div>
    ))}
  </section>;
}
