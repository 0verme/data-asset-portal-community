import { useState } from "react";
import { Button, Dialog, DropdownMenu, Select, ToastHost, toast } from "../../../src/ui/index.ts";
import { AppearanceProvider, useAppearance } from "../../../src/appearance/AppearanceProvider.tsx";
import type { AccentPreset, ThemeMode } from "../../../src/appearance/preferences.ts";

function Controls() {
  const { preference, setThemeMode, setAccent, setEffects, setDensity, reset } = useAppearance();
  return (
    <>
      {(["system", "light", "dark"] as ThemeMode[]).map((mode) => (
        <button key={mode} onClick={() => setThemeMode(mode)}>{mode}</button>
      ))}
      {(["green", "purple", "blue", "orange"] as AccentPreset[]).map((preset) => (
        <button key={preset} onClick={() => setAccent({ kind: "preset", preset })}>{preset}</button>
      ))}
      <button onClick={() => setAccent({ kind: "custom", hex: "#ffffff" })}>custom</button>
      <button onClick={() => setAccent({ kind: "custom", hex: "#fff" })}>invalid custom</button>
      <button onClick={() => setEffects("full")}>full effects</button>
      <button onClick={() => setDensity("compact")}>compact</button>
      <button onClick={reset}>restore defaults</button>
      <output data-testid="saved-effects">{preference.effects}</output>
    </>
  );
}

// Check theme propagation through the actual product adapters. Vendor-specific
// behavior is exercised independently in the raw component tests.
function PortalControls() {
  const [open, setOpen] = useState(false);
  return (
    <ToastHost>
      <Button data-testid="open-kumo-dialog" onClick={() => setOpen(true)}>打开对话框</Button>
      <Dialog open={open} onOpenChange={setOpen} title="字段映射确认">
        <Button onClick={() => toast.success("对话框内 Toast", { duration: 0 })}>Dialog 内触发 Toast</Button>
        <Button variant="primary" data-testid="close-kumo-dialog" onClick={() => setOpen(false)}>确认并关闭</Button>
      </Dialog>
      <Select aria-label="上游系统" defaultValue="prod">
        <Select.Option value="prod">生产数仓</Select.Option>
        <Select.Option value="stage">预发布</Select.Option>
      </Select>
      <DropdownMenu>
        <DropdownMenu.Trigger render={<Button data-testid="open-kumo-menu" />}>打开菜单</DropdownMenu.Trigger>
        <DropdownMenu.Content><DropdownMenu.Item>查看字段映射</DropdownMenu.Item></DropdownMenu.Content>
      </DropdownMenu>
    </ToastHost>
  );
}

export default function AppearanceFixture() {
  const [mounted, setMounted] = useState(true);
  return (
    <>
      <button onClick={() => setMounted(!mounted)}>toggle provider</button>
      {mounted && (
        <AppearanceProvider>
          <Controls />
          <PortalControls />
        </AppearanceProvider>
      )}
    </>
  );
}
