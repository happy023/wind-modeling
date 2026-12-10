# 包前缀清理实现计划

规格：`docs/superpowers/specs/2026-11-02-package-cleanup-design.md`

- [x] `core/package_prefixes.py`：校验 / 归一化 / 展开四棵子树相对路径
- [x] `steps.cleanup_package_dirs` + Linux 目录删除加引号
- [x] site_settings 键与默认；GET/PUT API（schema v9）
- [x] 任务派发透传 prefixes；runner 自动清
- [x] POST workers/cleanup-packages（SSH + Agent 协议）
- [x] 建模机页 UI
- [x] 测试
