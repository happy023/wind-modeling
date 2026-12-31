# Linux 公网部署与验收

适用于 10.2、11、12.1 三套本机离线工具包。默认允许游客提交 Java。按单 Hub 进程、Nginx 与 Hub 同机、站点挂载在根路径设计。启用前确认工具包和依赖的对外服务授权。

## 升级前

1. 备份数据库、配置和需要保留的结果。停止旧服务后升级代码和三套 modeling.sh，避免旧脚本忽略堆参数。启动自动迁移至 schema 10，新增 admissions 表和任务保留标记。旧任务首次手动重试后才进入清理范围。
2. 以运行 Hub 的非特权账号配置 Bubblewrap、unzip、对应 JDK、systemd 用户管理器和 cgroup v2。建议用用户服务运行 Hub，确保服务账号退出登录后仍有用户管理器且 cpu、memory、pids 已委派。在与服务相同的环境、仓库根目录执行以下检查。

   ```bash
   bwrap --unshare-all --die-with-parent --cap-drop ALL --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib64 /lib64 /usr/bin/true
   systemd-run --user --scope -p CPUQuota=200% -p MemoryMax=2048M -p TasksMax=256 -p RuntimeMaxSec=120s python3 -I src/wind_modeling/execution/check_scope.py 200 2048 256 /usr/bin/true
   ```

   只有两条命令均成功再开放流量。默认检查实际 cgroup 上限，未生效时任务失败。SYSTEMD_SCOPE=false 会关闭这层硬限制，仅适用于已有等效外部隔离的环境。每任务独立建模目录，Ant 在 bwrap 中运行。工作目录大小按 POLL_SECONDS 抽查并在退出时复查，可能瞬时超限。建议 TMPDIR 指向有文件系统硬配额的独立分区，按所有本机并发槽之和预留宿主机容量。
3. 合并 [完整环境变量示例](../deploy/security.env.example) 到工作目录 .env，保留自己已有的凭据和路径。变更后重启 Hub。建模机各自 concurrency 仍在 modeling.servers.yaml 中设置，所有任务必须指定目标，离线等待，失联不改派。
4. 将 [http 片段](../deploy/nginx-http.conf) 引入 Nginx http 块，将 [站点片段](../deploy/nginx-site.conf) 合并至已有 HTTPS server 块，替换原 location / 的代理设置，避免重复声明。保留证书、域名和 HTTP 到 HTTPS 的跳转。先运行 nginx -t 再重载。Hub 只监听回环，Uvicorn 只信任本机代理。前面另有 CDN 时仅对受信任的代理网段还原真实地址。反代和应用限额各自生效，调整请求大小或频率时同步修改两处。日志路径需存在且可写，原始 IP 日志由运维设置权限、轮转和保留期限。

## 限额

统一前缀为 WIND_MODELING_SECURITY__，角色名再加两个下划线和配置键。例如 WIND_MODELING_SECURITY__GUEST__RUNNING=1。下表均为默认值。

| 键 | 游客 GUEST | 用户 USER | 管理员 ADMIN |
|---|---:|---:|---:|
| RUNNING / QUEUED | 1 / 1 | 2 / 3 | 10 / 10 |
| MINUTE / HOUR / DAY | 2 / 10 / 20 | 5 / 30 / 100 | 20 / 0 / 0 |
| FILES / FILE_KIB / TOTAL_KIB | 10 / 512 / 2048 | 50 / 2048 / 10240 | 100 / 5120 / 20480 |
| TIMEOUT 秒 | 120 | 300 | 600 |
| SOURCE_HOURS / RESULT_HOURS | 1 / 24 | 24 / 168 | 24 / 168 |
| LOG_HOURS / RECORD_HOURS | 24 / 168 | 168 / 720 | 168 / 720 |

- 分钟、小时和日分别为滚动 60、3600 和 86400 秒，频率或次数设 0 可关闭对应业务窗口。成功入队与手动重试计入原任务归属及本次请求 IP，取消和删除不退回。游客按浏览器标识估计，清除 Cookie 后仍有 IP 限制。IP_MINUTE 同时限制单进程提交请求尝试次数，失败请求占用入口频率，不扣成功额度。API_MINUTE 包含查询和轮询。Nginx 另有限速、突发量及连接上限，企业共享出口可适当放宽。
- 队列上限约束新提交和手动重试，恢复中的任务保留原节点。跨节点累计派发中、运行中和取消中任务。上传额度、超时和平台全局上限取较小值，REQUEST_KIB 包含表单开销。无明确请求长度的直接上传返回 411。容量不足返回 503，超频返回 429，源码过期重试返回 410。
- LOCAL_ACCESS 默认 public，REMOTE_ACCESS 默认 admin，覆盖 SSH 和 Agent。可设 public、user、admin。WORKER_ACCESS 用管理端的建模机 ID 覆盖，WORKER_USERS 的账号 ID 白名单优先，管理员始终可用。使用 JSON 整体赋值保留 ID 大小写。权限收紧后已排队任务仍留在原队列，管理员可以取消。

  ```dotenv
  WIND_MODELING_SECURITY__WORKER_ACCESS='{"节点ID1":"user","节点ID2":"admin"}'
  WIND_MODELING_SECURITY__WORKER_USERS='{"节点ID3":["用户ID1","用户ID2"]}'
  ```

## 清理与审计

每 300 秒检查数据盘及临时盘。80% 记录警告，90% 将检查间隔缩至 30 秒，95% 或剩余空间低于 1024 MiB 暂停接收和派发，运行中的任务继续。只清理已到期的终态数据。时间从任务结束计算，输入、结果、日志的保留时间可以设为 0，表示下一轮清理。记录到期时一并删除关联数据。原始上传件和结果 src 副本同批清理，生成源码、字节码、任务日志也可能含敏感信息，请按业务需要配置相应保留期。定时删除不会自动清理外部备份或回收数据库已分配的文件空间。

应用日志检索 wind_modeling.security，可查路由模板、状态码、客户端地址摘要、拒绝原因、清理和磁盘告警。admissions 表按 AUDIT_DAYS 保存接收流水，默认 30 天，包含任务 ID、归属标识、IP 摘要和时间。IP 摘要仍按敏感数据保护。应用日志使用现有文件轮转策略。公开隐私说明应披露处理用途和期限。

## 上线验收

在预发布环境分别指定三台节点提交各自 examples/ExampleItem.java，确认 class、ClassInfo 和 SQL 可下载。使用同一浏览器跨节点提交，验证超额等待、其他用户可执行、取消后重试仍计数。验证非授权节点不可见且直接提交被拒绝。用临时数据目录缩短保留期，核对清理和重试结果。上线后观察真实模型耗时、超时次数、429、503 和磁盘告警，再按业务量调参。

## 兼容旧版 Linux

全站运行名额由 WIND_MODELING_SECURITY__RUNNING_TOTAL 控制，默认 50。派发中、运行中和取消中均占用名额。两核小内存共享主机建议先设为 1。

systemd 239 和 cgroup v1 可显式设置 WIND_MODELING_SECURITY__LEGACY_SYSTEM_SCOPE=true，使用系统级 scope 和 GNU timeout。服务需要创建系统作用域的权限。启动工具包前校验 cpu、memory、pids 三个控制器的实际限制。保持 SYSTEMD_SCOPE 开启。兼容模式不提供额外的账号隔离。

手工发布时若用 systemd 的 PYTHONPATH 和 BindReadOnlyPaths 指向独立目录，后续切回自动部署前需确认 master 包含本版功能，移除这两类路径覆盖，保留资源配置并执行 daemon-reload 和服务重启。切勿在路径覆盖生效时删除发布目录。

### 自动部署时保留限额

将线上生效的 WIND_MODELING_SECURITY__ 配置单独保存在 /etc/wind-modeling/security.env，权限 0600。在 /etc/systemd/system/wm-server.service.d/guard.conf 的 [Service] 段配置 EnvironmentFile=/etc/wind-modeling/security.env。修改环境文件后重启服务，修改单元配置还需 systemctl daemon-reload。deploy/guard-small-host.conf.example 给出小内存旧系统的六项参数示例，使用环境文件时将相应值写入该文件即可。

Git 自动发布只更新项目目录和 Python 包。保留上述两个外部文件及 Nginx 站点配置，升级后检查服务健康、建模机状态和实际资源限制。不要将账号或凭据写入版本库。
