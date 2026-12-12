# wind_modeling 命令参考

平台客户端 CLI，以游客身份经 REST 调用平台。任务全流程 + 只读查询；不含管理操作。
下文把 `python <本 skill 目录>/scripts/wind_modeling.py` 简写为 `wind_modeling`。

## 全局约定

- **输出**：成功结果 JSON 到 stdout（`--pretty` 切人读格式）；进度行到 stderr；
  错误为 JSON 到 stderr：`{"error": {"code", "detail", "status", "hint"}}`，`hint` 是给 agent 的下一步建议。
- **地址**：`--url` > 环境变量 `WM_URL` > `~/.wind-modeling/config.json` 的 `url` >
  默认 `https://wind-modeling.okcode.cn`（公网服务）。自建平台支持带子路径，如 `http://host:8080/modeling`。
  `WM_CONFIG` 可指定配置文件路径。
- **`--url` / `--pretty`** 写在子命令前后都可以。
- **游客身份**：任务进共享游客池，排队优先级 0（登录用户 10），看不到登录用户的任务（返回 403 / 404）。
- **只依赖 Python 标准库**（3.8+），不需要安装平台包。
- **建模流程不解析源码**：`run` / `submit` 把给出的 `.java` 原样上传，文件是否符合规则由平台校验。

## 退出码

| 退出码 | 含义 |
|---|---|
| 0 | 成功（`wait` / `run`：任务 `succeeded`） |
| 1 | 任务失败（`failed` / `lost`），或服务端错误 / 状态冲突（409、5xx），或安装冲突 |
| 2 | 用法错误 / 护栏拦截，或平台拒绝了请求（400 / 422）：缺参数、文件不符合平台规则、建模机不存在、覆盖冲突、`cancel` 未带 `--yes`、操作非本机任务 |
| 3 | 等待超时，任务仍在进行（不是错误，继续 `wait`） |
| 4 | 服务端拒绝访问：401 / 403 / 404 |
| 5 | 任务被取消 |
| 6 | 平台不可达（连接失败、无 HTTP 响应） |
| 130 | Ctrl+C 中断；平台上的任务不受影响 |

## 命令

### 连通与查询

```bash
wind_modeling whoami                  # 地址、身份（guest）、平台版本、上传上限
wind_modeling workers                 # 建模机：id / label / status / enabled / available / wc_versions
wind_modeling versions                # 当前可用 Windchill 版本
wind_modeling status                  # 队列深度、在跑数、各机状态
```

`available: true` = 已启用且在线或忙碌（忙碌 = 提交后排队）。

### 提交与一条龙

```bash
wind_modeling run src/ext/app/model --worker 01M8V1E9... --version 11.0 --out ./dist
wind_modeling submit a.java b.java --worker 01M8V1E9... --label 订单模型
```

| 参数 | 说明 |
|---|---|
| `路径…` | `.java` 文件或目录。目录递归取 `.java`，相对路径以该目录为根；跳过隐藏文件、临时文件、`target` / `build` / `node_modules` |
| `--worker` | 建模机 **id、名称（label）或 yaml 里的 id** 都可以；必填（或先用 `config init --worker` 设默认） |
| `--version` | Windchill 版本，省略由建模机决定 |
| `--label` | 任务标签，默认取前两个文件名（不带扩展名），超过两个加「等 N 个」 |
| `--as` | 提交人显示名，默认 `cli@<系统用户名>` |
| `--out` | 产物目录（`run` / `wait` / `download`），默认 `./dist/modeling_<任务id>/` |
| `--overwrite` | 允许替换目标目录里**内容不同**的已有文件（默认不覆盖） |
| `--timeout` | 最长等待秒数（`run` / `wait`），默认 300；0 = 只查一次 |

提交**不解析源码**：给出的 `.java` 原样上传，由平台校验——文件数 / 单文件 / 总量不超过平台上限、
全部源码同为 UTF-8 或同为 GBK、至少有一个可建模的类（含 `package` 与类型声明）。不符合时平台返回 400，
退出码 2，`error.code` 为 `upload_rejected` / `encoding_mismatch` / `no_model_classes`，`detail` 是平台给的原因。
个别文件缺 `package` 时平台不报错，只是不把它算作模型类；实际建了哪些类以任务详情的 `model_classes` 为准。

所选建模机离线或已停用时仍会提交，但 stderr 会提示「任务会排队等待这台机，不会改派」。

### 任务

```bash
wind_modeling jobs                    # 本机提交过的任务（最新在前）
wind_modeling jobs --all --status queued,running --limit 10
wind_modeling get <任务id>            # 排队中附 queue：position / ahead / estimated_wait_seconds
wind_modeling logs <任务id> --level error --tail 80
wind_modeling logs <任务id> --since-seq 120          # 从该序号之后取全部
wind_modeling logs <任务id> --follow                  # 每行一条 JSON，直到任务结束
wind_modeling wait <任务id> --timeout 300 --out ./dist
wind_modeling cancel <任务id> --yes
wind_modeling retry <任务id>
wind_modeling results <任务id>        # 产物清单：rel_path / size
wind_modeling download <任务id> --out <项目根> [--overwrite]
```

- 任务类命令输出服务端任务对象，另附 `url`（网页任务详情链接）与 `local`（是否本机提交过）。
- `logs`：`--tail` 默认 200（先按 `--level` 过滤再截尾）；`--tail 0` 或给了 `--since-seq` 则输出全部。
  输出里的 `next_seq` 可作为下次 `--since-seq`。
- `wait` 带 `--out`：成功后自动下载解压。
- `cancel` / `retry` 只允许本机提交过的任务（记录在 `~/.wind-modeling/history.json`）；
  否则退出码 2（`not_local_job`），须 `--force` 放行，`cancel` 另需 `--yes`。

产物结构：`codebase/**/X.ClassInfo.ser`、`src_gen/**/_X.java`、`db/sql3/**/create|drop_*_Table|Index.sql`。

**覆盖保护**：目标位置已有内容相同的文件 → 跳过不写（重复下载幂等）；已有内容不同的文件 →
默认一个文件都不写，退出码 2（`overwrite_conflict`，`data.conflicts` 列出冲突）；`--overwrite` 才替换。

### 配置与安装

```bash
wind_modeling config init --url http://hub:8080 --worker local-wc11
wind_modeling config show
wind_modeling skill install                              # → ~/.agents/skills/wind-modeling
wind_modeling skill install --target claude --target cursor
wind_modeling skill install --project                    # → ./.agents/skills/wind-modeling
```

`skill install` 整目录替换安装副本（源里删掉的文件不会残留）；目标目录被别的东西占着时拒绝并报
`skill_conflict`。

## 可选的独立命令：识别模型源码

`scan` **不在建模流程里**：`run` / `submit` 不依赖它，也不会按它的结果决定上传什么。
只在用户问「项目里有哪些模型类」「哪些还没建模」时使用：

```bash
wind_modeling scan                    # 当前目录
wind_modeling scan D:/proj --unmodeled
```

模型类 = 带 `@GenAsPersistable` / `@GenAsBinaryLink` / `@GenAsUnPersistable` 注解的手写 `.java`
（注释里提到的不算；跳过 `src_gen` / `codebase` / `db` / `target` / `build` / `node_modules` 等）。
每个类输出：`class`、`file`（相对扫描根目录）、`annotations`、`related`（源码里提到的其它模型类，
通常要一起建模）、`has_classinfo` / `has_src_gen` / `has_sql`（产物是否已在项目里）与 `modeled`。
`layout` 表示扫描根目录下有没有 `src` / `src_gen` / `codebase` / `db`——全是 `false` 时产物状态的判断不可靠。

## 错误码对照

| `error.code` | 含义 | 动作 |
|---|---|---|
| `worker_required` | 没指定建模机 | `--worker <id>`，或 `workers` 查看 |
| `worker_not_found` | 建模机不存在 / 名称不唯一 | `data.workers` 里选一个，名称重复时用 id |
| `upload_rejected` | 不是 `.java`，或数量 / 大小超过平台上限 | 只传 `.java`；`whoami` 看上限 |
| `no_model_classes` | 上传的文件里没有可建模的类（缺 `package` 或类型声明） | 按 `detail` 检查是否传错文件 |
| `encoding_mismatch` | UTF-8 与 GBK 混传 | 统一编码 |
| `overwrite_conflict` | 目标目录有内容不同的文件 | 报给用户，确认后 `--overwrite` |
| `not_local_job` | 操作非本机提交的任务 | 报给用户，确认后才 `--force` |
| `job_not_found` / `http_404` | 任务不存在，或平台地址不对 | 核对任务 id 与平台地址 |
| `http_403` | 任务属于登录用户 | 告知用户；游客无法访问 |
| `http_401` | 需要登录身份 | 告知用户在网页端操作 |
| `job_state_error` | 当前状态不允许该操作 | `get <id>` 看状态 |
| `no_results` | 还没有产物 | 任务成功后再下载 |
| `unreachable` | 平台不可达 | 确认平台地址与网络 |
| `bad_response` | 地址指向的不是平台 API | 确认地址是平台根路径，不是 `/app`、`/docs` |
