"""Generate local .env secrets for TracePilot AI and self-hosted Langfuse."""

from __future__ import annotations

import secrets
from pathlib import Path


def generate_env(env_path: Path) -> None:
    if env_path.exists():
        print(f"{env_path} already exists; preserving existing configuration.")
        return

    pk = f"pk-lf-{secrets.token_hex(16)}"
    sk = f"sk-lf-{secrets.token_hex(16)}"
    pg_pass = secrets.token_hex(16)
    ch_pass = secrets.token_hex(16)
    minio_pass = secrets.token_hex(16)
    redis_pass = secrets.token_hex(16)
    salt = secrets.token_hex(16)
    encryption_key = secrets.token_hex(32)
    nextauth_secret = secrets.token_hex(32)
    init_user_pass = secrets.token_urlsafe(16)

    content = f"""# Local TracePilot AI configuration (generated locally, never commit)
TRACEPILOT_HOST=127.0.0.1
TRACEPILOT_PORT=8000
TRACEPILOT_DB_PATH=data/tracepilot.db
TRACEPILOT_CORS_ORIGINS=http://127.0.0.1:5173,http://localhost:5173

# Privacy & Consent Controls
TRACEPILOT_EXTERNAL_AI_CONSENT=false
TRACEPILOT_EXTERNAL_LANGFUSE_CONSENT=false
TRACEPILOT_METADATA_ONLY_TRACING=true

# AI Providers (add your local keys if available)
GROQ_API_KEY=
GROQ_BASE_URL=https://api.groq.com/openai/v1
GROQ_MODEL=openai/gpt-oss-20b

GEMINI_API_KEY=
GEMINI_BASE_URL=https://generativelanguage.googleapis.com/v1beta
GEMINI_MODEL=gemini-3.5-flash-lite

# Langfuse SDK Configuration
LANGFUSE_PUBLIC_KEY={pk}
LANGFUSE_SECRET_KEY={sk}
LANGFUSE_BASE_URL=http://127.0.0.1:3000

# Local Self-Hosted Langfuse Docker Compose Secrets
LANGFUSE_IMAGE_TAG=4.106.0
POSTGRES_USER=postgres
POSTGRES_PASSWORD={pg_pass}
POSTGRES_DB=postgres
CLICKHOUSE_USER=clickhouse
CLICKHOUSE_PASSWORD={ch_pass}
MINIO_ROOT_USER=minio
MINIO_ROOT_PASSWORD={minio_pass}
REDIS_AUTH={redis_pass}
SALT={salt}
ENCRYPTION_KEY={encryption_key}
NEXTAUTH_SECRET={nextauth_secret}
NEXTAUTH_URL=http://127.0.0.1:3000

# Headless Langfuse Project Initialization
LANGFUSE_INIT_ORG_ID=tracepilot-org
LANGFUSE_INIT_ORG_NAME=TracePilot Local Org
LANGFUSE_INIT_PROJECT_ID=tracepilot-project
LANGFUSE_INIT_PROJECT_NAME=TracePilot AI
LANGFUSE_INIT_PROJECT_PUBLIC_KEY={pk}
LANGFUSE_INIT_PROJECT_SECRET_KEY={sk}
LANGFUSE_INIT_USER_EMAIL=admin@tracepilot.local
LANGFUSE_INIT_USER_NAME=TracePilot Admin
LANGFUSE_INIT_USER_PASSWORD={init_user_pass}
"""
    env_path.write_text(content, encoding="utf-8")
    print(f"Generated local {env_path} with fresh random secrets.")


if __name__ == "__main__":
    generate_env(Path(__file__).resolve().parent.parent / ".env")
