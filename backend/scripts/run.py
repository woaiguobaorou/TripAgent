from __future__ import annotations

import sys
from pathlib import Path

import uvicorn


# 允许通过 `python backend/scripts/run.py` 直接启动服务，不依赖当前 shell 所在目录。
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def main() -> None:
    # 默认按开发态启动，与现有 dev.sh 保持一致。
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        reload_dirs=[str(BACKEND_ROOT)],
    )


if __name__ == "__main__":
    main()
