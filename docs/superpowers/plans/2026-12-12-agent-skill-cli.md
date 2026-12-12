# 本地 Agent 调用建模平台（独立 Skill + 零依赖 CLI）— 实现计划

规格：`docs/superpowers/specs/2026-12-12-agent-skill-cli-design.md`

## 任务

全部是新增文件，不改任何原有代码、配置与文档：

1. **`skills/wind-modeling/scripts/wind_modeling.py`**：零依赖 CLI（配置 / HTTP / `scan` 用的源码规则 / 任务 / 命令 / 参数解析）
2. **`skills/wind-modeling/SKILL.md`**：给 agent 的说明（分工、标准流程、护栏、退出码）
3. **`skills/wind-modeling/references/commands.md`**：完整命令、输出字段、退出码与错误码
4. **`skills/README.md`**：三个 skill 的分工、安装与同步约定
5. **`tests/test_wind_modeling_skill.py`**：单测 + 与平台规则一致性 + ASGI 契约测试

## 关键设计决策

- **D1 传输层可注入**：`HubClient(transport=...)`，默认 `urllib`；测试用假传输层或 ASGI 传输，不占网络端口。
- **D2 multipart 手工拼接**：文件名按 UTF-8 原始字节写入 `filename`（Starlette 按 charset 解码，不做百分号解码）；
  Content-Type 带 `charset=utf-8`。
- **D3 退出码**：0 成功 / 1 任务失败或服务端错误 / 2 用法、护栏与平台拒绝请求（400·422）/ 3 等待超时 /
  4 服务端拒绝访问（401·403·404）/ 5 已取消 / 6 不可达；Ctrl+C 为 130。
- **D4 日志截尾**：服务端只有「从某序号往后取」，`--tail N` 由 CLI 按 5000 条分页取完后截尾；先按 `--level` 过滤再截尾。
- **D5 覆盖保护**：先全量比对再落盘；内容相同不算冲突；有冲突时整批不写、退出码 2，`--overwrite` 才替换。
- **D6 提交不解析源码**（第三轮改定，撤销本地预检）：`run` / `submit` 只换算建模机 id 并把文件原样上传，
  规则由平台校验（400 / 422 → 退出码 2）。`scan` 的模型类解析照平台规则重写，`tests` 里有两者一致性的测试。
- **D7 `scan` 是独立命令**：不在建模流程里，`run` / `submit` 不调用它，也不接受按识别结果提交的参数。
  模型类 = 带 `@GenAsPersistable` / `@GenAsBinaryLink` / `@GenAsUnPersistable` 注解的手写 `.java`；
  先去注释再匹配；`related` 只是提示。
- **D8 建模机解析**：`--worker` 接受 id / label / yaml id；不自动挑机器；离线或停用仍提交但明确提示不改派。
- **D9 本机记录**：`history.json` 只追加本机 `submit` 成的任务；`cancel` / `retry` 对不在记录中的任务退出码 2。
- **D10 `wait` 的时钟与休眠可注入**：测试不真等。
- **D11 skill 源即安装源**：`skill install` 从脚本上一级目录整目录拷贝；测试加载脚本时不写字节码，不在 skill 目录留缓存。

## 验收

- [x] `pytest -q` 全绿：279 个（原有 248 不改即通过 + 新增 31）
- [x] 本 skill 未改任何已跟踪文件，只新增文件；未提交（期间出现的前端国际化提交 `dcc6245` 不是本 skill 的）
- [x] 脚本只 import 标准库、不 import 平台包（测试断言 + `python -I -S` 下可运行）
- [x] 识别与建模流程解耦：`submit` / `run` 拒绝 `--models` / `--unmodeled`；文件原样上传；
  `SKILL.md` 标准流程不含 `scan`
- [x] 真实 HTTP 端口端到端（解耦前跑的）：提交 → 超时 3 → 等待并下载 → 重复下载幂等 → 覆盖保护 2 →
  日志 / 记录 / 取消 / 护栏
- [x] 公网真实建模：`MPMDrawing.java` 单文件，任务 `01M9NGN5G6G1J2F3ASHNKJHJ2J` 为 `succeeded`，
  取回 13 个文件。另发现包级 SQL 脚本带入了未上传的类（平台侧问题，见规格「验证结果」，未处理）
- [x] `skill install`：`--project` 与多个 `--target`、重复安装整目录替换、目标目录被占时拒绝（临时 home 下验证）
- [ ] 在真实 agent 里用自然语言走完整流程
- [ ] Python 3.8–3.12 实际运行（目前只有静态核对）

## 实施记录

- 2026-12-12：按第一轮选择（随包分发）写了平台包内的 CLI 与入口，改了 `pyproject.toml` 与 `class_parser.py`。
- 2026-12-13：对照用户方案后调整——撤销对两个原有文件的改动，CLI 迁出平台包并合并为零依赖单文件脚本，
  按方案补 `scan`、覆盖保护、默认公网地址，修正与 windchill-cli 的分工。
- 2026-12-13：测试过程中修掉脚本的两个真实缺陷——`logs --follow` 漏收尾日志；预检无效的文件仍被上传。
- 2026-12-13（第三轮）：按用户定位解耦——`run` / `submit` 去掉 `--models` / `--unmodeled` 与本地预检，
  改为原样上传、由平台校验；新增 `_exit_code_for`（400 / 422 → 退出码 2）；`scan` 保留为独立的可选命令；
  SKILL.md、commands.md、skills/README.md 同步。
- 2026-12-13（第三轮）：解耦时把 `_exit_code_for` 误插进了 `HubClient` 类体中间——语法能过，但类里后面的十几个方法
  成了不可达代码。重跑测试前核对类结构时发现，已挪到类之前并恢复方法。
- 2026-12-13（第三轮）：全量 279 个通过；公网实测任务的结果已取回。
- 2026-12-13：用户审核后确认提交并推送。
