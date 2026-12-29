"""Safely rotate rotatable local secrets in .env without deleting data or printing secrets."""

from __future__ import annotations

import secrets
from pathlib import Path


def rotate_secrets(env_path: Path) -> list[str]:
    if not env_path.exists():
        raise FileNotFoundError(f"{env_path} not found")

    rotations = {
        "REDIS_AUTH": secrets.token_hex(16),
        "NEXTAUTH_SECRET": secrets.token_hex(32),
        "LANGFUSE_INIT_USER_PASSWORD": secrets.token_urlsafe(16),
    }

    lines = env_path.read_text(encoding="utf-8").splitlines()
    updated_keys: list[str] = []
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key, _ = line.split("=", 1)
        if key in rotations:
            new_lines.append(f"{key}={rotations[key]}")
            updated_keys.append(key)
        else:
            new_lines.append(line)

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return updated_keys


if __name__ == "__main__":
    rotated = rotate_secrets(Path(__file__).resolve().parent.parent / ".env")
    print(f"Rotated {len(rotated)} local secret(s): {', '.join(rotated)}")
