# 站点联系信息（邮箱 / Gitee）

## 目标

- 「联系管理员」展示站点联系邮箱与 Gitee 仓库地址（可复制）
- 与管理员个人资料邮箱分离
- 管理员可在设置页修改；首页 Gitee 按钮读同一配置

## 存储

表 `site_settings`（schema v6）：`key` PK、`value` TEXT。

| key | 默认 |
|-----|------|
| `contact_email` | `pyk130380@126.com` |
| `gitee_url` | `https://gitee.com/happy0232/wind-modeling` |

迁移时写入缺省；之后以库内值为准。

## API

| 方法 | 路径 | 权限 | 说明 |
|------|------|------|------|
| GET | `/api/v1/system/contact` | 公开 | `{ contact_email, gitee_url }`，空串表示未配置 |
| PUT | `/api/v1/system/contact` | 管理员 | body 同结构；空串清除该项 |

## 前端

- 联系弹窗：有值才显示对应行（邮箱 / Gitee）
- `#/settings`：管理员可见「站点联系」卡片
- 首页 Gitee：`GET /contact` 动态填 `href`；无 `gitee_url` 则隐藏按钮

## 非目标

- 多语言联系文案
- 多管理员各自对外邮箱
