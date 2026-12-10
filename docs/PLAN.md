# 实施计划与交付状态

> 设计依据见 [`DESIGN.md`](DESIGN.md)，工程红线见 [`ARCHITECTURE.md`](ARCHITECTURE.md)，
> 部署运维见 [`DEPLOY.md`](DEPLOY.md)。

## 1. 里程碑总览

| 阶段 | 目标 | 状态 | 交付物 |
|---|---|---|---|
| **P0 地基** | 包骨架、配置、ID、日志去全局 hack、数据目录收敛、测试基线 | ✅ 完成 | `core/`、`settings.py`、`log_sink`、pytest 基线 |
| **P1 持久化** | 领域模型、ORM、迁移、仓储、建模机清单同步 | ✅ 完成 | `db/`、`services/`（job/worker）、`servers.py` 增强 |
| **P2 调度与执行** | 排队、并行、巡检、失联转移；SSH 直连执行 | ✅ 完成 | `scheduler/`、`execution/`（runner/logbus/ssh_backend） |
| **P3 API + SPA** | `/api/v1` 全量接口、旧接口兼容层、5 页前端 | ✅ 完成 | `api_app/`、`static/`、`cli.py` |
| **P4 Agent 接入** | 协议、网关、Agent 运行时、配对、脚本、UI 接入面板 | ✅ 完成 | `execution/protocol.py`、`worker_agent/`、`worker/` |
| **P5 加固** | 产物 TTL 清理、文档、后期安全规划 | ✅ 完成 | `services/retention.py`、`README`、`docs/` |

合计新增约 **46 个 Python 模块 / 118 个测试用例**，前端资源 103KB（无构建步骤）。

---

## 2. 各阶段验收标准与结果

### P0 地基

| 验收标准 | 结果 |
|---|---|
| 既有 `wind_modeling.api` 与独立脚本行为不变 | ✅ `log()` 签名不变，stderr 输出不变（`test_log_sink`） |
| 领域内核可脱离框架单测 | ✅ `core/` 零 IO 依赖 |
| 数据目录收敛到 `data/`（旧 `../model`、`../dist` 不再写入） | ✅ `Settings.ensure_dirs()` |

### P1 持久化

| 验收标准 | 结果 |
|---|---|
| 建模机清单同步幂等（重复同步不产生重复节点、不影响在跑任务） | ✅ `test_sync_managed_servers_is_idempotent` |
| 抢占与状态迁移原子、跨库一致 | ✅ `test_attach_job_is_atomic`、`test_transition_is_guarded_by_expected_status` |
| 日志序号按任务单调、可增量补发 | ✅ `test_log_seq_is_monotonic_per_job` |
| 版本能力可从 `wt_home` 推断 | ✅ `test_wc_versions_inferred_from_wt_home` |
| 重启后残留任务不悬空 | ✅ `test_recover_on_startup_marks_lost` |

### P2 调度与执行

| 验收标准 | 结果 |
|---|---|
| 同节点串行、跨节点并行 | ✅ `test_single_worker_runs_one_job_and_queues_the_rest`、`test_two_workers_run_in_parallel` |
| 版本路由：11.0 任务不派给 12.0 节点 | ✅ `test_version_routing_only_matches_capable_worker` |
| 失联转移；默认不限重试（`job_max_attempts=0`），显式设置上限时耗尽后判失败 | ✅ `test_lost_worker_requeues_job`、`test_retries_are_unlimited_by_default`、`test_lost_worker_gives_up_after_max_attempts` |
| 超时、取消转达、草稿不派发 | ✅ `test_running_timeout_fails_job_and_frees_worker` 等 12 例 |
| 日志并发隔离、幽灵任务不连累他人 | ✅ `test_log_sink_is_context_local_across_threads`、`test_logbus_isolates_ghost_job_logs` |
| 单步失败/异常/取消不拖垮调度器 | ✅ `test_runner_stops_at_failing_step` 等 9 例 |

### P3 API + SPA

| 验收标准 | 结果 |
|---|---|
| 上传 → 排队 → 派发 → 日志 → 下载 全链路 | ✅ `test_api.py` 21 例（含 ZIP 内容校验） |
| 日志先落库、WS 按 `since_seq` 补发 | ✅ `test_websocket_backlog_on_reconnect` |
| 响应中不出现任何密码 | ✅ `test_system_info_has_no_secret`、`test_workers_and_versions` |
| 非法输入被拒绝且给出可读原因 | ✅ 非 Java → `upload_rejected`；无 `package` → `no_model_classes` |
| 旧接口 `/create_task`、`/upload`、`/ws`、`/download` 可用 | ✅ 4 例 |
| 真实进程冒烟（HTTP + 静态资源） | ✅ 已验证（见 §4） |

### P4 Agent 接入

| 验收标准 | 结果 |
|---|---|
| 注册码一次性、可限版本/次数/过期/吊销 | ✅ `test_create_pairing_code`、`test_pairing_code_is_single_use` |
| 密钥重连不再下发密钥 | ✅ `test_agent_reconnects_with_worker_key` |
| 完整往返：派发 → 拉文件 → 日志 → 回传结果 → 下载 | ✅ `test_job_round_trip_through_agent` |
| 版本不匹配时任务留队列 | ✅ `test_version_mismatch_keeps_job_queued` |
| 取消能转达到 Agent 并落为已取消 | ✅ `test_cancel_is_forwarded_to_agent` |
| 掉线记录 `lost` 并收敛（不永久挂起） | ✅ `test_disconnect_mid_job_requeues` |
| 串台防护：不能报他人任务日志 | ✅ `test_agent_cannot_touch_foreign_job` |
| 任务签名防篡改/防过期 | ✅ `test_job_signature_rejects_tampering` |

### P5 加固

| 验收标准 | 结果 |
|---|---|
| 过期产物自动清理（目录 + 数据库记录） | ✅ `test_retention.py` 5 例 |
| 排队/执行中任务不被清理 | ✅ `test_running_and_queued_jobs_are_kept` |
| 部署、换库、备份、容量、故障排查成文 | ✅ `docs/DEPLOY.md` |

---

## 3. 测试分布

| 文件 | 用例 | 覆盖对象 |
|---|---|---|
| `test_core.py` | 10 | ULID、版本匹配、状态机、日志级别 |
| `test_settings.py` | 5 | 派生路径、环境变量、root_path、无泄漏 |
| `test_servers.py` | 2 | 建模机清单加载、版本推断 |
| `test_log_sink.py` | 5 | sink 注入、并发隔离、stderr 兼容 |
| `test_db.py` | 17 | 迁移幂等、同步幂等、抢占原子、序号、注册码、恢复 |
| `test_scheduler.py` | 12 | 串行/并行、版本路由、取消、超时、失联转移、重试上限 |
| `test_execution.py` | 9 | 日志总线（落库/补发/分发/隔离）、四步执行器（成功/失败/异常/取消） |
| `test_class_parser.py` | 6 | 类名解析与非法文件跳过 |
| `test_api.py` | 21 | HTTP 契约、WS 日志与补发、旧接口兼容 |
| `test_agent.py` | 15 | 配对、密钥重连、往返、取消、掉线、签名、串台防护 |
| `test_retention.py` | 5 | 产物清理 |
| **合计** | **118** | `pytest` 约 12s |

---

## 4. 人工冒烟记录（真实进程）

| 场景 | 结果 |
|---|---|
| 静态资源与首页 | ✅ `/`、CSS、JS 模块全部 200 |
| 系统接口 | ✅ `/system/info`（v0.2.0、SQLite）、`/health`、`/stats` |
| 建模机同步 | ✅ 两台真实机器从 `wt_home` 推断出 `11.0` / `10.2`，状态 online |
| 凭据不外泄 | ✅ 响应与页面均无密码字段 |
| 无节点时排队 | ✅ 3 秒后仍 `queued`，队列位置 1 |
| 版本不匹配排队 | ✅ `9.9` / `12.0` 任务保持排队 |
| 取消 | ✅ 排队任务 → `canceled`，调度器不再派发 |
| 非法上传 | ✅ 非 Java / 无 package 分别给出 `upload_rejected` / `no_model_classes` |
| 旧接口 | ✅ `/create_task` 返回 ULID；`/upload` 转正排队；`/download` 无结果 404 |
| Agent 注册码 | ✅ 创建、配对下发密钥、一次性核销、吊销 |
| Agent 脚本下载 | ✅ 11KB，`text/x-python` |

---

## 5. 开发过程中修正的真实缺陷

记录在案，避免同类问题复发：

| 缺陷 | 根因 | 处置 |
|---|---|---|
| 并发任务日志串台 | 旧实现劫持 `sys.stdout` | 改为 `ContextVar` sink（`test_log_sink.py`） |
| 任务 id 同秒冲突 | 时间戳 id | ULID（`core/ids.py`） |
| 无 `package` 的 `.java` 被当成模型类 | 解析器回退用文件名 | 显式要求 package + 类型声明 |
| 幽灵任务日志触发外键错误并连累其他任务日志 | 建任务前就投递 warning 日志 | 先建任务再投日志；LogBus 按任务隔离失败 |
| `lost` 任务永久挂起 | 巡检不处理 `lost` | 巡检收敛：`lost` → 重排队 / 失败 |
| `make_frame(kind=...)` 参数名与 payload 冲突 | 首参名为 `kind`，协议里 blob 帧也有 `kind` | 首参改为仅位置（`/`） |
| Agent 收不到上传件 | 网关未处理 `blob.get` | 补 `blob.get` 处理并与接收方向对称发 `blob.end` |
| 任务派发时 Agent 已断开导致状态抖动 | 派发失败误报 `on_lost` 与巡检互相打架 | 派发失败直接判失败（结果未知≠失联） |
| 取消无法转达「已派发未开始」窗口 | 巡检只看 `running` | 覆盖 `dispatching` |

---

## 5.1 规范化重构（v0.2 收尾）

为消除「`src/` 根部扁平模块与包并存」的历史包袱，做了一次纯结构调整（无功能变更）：

| 变更 | 前 | 后 |
|---|---|---|
| 执行引擎 | `src/remote_modeling_*.py`、`src/modeling_read_classname.py`（9 个扁平模块） | `wind_modeling/engine/{config,platform,logs,executor,steps,pipeline,classnames}.py` |
| 前端资源 | `src/static/`（依赖仓库目录，pip 安装后失效） | `wind_modeling/static/`（随包分发） |
| Agent | `worker/wind_modeling_worker.py`（手工分发脚本） | `wind-modeling-worker` 控制台脚本（`pip install "wind-modeling[agent]"`） |
| 服务入口 | `src/modeling_server.py` + `wind_modeling/cli.py` 两个 | 仅 `wind-modeling-server` |
| 旧 HTTP 接口 | `/create_task`、`/upload`、`/ws`、`/download` | **已移除**（两个外部调用方均只 import Python 包门面，无消费方） |
| 打包 | `py-modules` 平铺模块 | 纯包（`packages.find`），无扁平模块 |

影响与验证：

- 外部调用方 `windchill-cli` 与 `shark-brain` 均只 `from wind_modeling import ...`，
  公共门面（`ModelingSession` / 四步 / `run_pipeline` / `build_session_from_config` /
  `list_modeling_servers`）保持不变，**无需改动**；
- 四步流水线由 4 个文件合并为 `engine/steps.py`，行为逐行保留（同一份实现搬移）；
- 移除 4 个旧接口用例，测试总数 118 → 114；
- 全部用例通过；`pip install` 版自带前端资源。

## 6. 后续规划

### 6.1 近期（可选增强）

| 项 | 说明 | 预估 |
|---|---|---|
| ~~登录鉴权~~ | 已做：Cookie Session + 邀请注册 + 任务隔离（见 `docs/superpowers/specs/2026-10-17-auth-invite-design.md`）；SSO/LDAP 仍可选 | — |
| 限流 / WAF | 代理层配置建议已成文；如需应用层限流可加中间件 | 0.5 天 |
| 备份任务 | 定时 `sqlite3 .backup` / PG dump | 0.5 天 |
| 通知 | 任务完成/失败推企业微信、钉钉、邮件 | 1 天 |

### 6.2 中期（工程演进）

| 项 | 说明 | 触发条件 |
|---|---|---|
| 升级到 Alembic | 表结构继续增长时替换当前显式迁移链 | 表结构变更频繁后 |
| 多副本部署 | 调度器 leader 选举，或用 PG `SKIP LOCKED` 做分布式取任务 | 需要高可用时 |
| 前端组件化 | 引入 Vite + 组件库（当前手写 CSS 已可维护） | 页面继续增加时 |
| 结果预览增强 | 语法高亮、diff、SQL 结果集展示 | 使用反馈提出后 |
| 建模记录复用 | 把成功产物沉淀为模板，支持"一键再拉" | 业务提出后 |

### 6.3 明确不做（除非业务要求）

- 长期存储 Windchill 数据库内容（只做建模编排，不碰业务数据）
- 在平台内置建模机账号体系（凭据归属用户/管理员更清晰）