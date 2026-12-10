# 本机离线工具包建模机（kind=local）

日期：2026-11-02  
状态：已定稿

## 定稿选项

| # | 议题 | 定稿 |
|---|------|------|
| 1 | 登记方式 | **A** 写进 `modeling.servers.yaml`（`kind: local` + `toolkit_root`），启动同步进 workers；UI 只展示/启停/排队，不现场配路径 |
| 2 | 执行方式 | **A** 黑盒调用工具包根目录 `modeling.ps1 <模型.java…>`；成功后把包根 `dist\` 拷到任务 `result_dir` 供现有下载 API 使用 |
| 3 | 并发 | 与现网一致：一机一任务（`attach_job`）；同一 `toolkit_root` 另加文件锁防配置重复指向 |
| 4 | 多版本 | 多个工具包目录 → yaml 多条 → 多台建模机 |
| 5 | 健康探测 | 检查 `toolkit_root/modeling.ps1` 与 `toolkit_root/windchill/bin/tools.xml` 是否存在 |
| 6 | 包前缀清理 | 对 local 节点清理 `toolkit_root/windchill` 下四棵子树（与 SSH 同语义）；任务结束依赖 `modeling.ps1` 自清理，不再走 SSH `cleanup` |

## 背景

离线工具包（例：`D:\vm\windchill-model-toolkit-11`）把 Windchill 建模运行时拆到本机，不需要联机虚拟机。入口见工具包 `README.md`：

```powershell
cd <工具包根>
.\modeling.ps1 <模型目录或.java>
# 成功：OK -> dist\
```

产物布局与现网 collect 一致（`src` / `src_gen` / `codebase` / `db/sql3`），可直接进入 Hub `results/{job_id}/` 打 zip 下载。

## 目标

- 新增建模机类型 `kind=local`，调度/排队/指定建模机/启停/下载与 ssh、agent **同一套 UI 与状态机**。
- Hub（本机 Windows）直接调工具包命令拿产物，不 SSH、不跑 Agent。
- 不支持同一工具包并发（目录冲突）。

## 非目标

- 不在 UI 里配置 `toolkit_root`（1A）。
- 不复刻四步 SSH 流水线到本地 ant（2A：黑盒脚本）。
- 不要求 Linux Hub 跑 `modeling.ps1`（local 节点假定 Hub 在 Windows；非 Windows 探测为 offline）。
- 不改 Agent 协议。

## Yaml 契约

```yaml
servers:
  local-wc11:
    kind: local
    label: "本机 WC11 离线包"
    toolkit_root: D:/vm/windchill-model-toolkit-11
    wc_versions: ["11.0"]   # 建议显式；省略则从 toolkit_root 路径推断
    concurrency: 1          # 强制按 1 入库
    enabled: true
    # os: windows           # 默认 windows
```

规则：

- `kind` 省略或 `ssh` → 现有 SSH 字段校验（`host`/`user`/`wt_home`）。
- `kind: local` → 必填 `toolkit_root`；不要求 `host`/`user`/`password`。
- 入库 `wt_home` = `toolkit_root/windchill`（可被显式 `wt_home` 覆盖，一般不需要）。
- `source_key` = `local:{yaml_id}`；`secret_ref` = `servers.yaml:{yaml_id}`。
- yaml 删除 → 与 ssh 一样 `enabled=false`。

## 执行流

```mermaid
sequenceDiagram
  participant Sched as Scheduler
  participant Local as LocalExecutionBackend
  participant PS as modeling.ps1
  participant Dist as toolkit/dist
  participant Res as results/job_id

  Sched->>Local: submit(ExecutionTask)
  Local->>Local: prepare 校验工具包
  Local->>Local: upload 步骤仅确认 upload_dir 内 .java
  Local->>PS: powershell -Command "& modeling.ps1 -ModelJava @(javaFiles...)"
  PS->>Dist: 重建 dist
  Local->>Res: 拷贝 dist 树
  Local->>Sched: on_finished
```

步骤映射（前端进度条不变）：

| JobStep | local 行为 |
|---------|------------|
| prepare | 校验 `modeling.ps1` / JDK / `tools.xml`；获取 toolkit 文件锁 |
| upload | 扫描 `upload_dir` 下手写 `*.java`（跳过 `_*.java`）；无文件则失败 |
| generate | 子进程调用 `modeling.ps1`，stdout/stderr → 任务日志 |
| collect | 将 `toolkit_root/dist` 递归拷入 `result_dir`；校验至少有 ClassInfo / create table sql |

取消：终止子进程树；释放锁。

## 调度与健康

- `WorkerKind.LOCAL`；`Worker.is_stale` 与 ssh 一样不依赖心跳。
- `backends["local"] = LocalExecutionBackend`；`supports(kind==local)`。
- 健康探测：非 busy 的 local 节点检查路径存在性（及 Hub `os.name == "nt"`）；写 `online`/`offline`。
- 启停：启用时若路径可用可标 online（与 ssh 启用即 online 类似，后续由探测定夺）。

## 清理

- **任务结束**：不调用 SSH `cleanup`；`modeling.ps1` 成功路径已清 windchill 工作区。失败残留由下次成功跑或手动清理处理。
- **管理员「立即清理」**：local 分支在本机 `wt_home`（即 `toolkit/windchill`）按站点前缀删四棵子树目录。

## UI

- `kind_label`：`本机工具包`
- 心跳列：与 ssh 一样显示 `—`
- 删除提示：若仍在 yaml，下次同步会再出现
- 工作台下拉：`（本机）` 区分来源
- 远程包清理文案可保留；local 一并参与

## 测试要点

- yaml 解析 local / 缺 `toolkit_root` 报错 / ssh 兼容
- `sync_managed` 创建 `local:*`、删除禁用、与 ssh 共存
- LocalExecutionBackend：mock 子进程成功时拷贝 dist；取消杀进程
- mapping / 健康探测分支
