# Agent 接入简化：预置 zip / 源码自编译

日期：2026-10-17  
状态：已定稿（待实现）

## 问题

当前接入路径过重：bat/sh 首次再拉 exe、「自己写/AI」提示词、pip 源码 CLI、以及「自行编译」选项叠在一起。  
exe 本身已具备 `init`/`start` 与 Hub 配对；用户期望的是「下一包 → 配好本地信息 → 跑」。

## 目标体验

建模机用户只面对两条路：

1. **下载 Agent（有预置二进制时）**  
   Hub 打出 zip：`wm-worker` + 预填 `config.json` + `start.bat`/`start.sh`。  
   解压后执行 start 即可连 Hub。

2. **源码自编译（无预置二进制时）**  
   下载 `wm-agent-src.zip`（精简源码 + `BUILD.md` + 预填 `config.json`），本机 PyInstaller 后再 `start`。

## 平台策略（当前）

| 平台 | 路径 | 原因 |
|------|------|------|
| **Windows** | 主路径：预置 zip（`POST /workers/agent-bundle`） | 本机/CI 可打出 `wm-worker-windows-amd64.exe` |
| **Linux** | 与 Mac 相同：只走源码自编译 | **当前无可靠预置 Linux 二进制**（本机无 Docker/WSL 常态产物） |
| **macOS** | 源码自编译 | 无法交叉编译，且无预置 |

说明：

- UI **不再提供「Linux 预置二进制」选项**，避免 503 / 误导。
- 部署脚本 / CI 仍可继续产出 Linux 二进制并放入 `data/agent/`；**将来**若 `available_binaries` 报 linux 可用，再把 Linux 抬回「下载 Agent」主路径（YAGNI：本次不做自动切换，文档留一句即可）。
- `GET /workers/agent-binary/file` 保留给部署/脚本，**UI 不主推「首次拉 exe」**。

## UI（接入弹窗）

两个 tab，去掉第三个：

| Tab | 文案 | 行为 |
|-----|------|------|
| **下载 Agent** | 默认；平台固定 Windows（或仅展示 Win） | 填表 → `downloadAgentBundle({ platform: 'windows', ... })` → `wm-agent-windows.zip` |
| **源码自编译** | Linux / Mac / 想自己编 | 同一表单字段 → `downloadAgentSdk(...)` → `wm-agent-src.zip` |

删除：

- 「自己写 / AI」整 tab、`AGENT_AI_PROMPT`、复制提示词
- 「启动脚本」bat/sh 生成逻辑（`buildLauncherScript` 及首次 curl 拉 exe）
- 源码 tab 内的 `pip install` / 手写 `wind-modeling-worker init` 长命令（改为一键下源码包；包内 `BUILD.md` + 已有 `config.json`）

文案要点：

- 下载 Agent：Windows 建模机用；解压后双击 `start.bat`。
- 源码自编译：Linux / Mac（以及无预置 exe 时）用；见包内 `BUILD.md`。

## API / 后端

已有能力复用，少改：

- 保留 `POST /workers/agent-bundle`（Windows 主路径）
- 保留 `GET|POST /workers/agent-sdk`（源码包；POST 注入 config）
- `available_binaries` 的 `sdk` 字段继续用于按钮可用态
- 不再依赖 UI 调用「仅脚本、无二进制」路径

可选小清理（实现时顺手，非必须）：

- 删除或停用前端对 `buildLauncherScript` 的引用
- docs：`AGENT.md` / `DEPLOY.md` 与上表对齐；标明 Linux 暂走源码包

## 包内容（不变 / 对齐已有实现）

**预置 zip（Windows）**

- `wm-worker.exe`
- `config.json`（含 `hub_url`、`pending_code`、`name`、`wc_versions`、`wt_home`、`ssh`）
- `start.bat` → `wm-worker.exe --config config.json start`

**源码包**

- `BUILD.md`、`scripts/build_worker_bin.py`、`scripts/wm_worker_entry.py`、精简 `src/wind_modeling/...`
- `config.json` / `config.example.json`（预填）
- 不含 `api_app` / `db` / `gateway` 等 Hub 专属模块（现有 import 边界测试继续守门）

## 非目标

- 不做双击交互向导 / GUI
- 不做「自己实现 Agent」协议教学入口
- 本次不强制产出 Linux 预置二进制；有了再开 UI 开关

## 验收

1. Windows：填表 → 下 zip → 解压 `start.bat` 能连上（config 含注册码）
2. 弹窗无「自己写 / AI」；无 bat「首次拉 exe」
3. 「源码自编译」下载的 zip 含 `BUILD.md` + `config.json`，且无 Hub 专属目录
4. 文案明确：Linux/Mac 走源码包
