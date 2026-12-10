# 设计方案：Windchill 拉模在线建模平台

> 本文是 v0.2 的**设计依据与决策记录**，回答「为什么这么做」。
> 部署运维见 [`DEPLOY.md`](DEPLOY.md)，工程红线见 [`ARCHITECTURE.md`](ARCHITECTURE.md)，
> 阶段计划与完成情况见 [`PLAN.md`](PLAN.md)。

---

## 0. 背景与问题

改造前的系统（`src/modeling_server.py`，375 行单文件）能跑通建模，但只解决了「一个人一次拉一个模型」：

| 现状 | 问题 | 后果 |
|---|---|---|
| 全局 `working_client_id` 串行 | 不是排队，是「后来者直接拒绝」 | 第二个用户被踢回去，没有等待位置、没有恢复 |
| 任务 id = `%Y%m%d_%H%M%S` | 同秒并发必冲突 | 并发提交互相覆盖目录 |
| 劫持 `sys.stdout` 抓日志 | 全局状态 | 多任务日志必然串台；刷新页面日志全丢 |
| 状态只在内存 + `modeling.log` | 重启即丢 | 无法监控、无法审计、无法追溯 |
| 单机配置（`remote_modeling_config.py`） | 只有一台 Windchill | 不同版本 Windchill 产出的 class 不兼容，但系统无法表达「要哪一版」 |
| 界面是 demo 级单页 | — | 缺少队列/版本/节点的全局视图 |

---

## 1. 目标与约束

**目标**

1. 用户可选择 Windchill 版本，任务只派给能产出该版本 class 的建模机
2. 支持多用户并发：单台 Windchill 串行排队，多台并行执行
3. 允许用户把自己的建模机接入平台（凭据可不出本机）
4. 任务与日志持久化，为后续监控/记录/审计打底
5. 界面产品化：信息架构清晰、过程可见、错误可读

**硬约束**

- `wind_modeling` 作为**库**被 `windchill-cli` 等外部调用，其 `ModelingSession` / `run_pipeline`
  与既有引擎模块 `wind_modeling/engine/` 的行为**不得改变**
- 建模机无需安装任何程序（直连模式），Windchill 不支持并发
- 凭据只在本机保存；平台无需访问 Windchill 数据库
- 未来要能换 PostgreSQL / MySQL，**不允许**写死方言
- 内网/离线可用：前端不依赖 CDN，不引入构建链

---

## 2. 总体架构

```
 浏览器(SPA) ─HTTP/WS─▶  Hub（中心服务）  ──SSH 拉──▶  建模机 A (WC11, 内网)
        │                     │  ▲
        │                     │  └─── WS 推 ──▶ 建模机 B (WC12, 用户自建 Agent)
        ▼                     ▼
          data/（SQLite + uploads/ + results/ + logs/）
```

### 2.1 分层与依赖方向

```
api_app  →  services  →  db.repositories  →  db.models  →  core
scheduler →  services + execution  →  core
worker_agent →  services(registry) + core
```

- `core/` 纯数据 + 规则，**零 IO**，可直接单测；
- `scheduler/` 是任务执行状态的**唯一写入方**；
- `services/` 不出现 FastAPI 类型，异常抛 `core.errors`，HTTP 状态码翻译只发生在 `api_app`；
- `execution/` 不知道队列的存在，只负责「给我一个任务，我跑完四步并上报进度」。

### 2.2 模块职责

| 模块 | 职责 | 不负责 |
|---|---|---|
| `core/` | 领域模型：Job/Worker/LogEvent/ULID/状态机/版本匹配 | 任何 IO |
| `db/` | ORM 模型、会话（WAL/事务串行）、版本化迁移、仓储 | 业务判断 |
| `execution/runner` | 四步流水线 + 步骤进度 + 步骤间取消 | 调度、传输 |
| `execution/ssh_backend` | Hub 主动 SSH，线程执行 | 同上 |
| `worker_agent/gateway` | Agent 协议：配对/心跳/派发/文件流/结果/失联 | 排队决策 |
| `scheduler/` | 排队、派发、巡检、失联转移、超时、取消转达 | 业务规则解释 |
| `services/` | 任务用例、建模机注册表、注册码、类名解析、上传落盘、产物清理 | HTTP |
| `api_app/` | 路由、请求校验、异常→状态码、WS 端点 | 业务分支 |

---

## 3. 需求逐条设计

### 3.1 需求① 建模机（Windchill 版本）选择

**能力模型**

```python
@dataclass(frozen=True)
class WorkerCapabilities:
    wc_versions: tuple[str, ...]   # ("11.0", "12.0")，用户勾选的正是它
    os: str                        # linux / windows
    wt_home: str
    concurrency: int = 1           # Windchill 不支持并发
```

**版本来源与可信度**

| 节点 | 版本能力来源 | 可信度 |
|---|---|---|
| `kind=ssh` | `modeling.servers.yaml` 的 `wc_versions`；**省略时从 `wt_home` 路径推断**（`/ptc/Windchill_10.2/Windchill` → `10.2`） | 管理员声明 |
| `kind=agent` | 注册码的 `allowed_versions` ∩ Agent 上报值；**注册码为空时才接受上报值** | 注册码授权优先 |

> 决策：不信任 Agent 自称的版本。注册码授权范围是管理员的显式授权，
> 防止任何能连上平台的 Agent 冒充 WC12 抢走 12.0 的任务。

**匹配规则**（`core.worker.version_matches`）

- 提交**必须**指定 `preferred_worker_id`；调度只派给该机，忙碌/离线/失联重试均不改派其它节点。
- 能力含 `*` → 通吃该机能力声明；
- 否则按「主要号 + 次要号」比对：`11` 匹配 `11.0`/`11.1`；`12.1` **不**匹配 `12.0`
  （Windchill 的 class 由完整版本决定，不允许"就近"匹配）。

**指定机不可用时**：任务留在队列等待该机，UI 提示等待；不改派、不静默丢弃。

### 3.2 需求② 排队 + 多机并行

**并发模型**：并发上限 = Σ 各节点 `concurrency`；Windchill 不支持并发 → 默认 1。
一台机器串行、两台机器并行，这是配置的自然结果而非特例逻辑。

**调度 tick**（默认 1s，单循环串行执行）

```
1) 巡检 reconcile
   ├ dispatching 超过 60s 未接单      → lost →（可重试）queued
   ├ running 但执行端已不在           → lost →（可重试）queued
   ├ lost 且重试次数耗尽（默认不限）  → 继续重排队    # 超过 10 次写告警日志
   ├ running 超过 job_timeout_seconds → failed
   └ 心跳超时的 Agent 节点 → offline
2) 派发 dispatch
   ├ 取空闲节点（current_job_id IS NULL + 版本匹配）
   ├ 按 (priority desc, enqueue_ms asc, id asc) 取排队队首
   ├ 原子抢占：UPDATE workers SET current_job_id=? WHERE id=? AND current_job_id IS NULL
   └ 状态迁移：queued → dispatching（同样用条件更新 + 领域状态机校验）
3) 取消转达 cancel_requested → 通知执行端
```

**关键取舍**

| 取舍 | 选择 | 理由 |
|---|---|---|
| 并发抢占用 `FOR UPDATE` 还是条件更新 | 条件更新（`WHERE current_job_id IS NULL`） | SQLite 不支持 `FOR UPDATE`；条件更新在三种库语义一致，且天然多进程安全 |
| 队列顺序键 | `priority + enqueue_ms + id` | MySQL `DATETIME` 默认秒级精度，用 epoch 毫秒整数列兜底；`id` 作最终 tie-break |
| 全局 FIFO vs 按版本分队列 | 全局 FIFO + 优先级 | 建模机数量少，单队列可预测性更好；防饿死用优先级而非分队列 |
| 等待时长估算 | 该版本历史成功任务平均耗时 × 位置 | 实现简单；样本不足时不给估算（宁缺勿误导） |

### 3.3 需求③ 用户自建 Worker：方案评估与最终设计

原始设想是「Worker 开 WebSocket ↔ web ↔ 平台 ↔ 客户」的**隧道式转发**。
方向正确（Agent 出方向连 Hub 是必须的，否则建模机要开端口、要公网 IP），但**协议不能是字节流隧道**。

**隧道方案的四个硬伤**

| 硬伤 | 后果 |
|---|---|
| 日志无结构、断线即丢 | 前端刷新/抖动就丢历史；无法按任务检索 |
| 不可取消/不可重试 | 用户点取消无能为力；执行端重启后任务状态悬空 |
| 无法失败转移 | 节点掉线时任务只能挂死 |
| 传输与业务耦合 | 换成 HTTP/隧道/其他通道要重写业务代码 |

**最终设计：统一 Worker 抽象 + 拉/推双通道**

```
一切执行节点都是 Worker，区别只在 backend：

  kind=ssh    Hub 主动 SSH（拉）  —— 建模机零安装，凭据在 Hub
  kind=agent  Agent 反向 WS（推）  —— 凭据不出用户本机，穿透 NAT
```

两者共用**同一个调度器、同一套排队规则、同一个 UI、同一套版本路由、同一份四步执行器**。

**Agent 协议（`execution/protocol.py`，结构化作业协议）**

```
Agent → Hub   hello / heartbeat / log / job.accepted / job.result / blob.begin+二进制帧 / blob.end
Hub → Agent   welcome / job.assign(带 HMAC 签名) / job.cancel / blob.get
```

为什么这样更好：

1. **日志结构化落库** → 可检索；前端按 `since_seq` 增量补发，刷新/断线不丢字；
2. **按 `job_id` 幂等** → 重连重发不产生脏任务；
3. **取消 / 超时 / 失联转移**成为协议级能力；
4. **传输层可插拔**（`blob` 换成 HTTP 签名 URL 不影响业务代码）；
5. **安全边界清晰**（见 3.4）。

**Agent 脚本只有 200 行**：因为它**不重新实现建模逻辑**，而是复用同一个库
（`wind_modeling.session` 的 prepare/upload/generate/collect），
因此 Linux/Windows 双平台、ant/sql_script 细节全部自动一致。

### 3.4 安全模型

| 面 | 措施 |
|---|---|
| 谁能接入 | 一次性注册码（可限版本/次数/有效期）→ 换发长期 `worker_key`；密钥只回传一次，之后用密钥认领；页面可随时吊销/停用节点 |
| 谁发指令 | 每个任务带 `sig = HMAC-SHA256(worker_key, "job_id\|exp")`，Agent 校验通过才执行（防注入/防重放，有效期 1h） |
| 串台 | 消息里的 `job_id` 必须等于该会话持有的任务，否则拒绝并回 error |
| 路径穿越 | 上传落盘、结果回传、文件分发三处均经 `sanitize_rel_path`（剥 `..`/盘符/隐藏文件） |
| 体积 | 单文件/单任务总量上限；Agent 回传结果有 `max_result_bytes` 截断 |
| 凭据 | SSH 明文存 `modeling.servers.yaml`（已 gitignore，仅本机）；Agent 凭据在 Agent 本机；API 响应永不包含密码（测试断言） |

> 未做：登录鉴权、限流、WAF（按规划后置，防护建议见 `DEPLOY.md` 第 7 节）。

### 3.5 需求④ 持久化与数据库兼容层

**技术选型**：SQLAlchemy 2.0 声明式 + **显式版本化迁移链**（`db/migrations.py`），不用 Alembic。

> 决策理由：表结构单一、迁移次数预期很少，Alembic 会带来一份运行期依赖 + 环境样板文件
> 却不增加能力。这里用「版本号 + 幂等步骤」，三库通用、无额外依赖、可单测。
> 将来若要换 Alembic，ORM `metadata` 可直接复用。

**表结构**

| 表 | 用途 | 关键设计 |
|---|---|---|
| `workers` | 建模机 | `source_key` 唯一（yaml 同步幂等）；`auth_key`（Agent 长期密钥）；`current_job_id` 记录占用 |
| `jobs` | 任务 | `enqueue_ms` 队列排序键；`worker_id` 关联；`attempt` 重试计数 |
| `job_files` | 上传件/生成物清单 | `(job_id, role)` 索引 |
| `job_logs` | 任务日志 | **`(job_id, seq)` 唯一** → 前端增量补发的依据 |
| `job_events` | 状态变更时间线 | 审计与排障 |
| `pairing_codes` | Agent 注册码 | 条件更新原子核销（防并发重放） |
| `schema_version` | 迁移版本 | 当前 `2` |

**可移植性红线**（写在 `ARCHITECTURE.md`，并由测试兜住）

| 禁止 | 原因 | 替代 |
|---|---|---|
| 方言原生 SQL（`INSERT OR REPLACE`、反引号、`ILIKE`） | 换库即报错 | ORM 表达式 / `lower()` |
| `SELECT ... FOR UPDATE` / `SKIP LOCKED` | SQLite 不支持 | 应用层串行状态机 + 条件更新 |
| 自增主键当业务 ID | 各库回填/语义不同 | 应用侧 ULID（有序、免发号器） |
| `rowid` / `json_extract` / `GLOB` | SQLite 私有 | `JSON` 泛型列 / `like()` |
| 隐式依赖列序 `SELECT *` | 各库行为不同 | 显式列名 |

**时间处理**：自定义 `UtcDateTime` 在绑定期/取回期统一归一 UTC aware——
解决 SQLite 读回 naive、MySQL 秒级精度两个坑。

### 3.6 需求⑤ 界面产品化

**技术选择**：无构建步骤（手写 CSS 设计系统 + ES Modules），理由：

- 内网环境不能依赖 npm/CDN；旧实现虽然内置了 Tailwind CDN 脚本，
  但运行时 JIT + 400KB 体积不可控，且难以做精细的产品化视觉；
- 旧资源（Tailwind 398KB / FontAwesome 105KB）在切换后已删除，前端资源降到 103KB。

**信息架构（5 页，Hash 路由）**

| 页面 | 关键能力 |
|---|---|
| 工作台 | 上传（拖拽/多选/目录）、WC 版本选择、队列实时概览、可用版本与节点一览 |
| 任务 | 状态/版本/关键词筛选、分页、取消/重试、进度条、排队位置 |
| 任务详情 | 四步流水线可视化、排队横幅与预计等待、实时日志（级别/关键词过滤、虚拟滚动上限）、结果清单与 ZIP 下载、状态时间线 |
| 建模机 | 节点列表（来源/状态/版本/并发/当前任务/心跳）、启停、能力编辑、**Agent 接入面板（注册码 + 脚本下载 + 接入步骤）** |
| 监控 | 队列水位、成功率、调度 tick、各版本分布、节点负载、最近任务 |

**产品级细节**：深色模式（`prefers-color-scheme`）、骨架与空态、Toast、断线指数退避重连、
日志先落库再推送（刷新不丢字）、表单禁用与错误提示、移动端侧边栏收起。

### 3.7 日志链路（顺带解决的历史包袱）

```
建模库 log()
   ├─ stderr（保留：独立脚本、wc model 的既有行为不变）
   └─ ContextVar sink → LogBus
        ├─ 内存队列 → 批量落 job_logs（200ms / 200 条）
        └─ 按任务分发到 WS 订阅者（慢消费者只丢自己的消息）
前端
   └─ 先拉历史 /logs?since_seq=，再接 WS 实时流
```

- **不再劫持 stdout**：`ContextVar` 让每个任务线程各有一份 sink，并发不串台（有测试）；
- **刷新不丢日志**：日志先落库、带 `seq`，重连按 `since_seq` 补发；
- **失败隔离**：日志落库按任务分组，单个幽灵任务 ID 不会连累其他任务（有测试）。

---

## 4. 任务状态机

```
draft ──▶ queued ──▶ dispatching ──▶ running ──▶ succeeded
  │          ▲            │             │
  │          │            ├──▶ lost ────┴──▶ failed
  │          └──── 重排队 ─┘        （canceling ──▶ canceled）
  └──▶ canceled / failed
```

- `draft`：已建任务但文件未就位（兼容旧的两段式接口 `create_task` → `upload`），调度器跳过；
- `lost`：执行端失联，结果未知；可重试则回 `queued`，否则收敛为 `failed`；
- 跃迁合法性由 `core.job.can_transition` 定义，仓储层在执行前拦截（`JobStateError`），
  防止「调用顺序写错时静默写出错乱状态」。

---

## 5. 关键取舍记录（ADR 摘要）

| # | 决策 | 备选 | 结论与理由 |
|---|---|---|---|
| 1 | 任务级日志 sink（ContextVar） | 全局 stdout 劫持 / logging 全局 handler | 选 ContextVar：并发隔离，且不破坏既有 stderr 行为 |
| 2 | 抢占用条件更新 | `FOR UPDATE` / 进程内锁 | 条件更新：跨库一致、可多进程 |
| 3 | 显式迁移链 | Alembic | 少一个运行期依赖；结构简单、可单测；保留升级到 Alembic 的可能 |
| 4 | 结构化 Agent 协议 | 字节流隧道 / HTTP 轮询 | 结构化：日志可补发、可取消、可转移；传输层仍可换 |
| 5 | 注册码授权优先于 Agent 自称 | 直接信任 Agent 上报 | 防冒充；管理员显式授权 |
| 6 | 无构建前端 | Vite/React、CDN Tailwind | 内网可离线、可维护；如需组件化可后续引入 |
| 7 | 不引入鉴权 | 内置登录 / LDAP | 用户明确当前为公网工具但暂不认证；防护放代理层（已写配置建议） |
| 8 | 一次提交即建任务（新 API） | 先建后传两段式 | 新前端用一次请求，减少竞态（两段式草稿态已随规范化重构移除） |

---

## 6. 已知限制与后续演进

| 限制 | 影响 | 后续 |
|---|---|---|
| 无鉴权 | 公网暴露时任何人可提交/下载 | SSO/LDAP；反代层限流/WAF（`DEPLOY.md` §7） |
| 取消只在步骤之间生效 | 正在跑的 ant 任务不被强杀（避免 Windchill 侧半成品） | 可评估在 Agent 侧杀 SSH 通道 |
| 单进程调度器 | 多副本部署会重复调度（当前靠条件更新避免双派，但无全局领导选举） | 需 leader 选举或把队列搬到 PG 的 `SKIP LOCKED` |
| SQLite 单写 | 写并发有限 | 已按可移植性纪律写，换 PG 即可 |
| Agent 结果体积上限 | 超大结果集被截断 | 换对象存储/分片传输 |