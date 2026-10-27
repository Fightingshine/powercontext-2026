"""sddctx：面向规格驱动开发（SDD）的工程上下文模块。

模块职责边界：

* ``store`` / ``importer``  —— 用 seekdb 存放并检索工程资料（规格、代码、测试）。
* ``memory``                —— 用 PowerContext 保存并复用任务状态。
* ``context``               —— 组装开发上下文（规格条目 + 代码 + 测试 + 任务状态）。
* ``minimax_client`` / ``patcher`` —— 让 MiniMax 参与代码修改，并落地补丁。
* ``cli``                   —— 统一调用入口（``python -m sddctx``）。

三个外部依赖各自承担不可替代的作用：seekdb 提供可检索的工程资料索引，
PowerContext 提供跨进程的任务状态，MiniMax 提供代码生成能力。
"""

__version__ = "1.0.0"
__all__ = ["__version__"]
