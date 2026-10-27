"""Load the one app's API credential without printing or persisting it in the DSL."""
import os
from urllib.parse import urlparse

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"


def load_deepseek_config(values):
    key = (os.getenv("DEEPSEEK_API_KEY") or values.get("DEEPSEEK_API_KEY", "")).strip()
    if len(key) >= 2 and key[0] == key[-1] and key[0] in {"'", '"'}:
        key = key[1:-1].strip()
    if not key or key.startswith(("replace-", "your-", "<")) or any(c.isspace() for c in key):
        raise ValueError("请先在作品 .env 中设置有效的 DEEPSEEK_API_KEY；不要将密钥发到聊天或提交到仓库。")
    base = (os.getenv("DEEPSEEK_BASE_URL") or values.get("DEEPSEEK_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
    parsed = urlparse(base)
    if (parsed.scheme != "https" or parsed.hostname != "api.deepseek.com" or parsed.port not in {None, 443}
            or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in {"", "/v1"}):
        raise ValueError("本作品只向官方 https://api.deepseek.com 或其 /v1 地址发送 DeepSeek 密钥。")
    model = (os.getenv("DEEPSEEK_MODEL") or values.get("DEEPSEEK_MODEL") or DEFAULT_MODEL).strip()
    if not model or any(c.isspace() for c in model):
        raise ValueError("DEEPSEEK_MODEL 不能为空或包含空白。")
    return {"key": key, "base_url": base, "model": model}
