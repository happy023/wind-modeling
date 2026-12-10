# 自建 Agent

平台调度任务到你的建模机时，有两条路：

1. **Hub 直连**：平台 SSH 进建模机（需要平台持有密码、能打到主机）。
2. **Agent（本文件）**：建模机上的进程**主动外连**平台 WebSocket；凭据不出本机，适合内网 / NAT / 虚拟机。

## 接入（推荐）

1. Hub 管理员准备分发物：

   ```bash
   python scripts/prepare_agent_bins.py
   # → data/agent/wm-worker-windows-amd64.exe
   # → data/agent/wm-agent-src.zip
   ```

2. 用户在平台「建模机 → 接入 Agent」填注册码与本地 SSH / WT_HOME：

   | 路径 | 适用 | 产物 |
   |------|------|------|
   | **下载 Agent** | Windows（有预置 exe） | `wm-agent-windows.zip`：exe + `config.json` + `start.bat` |
   | **源码自编译** | Linux / Mac（当前无预置二进制） | `wm-agent-src.zip`：按包内 `BUILD.md` 本机 PyInstaller |

3. 预置 zip：解压后双击 `start.bat`。源码包：编译出单文件后 `--config config.json start`。

配对成功后长期密钥写在本地 `config.json`，勿提交 Git。

---

## 协议要点

| 方向 | `t` | 作用 |
|------|-----|------|
| → Hub | `hello` | `{code}` 或 `{worker_key}` + `name` / `wc_versions` / `stats` |
| ← Hub | `welcome` | 下发 `worker_id`、`worker_key`（首次） |
| → Hub | `heartbeat` | 保活；掉线后任务按策略转移 |
| ← Hub | `job.assign` | 派发，含 `sig` / `expires_at` |
| → Hub | `job.accepted` / `log` / `job.result` | 接单、日志、结果 |
| ↔ | `blob.begin` / 二进制 / `blob.end` | 小文件传输 |
| ← Hub | `job.cancel` | 取消当前任务 |

签名：`sig = hex(HMAC-SHA256(worker_key, f"{job_id}|{expires_at}"))`，过期拒绝。

SSH 密码**可选但执行任务时通常需要**；可写进本地 `config.json`，**不要**提交到 Git。

实现参考：`src/wind_modeling/execution/protocol.py`、`worker_agent/runtime.py`。
