# 缺陷修复实施计划（2026-12-08）

对应审查报告：`docs/reviews/2026-12-08-code-defect-review.md`（61 项：C4 / H20 / M23 / L14）。
用户指示「帮我改」→ 修复全部确认缺陷，保持 pytest 全绿；**不创建 git commit**。

## 批次与分工

| 批次 | 内容 | 负责 |
|---|---|---|
| A | 测试基建：H-20 边界测试改子进程；M-23 retention 测试指定建模机 | 主审 |
| B | 安全 P0：C-1/C-2/H-11/H-12/H-13/H-17/H-18/M-2/M-4/M-5/M-8/M-9/M-10/M-20(后端)/L-1/L-3/L-4/L-5/L-9/L-10 | 主审（C-2 的 platform/class_parser 部分归 ENG） |
| C | 调度/状态机 P1：C-3/C-4/H-1/H-4/H-5/H-14/H-19/M-6/M-7/M-11/M-12/M-1(Hub侧)/L-2 | 主审 |
| D | 引擎/本机执行 P2：H-6/H-7/H-8/H-9/H-10/M-13/M-14/M-15/M-16/M-17/C-2(platform+class_parser) | 子代理 ENG |
| E | Agent 运行时：H-2/H-3/M-3/M-1(Agent侧) | 主审 |
| F | 前端：H-15/H-16/M-18/M-19/M-20(前端)/M-21/M-22/L-11/L-12 | 子代理 FE |
| G | 其余 Low：L-6/L-7/L-8/L-14 + 全量回归 + 报告修复状态回写 | 主审 |

文件所有权（避免并行冲突）：
- ENG 只改：`engine/executor.py`、`engine/steps.py`、`engine/platform.py`、`services/class_parser.py`、`execution/local_backend.py`、`execution/linux_toolkit.py` 及其对应测试。
- FE 只改：`static/js/**`、`static/landing.html`（不改任何 .py）。
- 其余全部归主审。

## 关键设计决策（一次写全）

### D1 节点占用-任务代际（C-3/C-4/H-1/H-14/H-19）
1. `workers.detach_job(session, worker_id, *, job_id=None, status=None)`：传 job_id 时 WHERE 追加 `current_job_id == job_id`（守卫式释放）。
2. `on_finished/on_lost/_fail_job`：**先条件 transition，成功后才 detach（带 job_id 守卫）**；transition 失败说明任务已被他方收敛，不得动节点。
3. `_start_job`（H-1）：attach 成功但 transition 失败 → **同一写事务内 detach 回滚**；`increment_attempt` 移到 transition 成功之后。
4. `_enforce_timeouts`（C-3）：超时先 `backend.cancel(job_id)`；判 FAILED 后**仅当 `backend.is_running(job_id)` 为假才 detach**；仍占用则留给新巡检 `_release_stale_workers` 释放。
5. 新巡检 `_release_stale_workers`：busy 节点的 current_job_id 对应任务已终态/不存在（且非 cleanup 占位、backend 不在跑）→ 守卫 detach。兼作 H-1 的第二道自愈。
6. DISPATCHING 宽限（H-19）：重排前查 `backend.is_running(job_id)`；在跑 → `backend.cancel` 并跳过本轮重排（等执行端真正退出）；ssh_backend `_running` 值携带 token，回调转发前校验「本线程 token 仍是该 job 的当前 token」，旧代际回调一律丢弃（on_log/on_step/on_finished）。
7. health 回写（H-14）：改条件更新 `WHERE current_job_id IS NULL`（新增 `set_status_if_idle`），忙碌节点一律不改状态。

### D2 协议签名与防重放（H-18/M-2）
- `sign_job` 增 `payload_sig`：HMAC(worker_key, canonical_json(业务字段)+job_id+expires)；hub 下发时同时携带旧 `sig`（兼容旧 Agent）与新 `payload_sig`。
- **新 Agent 强制要求 payload_sig**（缺失/不符即拒单并回 job.result(ok=False)）；旧 Agent 忽略新增字段继续用旧 sig（无法远程修复，文档注明需升级）。`job.cancel` 同样加签。
- 防重放：Agent 本地持久化最近已执行 job_id（上限 500，`~/.wind-modeling-worker/executed_jobs.json`），接单前查重。
- 协议版本保持 v1（增量字段，旧端可解析）。

### D3 路径安全（C-1/C-2/H-17/M-10）
- `sanitize_rel_path`：按 `/` 切段后丢弃 空段/`.`/`..`/`^[A-Za-z]:$` 盘符段/裸 `:`/点前缀段；docstring 与行为对齐。
- 新增 `safe_join(root, rel)`：resolve 后 `is_relative_to` 校验，越界抛 UploadError。用于 store_uploads、gateway blob.get/blob.begin、runtime blob.begin。
- runtime blob.begin：`job_id == self.current_job` 且匹配 `^[A-Za-z0-9_-]+$`，否则拒收。
- C-2：platform.py Linux 分支一律 `shlex.quote`（安全路径 shlex 不加引号 → 现有测试期望不变）；class_parser 回退 `path.stem` 必须匹配 Java 标识符 `^[A-Za-z_$][A-Za-z0-9_$]*$`，否则拒绝该文件（warn+skip）。

### D4 凭据暴露（H-11/H-12/L-4）
- `settings.redact_dsn()`：去 userinfo（`scheme://***@host/db`），public_dict 与 --init-db 日志共用。
- gateway 配对 note 只留注册码尾 4 位。

### D5 停用节点（H-13）
- 密钥认领：`row.enabled=False` → 拒绝握手（PairingError「节点已停用」）；不再无条件 enabled=True。
- `workers.heartbeat`：status 回 online 用 CASE WHEN enabled（停用节点保持原状态）。
- registry upsert 同模式尊重 enabled；`POST /workers/{id}/enabled` 停用时同步 `gateway.drop_session`（路由改 async）。

### D6 引擎执行正确性（ENG 负责）
- `_send_and_wait` 返回 (output, completed)；超时 → execute_command 返回失败「命令超时」。
- ant 结果正向确认：输出必须含 `BUILD SUCCESSFUL`（Windows 管道批量按命令数计数）。
- collect：`ClassInfo.ser` 与 `create_*_Table.sql` 任一下载失败 → 步骤失败；其余模板仍 warning。
- 提示符误判（M-14）：marker 命中后做 ~0.3s 静默确认，期间再来数据则继续等（消除块边界假命中）。
- 解码（M-15）：首批输出探测 utf-8/gbk 后用 `codecs.getincrementaldecoder` 流式解码（跨块状态）。
- Windows exec（H-8）：stderr 用线程并发读；try/finally 关闭 channel。
- SFTP 下载 connect 加 timeout=10/banner_timeout=15/auth_timeout=15（M-16）。
- linux_toolkit（H-9）：接收 encoding 参数（argv `--encoding`），按其读源码，ant 加 `-Dencoding`。
- local 取消（H-10）：Windows `taskkill /T /F /PID`，Linux `start_new_session+killpg`；Popen 赋值加锁 + 启动后复查 cancel；cancel() 主动杀树（静默进程也能停）。
- SIGTERM（M-13）：linux_toolkit 注册 handler 转 SystemExit 走 TemporaryDirectory 清理；build 开始清扫残留 tmp*。
- 陈旧锁（M-17）：FileExistsError 时读锁内 pid，跨平台判活（Windows 用 ctypes OpenProcess，**禁止 os.kill(pid,0)**），死进程 → 删锁重试一次。

### D7 Agent 运行时（H-2/H-3/M-3/M-4/M-8）
- outbox 重设计：`self._loop` + 实例级 `asyncio.Queue`；工作线程 `loop.call_soon_threadsafe(q.put_nowait, item)`；pump 纯 async get（可取消、无线程泄漏）；断线期间队列保留，重连后继续投递。
- 活动 socket 引用 + connected Event：`_send_json` 断线时等重连（超时 300s）再发；`current_job` 只在 `_job_task` finally 清；结果/日志跨重连可达。
- gateway 顶替会话：继承 `previous.current_job_id` 与 pending_blob。
- 拒单/忙/签名无效一律回 `job.result(ok=False, error=原因)`；gateway 增加 MSG.ERROR 分支（记日志）。
- blob.end 用 pending 内记录的 job_id + `_owns` 校验（M-4）。
- blob 配额（M-8）：单文件 ≤ max_upload_bytes、单任务累计 ≤ max_job_bytes，超限关闭句柄并 on_finished(ok=False)。
- Agent 侧 cleanup 忙标志（M-1）：cleanup 运行期间拒单（回 job.result 忙碌）。

### D8 Hub 清理互斥（M-1）【实施中修订】
- 原设计用 `attach_job(worker_id, "cleanup:<id>")` 占位——实施中发现
  `workers.current_job_id` 有 **FK→jobs.id**（models.py:64-65），占位 token 违反外键。
- **修订**：新增 `WorkerStatus.CLEANING` 状态（无需迁移）：
  - `try_start_cleaning`：条件更新（enabled + 无占用 + status∈{online,busy}）原子占用；
  - `attach_job` WHERE 排除 cleaning → 清理与派发互为竞争条件，谁先提交谁生效；
  - `finish_cleaning`：仅当仍处 cleaning 才恢复 online（不覆盖管理员停用）；
  - 心跳 CASE 与 `set_status_if_idle` 均不覆盖 cleaning；health 快照跳过 cleaning 节点。

### D9 数据生命周期（M-6/M-7）
- retention/delete_terminal：**先写事务内条件删行**（WHERE id AND status IN 终态[AND finished_at<阈值]），rowcount=0 跳过；提交后再 best-effort 删文件，失败记警告不回滚。
- retention 增加孤儿目录清扫（DB 无对应任务且超龄的 uploads/results 目录）。
- retry/requeue  transition 到 QUEUED 时重置 `cancel_requested=False`（H-5，在 jobs.transition 内统一处理）。

### D10 认证与限流（M-5/M-9）
- register 拒空/纯空格密码并设最小长度 8；与改密一致。
- 邀请码 `secrets.token_urlsafe(16)`（≥128bit）；默认有效期 168h（ttl_hours=None 时）。
- 新增 `services/rate_limit.py`：进程内滑动窗口，login 按 IP+用户名、register 按 IP 限速（失败计数，超限 429）；单进程部署适用（文档注明）。

### D11 前端（FE 负责）
- 历史日志循环翻页追平（REST since_seq 分页）→ 用最后 seq 初始化 socket.lastSeq → connect；appendLine 按 seq 去重兜底。
- loadJob 快照比较（updated_at/终态保护）旧数据不回写；列表页请求序号 + 闭包 host 渲染，cleanup 置 aborted。
- gitee href 仅 http(s)；剪贴板三处 try/catch+降级；onJob 补 renderTimeline；close code 4004 停止重连并提示；目录拖拽用 webkitGetAsEntry 递归（保留相对路径上传）或如实改文案（二选一，优先实现）。

### D12 其余 Low
- L-1 pairing：offered 逐版本须被 allowed 覆盖（all），`*` 不得通过受限码。
- L-2 `_aware(_to_dt(row.enqueue_ms))`。
- L-3 Windows icacls 收紧 config.json（best-effort）。
- L-5 yaml password 非 str 直接报错提示加引号（先核对现有 modeling.servers.yaml 不受影响）。
- L-6 since_seq accept 后解析校验，非法发 error+close(4000)，钳制 ≥0。
- L-7 WS cancel 失败回 error 帧并记日志。
- L-8 --reload 把 CLI 覆盖写入 WIND_MODELING_* 环境变量传给子进程。
- L-9 SSH TOFU：新增 known_hosts 落盘（平台用 data/ssh_known_hosts；库层可选参数，缺省行为不变），首连记录指纹、之后 RejectPolicy 校验。
- L-10 删除死代码 read_upload。
- L-14 更新 ARCHITECTURE.md（config.py/api.py 描述）、清理无主 .pyc。
- M-11 transition 按**实际当前状态**校验领域跃迁（读行→can_transition→条件更新）。
- M-12 迁移用 inspector 判存在性，只豁免重复对象错误，其余上抛阻止版本推进。
- M-20 后端 ContactIn 校验 http(s)。

## 验收
1. 全量 pytest 绿（含新增回归测试：取消竞态回滚、sanitize 根段/盘符、shlex 注入、collect 关键产物、超时失败、cancel_requested 重置、停用拒绝、DSN 脱敏、邀请码熵/空密码）。
2. 每项修复在审查报告追加「修复状态」列/附录。
3. 不创建 commit；engine 改动遵守 ARCHITECTURE 改动纪律（session 五函数返回值结构不变、双平台命令拼法集中 platform.py）。

---

## 实施记录（2026-12-08 完成）

- **分工变更**：ENG/FE 实现子代理两次启动均立即失败（执行路由故障，无产出），
  全部修复由主审独立完成；文件所有权边界不再适用。
- **结果**：全量 pytest **248/248 通过**（原 228 个 + 新增 20 个回归：
  test_scheduler 3 个、test_security_fixes.py 17 个）。
- **额外发现并修复**（审查报告之外）：`WindchillSFTPUploader` 无 port 参数，
  非 22 端口建模机上传必失败——已补 port 传递（steps.py）。
- **行为变更（需知会用户）**：
  1. 新 Agent 强制校验任务内容签名 `payload_sig`（旧 Hub 不带 → 拒单提示升级）；
     旧 Agent 忽略新增字段仍可运行，但内容防篡改保护需升级 Agent 才生效。
  2. 邀请码默认有效期 7 天（原永不过期）；熵 ≥128bit。
  3. 注册密码最小 8 位；登录/注册限流（10 次/5 分钟、5 次/小时，进程内）。
  4. 停用节点重连被拒绝（原自动复活）；停用时同步断开存量连接。
  5. SSH 主机密钥 TOFU：首连记录指纹到 data/ssh_known_hosts，之后校验。
  6. 执行超时/失联重排前确认执行端已停，节点占用守卫式释放（同机并发红线）。
  7. YAML 密码必须加引号（非字符串直接报错）；现有 modeling.servers.yaml 已核对不受影响。
  8. gitee_url 仅允许 http/https；邀请码 note 只留尾 4 位；/system/info DSN 脱敏。
- **遗留说明**：H-16 采用前端翻页追平方案（服务端 backlog 上限 2000 保留，
  REST 追平与 WS 连接之间的亚秒窗口理论上仍可能漏 >2000 条/秒的极端日志，实际不可达）。
