# 包前缀远程清理（默认名单 + 管理员配置）

日期：2026-11-02  
状态：已定稿

## 定稿选项

| # | 议题 | 定稿 |
|---|------|------|
| 1 | 名单含义 | **A** 包路径前缀（`ext`、`com/example`） |
| 2 | 清什么 | **A** 在 `src`/`src_gen`/`codebase`/`db/sql3` 下对匹配前缀**整目录删除**；须防误删 |
| 3 | 何时用 | **C** 任务结束自动清 + 管理员手动清 |
| 4 | 手动选机 | **B** 所有在线建模机（忙碌中跳过，见下） |
| 5 | 默认名单 | **A** 出厂 `ext`、`com/example`，可改可删可清空 |
| 6 | UI 入口 | **C** 挂在「建模机」页（管理员可见） |

## 安全约束（防误删）

1. **仅四棵子树**：删除目标只能是  
   `{WT_HOME}/{src|src_gen|codebase|db/sql3}/{prefix}`  
   不得触碰 `WT_HOME` 根、其它目录、配置文件。
2. **前缀校验**（保存与执行前均校验）：
   - 归一化：`\`→`/`、去首尾 `/`、`.`→`/`（允许录入 `com.example`）
   - 拒绝：空、`.`、`..`、绝对路径、含 `..` 段、空段、非法字符（仅 `[A-Za-z_][A-Za-z0-9_]*` 段）
   - 单条最长 200；名单最多 50 条
3. **幂等**：目录不存在则跳过，不算失败。
4. **手动清理跳过忙碌节点**（`busy` / 持有 `current_job`）：避免任务执行中删包；结果里标明 skipped。
5. **与「本次类文件」清理分离**：类文件仍走 `remove_file_cmds`；包前缀走 `remove_dir_cmds`，互不替代。

## 配置存储

`site_settings` 键：

- `cleanup_package_prefixes`：JSON 数组字符串，如 `["ext","com/example"]`
- 迁移 / `ensure_defaults`：键不存在时写入默认；**已有键不覆盖**（含空数组）

## 自动清理（任务结束）

在现有「本次类文件」清理之后，再清站点名单包目录：

- SSH：Hub 读配置，传入 `modeling_config["cleanup_prefixes"]`
- Agent：`job.assign.options.cleanup_prefixes` 下发；Agent 无配置时不额外清包目录

失败策略与类文件清理一致：记 warning / `cleanup_warning` 追加，不改任务终态。

## 手动清理（管理员）

- `GET /api/v1/system/cleanup-prefixes`：读名单（admin）
- `PUT /api/v1/system/cleanup-prefixes`：写名单（admin，体 `{prefixes: string[]}`）
- `POST /api/v1/workers/cleanup-packages`：对所有**在线且空闲**节点执行包前缀清理（admin）
  - SSH：Hub 直连执行
  - Agent：下发 `cleanup.assign`（带 HMAC），等 `cleanup.result`（超时如 120s）
  - 返回 `{ok, results: [{worker_id, label, status: ok|error|skipped, error?}]}`

## Agent 协议增量

- Hub→Agent：`cleanup.assign`（`prefixes`, `sig`, `expires_at`, `request_id`）
- Agent→Hub：`cleanup.result`（`request_id`, `ok`, `error?`）
- Agent 忙碌（`current_job`）时拒绝并回报 skipped/error

## UI（建模机页）

管理员卡片「远程包清理」：

- 多行/标签编辑前缀列表；保存
- 「立即清理」按钮：确认对话框说明将删除四棵子树下匹配目录、跳过忙碌机 → 调用 POST → toast 汇总

## 非目标

- 不清 `wtCustom` / 整个 `codebase` 根
- 不做按文件通配的精细删除（整目录）
- 非管理员不可见配置与按钮
