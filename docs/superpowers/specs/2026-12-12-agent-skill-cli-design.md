# 本地 Agent 调用建模平台：独立 Skill + 零依赖 CLI

日期：2026-12-12（2026-12-13 第三轮定稿）  
状态：已定稿，用户已确认提交

## 定稿选项

| # | 问题 | 选定 | 说明 |
|---|---|---|---|
| Q1 | CLI / agent 用什么身份调用平台 | **仅游客模式**（两轮确认） | 服务端零改动；CLI 不预埋令牌代码。方案里的「用户认证」因此本期不做，见「后续演进」 |
| Q2 | 首版 CLI 能力范围 | **任务全流程 + 只读查询** | 不含管理操作（启停建模机、删任务、发 Agent 注册码） |
| Q3 | CLI 命令名 | **`wind_modeling`** | 脚本文件名即命令名 |
| Q4 | Skill 安装形态 | **独立目录 + 零依赖脚本**（第二轮改定，撤销第一轮的「随包分发」） | 源在仓库根 `skills/wind-modeling/`，拷目录即用，不需要 pip 安装平台包 |
| Q5 | 默认平台地址 | **`https://wind-modeling.okcode.cn`** | 用户部署的公开建模服务；自建平台用 `config init --url` 切换 |
| Q6 | 「识别模型源码」在 CLI 里的位置 | **独立命令，不在建模流程里**（第三轮改定） | 提交是傻瓜式的：给的 `.java` 原样上传、由平台校验；`scan` 保留为可选的独立命令，不拆脚本 |

## 与用户方案的对照

用户方案标题为「新增 wind-modeling Agent Skill」，要求在本仓库新增独立 Skill，让 AI Agent 直接调用在线建模平台。

| 方案条目 | 落地情况 |
|---|---|
| Skill 名称 wind-modeling | ✓ |
| 独立开发、独立安装、独立使用 | ✓ 源与安装源都是 `skills/wind-modeling/`，不依赖平台包与其它 skill |
| 通过 API 调用现有平台，支持公网与自建服务 | ✓ 纯 REST 客户端；默认公网地址，`--url` / `WM_URL` / 配置文件可切换 |
| 不依赖本地 Windchill、建模工具包、SSH、wc.exe | ✓ 脚本只 import 标准库，只发 HTTP |
| 服务配置 | ✓ `config init/show`、`--url`、`WM_URL` |
| **用户认证** | **✗ 未做**（Q1 选仅游客）。公网上任务进共享游客池、人人可见可取消、优先级最低 |
| 查询建模节点及版本 | ✓ `workers` / `versions` |
| 自动识别项目里的模型源码 | ✓ **独立的可选命令** `scan`：按 `@GenAsPersistable` / `@GenAsBinaryLink` / `@GenAsUnPersistable` 识别，标出产物现状与关联类。不在建模流程里：`run` / `submit` 不依赖它，也不按识别结果决定上传内容（第三轮改定，撤销 `--models`） |
| 单模型、多模型 | ✓ 传文件或目录；`scan` 的 `related` 可提示需要一起传的类（仅供参考，传哪些以用户的说法为准） |
| 提交、进度、日志、失败原因 | ✓ `run` / `submit` / `wait` / `logs` |
| 历史任务、取消、重试、恢复中断 | ✓ `jobs` / `cancel` / `retry`；中断后 `wait <id> --out` 续等并下载 |
| 下载产物并按目录结构集成回项目 | ✓ 解压保留 `codebase/` `src_gen/` `db/sql3/` 结构，`--out <项目根>` |
| 一键完成全流程 | ✓ `run` |
| 上传范围控制 | ✓ 只收 `.java`，跳过构建目录，单任务 ≤ 50 文件，不整仓上传 |
| **本地文件覆盖保护** | ✓ 默认不覆盖内容不同的文件：有冲突时一个文件都不写，退出码 2；`--overwrite` 才替换 |
| 三个 skill 分工（windchill-ext / wind-modeling / windchill-cli） | ✓ `complements` 互相指向；`skills/README.md` 写明分工 |

## 背景

目标：让本地 AI agent 通过一个 skill 调用平台——提交建模任务 → 等待 → 看日志 → 下载产物。

已核对的现状：

- **REST 已覆盖任务全生命周期**：`POST /api/v1/jobs`（multipart）、`GET /jobs/{id}`、`/logs?since_seq=`（增量）、
  `/queue`、`/results`、`/download`（ZIP）、`POST /cancel`、`/retry`；`GET /workers`、`/workers/versions`、`/system/stats`。
  游客身份全部可用，平台没有「关闭游客」的配置。
- **鉴权只有 Cookie Session**，没有 `Authorization: Bearer`。
- **游客语义**：所有游客共用一个逻辑账户（任务 `owner_user_id IS NULL`），互相可见、可操作；优先级 0（登录用户 10）。
- **上传约束**：单任务 ≤ 50 个文件、单文件 32MB、总量 64MB；源码须含 `package` + 类型声明；编码仅 utf-8 / gbk。
- **平台对包名含非 ASCII 字符的类是静默忽略的**（拼不出带包名的全路径，连告警都没有）。
- **日志接口只有「从某序号往后取」**，没有「最后 N 行」。
- **公网服务的建模机 `id` 是一串 ULID**，不是 yaml 里的名字。
- **建模注解**（`com.ptc.windchill.annotations.metadata`）：`@GenAsPersistable` / `@GenAsBinaryLink` / `@GenAsUnPersistable`。
  Master / Iteration 等成对的类会互相引用，需要一起上传编译。
- 关联仓库 windchill-skill 的约定：skill 源放仓库根 `skills/<name>/`，frontmatter `complements` 互相指向，
  改源后同步安装副本。

## 方案对比：CLI + REST 与 MCP

| 维度 | CLI + REST | MCP |
|---|---|---|
| 调用形态 | 一条命令一个结果；`run` 可阻塞到任务完成 | 需常驻 MCP server 进程；工具调用要跨过几分钟的排队等待 |
| agent 适配 | 能跑 shell 的 agent 都能用 | 每个客户端各配一份 MCP 配置，各家支持度不一 |
| 上下文开销 | 加载 skill 时读一次说明；输出可裁剪（`--tail` / `--level`） | 工具 schema 常驻每轮上下文 |
| 服务端 | 零新增组件 | 新增长驻组件与协议层的长期维护 |
| 可调试性 | 人可以复跑同一条命令；`curl` 可兜底 | 只能经 MCP 客户端调用 |
| 结构化发现 | 靠 SKILL.md 告诉 agent 有哪些命令 | 客户端自动发现工具 schema |

**结论：CLI + REST。** 本场景是「提交 → 等 → 取结果」，CLI 的退出码语义正好对应
「成功 / 失败 / 还在跑」，MCP 的唯一优势（自动发现 schema）在已有 skill 说明的前提下不明显。
MCP 留作后续可选薄封装，本期不做。

## 目标

1. 一个独立的 skill 目录：`SKILL.md` + 命令参考 + 零依赖 CLI 脚本。
2. CLI：提交 / 等待 / 日志 / 取消 / 重试 / 下载一条龙，输出与退出码面向 agent；提交不解析源码。
   另带一个独立的识别命令 `scan`（可选，不在建模流程里）。
3. 不改平台任何原有代码、配置与文档。

## 非目标

- 服务端改动（鉴权、接口、表结构、页面）。
- 个人访问令牌：见「后续演进」。
- MCP server；管理类操作；项目级配置文件；代理 / 自签证书选项。
- 修改 README / 文档站 / DESIGN.md 等原有文件（保持零改动，是否加入口由审核时决定）。
- 与 `windchill-cli` 整合：三个 skill 相互独立，靠 `complements` 与 description 分工。

## 设计一：形态与边界

```
skills/
  README.md                         三个 skill 的分工、安装与同步约定
  wind-modeling/
    SKILL.md                        给 agent 的说明
    references/commands.md          完整命令、输出字段、退出码与错误码
    scripts/wind_modeling.py        零依赖 CLI（纯标准库）
tests/test_wind_modeling_skill.py   新增测试（不改任何现有测试）
```

- **独立**：脚本只 import 标准库（`argparse` `json` `urllib` `zipfile` 等），不 import `wind_modeling` 包；
  在禁用 site-packages 的隔离模式下可运行。`scan` 用的模型类解析无法复用平台包，照规则重写，
  并有测试保证与平台服务端同解。
- **零改动**：平台源码、`pyproject.toml`、原有文档一字未动。工作区只有新增文件。
- **游客身份**：任务进共享游客池。对策见「本机记录」。
- **兼容性**：按 Python 3.8+ 语法编写（静态核对通过）；实际只在 3.13 上运行过。

## 设计二：CLI

调用方式：`python <skill 目录>/scripts/wind_modeling.py <命令>`。

### 配置（优先级高 → 低）

1. 命令行 `--url`
2. 环境变量 `WM_URL`（`WM_CONFIG` 指定配置文件路径）
3. 用户级配置 `~/.wind-modeling/config.json`：`{url, default_worker}`
4. 默认 `https://wind-modeling.okcode.cn`

不用 `WIND_MODELING_` 前缀：那是服务端 `Settings` 的环境变量前缀。地址支持带子路径（`root_path`）。

### 命令

| 命令 | 说明 |
|---|---|
| `whoami` | 连通性检查：地址、身份（guest）、平台版本、上传上限 |
| `workers` · `versions` · `status` | 建模机列表（含 `available`、`wc_versions`）/ 可用版本 / 队列与建模机概览 |
| `scan [目录] [--unmodeled]` | **独立的可选命令**，不在建模流程里：识别带建模注解的手写 `.java`，每个类给出 `related` 与产物现状 |
| `submit` · `run` | 上传并提交 / 提交 + 等待 + 下载一条龙。路径为文件或目录；**不解析源码**，原样上传 |
| `jobs [--all]` | 本机提交过的任务（含实时状态）；`--all` 列整个游客池 |
| `get` | 任务详情（排队中附队列位置与预计等待） |
| `logs` | 增量日志；`--tail`（CLI 分页取完截尾）、`--level`、`--since-seq`、`--follow` |
| `wait [--out]` | 阻塞到终态；成功后按需下载 |
| `cancel --yes` · `retry` | 仅限本机提交过的任务 |
| `results` · `download [--out] [--overwrite]` | 产物清单 / 下载 ZIP 并解压 |
| `config init` · `config show` | 写入 / 查看配置 |
| `skill install [--target agents｜claude｜cursor]… [--project]` | 把整个 skill 目录装到 agent 的 skills 目录 |

### 输出与退出码

- **成功结果 JSON 到 stdout（默认）**，`--pretty` 切人读格式；进度与提示走 stderr；错误为 JSON 到 stderr：
  `{"error": {"code", "detail", "status", "hint"}}`，`hint` 是给 agent 的下一步建议。
- 用法错误（argparse）也输出 JSON。`logs --follow` 在 stdout 按行输出 JSON。
- 任务类命令输出服务端任务对象，附 `url`（网页详情链接）与 `local`（是否本机提交过）。
- 入口处把 stdout / stderr 重配置为 UTF-8，避免 Windows GBK 管道下中文报错。

| 退出码 | 含义 | agent 的动作 |
|---|---|---|
| 0 | 成功（`wait` / `run`：任务 `succeeded`） | 读结果 |
| 1 | 任务失败（`failed` / `lost`），或服务端错误 / 状态冲突（409、5xx） | 看 `logs --level error`，修源码 |
| 2 | 用法错误 / 护栏拦截 / 平台拒绝了请求（400、422）：缺 `--worker`、文件不符合平台规则、建模机不存在、覆盖冲突、`cancel` 未带 `--yes`、操作非本机任务 | 按 `hint` 改命令或改文件 |
| 3 | 等待超时，任务仍在进行（**不是错误**） | 继续 `wait`，不要重新提交 |
| 4 | 服务端拒绝访问（401 / 403 / 404：任务属于登录用户或不存在） | 告知用户 |
| 5 | 任务被取消 | 告知用户 |
| 6 | 平台不可达 | 向用户确认地址与网络 |
| 130 | Ctrl+C 中断；平台上的任务不受影响 | `jobs` 找回任务后 `wait` |

### 关键行为

- **建模机解析**：`--worker` 可写 id、名称（label）或 yaml 里的 id；只做名称 → id 的换算，
  **不会替用户挑机器**。所选建模机离线或停用时仍提交，但提示「任务会排队等待这台机，不会改派」。
- **提交不解析源码**（第三轮改定，撤销本地预检）：`run` / `submit` 只做两件事——把 `--worker` 换算成 id、
  把给出的 `.java` 原样上传。文件是否符合规则由平台校验；平台返回 400 / 422（`upload_rejected` /
  `encoding_mismatch` / `no_model_classes`）时退出码 2，`detail` 是平台给的原因。输出里不再有 `classes` / `skipped`。
- **`scan`**（独立命令，建模流程不调用它）：跳过 `src_gen` / `codebase` / `db` / `target` / `build` / `node_modules` 等；注释里提到注解不算；
  `related` 按简单类名整词匹配，只是提示；`layout` 表示扫描根目录下有没有产物目录，全为 false 时产物状态不可信。
- **下载与覆盖保护**：目录结构原样保留。目标位置已有内容相同的文件 → 跳过不写（重复下载幂等）；
  已有内容不同的文件 → 默认一个文件都不写，退出码 2 并列出冲突；`--overwrite` 才替换。拒绝逃逸出目录的条目。
- **轮询**：`wait` 每 2 秒查任务详情，排队中每 10 秒查队列位置；`--timeout` 默认 300 秒，0 = 只查一次。
  `logs --follow` 先补尾部再续拉；终态后再清一次尾，不漏收尾日志。
- **本机记录**：`~/.wind-modeling/history.json` 只记本机提交成功的任务。游客池是所有人共享的，
  `cancel` / `retry` 对不在记录中的任务退出码 2（`not_local_job`），须 `--force`；只读命令不受限。
- **提交人**：`submitted_by` 默认 `cli@<系统用户名>`；`label` 默认取前两个文件名（不带扩展名）。

## 设计三：Skill

- description 写清 WHAT / WHEN / 分工：触发词「拉模、在线建模、建模平台、wind-modeling、wind_modeling」；
  模型设计与源码编写指导用 windchill-ext，部署 / 编译 / 重启 / 验证用 windchill-cli；**建模一律走本 skill**。
- `complements: [windchill-ext, windchill-cli]`。
- 章节：分工 → 标准流程（workers → run → 读结果）→ 传什么 / 产物去哪 → 退出码 → 恢复中断 →
  护栏 → 汇报 → 可选：识别项目里的模型源码（独立命令）→ 维护约定。
- 护栏：不绕过护栏（`cancel` 须 `--yes`）；只操作本机提交过的任务；同一任务 `retry` 不超过 1 次；
  建模机离线就等、不改派；不删任务；不整仓上传；集成回项目须用户明确要求 `--out`，覆盖须确认 `--overwrite`；
  不要用 `scan` 的结果替用户决定建模时传哪些文件。
- 安装：拷贝整个目录，或 `skill install`（整目录替换；目标目录被别的东西占着时拒绝）。

## 后续演进：个人访问令牌（本期不做）

方案里的「用户认证」留档备查，需要登录身份时再启用：

- 新表 `api_tokens`（迁移 v10）：`id` / `user_id` / `name` / `token_hash`（SHA-256，唯一）/ `prefix` /
  `expires_at` / `last_used_at` / `revoked` / `created_at`。
- 令牌 `wm_` + `secrets.token_urlsafe(32)`，只在创建响应里出现一次；默认永不过期，可选 `ttl_days`。
- `get_actor`：带 `Authorization: Bearer` 时查令牌；**无效 / 过期 / 已吊销一律 401，不降级为游客**；否则走 Cookie。
- 接口 `/api/v1/auth/tokens`：创建仅限 Cookie Session（令牌不能再造令牌）；列表与吊销 Session 或令牌均可，只能吊销自己的。
- 失效：手动吊销；用户被禁用；本人改密或管理员重置密码时一并吊销。
- 用户中心加「访问令牌」卡片；CLI 届时增加 `WM_TOKEN` / `--token`，`jobs` 改为服务端的「我的任务」。

## 关键取舍记录

| # | 取舍 | 理由 |
|---|---|---|
| 1 | CLI 优先，MCP 仅作后续薄封装 | 见「方案对比」 |
| 2 | 本期仅游客，不预埋令牌代码 | 用户两轮确认；预埋会让人「配了令牌却其实是游客」 |
| 3 | 独立目录 + 零依赖单文件脚本 | 用户要求独立安装；不随平台包可以不连带安装 paramiko 等依赖 |
| 4 | `scan` 的规则重写而非复用平台包，用一致性测试兜底 | 独立性的代价；测试保证两边同解 |
| 5 | JSON 默认输出，`--pretty` 切人读 | 与 `wc` 一致，agent 直接解析 |
| 6 | 轮询日志而非 WebSocket | REST 增量语义现成，CLI 无需长连接 |
| 7 | 默认不覆盖，有冲突时整批不写 | 「本地文件覆盖保护」；不留半集成状态；内容相同不算冲突保证幂等 |
| 8 | `--worker` 接受名称但不自动挑机器 | 公网 id 是 ULID，名称更好写；「必须指定建模机」是产品规则 |
| 9 | **提交不做本地预检**（第三轮撤销原「无效文件不上传并列入 `skipped`」） | 用户定位：CLI 只管把文件丢给平台；规则只在平台一处判定，CLI 不另养一套预检，免得两边不一致 |
| 10 | `--tail` 在 CLI 侧分页截尾 | 不改服务端接口；常规日志一次请求即可取完 |
| 11 | 不动任何原有文件 | 用户要求 CLI 独立、不动原代码；审核面最小 |
| 12 | `scan` 保留为独立命令：不拆脚本、不进建模流程 | 用户：「业务上独立」——功能留着，但不强制揉进建模流程 |

## 验证结果

- **测试**：`pytest -q` 279 个全部通过（原有 248 + 新增 31）。新增测试含三类：
  假传输层单测、与平台服务端规则的一致性、经 ASGI 传输对接真实应用的契约测试。
  其中专门锁住「识别与建模流程解耦」：`submit` / `run` 不接受 `--models` / `--unmodeled`；
  没有建模注解、没有 `package` 的文件照样原样上传；平台回 400 `no_model_classes` 时退出码 2 且不进本机记录；
  `SKILL.md` 的「标准流程」小节不含 `scan`。
- **真实 HTTP 端到端**（本机临时起带假执行后端的平台实例，脚本作为独立进程）：
  提交 → 超时退出码 3 → 等待成功并下载 3 个产物 → 重复下载幂等 → 改本地文件后被覆盖保护拦下 →
  日志 / 本机记录 / 取消 / 护栏，全部符合预期。这条是解耦前跑的；解耦后的提交路径由上面的契约测试覆盖。
- **公网实测**（2026-12-13，用户指定的 `MPMDrawing.java` 单文件）：任务
  `01M9NGN5G6G1J2F3ASHNKJHJ2J` 在「云端 Windchill 11 建模工具包」（WC 11.0）上 `succeeded`，约 31 秒；
  取回 13 个文件（`MPMDrawing.ClassInfo.ser`、`_MPMDrawing.java`、建表 / 删表 SQL 等），
  类自己的产物都只涉及 `ext.app.process.model.MPMDrawing`。
  **发现一个平台侧的问题**：4 个包级脚本带进了这次没上传的类。`Make/Drop_pkg_model_Table.sql` 引用了
  `BOPChildPCBInfo`、`BOPPlanRelationLink`、`BOP_PROCESSPARAMTABLE`（含 `_DETAIL` / `_TITLE`）的建表 / 删表脚本；
  `Make/Drop_pkg_model_Index.sql` 里只有 `BOPPlanRelationLink`、`BOP_PROCESSPARAMTABLE` 的索引脚本。
  本次只上传 1 个文件，日志却显示 SQL 生成阶段处理了同包的这些类——**推测**是建模机工作目录里残留了之前任务的类。
  被引用的脚本不在交付的产物里，照现在的写法这两个包级脚本不能直接拿去执行。**未处理**：属于平台 / 建模机侧，不在本 skill 范围。
- **独立性**：禁用 site-packages 的隔离模式（`python -I -S`）下平台包不可导入，脚本照常运行。
- **工作区说明**：本 skill 只新增文件，已跟踪文件零改动。本次工作期间仓库里另有一条线在做前端国际化
  （后来的提交 `dcc6245 feat(web): 主应用支持中英双语，默认中文`），不是本 skill 产生的；本 skill 未触碰它，也未提交任何东西。
- **未验证**：在真实 agent 里走自然语言流程；自建平台的子路径部署；代理与自签证书；
  Python 3.8–3.12 的实际运行（只做了静态核对）。

## 讨论记录

- 2026-12-12：用户倾向 CLI + REST；经对比确认采用。
- 2026-12-12：Q1–Q4 选定——仅游客、任务全流程 + 只读查询、命令名 `wind_modeling`、随包分发。
- 2026-12-13：用户给出方案全文并要求核对一致性。逐条对照后发现：认证未做（方案有）、覆盖保护未做（方案有）、
  自动识别未做（方案有）、安装形态与「独立安装」不符、与 windchill-cli 的分工写错。
- 2026-12-13：用户确认 CLI 本质是 REST 客户端，必须独立、不动原有代码。Q4 改为独立目录 + 零依赖脚本，
  Q5 默认公网地址 `https://wind-modeling.okcode.cn`，Q1 再次选仅游客。已写的随包实现撤回并迁出平台包。
- 2026-12-13：用户要求改完不要提交，先审核。工作区保持未提交状态。
- 2026-12-13（第三轮）：实测时擅自对整个项目跑了识别、还去看了别的文件，被用户叫停。用户定位：CLI 不需要关心
  识别、关联、预检，「只管傻瓜的把文件丢给建模平台」；「自动识别」功能可以留着，但不强制揉进建模流程——
  业务上独立，不用拆。据此：`run` / `submit` 去掉 `--models` / `--unmodeled` 与本地预检，原样上传、由平台校验
  （400 / 422 → 退出码 2）；`scan` 保留为独立的可选命令；SKILL.md 标准流程改为 workers → run → 读结果。
- 2026-12-13（第三轮）：用用户指定的 `MPMDrawing.java` 在公网实测通过，并发现包级脚本带入了未上传的类（见「验证结果」）。
