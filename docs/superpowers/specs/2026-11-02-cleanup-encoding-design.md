# 远程清理保证 + 源码编码（UTF-8 / GBK）

日期：2026-11-02  
状态：已定稿

## 背景与定稿选项

| # | 议题 | 定稿 |
|---|------|------|
| 1 | 清理范围 | **B**：`RESULT_TEMPLATES`（含 `src/.../*.java` 上传源） |
| 2 | 何时清理 | **失败与成功都清**（含取消） |
| 3 | 清理失败 | **B**：任务仍按原结果结束，额外标「清理失败」警告给前端 |
| 4 | 编码来源 | **自动检测上传文件**；多文件编码不一致 → 提交报错 |
| 5 | 编码取值 | **仅 `utf-8` / `gbk`** |
| 6 | 现象 | **A**：主要为 WT_HOME 残留 |

## 问题

1. **远程残留**：流水线在 prepare / upload / generate 任一步失败或成功结束后，**不会**再清 WT_HOME 上本次类文件；下次同名类虽靠 prepare 再清一轮，半成品与源文件仍可能污染建模机。
2. **源码编码**：ant 命令写死 `-Dencoding=utf-8`；类名解析也按 UTF-8 读。GBK 源文件在中文 Windows 建模机上常见，会导致编译失败或乱码。控制台输出解码已有 UTF-8→GBK 回退，不在本需求范围。

## 目标

1. 每次任务在流水线结束后（成功 / 失败 / 取消）对远程做 **best-effort 清理**，范围与 prepare 删文件清单一致（含上传的源 `.java`）。
2. 清理失败不覆盖原任务结果；写入 `cleanup_warning`，日志 warning，详情页展示警告条。
3. 提交时自动判定全部 `.java` 为 `utf-8` 或 `gbk`；不一致则 400 拒绝；贯通到 ant `-Dencoding` 与类名解析。

## 远程清理

### 时机

`ModelingRunner.run` 在四步结束后（含中途失败 / 取消）**始终**执行一次远程清理，再返回 `RunResult`。  
不新增正式 `JobStep`（避免前端步骤机复杂化）；日志 step 记为当前步或 `cleanup`。

### 范围

复用 `prepare_file_rel_paths(model_classes)` → `remove_file_cmds`（仅文件、幂等）。  
`RESULT_TEMPLATES` 已含 `src/{package}/{Class}.java`，覆盖「上传源 + 生成物」。

成功路径也清：产物已通过 collect 拉回 Hub/Agent 本地；WT_HOME 不留本次类文件。

### 失败策略

- 清理异常或命令失败 → 记日志 warning，`RunResult.cleanup_error` 非空。
- 任务 `ok` / `error` / 终态不变；`jobs.cleanup_warning` 写入可读文案。
- 前端详情：`cleanup_warning` 用 warning 横幅（与 `error` danger 横幅并列）。

### 协议 / 回调

- `RunResult` 增加 `cleanup_error: Optional[str]`
- `on_finished(..., cleanup_warning: Optional[str] = None)`
- Agent `job.result` 增加可选 `cleanup_warning`
- SSH / Agent 两条路径行为一致

## 源码编码

### 检测规则（提交时）

对上传目录每个有效 `.java`：

1. 纯 ASCII → `ambiguous`（汇总时中立）
2. 合法 UTF-8 且含非 ASCII → `utf-8`（即使 GBK 也能解出乱码，仍记 utf-8）
3. 仅 GBK 合法 → `gbk`
4. 皆不可 → 该文件报错，整单拒绝

汇总：

- 明确 `utf-8` 与明确 `gbk` 并存 → **不一致，400**
- 仅有 `gbk`（可夹杂 ASCII）→ 任务编码 `gbk`
- 仅有 `utf-8` 或全 ASCII → 任务编码 `utf-8`

### 贯通

| 位置 | 行为 |
|------|------|
| `POST /jobs` | 检测；失败清上传目录并 400；成功写入 `jobs.source_encoding` |
| `extract_model_classes` / `get_java_class_full_path` | 按检测编码读（或接收显式 encoding） |
| `ModelingSession` / `modeling_config` | `encoding: utf-8\|gbk` |
| `generate_code` | `-Dencoding={encoding}`（不再写死 utf-8） |
| SSH `build_session` | 从 job / task.extra 注入 |
| Agent `job.assign` | `options.encoding`；无则对本地 src **再检测一次**（兼容旧 Hub） |

CLI：未指定时对 `local_root` 自动检测；可加 `--encoding` 覆盖（可选，实现时若成本低则带上）。

### 不做

- 不支持 `gb2312` / 自定义编码名
- 不做任务内混编转换
- 不改控制台 `decode_bytes` 策略

## 数据模型

schema **v8**：

- `jobs.source_encoding VARCHAR(16) NOT NULL DEFAULT 'utf-8'`
- `jobs.cleanup_warning TEXT NULL`

`job_to_dict` / `JobOut` 透出这两个字段。

## 测试要点

- Runner：成功 / 失败 / 取消后都会调用清理；清理失败时 `ok` 不变且带 `cleanup_error`
- 编码检测：纯 UTF-8、纯 GBK、ASCII→utf-8、混编拒绝、坏字节拒绝
- `generate` 命令串含正确 `-Dencoding=`
- 提交 API：混编 400；一致时 `source_encoding` 落库

## 非目标

- 不清同包其它无关类文件（仍只删本次类清单）
- 不改调度占用 / 建模机 busy 释放逻辑（本问题根因是 WT_HOME 残留，非 Agent 卡死）
