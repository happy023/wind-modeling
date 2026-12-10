# 鉴权 / 邀请注册 / 任务隔离

日期：2026-10-17  
状态：已定稿  

## 问题

平台当前无登录：任何人可看全部任务与生成 Agent 注册码。需要支持登录与游客、任务按身份隔离、登录排队优先，以及管理员专属能力（监控、删任务、Agent 注册码）。

## 目标

1. 三种身份：`guest`（未登录）/ `user`（登录）/ `admin`
2. 邀请码注册（不做无码公开注册）
3. Cookie Session
4. 任务可见性与排队优先级按身份区分
5. 管理员可在监控页删除历史任务

## 非目标

- SSO / LDAP
- 密码复杂度策略
- Bearer Token / API Key（可后补）
- 用户自助升 admin
- 改 Agent 协议鉴权（仍用 worker key）

## 角色与权限

| 能力 | guest | user | admin |
|---|---|---|---|
| 工作台提交 / 看任务 | ✓ 共享游客池 | ✓ 仅自己的 | ✓ 全部 |
| 取消 / 下载任务 | ✓ 游客池内任意 | ✓ 仅自己的 | ✓ 全部 |
| 建模机页 | 只读 | 只读 | 读写（停用、改版本等） |
| 监控页 | ✗ | ✗ | ✓ |
| Agent 配对注册码 | ✗ | ✗ | ✓ |
| 用户邀请链接 | ✗ | ✓ | ✓ |
| 删除任务 | ✗ | ✗ | ✓（监控） |

说明：

- **游客** = 共用一个逻辑账户（任务 `owner_user_id IS NULL`）。游客之间任务互相可见、可操作。
- **登录用户**任务互不可见；直链猜 id → API 返回 403。
- **监控**仅 admin；普通用户 / 游客导航不展示该入口。

## 账号与邀请

### 数据

- `users`：`id`（ULID）、`username`（唯一）、`password_hash`、`role`（`user`|`admin`）、`created_at`、`disabled`（可选，默认 false）
- `invite_codes`：`code`、`created_by_user_id`、`expires_at`（可空）、`max_uses`、`use_count`、`revoked`、`created_at`

与现有 `pairing_codes`（Agent 配对）**分开**，勿混用。

### 引导 admin

首次部署用环境变量种子 admin，例如：

`WIND_MODELING_BOOTSTRAP_ADMIN=admin:明文密码`

支持逗号分隔多个 `user:pass`。启动时对每个用户名：不存在则创建为 `admin`，已存在则不改密码/角色。  
邀请注册得到的角色**固定为 `user`**；本期不做提权 UI（更多 admin 继续靠 bootstrap）。

### 邀请流程

1. 已登录的 `user` / `admin` 生成邀请码 → 得到链接 `/#/register?code=XXXX`
2. 持码者打开链接，设用户名 + 密码完成注册 → `user`
3. 无码不可注册
4. 邀请码支持限次 / 过期 / 吊销（实现可先做限次 + 吊销，过期可选）

### 密码

- 不限制复杂度
- 仅存 hash（优先用已有依赖；没有则 `hashlib` + 盐，或 stdlib 可用方案；不为此新加重型 IdP 库）

## 会话与 API

- Cookie Session（服务端 session 或签名 cookie，二选一；推荐服务端 session 表或现有栈最简单的一种）
- `GET /api/v1/auth/me`：当前身份（guest 时 `role=guest`，无 user id）
- `POST /api/v1/auth/login`、`POST /api/v1/auth/logout`
- `POST /api/v1/auth/register`（必须带有效 invite code）
- `POST /api/v1/auth/invite-codes`（user/admin）、列表/吊销按创建者或 admin 可见策略：创建者看自己的，admin 看全部

未带有效 session → 按 **guest** 处理（不是 401 挡在门外；页面可匿名用工作台）。

需登录才允许的接口（邀请、改节点、配对码、删任务、监控聚合若含敏感全量）→ 401/403。

Agent WebSocket 与调度器 **不**走用户 Session。

## 任务隔离与优先级

### 字段

- `jobs.owner_user_id`：可空 FK → `users.id`；`NULL` = 游客池
- 保留 `submitted_by` 作为展示备注（工作台可填）；**隔离不以它为准**
- 提交时服务端强制：
  - 已登录 → `owner_user_id=当前用户`，`priority=10`（忽略客户端伪造的更高/更低优先，除非 admin 另有规则；本期不做 admin 自定义优先）
  - guest → `owner_user_id=NULL`，`priority=0`

### 列表 / 详情 / 日志 / 下载 / 取消 / 重试

| 调用方 | 可见范围 |
|---|---|
| guest | `owner_user_id IS NULL` |
| user | `owner_user_id = 自己` |
| admin | 全部 |

历史任务（迁移前已有）：迁移时 `owner_user_id` 置 `NULL` → 归入游客池。

调度已有 `ORDER BY priority DESC, enqueue_ms` → 登录任务自然优先，无需改调度算法。

## 建模机页

- guest / user：列表与状态只读；隐藏或禁用「生成配对码 / 停用 / 改版本」等写操作
- admin：现有写能力全部保留；**Agent 配对码 UI 仅 admin 可见**

## 监控与删任务

- 监控页仅 admin 可进（路由 + API 双重校验）
- 增加删除历史任务：
  - 仅终态（如 `succeeded` / `failed` / `canceled`）；`queued` / `running` / `dispatching` 等拒绝，提示先取消
  - 硬删：DB 行（及关联 logs/files/events）+ 磁盘上传/结果目录（对齐现有 retention 清理路径）
  - 写一条审计事件（`job_events` 或等价 admin 操作记录）

## UI

- 顶栏：未登录显示「登录 / 游客」；已登录显示用户名 + 退出；admin 多「监控」导航
- 登录页、注册页（带 code）
- 用户中心轻量入口：生成/复制邀请链接、查看自己发出的码（admin 可看全部）
- 工作台「提交人」仍可填备注；不再等同于身份

## 安全边界（本期必做）

- 所有任务读接口按 `owner_user_id` 过滤，禁止仅靠前端藏按钮
- 客户端传入的 `priority` / 伪造 `owner` 无效
- Session Cookie：`HttpOnly`；生产建议 `Secure`（随 HTTPS）
- 密码 hash 不可逆；响应不回传 hash

## 验收

1. 游客可提交；任务出现在游客池；登录用户看不到这些任务（admin 能看到）
2. 用户 A 看不到用户 B 的任务；猜 id → 403
3. 同队列下登录任务优先于游客（priority 10 vs 0）
4. 无邀请码无法注册；任意登录用户可发邀请链接；注册后为 `user`
5. 监控 / 删任务 / Agent 配对码：仅 admin
6. 建模机写操作：仅 admin
7. Bootstrap 环境变量可创建首个 admin
8. Agent 配对与任务执行不受用户登录影响

## 实现备注（ponytail）

- 复用现有迁移链加表/加列，不为此上 Alembic
- 少改调度：只靠 priority 常量
- 前端：现有静态 JS 加 auth 状态与路由守卫即可，不上新框架
