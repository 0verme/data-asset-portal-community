# DAP 官网

官网直接托管此目录。中文文案位于 `locales/zh-CN.json`，页面结构位于 `page.template.html`。从仓库根目录运行：

```sh
node website/build.mjs
node website/build.mjs --check
node --test website/scripts/readiness.test.mjs
```

提交生成的 `index.html`。稳定发行标签沿用 Release 工作流同步的 `frontend/package.json` 和 `{releaseTag}`。演示实例的版本取自采样记录。

## 更新资产就绪度

```sh
node website/scripts/refresh-readiness.mjs && node website/build.mjs
```

脚本通过匿名 GET 读取 [统一统计](https://data.overme.cn/api/portal/readiness)、[前端构建](https://data.overme.cn/build-info.json) 和 [后端构建](https://data.overme.cn/api/version)，验证后原子替换 [公开快照](evidence/readiness.json)。更新失败时命令以非零退出，页面继续显示标有采样时间的最近有效快照。构建和页面浏览均使用已提交的文件。

接口提供模块标识、状态、定义、分子、分母、排除的停用记录数、百分比和源端更新时间。`sampledAt` 表示采集时刻；本次接口的 `updatedAt` 为空。分母范围取自 [统计实现](../backend/app/services/portal_service.py)，侧栏契约见 [产品端模块定义](../frontend/src/components/sidebar/common/moduleReadiness.ts)。血缘一项表示激活快照对数仓表的覆盖。系统管理不适用，字段释义完整率目前没有独立指标。统计契约、模块或演示版本变化后，复核这些说明和快照。

## 案例与录制来源

- 销售额和包裹状态截图于 2026-12-02 在公开演示 v0.2.8（前后端 `eef31ab`）取证。销售额图展示展开抽屉内的公式，包裹图保留源字段、目标字段与转换规则各列。按名称搜索「销售额」与「履约包裹」，检查 ORD00001 的来源字段和 PACKAGE_INFO 的映射行，核对技术名、中文名和页面焦点后再更新书签与截图。源数据变化时可保留搜索入口并更新操作指引。
- [AI 回答摘录](evidence/ask-field.json) 与 `assets/media/ask-field.webp` 对应北京时间 2026-12-02 01:24 的同一次公开问答。录制时页脚为 v0.2.7，精确构建未知。回答原文中的「订单总额」沿用当时的目录注释。
- 两段历史操作录屏与原始 JPG 来自 [录屏素材提交](https://github.com/0verme/data-asset-portal-community/commit/17501e84ff4339ad2ae464d5506c6fedd8fca7b7)。该提交标识素材来源，录屏中运行的产品构建未记录。首屏 WebP 海报由原 JPG 缩放生成。原分享图 URL 继续可用。
