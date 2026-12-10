# 架构约定（评审红线）

改造后的 `wind-modeling` 分两层语义：**库**（`wind_modeling.session`，被 `windchill-cli` 等
CLI 复用）与**平台**（Web 服务 + 调度 + 持久化）。库的行为保持不变，平台是新增能力。

```
src/wind_modeling/
  engine/        与 Windchill 交互的执行引擎（实测资产，见 §5）
  core/          领域模型：纯数据类型 + 规则。零 IO 依赖，可直接单测
  settings.py    平台配置（环境变量 WIND_MODELING_* 覆盖）
  servers.py     建模机清单（modeling.servers.yaml）—— 建模机唯一事实源
  session.py     库入口：ModelingSession + prepare/upload/generate/collect/run_pipeline
  db/            SQLAlchemy 模型、会话、迁移、仓储
  execution/     执行后端：protocol(Agent 协议) / runner(四步) / ssh_backend / logbus
  scheduler/     排队与派发状态机（唯一有权修改任务执行状态的地方）
  services/      业务用例：job_service / worker_registry / pairing / class_parser / retention
  worker_agent/  Agent 接入：gateway(Hub 侧) + runtime(Agent 侧)
  api_app/       FastAPI 应用与路由（薄：只做参数校验与序列化）
```

## 1. 依赖方向（单向，禁止反向 import）

```
api_app → services → db.repositories → db.models → core
scheduler → services + execution → core
worker_agent → services(worker_registry) + core
```

- `core` **不得** import `fastapi` / `sqlalchemy` / `paramiko` / `yaml`，不得做 IO。
- `services` 不得 import `fastapi`（异常到 HTTP 的翻译只发生在 `api_app`）。
- `scheduler` 是任务状态的唯一写入方；`job_service` 只提供「查询 + 用户意图」，
  状态迁移统一走 `scheduler`/仓储的原子操作。
- `execution` 不知道「任务」这个概念之外的调度/队列，只负责「给我一个 Job，
  我把四步流水线跑完并回调进度」。

## 2. 数据库可移植性（SQLite ⇄ PostgreSQL ⇄ MySQL 无痛切换）

切换方式只有一个环境变量：`WIND_MODELING_DATABASE_URL`。为此必须遵守：

| 禁止 | 原因 | 替代做法 |
|---|---|---|
| 方言原生 SQL（`INSERT OR REPLACE`、`` `反引号` ``、`ILIKE`） | 换库即报错 | ORM 表达式 / `lower()` |
| `SELECT ... FOR UPDATE` / `SKIP LOCKED` | SQLite 不支持 | 应用层串行状态机 + 乐观版本号 |
| 自增主键作为业务 ID | 各库语义/回填行为不同 | 应用侧 ULID（`core.ids`） |
| `rowid` / `json_extract` / `GLOB` | SQLite 私有 | `JSON` 泛型列 / `like()` |
| 隐式依赖列顺序 `SELECT *` | 各库行为不同 | 显式列名 |
| SQLite `PRAGMA` / `ATTACH` 写在仓储里 | 绑定方言 | 放在 `db/session.py` 的方言分支内 |

并发写：SQLite 开 WAL（`db/session.py` 已配），且**只有调度器一个写者**改任务执行状态，
其余写入（任务创建、日志批量落库）走短事务 + 重试。

JSON 字段统一用 SQLAlchemy `JSON` 类型：SQLite 上落 TEXT，PG 上落 `jsonb`，MySQL 落 `json`，
读写一律走 `dict`/`list`，查询不做 JSON 内部检索。

## 3. 日志链路

- 任务日志**不依赖任何全局状态**：`wind_modeling.engine.logs.log_sink()` 注入 sink，
  每个任务线程一份 `ContextVar`，并发不串台（旧实现的 `sys.stdout` 劫持已废弃）。
- 日志先落 `job_logs`（带单调 `seq`），再由 WebSocket 推送；前端按 `since_seq` 增量补发，
  因此刷新页面、断线重连都不丢日志。
- 级别取值收敛在 `core.logs.normalize_level`，与前端图标一一对应。

## 4. 建模机（Worker）抽象

一切执行节点都是 `Worker`，两种 kind 共用调度器与 UI：

- `kind=ssh`：Hub 主动 SSH（复用 `wind_modeling.engine`），建模机无需安装任何东西；
- `kind=agent`：用户自建节点反向 WebSocket 出指令，凭据不出用户本地，能穿透 NAT。

版本能力统一由 `WorkerCapabilities.wc_versions` 表达，用户在 UI 选版本，
调度器只把任务派给能力匹配的节点（`core.worker.version_matches`）。

## 5. 目录结构与执行引擎（`engine/`）

```
src/wind_modeling/
  engine/        与 Windchill 交互的引擎（实测资产，改动需谨慎）
    platform.py    Windows/Linux 差异：路径 / 提示符 / 解码 / windchill 管道 / TOFU 连接
    logs.py        log() 与 log_sink()：引擎日志 + 任务级采集接缝
    executor.py    交互式 SSH 执行器
    steps.py       四步流水线 prepare / upload / generate / collect
    pipeline.py    一次性跑完四步（对外库 API run_pipeline 的实现）
  core/          领域模型（纯数据 + 规则，零 IO）
  settings.py    平台配置（环境变量 WIND_MODELING_* 覆盖）
  servers.py     建模机清单（modeling.servers.yaml）
  session.py     对外库门面（外部工具只依赖这一层）
  db/            SQLAlchemy 模型、会话、迁移、仓储
  execution/     平台编排：runner / ssh_backend / protocol / logbus
  scheduler/     排队与派发状态机（任务执行状态的唯一写入方）
  services/      任务 / 建模机 / 注册码 / 类名解析 / 上传 / 产物保留
  worker_agent/  gateway（Hub 侧）/ runtime / cli（Agent 侧）
  api_app/       FastAPI 应用与路由（薄）
  static/        前端资源（随包分发，pip 安装后即可用）
tests/           单元 + 集成测试
docs/            设计方案 / 实施计划 / 工程红线 / 部署运维
data/            运行时数据（数据库、上传件、结果、日志，自动创建）
```

调用链：

```
平台调度器 → ssh_backend / worker_agent.gateway
                 ↓
        execution/runner.py        四步循环、步骤进度、取消点、日志注入
                 ↓
        engine/steps.py            prepare / upload / generate / collect
                 ↓
  engine/{platform,executor,logs}   SSH/SFTP/ant 实际动作
```

**为什么保留 engine 这一层**：那套逻辑是实测资产（双平台、ant 命令拼法、GBK 兼容、
`*.ClassInfo.ser` 下载清单），重写风险远大于收益；平台只通过 `log_sink` 与 `session.py`
两个接缝接入，不侵入其内部。

**改动纪律**：修改 `engine/*` 前必须确认
（1）`wind_modeling.session` 五个公开函数的返回值结构不变；
（2）`tests/test_log_sink.py` 与 `tests/test_execution.py` 通过；
（3）Windows 与 Linux 的命令拼法没有变化（这两条平台差异都在 `platform.py` 集中）。

**为什么没有 `src/` 根部模块**：历史原因让 9 个扁平模块与包并存，可读性差、
`pythonpath` 依赖混乱。现已全部收进包内，`src/` 下只有 `wind_modeling/`。

## 6. Agent 协议要点（`execution/protocol.py`）

结构化作业协议，而不是字节流隧道：

```
Agent → Hub  hello / heartbeat / log / job.accepted / job.result / blob.begin+帧 / blob.end
Hub → Agent  welcome / job.assign(带 HMAC 签名) / job.cancel / blob.get / blob.begin+帧
```

- 日志带 `job_id`，断线重连用 `since_seq` 增量补发；
- 任务按 `job_id` 幂等，取消 / 失联转移都是协议级能力；
- 传输层可插拔（`blob` 换成 HTTP 签名 URL 不影响业务代码）；
- 安全：一次性注册码换长期 `worker_key`，任务派发用 HMAC 签名，
  Agent 只执行签名有效的任务；消息里的 `job_id` 必须等于该会话持有的任务（防串台）。

## 7. 状态机

```
draft ──▶ queued ──▶ dispatching ──▶ running ──▶ succeeded
  │          ▲            │             │
  │          │            └──▶ lost ────┴──▶ failed
  │          └────── 重排队 ─────┘        （canceling ──▶ canceled）
  └──▶ canceled / failed
```

跃迁合法性由 `core.job.can_transition` 定义，仓储层在执行前拦截（`JobStateError`），
避免「看起来成功但状态错乱」。调度器是唯一有权改执行状态的角色。
