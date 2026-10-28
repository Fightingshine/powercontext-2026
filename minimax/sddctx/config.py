"""运行期配置。

所有配置项都可以用环境变量覆盖，便于在干净环境中复现：

===========================  ====================================================
环境变量                     含义
===========================  ====================================================
``SDDCTX_HOME``             模块工作目录（seekdb 索引、scope 映射、日志）
``SDDCTX_SEEKDB_DIR``       seekdb 索引目录（默认在 ``SDDCTX_HOME`` 下）
``SDDCTX_PROJECT_ROOT``     业务工程根目录（默认 ``minimax/business``）
``SDDCTX_PROJECT_NAME``     业务工程在索引中的项目名（默认 ``orderhub``）
``SDDCTX_EVIDENCE_DIR``     证据输出目录（默认 ``minimax/evidence``）
``SDDCTX_POWERCONTEXT_URL`` PowerContext 服务地址（默认 ``http://127.0.0.1:18880``）
``POWERCONTEXT_URL``         同上，优先级低于 ``SDDCTX_POWERCONTEXT_URL``
``POWERCONTEXT_SERVER_HTTP_PORT``
                            PowerContext 服务端口。官方 ``powercontext config init``
                            的默认端口是 8000；只设置这个变量时，模块会据此拼出
                            ``http://127.0.0.1:<端口>``
``SDDCTX_SCOPE_TITLE``      PowerContext Scope 标题
``MINIMAX_BASE_URL``        MiniMax API 基地址（不配置则 ``patch --api`` 不可用）
``MINIMAX_API_KEY``         MiniMax API Key（不提交真实凭据）
``MINIMAX_MODEL``           MiniMax 模型名
``MINIMAX_API_STYLE``       ``anthropic``（``/messages``）或 ``openai``（``/chat/completions``）
===========================  ====================================================
"""

from __future__ import annotations

import os
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent

HOME = Path(os.environ.get("SDDCTX_HOME", Path.home() / ".local" / "share" / "sddctx")).expanduser()
SEEKDB_DIR = Path(os.environ.get("SDDCTX_SEEKDB_DIR", HOME / "seekdb")).expanduser()
EVIDENCE_DIR = Path(os.environ.get("SDDCTX_EVIDENCE_DIR", PROJECT_ROOT / "evidence")).expanduser()
SCOPES_FILE = HOME / "scopes.json"

BUSINESS_ROOT = Path(
    os.environ.get("SDDCTX_PROJECT_ROOT", PROJECT_ROOT / "business")
).expanduser()
PROJECT_NAME = os.environ.get("SDDCTX_PROJECT_NAME", "orderhub")

#: PowerContext 服务端口。官方 `powercontext config init` 的默认端口是 8000，
#: 本模块默认连 18880；设置端口变量时直接据此拼出地址。
POWERCONTEXT_PORT = os.environ.get("POWERCONTEXT_SERVER_HTTP_PORT", "").strip()

_DEFAULT_POWERCONTEXT_URL = (
    f"http://127.0.0.1:{POWERCONTEXT_PORT}" if POWERCONTEXT_PORT else "http://127.0.0.1:18880"
)

POWERCONTEXT_URL = os.environ.get(
    "SDDCTX_POWERCONTEXT_URL",
    os.environ.get("POWERCONTEXT_URL", _DEFAULT_POWERCONTEXT_URL),
).rstrip("/")
SCOPE_TITLE = os.environ.get("SDDCTX_SCOPE_TITLE", "SDD 上下文管理 · orderhub")

MINIMAX_BASE_URL = os.environ.get("MINIMAX_BASE_URL", "").rstrip("/")
MINIMAX_API_KEY = os.environ.get("MINIMAX_API_KEY", "")
MINIMAX_MODEL = os.environ.get("MINIMAX_MODEL", "MiniMax-M3")
MINIMAX_API_STYLE = os.environ.get("MINIMAX_API_STYLE", "anthropic").lower()
MINIMAX_TIMEOUT = float(os.environ.get("MINIMAX_TIMEOUT", "300"))

#: 检索与上下文组装的默认参数
DEFAULT_TOP_K = int(os.environ.get("SDDCTX_TOP_K", "6"))
DEFAULT_EXTRA_CANDIDATES = int(os.environ.get("SDDCTX_EXTRA_CANDIDATES", "3"))

#: 规格相关性阈值：全文得分低于最高分该比例的条目视为不适用，不进入上下文
SPEC_SCORE_RATIO = float(os.environ.get("SDDCTX_SPEC_SCORE_RATIO", "0.5"))
#: 代码/测试补充候选的相关性阈值
CANDIDATE_SCORE_RATIO = float(os.environ.get("SDDCTX_CANDIDATE_SCORE_RATIO", "0.3"))

#: 本地哈希向量的维度；与 seekdb 表结构中的 VECTOR(EMBED_DIM) 保持一致
EMBED_DIM = 256

#: 上下文模块的入口版本号，写入证据文件便于核对
MODULE_VERSION = "1.0.0"


def ensure_dirs() -> None:
    """创建模块工作目录。"""
    for path in (HOME, SEEKDB_DIR, EVIDENCE_DIR):
        path.mkdir(parents=True, exist_ok=True)
