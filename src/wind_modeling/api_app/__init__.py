"""API 层：只做「参数校验 + 调用服务 + 序列化」。

红线（见 ``docs/ARCHITECTURE.md``）：

- 不在这里写业务判断分支，业务语义一律在 ``services``；
- 不出现 ORM 对象，返回值直接来自服务层的 dict；
- 领域异常在这里翻译成 HTTP 状态码（见 :mod:`.errors`）；
- 入口限制请求体和频率，身份依赖与服务层共同执行访问控制。
"""

from __future__ import annotations

from .app import create_app

__all__ = ["create_app"]