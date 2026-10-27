"""Prepare isolated local configuration; never print or commit generated secrets."""
import argparse
import hashlib
import json
import secrets
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.18.0"
SOURCE_SHA256 = "16654704373c1b6cfe81a77bf0402b4f75cab7791ce2485d6fcee5f18e1d9ec4"


def write_private(path, text):
    path.write_text(text, encoding="utf-8")
    path.chmod(0o600)


def read_env(path):
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line and not line.startswith("#"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime-dir", type=Path, default=ROOT / ".runtime")
    args = parser.parse_args()
    runtime = args.runtime_dir.resolve()
    runtime.mkdir(parents=True, exist_ok=True)
    env = ROOT / ".env"
    if not env.exists():
        values = {"ECHO_API_TOKEN": secrets.token_urlsafe(36), "SEEKDB_HOST": "seekdb", "SEEKDB_PORT": "2881",
                  "SEEKDB_USER": "root", "SEEKDB_PASSWORD": "", "SEEKDB_DATABASE": "echo_archive",
                  "SEEKDB_ROOT_PASSWORD": secrets.token_urlsafe(30), "DEEPSEEK_API_KEY": "",
                  "DEEPSEEK_BASE_URL": "https://api.deepseek.com", "DEEPSEEK_MODEL": "deepseek-flash"}
        write_private(env, "\n".join(k + "=" + v for k, v in values.items()) + "\n")
    source = runtime / ("dify-" + VERSION)
    archive = runtime / ("dify-" + VERSION + ".tar.gz")
    if not source.exists():
        if not archive.exists():
            partial = archive.with_suffix(".download")
            urllib.request.urlretrieve("https://github.com/langgenius/dify/archive/refs/tags/" + VERSION + ".tar.gz", partial)
            partial.replace(archive)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != SOURCE_SHA256:
            raise ValueError("Dify source archive checksum mismatch; remove the damaged archive and retry")
        with tarfile.open(archive) as bundle:
            for member in bundle.getmembers():
                target = (runtime / member.name).resolve()
                if not target.is_relative_to(runtime):
                    raise ValueError("Unexpected archive member")
            # data_filter also checks link destinations; the official archive has internal symlinks.
            bundle.extractall(runtime, filter="data")
    defaults = read_env(source / "docker" / ".env.example")
    dify_env = source / "docker" / ".env"
    current = read_env(dify_env) if dify_env.exists() else defaults
    settings = {"COMPOSE_PROFILES": "postgresql,pgvector,collaboration", "VECTOR_STORE": "pgvector",
                "EXPOSE_NGINX_PORT": "127.0.0.1:8780", "EXPOSE_NGINX_SSL_PORT": "127.0.0.1:8743",
                "EXPOSE_PLUGIN_DEBUGGING_PORT": "8753", "NEXT_PUBLIC_SOCKET_URL": "ws://localhost:8780",
                "CELERY_WORKER_AMOUNT": "1", "NEXT_TELEMETRY_DISABLED": "1", "LOG_TZ": "Asia/Shanghai",
                "SSRF_PROXY_ALLOW_PRIVATE_DOMAINS": "echo-api"}
    for name in ["DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN", "DIFY_AGENT_API_TOKEN", "SECRET_KEY"]:
        if not current.get(name):
            current[name] = secrets.token_urlsafe(42)
    current.update(settings)
    write_private(dify_env, "\n".join(k + "=" + v for k, v in current.items()) + "\n")
    access_file = runtime / "access.local.json"
    if not access_file.exists():
        write_private(access_file, json.dumps({"base_url": "http://localhost:8780", "email": "echo-admin@example.com",
                                             "password": "Echo-" + secrets.token_urlsafe(20) + "8a"}, ensure_ascii=False, indent=2))
    metadata = {"dify_version": VERSION, "dify_source_url": "https://github.com/langgenius/dify/tree/" + VERSION,
                "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest() if archive.exists() else None}
    (runtime / "source.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2))
    print("配置已准备；本地 Dify 地址 http://localhost:8780；私有登录信息位于 " + str(access_file))


if __name__ == "__main__":
    main()
