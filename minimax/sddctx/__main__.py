"""支持 ``python -m sddctx`` 方式启动命令行入口。"""

from .cli import main

if __name__ == "__main__":  # pragma: no cover - 入口
    raise SystemExit(main())
