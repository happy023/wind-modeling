"""``python -m wind_modeling.worker_agent`` / PyInstaller 入口。"""

from __future__ import annotations

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
