---
name: windchill-modeling
description: >-
  经在线建模平台完成 Windchill 模型建模与产物收集：选建模机与版本、提交 .java 模型源码、
  等待排队执行、看日志与失败原因、下载 ClassInfo.ser / src_gen / 建模 SQL 并集成回项目。
  Use when 用户提到拉模、在线建模、建模平台、windchill-modeling、wind-modeling、wind_modeling，
  或要求按某个 Windchill 版本建模并收回产物。模型设计与源码编写指导用 windchill-ext；
  部署、编译、重启、运行验证用 windchill-cli。
complements: [windchill-ext, windchill-cli]
---

# windchill-modeling：经在线建模平台拉模

`scripts/wind_modeling.py` 是平台的客户端 CLI（下文简写 `wind_modeling`），本质是一个 REST 客户端：
只用 Python 标准库，**以游客身份**调用平台接口，不依赖本地 Windchill 环境、建模工具包或 SSH。
默认输出 JSON 到 stdout，进度行走 stderr，错误是 stderr 上的 JSON。

```bash
python <本 skill 目录>/scripts/wind_modeling.py whoami      # 先确认能连上
```

默认连公网服务 `https://wind-modeling.okcode.cn`；自建平台用 `config init --url <地址>` 切换。
完整命令、输出字段与错误码见 [references/commands.md](references/commands.md)。

## 标准流程

1. `wind_modeling workers` —— 选建模机：`available: true` 且 `wc_versions` 对应用户要的版本。
   **没有合适的就问用户**，不要自己挑别的版本。
2. 把用户要建模的文件提交并等结果，**首选 `run`**：

   ```bash
   wind_modeling run <文件…> --worker <id> [--version 11.0] [--out <目录>]
   ```

3. 退出码 0 后读 stdout 的 JSON：`download.out_dir` 是产物目录，`download.files` 是文件清单。

CLI 不解析源码：给的 `.java` 原样上传，由平台校验。文件不符合规则（缺 `package`、编码混用、
超过数量上限）时平台会拒绝，退出码 2，按 stderr 里的 `hint` 处理。

**传什么**

- 传用户要建模的模型类 `.java`。给目录会递归取 `.java`，自动跳过 `target` / `build` / `node_modules`。
  **不要整仓上传**（单任务上限 50 个文件）。
- 模型类引用到的其它自定义类（如 Master / Iteration 成对的类）要一起传，否则建模机上编译不过。
  传哪些以用户的说法为准；用户没说、又拿不准时问用户。

**产物去哪**

- 默认 `./dist/modeling_<任务id>/`，目录结构原样保留：`codebase/**/X.ClassInfo.ser`、
  `src_gen/**/_X.java`、`db/sql3/**/create|drop_*_Table|Index.sql`。
- 要集成回项目就加 `--out <项目根>`（含 `src` / `src_gen` / `codebase` / `db` 的那一层）。
  **默认不覆盖**本地内容不同的已有文件：有冲突时一个文件都不写，退出码 2 并列出冲突文件；
  用户确认替换后才加 `--overwrite`。内容相同的文件不算冲突。

## 退出码 → 动作

| 退出码 | 含义 | 动作 |
|---|---|---|
| 0 | 成功 | 汇报产物目录与文件清单 |
| 1 | 任务失败（`failed` / `lost`） | `logs <id> --level error --tail 80`，把关键报错给用户 |
| 2 | 用法错误，或平台拒绝了请求（缺 `--worker`、文件不符合规则、覆盖冲突、操作非本机任务） | 按 stderr 里的 `hint` 改命令或改文件 |
| 3 | 等待超时，任务**仍在进行** | `wind_modeling wait <id> --out <目录>` 继续；**不要重新提交** |
| 4 | 无权访问（401 / 403 / 404） | 告知用户：游客身份只能访问游客池里的任务 |
| 5 | 任务被取消 | 告知用户 |
| 6 | 平台不可达 | 向用户确认平台地址与网络 |

stderr 里 `error.hint` 是给 agent 的下一步建议，先读它。

## 恢复中断的任务

`run` 被打断（超时、Ctrl+C、会话中断）时平台上的任务照常运行。`wind_modeling jobs` 列出本机提交过的
任务及实时状态，找到 id 后 `wind_modeling wait <id> --out <目录>` 接着等并下载。

## 护栏

- **不要绕过护栏**。`cancel` 必须用户确认后才带 `--yes`。
- **只操作本机提交过的任务**。游客池是所有人共享的：`cancel` / `retry` 遇到 `not_local_job` 就停，
  把情况报给用户；用户明确要求才加 `--force`。只读命令（`get` / `logs` / `results` / `download`）不受限。
- **失败不要盲目重试**：同一任务 `retry` 不超过 1 次，先看日志定位原因。
- **建模机离线就等**：任务会留在队列等这台机，平台不会改派。告知用户，不要换别的机。
- **不删任务**：CLI 不提供删除，也不要引导用户去动别人的任务。

## 汇报

完成后告诉用户：任务 id、状态、产物目录、文件数量；失败时给日志里的关键报错原文。
需要人在网页上看时给 `url` 字段。

## 可选：识别项目里的模型源码

`wind_modeling scan [目录]` 是一个**独立命令**，不在建模流程里，平时不需要用。
只有用户问「项目里有哪些模型类」「哪些还没建模」时才跑它：按建模注解识别类，列出产物现状。
它的输出只是参考，不要据此替用户决定建模时传哪些文件。

## 维护约定

- 源在本仓库 `skills/windchill-modeling/`（`SKILL.md`、`references/`、`scripts/wind_modeling.py`），
  拷贝整个目录到 `~/.agents/skills/windchill-modeling/` 即安装；或
  `python scripts/wind_modeling.py skill install`（默认只装 agents；`--project` 装到当前项目）。
- CLI 脚本名仍为 `wind_modeling.py`（包/命令别名不变）；平台地址与 `~/.wind-modeling` 配置路径不变。
- 遇到说明过时、命令不对、护栏不合理：**改仓库里的源文件**，然后重新安装。
- 不确定命令怎么用时先跑 `wind_modeling <命令> --help`，以 help 输出为准。

## 本地 Java 模型

在项目根运行 wc model list 或 servers。detail、preview、confirm、apply-artifacts 子命令使用 --input 请求.json 或 --input - 从标准输入读取 JSON。
先 preview，再经用户确认后用 confirm 写入。例如 {"mode":"existing","fqcn":"ext.demo.model.Part","additions":[{"name":"note","type":"string","length":100}],"run_remote":false}。
新建时使用 mode=new、package 和 class_name。需要远程建模时必须指定 server_id 且 run_remote=true。产物先暂存，展示清单并经用户确认后才用 apply-artifacts，传入返回的 dist_dir、overlay_root 和选定的 tops。
