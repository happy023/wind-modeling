"""PyInstaller 入口：绝对导入，避免 frozen 后相对导入失败。"""

from __future__ import annotations

from wind_modeling.worker_agent.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
