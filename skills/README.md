# skills（Agent Skill）

本目录放本仓库维护的 Agent Skill，**各自独立**：安装源即本目录，只依赖 Python 标准库，
不需要安装平台包，也不依赖其它仓库的 skill。

| skill | 职责 | 安装方式 |
|---|---|---|
| [`wind-modeling/`](wind-modeling/) | 经**在线建模平台**完成 Windchill 模型建模与产物收集：选建模机与版本、提交、等待、看日志、下载并集成回项目 | 拷贝整个目录到 agent 的 skills 目录，或 `python wind-modeling/scripts/wind_modeling.py skill install` |

## 与其它 skill 的分工

wind-modeling 与关联仓库 windchill-skill 里的两个 skill 相互独立，按需协作，
三者通过 frontmatter `complements` 互相指向：

| skill | 负责 |
|---|---|
| windchill-ext | 模型设计、建模注解怎么写、源码编写指导 |
| **wind-modeling** | 在线建模、任务管理、产物收集 |
| windchill-cli | 部署、编译、重启、运行验证 |

## 安装与同步

```bash
# 通用（ZCode / Codex 等）：~/.agents/skills/wind-modeling
python skills/wind-modeling/scripts/wind_modeling.py skill install
# Claude Code / Cursor
python skills/wind-modeling/scripts/wind_modeling.py skill install --target claude --target cursor
# 项目级：./.agents/skills/wind-modeling
python skills/wind-modeling/scripts/wind_modeling.py skill install --project
```

**改源后必须重新安装**，让安装副本与源保持一致（`skill install` 是整目录替换）。
直接拷贝目录等价：`cp -r skills/wind-modeling ~/.agents/skills/wind-modeling`。

## 使用

```bash
WM=skills/wind-modeling/scripts/wind_modeling.py
python $WM whoami                       # 默认连公网服务 https://wind-modeling.okcode.cn
python $WM config init --url <自建平台地址>
python $WM workers                      # 建模机 id 是一串 ULID；--worker 也可写名称
python $WM run src/ext/app/model --worker <建模机id> --out ./dist
```

`run` / `submit` 不解析源码：给出的 `.java` 原样上传，由平台校验。
`scan` 是可选的独立命令（查项目里有哪些模型类），建模流程不需要它。

CLI 以**游客身份**调用平台：任务进共享游客池、排队优先级低于登录用户。
完整说明见 [wind-modeling/SKILL.md](wind-modeling/SKILL.md) 与
[wind-modeling/references/commands.md](wind-modeling/references/commands.md)。
