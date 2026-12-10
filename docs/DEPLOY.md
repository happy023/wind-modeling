# 部署与运维

## 1. 最小部署

```bash
# 服务器上（Linux / Windows 均可）
pip install "wind-modeling[server]"

cp modeling.servers.example.yaml modeling.servers.yaml
$EDITOR modeling.servers.yaml          # 填 host / 密码 / wt_home / wc_versions

wind-modeling-server --host 0.0.0.0 --port 8080
```

首次启动会自动创建 `data/`（数据库、上传件、结果、日志）并同步建模机清单。

### Agent 分发（部署必做）

用户侧「下载 Agent」打出带 `config.json` 的 Windows zip；Linux/Mac 走「源码自编译」包。部署时至少准备 Windows exe + 源码 zip：

```bash
pip install "pyinstaller>=6.0"
python scripts/prepare_agent_bins.py
```

产物：

| 文件 | 用途 |
|------|------|
| `data/agent/wm-worker-windows-amd64.exe` | Windows 预置 zip |
| `data/agent/wm-agent-src.zip` | Linux / Mac 源码自编译（当前 UI 主路径） |
| `data/agent/wm-worker-linux-amd64` | 可选；有 Docker/CI 时可打，UI 暂不主推 |

也可在有 GitHub 的环境跑 `.github/workflows/build-agent.yml`，把 artifact 拷进 `data/agent/`。

用 systemd 常驻示例：

```ini
# /etc/systemd/system/wind-modeling.service
[Unit]
Description=Windchill modeling platform
After=network-online.target

[Service]
WorkingDirectory=/opt/wind-modeling
ExecStart=/opt/wind-modeling/.venv/bin/wind-modeling-server --host 0.0.0.0 --port 8080
Environment=WIND_MODELING_DATA_DIR=/var/lib/wind-modeling
Environment=WIND_MODELING_LOG_LEVEL=INFO
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Windows 用 NSSM / 计划任务同样可行，命令一致。

## 2. 反向代理（Nginx）

WebSocket 必须显式升级，否则实时日志不可用：

```nginx
server {
    listen 443 ssl;
    server_name modeling.example.com;

    ssl_certificate     /etc/ssl/cert.pem;
    ssl_certificate_key /etc/ssl/key.pem;

    # 上传限制要略大于平台自身的 max_upload_bytes
    client_max_body_size 80m;
    proxy_read_timeout 3600s;      # 建模任务可能跑很久（WebSocket 保活）

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;      # ← WebSocket
        proxy_set_header Connection "upgrade";       # ← WebSocket
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

若挂在子路径下：给平台加 `--root-path /modeling`，前端会自动带上前缀。

## 3. 换数据库（SQLite → PostgreSQL / MySQL）

只改一个环境变量，**不需要改代码或迁移脚本**：

```bash
pip install "wind-modeling[server,postgres]"        # 或 [mysql]

export WIND_MODELING_DATABASE_URL="postgresql+psycopg://user:pw@127.0.0.1:5432/wind_modeling"
wind-modeling-server --init-db                      # 建表（幂等）
wind-modeling-server
```

可移植性由三条纪律保证（详见 `ARCHITECTURE.md`）：不用方言原生 SQL、不用 `FOR UPDATE`、
业务主键统一用应用侧 ULID。

> SQLite 注意事项：默认开 WAL；请把 `data/` 放在本地磁盘（不要放 SMB/NFS 共享目录）。

## 4. 备份与恢复

需要备份的只有 `data/` 一个目录：

- `data/wind_modeling.db` —— 任务、日志、节点、审计
- `data/uploads/<job_id>/` —— 上传的模型源码
- `data/results/<job_id>/` —— 生成结果
- `data/logs/` —— 平台运行日志

```bash
# 热备（SQLite 在线备份，避免直接拷贝破坏一致性）
sqlite3 data/wind_modeling.db ".backup '/backup/wm-$(date +%F).db'"

# 整体归档
tar czf wind-modeling-data-$(date +%F).tar.gz data/
```

## 5. 日常运维

| 场景 | 操作 |
|---|---|
| 建模机换了 IP / 密码 | 改 `modeling.servers.yaml` → `wind-modeling-server --sync-only` |
| 临时不让某台机器接单 | 建模机页面 → 「停用」（不影响在跑的任务） |
| 某版本任务一直排队 | 建模机页面确认是否有该版本节点；或为节点补 `wc_versions` |
| 怀疑有僵尸任务 | 监控页看「执行中」数量与耗时；超时会自动判失败 |
| 清理历史产物 | `result_retention_days`（默认 7 天，每小时自动清理一次） |
| 排查某次拉模 | 任务详情页 → 日志（可搜索）+ 状态变更时间线 |
| 从旧独立脚本迁移 | 见 [`MIGRATION.md`](MIGRATION.md)；离线用 `wind-modeling run` |

平台自身的日志在 `data/logs/wind-modeling.log`（滚动 5 份 × 32MB）。

## 6. 容量估算

| 资源 | 估算 |
|---|---|
| SQLite 文件 | 每个任务约 20–60KB（主要是日志） |
| 上传件 | 每个模型类几十 KB |
| 生成结果 | 典型 50–500KB/任务 |
| 保留 7 天、每天 200 个任务 | 数据目录约 1–2GB |

## 7. 鉴权与安全

### 7.1 登录 / 游客 / 管理员

- **游客**：未登录可用工作台 / 任务 / 建模机（只读）；任务进共享游客池（`owner_user_id` 为空）。
- **登录用户**：仅看自己的任务；排队 `priority=10`（游客为 0）；可发**用户邀请链接**；建模机只读。
- **管理员**：看全部任务；监控页；删终态任务；Agent 配对注册码；建模机启停/能力。

首个（或多个）admin 用环境变量种子（不存在才创建，不改已有密码）：

```bash
set WIND_MODELING_BOOTSTRAP_ADMIN=admin:改成强密码
# 多个：admin:pass1,ops:pass2
```

HTTPS 生产建议：`WIND_MODELING_SESSION_COOKIE_SECURE=true`。

邀请：登录后侧栏「邀请」→ 生成链接 `/#/register?code=…`（无码不可注册）。

### 7.2 其它防护

1. **限流 / WAF**（可选）：反代对 `/api/v1/jobs` 与 `/api/v1/agent/ws` 限流；Agent WS 可按来源 IP 白名单。
2. **HTTPS + WS**：生产启用 `wss://`。
3. **Agent 注册码**：可限版本/次数/有效期；异常时吊销并停用节点。
4. **凭据治理**：SSH 密码在 `modeling.servers.yaml`（gitignore）；后续可改为环境变量或 keyring。

## 8. 故障排查速查

| 现象 | 排查 |
|---|---|
| 页面 404 / 静态资源 404 | 前端资源随包分发（`wind_modeling/static`）；若自行指定过 `WIND_MODELING_STATIC_DIR`，确认该目录含 `index.html` |
| 任务一直排队 | 建模机页面看是否有 `online` 且版本匹配的节点；版本下拉框是否选了机器不支持的版本 |
| 建模机显示离线（ssh 类型） | ssh 节点不依赖心跳；若持续失败，多为凭据 / SSH / `wt_home` 问题，先跑 Agent 自检或手测 `paramiko` 连接 |
| Agent 频繁掉线 | 平台日志搜 `Agent 断开`；确认网络可达、注册码未过期、平台心跳超时配置是否过短 |
| 下载 Agent 提示缺 Windows 二进制 | `data/agent/` 无 exe；跑 `python scripts/prepare_agent_bins.py`；Linux/Mac 改用「源码自编译」 |
| 日志刷不出来 | 反代是否透传 `Upgrade`；浏览器控制台是否有 WS 重连 |
| `database is locked` | 不要把 `data/` 放网络盘；或改用 PostgreSQL |