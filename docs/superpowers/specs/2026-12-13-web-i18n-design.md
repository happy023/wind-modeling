# Web 多语言（中/英）设计

日期：2026-12-13

## 背景

用户中心已具备 `wm.locale`（`zh` \| `en`，默认 `zh`）、设置页语言下拉与最小文案表（[`prefs.js`](../../../src/wind_modeling/static/js/prefs.js)）。主应用其余页面与壳层仍为硬编码中文。

## 目标与范围

- **目标**：主应用 SPA（`index.html` + 全部 `static/js` 页面与壳层）支持中文 / 英文；默认中文；缺键回退中文。
- **入口**：「设置 → 语言」+ 顶栏 `中 | EN`；切换后 `location.reload()`。
- **不做**：`landing.html` / `guide.html`；后端按语言返回错误文案；无刷新热切换。
- **API**：服务端 `detail` 原样展示；仅翻译前端自写的静态文案（含 `api.js` 内网络失败等兜底句）。

## 方案

- 继续单模块字典：`STRINGS.zh` / `STRINGS.en` + `t(key, vars?)`。
- `t` 支持 `{name}` 插值；缺键：`en` → `zh` → key。
- HTML 壳层：侧栏/页脚等静态节点加 `data-i18n`，启动与 `wm-prefs` 时 `applyNavI18n`。
- 页面 JS：渲染时读 `t(...)`；状态徽标、步骤条、相对时间等共享文案集中在 `ui.js` / `prefs.js`。
- 文档标题、`document.documentElement.lang` 随 locale 更新。

## 确认记录

用户确认按推荐实现：`1a 2a 3a 4a`（SPA 全量、API 错误不翻、仅设置入口、reload）。
