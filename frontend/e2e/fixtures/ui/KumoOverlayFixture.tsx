import { useState } from "react";
import {
  Banner,
  Button,
  ConfirmDialog,
  ConfirmDialogHost,
  Dialog,
  DropdownMenu,
  EmptyState,
  ErrorState,
  FormModal,
  LoadingState,
  Popover,
  Surface,
  ToastHost,
  Tooltip,
  confirmAction,
  toast,
} from "../../../src/ui/index.ts";
import "./kumo-overlays.css";

export default function KumoOverlayFixture() {
  const [hostMounted, setHostMounted] = useState(true);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [nestedOpen, setNestedOpen] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [formBusy, setFormBusy] = useState(false);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [confirmResult, setConfirmResult] = useState("尚未确认");
  const [serviceConfirmResult, setServiceConfirmResult] = useState("pending");
  const [activeRoute, setActiveRoute] = useState<"assets" | "mapping">("assets");

  const waitForOperation = () => new Promise<void>((resolve) => {
    if (new URLSearchParams(window.location.search).has("controlled")) {
      window.addEventListener("dap-fixture-complete", () => resolve(), { once: true });
    } else {
      window.setTimeout(resolve, 900);
    }
  });

  const submitForm = () => {
    setFormBusy(true);
    void waitForOperation().then(() => {
      setFormBusy(false);
      setFormOpen(false);
    });
  };

  const confirmDelete = () => {
    setConfirmBusy(true);
    return waitForOperation().then(() => {
      setConfirmBusy(false);
      setConfirmOpen(false);
      setConfirmResult("确认已完成");
    });
  };

  return (
    <ToastHost>
      <main className="kumo-overlays-fixture" data-testid="kumo-overlays-fixture">
        <header className="kumo-overlays-header">
          <p>Issue #355 · Phase 2 shared overlay/feedback contract</p>
          <h1>Kumo Overlay Adapter Fixture</h1>
          <p>仅验证 DAP adapter 与浏览器行为；不迁移业务页面。</p>
        </header>

        <section className="kumo-overlays-section" aria-labelledby="overlay-actions-heading">
          <h2 id="overlay-actions-heading">共享交互</h2>
          <div className="kumo-overlays-actions">
            <Button data-testid="open-dialog" onClick={() => setDialogOpen(true)}>打开 DAP Dialog</Button>
            <Button data-testid="open-confirm" variant="danger" onClick={() => setConfirmOpen(true)}>打开关键字确认</Button>
            <Button data-testid="open-form-modal" variant="secondary" onClick={() => setFormOpen(true)}>打开 FormModal</Button>
            <Button data-testid="show-toast" variant="tertiary" onClick={() => toast.success("字段映射保存成功", { duration: 0 })}>显示 Toast</Button>
            <Button data-testid="show-toast-timeout" variant="tertiary" onClick={() => toast.info("短时通知已到达", { duration: 250 })}>显示短时 Toast</Button>
            <Button
              data-testid="show-toast-queue"
              variant="tertiary"
              onClick={() => {
                toast.success("队列消息一", { duration: 0 });
                toast.error("队列消息二", { duration: 0 });
              }}
            >
              显示 Toast 队列
            </Button>
            <Button
              data-testid="show-toast-duplicate"
              variant="tertiary"
              onClick={() => {
                toast.warning("重复的诊断提醒", { duration: 0 });
                toast.warning("重复的诊断提醒", { duration: 0 });
              }}
            >
              重复提示
            </Button>
            <Button
              data-testid="change-fixture-route"
              variant="tertiary"
              onClick={() => setActiveRoute((current) => current === "assets" ? "mapping" : "assets")}
            >
              切换模拟路由
            </Button>
            <Button
              data-testid="open-service-confirm"
              variant="secondary"
              onClick={() => {
                void confirmAction({
                  title: "Promise-based confirmation",
                  content: "服务确认结果应返回 Promise<boolean>。",
                  confirmText: "执行确认",
                  onConfirm: waitForOperation,
                }).then((result) => setServiceConfirmResult(String(result)));
              }}
            >
              打开 Promise 确认
            </Button>
          </div>
          {activeRoute === "assets" ? (
            <p key="assets" data-testid="fixture-route-content">当前模拟模块：数据资产</p>
          ) : (
            <p key="mapping" data-testid="fixture-route-content">当前模拟模块：字段映射</p>
          )}
          <p data-testid="confirm-result">{confirmResult}</p>
          <p data-testid="service-confirm-result">{serviceConfirmResult}</p>
        </section>

        <section className="kumo-overlays-section" aria-labelledby="floating-overlays-heading">
          <h2 id="floating-overlays-heading">Tooltip / Popover / Dropdown</h2>
          <div className="kumo-overlays-actions">
            <Tooltip trigger={<Button data-testid="tooltip-trigger" variant="secondary">提示</Button>} content="Tooltip 可访问描述" delay={0} />
            <Popover>
              <Popover.Trigger render={<Button data-testid="popover-trigger" variant="secondary" />}>打开 Popover</Popover.Trigger>
              <Popover.Content data-testid="popover-content" side="bottom" align="start">
                <Popover.Title>资产字段说明</Popover.Title>
                <Popover.Description>schema.table_name · 中文说明</Popover.Description>
              </Popover.Content>
            </Popover>
            <DropdownMenu>
              <DropdownMenu.Trigger render={<Button data-testid="dropdown-trigger" variant="secondary" />}>打开菜单</DropdownMenu.Trigger>
              <DropdownMenu.Content align="end" className="dap-ui-dropdown-content">
                <DropdownMenu.Item data-testid="dropdown-item">查看字段映射</DropdownMenu.Item>
                <DropdownMenu.Item variant="danger">删除（危险操作）</DropdownMenu.Item>
              </DropdownMenu.Content>
            </DropdownMenu>
          </div>
        </section>

        <section className="kumo-overlays-section" aria-labelledby="states-heading">
          <h2 id="states-heading">状态组件</h2>
          <div className="kumo-overlays-state-grid">
            <Surface><LoadingState title="正在加载资产" desc="请稍候。" /></Surface>
            <Surface><EmptyState title="没有匹配的数据资产" desc="调整筛选条件后重试。" actionText="清除筛选" onAction={() => toast.info("筛选条件已清除")} /></Surface>
            <Surface><ErrorState title="读取数据失败" desc="网络连接中断。" onRetry={() => toast.warning("正在重试")} /></Surface>
          </div>
          <Banner title="同步任务待复核" description="上游连接信息需要管理员确认。" tone="warning" />
        </section>

        <Dialog
          open={dialogOpen}
          onOpenChange={setDialogOpen}
          title="DAP Dialog"
          description="WebKit Tab 边界、Portal 与 aria-hidden 兼容性探针。"
          closeOnOutsideClick={false}
          size="md"
        >
          <div className="kumo-overlays-dialog-body">
            <p>焦点应该留在 Dialog 中；此 Portal 与其他 DAP adapter 共用 overlay root。</p>
            <Tooltip trigger={<Button data-testid="dialog-tooltip-trigger" variant="tertiary">Dialog 内 Tooltip</Button>} content="Tooltip 在 Dialog 的 portal 内" delay={0} />
            <Button data-testid="dialog-toast" variant="secondary" onClick={() => toast.info("Dialog 内的通知", { duration: 0 })}>Dialog 内触发 Toast</Button>
            <Button data-testid="dialog-first" variant="secondary">第一个焦点项</Button>
            <Button data-testid="dialog-last" variant="secondary">最后一个焦点项</Button>
            <Button data-testid="open-nested-dialog" onClick={() => setNestedOpen(true)}>嵌套 Dialog</Button>
            <Dialog open={nestedOpen} onOpenChange={setNestedOpen} title="嵌套 Dialog">
              <Button data-testid="close-nested-dialog" onClick={() => setNestedOpen(false)}>关闭嵌套 Dialog</Button>
            </Dialog>
            <Button data-testid="close-dialog" onClick={() => setDialogOpen(false)}>关闭 Dialog</Button>
          </div>
        </Dialog>

        <ConfirmDialog
          open={confirmOpen}
          title="确认删除字段映射？"
          content="此操作无法撤销。"
          details={["资产：会员增长指标汇总表", "字段：schema.table_name"]}
          confirmKeyword="schema.table_name"
          confirmKeywordLabel="输入字段名以继续"
          confirmText="确认删除"
          busy={confirmBusy}
          onConfirm={confirmDelete}
          onCancel={() => setConfirmOpen(false)}
        />

        <button hidden data-testid="unmount-confirm-host" onClick={() => setHostMounted(false)} />
        {hostMounted && <ConfirmDialogHost />}

        <FormModal
          open={formOpen}
          title="编辑资产字段"
          subtitle="schema.table_name · 只读预览"
          icon={<span>✎</span>}
          busy={formBusy}
          onClose={() => setFormOpen(false)}
          onSubmit={submitForm}
        >
          <label className="kumo-overlays-form-field">
            字段名称
            <input aria-label="字段名称" defaultValue="table_name" />
          </label>
        </FormModal>
      </main>
    </ToastHost>
  );
}
