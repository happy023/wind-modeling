# Windchill 拉模在线建模平台

把「拉 Windchill 模型」这件事变成一个**多版本可选、多人并发、排队有序、过程可见**的在线服务。

- **多版本建模机**：提交任务时选 Windchill 版本（11.0 / 12.1 / …），调度器只派给能产出该版本 class 的节点
- **排队而非拒绝**：Windchill 本身不支持并发，同一台机器的任务自动排队；有第二台在线机器就并行跑
- **两种节点接入**：
  - **Hub 直连（ssh）**：平台主动 SSH 到建模机，凭据写在 `modeling.servers.yaml`，建模机上不用装任何东西
  - **自建 Agent**：建模机上跑一个脚本，反向 WebSocket 连回平台 —— 适合内网 / 虚拟机 NAT，且**凭据不出本机**
- **过程可见**：实时日志、断线补发不丢字、四步流水线进度、结果在线预览与打包下载
- **可持久化**：任务、日志、节点、审计时间线全部入库（默认 SQLite，可无痛切 PostgreSQL / MySQL）
- **登录 / 游客 / 管理员**：游客共用任务池；登录用户只看自己的任务且排队优先；管理员看全部、监控删任务、发 Agent 注册码（`WIND_MODELING_BOOTSTRAP_ADMIN` 种子首个管理员，邀请链接注册）

```
浏览器 ──HTTP/WS──▶  Hub（本平台）  ──SSH 拉──▶  建模机 A（WC11）
                        │  ▲
                        │  └──WS 推──▶ 建模机 B（WC12，用户的 Agent）
                        ▼
                    data/（SQLite + 上传件 + 结果）
```

---

## 30 秒跑起来

```bash
# 1. 安装（Python 3.10+）
pip install -e ".[server]"

# 2. 告诉平台有哪些建模机（复制示例并填写；密码明文，文件已 gitignore）
cp modeling.servers.example.yaml modeling.servers.yaml

# 3. 启动
wind-modeling-server                      # 默认 0.0.0.0:8080
```

浏览器打开 <http://localhost:8080> 即可。API 文档在 `/docs`。

---

## 使用流程

1. **工作台**：右上角选 Windchill 版本 → 拖入 `.java` 模型源码 → 提交
2. **排队**：没有匹配版本的空闲机器时，任务留在队列，页面显示位置与预计等待
3. **执行**：调度器按「优先级 → 入队时间」取队首，匹配空闲且版本兼容的节点
4. **看日志**：任务详情页实时输出四步流水线（准备目录 → 上传模型 → 生成代码 → 收集结果），
   支持级别过滤、关键词过滤、断线自动补发
5. **下载结果**：完成后在线预览文件清单或打包 ZIP 下载

> 提示：建模源码必须是**含 `package` 声明与 `class` 声明**的 `.java` 文件；
> 不满足的上传会被拒绝并说明原因（否则 ant 会跑出垃圾结果）。

---

## 建模机配置（Hub 直连节点）

`modeling.servers.yaml` 是**建模机清单的唯一事实源**，平台启动时自动同步到数据库：

```yaml
default: lab-wc11

servers:
  lab-wc11:
    label: "实验室 WC11 建模机"
    host: 192.168.1.100
    user: root
    password: "change-me"        # 明文：仅本地文件，平台不出网
    port: 22
    wt_home: /ptc/Windchill_11.0/Windchill
    os: linux                    # 可选，linux / windows；省略则连接后自动探测
    timeout: 60
    wc_versions: ["11.0"]        # 省略则从 wt_home 路径自动推断
    concurrency: 1               # Windchill 不支持并发，保持 1
    enabled: true
```

- 改了 yaml 后重启平台即可（`wind-modeling-server --sync-only` 可只做同步不启服务）
- yaml 里删掉的机器会被自动停用（历史任务关联保留）
- 也可以在「建模机」页面临时停用 / 改版本能力，不必改文件

---

## 自建 Agent（用户把自己的建模机接进来）

适合：建模机在你的内网 / NAT 后面，或你不愿把 SSH 密码交给平台。

**推荐接入**

1. Hub 管理员：`python scripts/prepare_agent_bins.py`（`data/agent/`：Windows exe + 源码 zip）。
2. 用户：建模机页 → 生成注册码 → **接入 Agent** → 填表：
   - **下载 Agent**（Windows）：`wm-agent-windows.zip`，解压双击 `start.bat`
   - **源码自编译**（Linux / Mac）：`wm-agent-src.zip`，按包内 `BUILD.md`

要点：

- Agent **主动外连**平台，建模机不需要开端口、不需要公网 IP
- SSH 账号密码、`WT_HOME` 只存在于本机 `config.json`
- 配对成功后平台下发长期密钥写入本地，之后重连不再需要注册码
- 每个下发的任务都带 HMAC 签名，Agent 校验后才执行
- 详见 [`docs/AGENT.md`](docs/AGENT.md)
- 平台侧心跳超时（默认 30s）即视为掉线，任务自动标记失联并按策略重排队
- 详细协议见 [`docs/AGENT.md`](docs/AGENT.md)

---

## 命令行

```bash
wind-modeling-server                      # 启动平台
wind-modeling-server --port 9000          # 指定端口
wind-modeling-server --init-db            # 只建库/升级表结构
wind-modeling-server --sync-only          # 只同步建模机清单
wind-modeling-server --database-url postgresql+psycopg://user:pw@host/db   # 换库
wind-modeling-server --reload             # 开发模式

# 离线建模
cp modeling.cli.example.yaml modeling.cli.yaml   # 可选：本地路径默认
wind-modeling list
wind-modeling run --server lab-wc11 --root ./model --out ./dist
wind-modeling prepare|upload|generate|collect -s lab-wc11
```

从旧版脚本迁移见 [`docs/MIGRATION.md`](docs/MIGRATION.md)。

## 配置项

全部支持环境变量（前缀 `WIND_MODELING_`）或 `.env`：

| 变量 | 默认 | 说明 |
|---|---|---|
| `WIND_MODELING_DATA_DIR` | `<仓库>/data` | 数据根目录（数据库 / 上传件 / 结果 / 日志） |
| `WIND_MODELING_DATABASE_URL` | `sqlite+pysqlite:///data/wind_modeling.db` | 换库只改这个 |
| `WIND_MODELING_SERVERS` | 自动发现 | `modeling.servers.yaml` 路径 |
| `WIND_MODELING_HOST` / `_PORT` | `0.0.0.0` / `8080` | 监听地址 |
| `WIND_MODELING_SCHEDULER_TICK_SECONDS` | `1.0` | 调度心跳 |
| `WIND_MODELING_HEARTBEAT_TIMEOUT_SECONDS` | `30` | Agent 心跳超时（判掉线） |
| `WIND_MODELING_JOB_TIMEOUT_SECONDS` | `7200` | 单任务最长执行时间 |
| `WIND_MODELING_JOB_MAX_ATTEMPTS` | `0` | 失联等故障的最大重排次数，**0 = 不限** |
| `WIND_MODELING_MAX_UPLOAD_FILES` / `_BYTES` | `50` / `32MB` | 上传限制 |
| `WIND_MODELING_RESULT_RETENTION_DAYS` | `7` | 产物保留天数（0 = 不清理） |
| `WIND_MODELING_ROOT_PATH` | 空 | 反向代理子路径，如 `/modeling` |

---

## API 速览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/system/info` · `/stats` · `/health` | 平台信息 / 实时指标 / 存活探针 |
| GET | `/api/v1/workers` · `/versions` | 建模机列表 / 当前可用版本 |
| POST | `/api/v1/workers/{id}/enabled` · `/capabilities` | 停用启用 / 改版本能力 |
| POST/GET/DELETE | `/api/v1/workers/pairing-codes[/{code}]` | Agent 注册码 |
| WS | `/api/v1/agent/ws` | Agent 接入（Agent 主动连） |
| GET/POST | `/api/v1/jobs` | 任务列表 / 上传提交 |
| GET | `/api/v1/jobs/{id}` · `/logs` · `/queue` · `/results` | 详情 / 日志（增量） / 队列位置 / 结果清单 |
| POST | `/api/v1/jobs/{id}/cancel` · `/retry` | 取消 / 重试 |
| GET | `/api/v1/jobs/{id}/download` | 结果 ZIP |
| WS | `/api/v1/ws?job_id=&since_seq=` | 浏览器实时日志 |

---

## 作为库使用（不变）

`windchill-cli` 等外部工具继续按原方式调用：

```python
from wind_modeling import ModelingSession, run_pipeline, build_session_from_config

server, session = build_session_from_config(
    "lab-wc11",                       # modeling.servers.yaml 里的机器 id
    model_classes=["ext.app.process.model.BOPTableConfig"],
    local_root="./model", local_base="./dist",
)
print(run_pipeline(session))
```

引擎实现位于 `wind_modeling.engine`（`steps` 四步流水线 / `pipeline` 一把梭 / `executor` SSH 会话 / `platform` 平台差异）。

---

## 开发

```bash
pip install -e ".[server,dev]"
pytest -q                 # 全部用例：领域 / 持久化 / 调度 / 执行 / API / Agent / 保留策略
pytest tests/test_scheduler.py -q
```

## 文档

| 文档 | 内容 |
|---|---|
| [DESIGN.md](docs/DESIGN.md) | **设计方案**：需求逐条设计、架构分层、Agent 方案评估、安全模型、数据库兼容层、关键取舍记录（ADR）、已知限制 |
| [PLAN.md](docs/PLAN.md) | **实施计划**：P0–P5 里程碑、验收标准与结果、测试分布、人工冒烟记录、修正过的真实缺陷、后续规划 |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | 工程红线：依赖方向、数据库可移植性纪律、日志链路、状态机 |
| [DEPLOY.md](docs/DEPLOY.md) | 部署运维：systemd、反向代理、换库、备份、容量、故障排查、后期安全规划 |

## 目录结构

```
src/wind_modeling/
  engine/        与 Windchill 交互的引擎：config/platform/logs/executor/
                 steps（四步流水线）/pipeline
  core/          领域模型（纯数据 + 规则，零 IO）
  settings.py    平台配置（环境变量覆盖）
  servers.py     建模机清单（modeling.servers.yaml）
  api.py         对外库门面（ModelingSession + 四步 + run_pipeline）
  db/            SQLAlchemy 模型、会话、迁移、仓储
  execution/     平台编排：runner / ssh_backend / protocol / logbus
  scheduler/     排队 / 派发 / 巡检 / 失联转移（任务状态的唯一写入方）
  services/      任务 / 建模机 / 注册码 / 类名解析 / 上传 / 产物保留
  worker_agent/  Agent：gateway（Hub 侧）/ runtime / cli（Agent 侧）
  api_app/       FastAPI 路由（薄）
  static/        前端（无构建步骤的 ES Modules，随包分发）
tests/           单元 + 集成测试（pytest）
docs/            设计方案 / 实施计划 / 工程红线 / 部署运维
data/            数据库、上传件、结果、日志（自动创建）
```

## 许可证

MIT