# 本机离线工具包建模机 — 实现计划

规格：`docs/superpowers/specs/2026-11-02-local-toolkit-worker-design.md`

## 任务

1. **servers.py**：`ModelingServer.kind` / `toolkit_root`；`_parse_server` 分支；`to_public_dict`；example yaml
2. **WorkerKind.LOCAL** + `is_stale`；`sync_managed` 按 kind 写 `local:` / `ssh:`；`set_enabled` 含 local；`resolve_server` 允许 local
3. **LocalExecutionBackend**（`execution/local_backend.py`）+ `__init__` lazy；`context` 装配
4. **health / cleanup / mapping**：local 探活、本机前缀清理、kind_label
5. **前端** `workers.js` / `workbench.js`
6. **测试**：`test_servers`、`test_db`/`sync`、`test_local_backend`、必要时 health/mapping

## 验收

- yaml 配 `kind: local` 后启动列表出现「本机工具包」节点
- 指定该机提交任务 → 调 `modeling.ps1` → 可下载 zip
- 忙碌时同机后续任务排队；界面操作与现网一致
