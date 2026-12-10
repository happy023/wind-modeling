# Agent 接入简化 Implementation Plan

> **For agentic workers:** 按任务顺序改；spec 见 `docs/superpowers/specs/2026-10-17-agent-onboard-simplify-design.md`。

**Goal:** 接入弹窗只留「下载 Agent」(Windows zip) 与「源码自编译」；去掉 AI / bat 拉 exe。

**Architecture:** 复用 `POST /workers/agent-bundle` 与 `POST /workers/agent-sdk`；前端删 launcher 脚本生成。

**Tech Stack:** 现有 FastAPI + 静态 JS。

## Global Constraints

- Windows → 预置 zip；Linux/Mac → 仅源码包（当前无预置）
- 不新增依赖

---

### Task 1: 简化 workers.js 接入弹窗

- [x] 删 `AGENT_AI_PROMPT` / `AGENT_PIP` / `buildLauncherScript` / `utf8ToBase64` / `guessAgentPlatform`（若无用）
- [x] 两 tab：下载 Agent（Windows bundle）、源码自编译（sdk）
- [x] 脚注按钮两 tab 都可下载

### Task 2: 文档对齐

- [x] `docs/AGENT.md` / `DEPLOY.md` 与上表一致

### Task 3: 提交推送

- [x] commit + push origin
