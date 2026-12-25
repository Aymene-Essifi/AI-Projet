from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _optional_positive_int(name: str) -> int | None:
    value = os.getenv(name)
    if value is None or not value.strip():
        return None
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer.") from exc
    if parsed <= 0:
        raise ValueError(f"{name} must be a positive integer.")
    return parsed


def _visual_similarity_threshold() -> float:
    value = os.getenv("SEARCH_VISUAL_MIN_SIMILARITY", "0.85")
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(
            "SEARCH_VISUAL_MIN_SIMILARITY must be between 0 and 1."
        ) from exc
    if not 0 <= parsed <= 1:
        raise ValueError("SEARCH_VISUAL_MIN_SIMILARITY must be between 0 and 1.")
    return parsed


@dataclass(frozen=True)
class Settings:
    app_name: str = "MaintiDoc"
    app_env: str = os.getenv("APP_ENV", "development")
    app_allowed_hosts: str = os.getenv("APP_ALLOWED_HOSTS", "*")
    postgres_url: str = os.getenv(
        "POSTGRES_URL",
        "postgresql://maintidoc:maintidoc@localhost:5432/maintidoc",
    )
    qdrant_url: str = os.getenv("QDRANT_URL", "http://localhost:6333")
    minio_endpoint: str = os.getenv("MINIO_ENDPOINT", "http://localhost:9000")
    minio_access_key: str = os.getenv("MINIO_ACCESS_KEY", "maintidoc")
    minio_secret_key: str = os.getenv("MINIO_SECRET_KEY", "maintidoc-secret")
    vlm_provider: str = os.getenv("VLM_PROVIDER", "openai_compatible")
    vlm_api_base_url: str = os.getenv("VLM_API_BASE_URL", "")
    vlm_model: str = os.getenv("VLM_MODEL", "")
    vlm_api_key: str = os.getenv("VLM_API_KEY", "")
    vlm_max_image_bytes: int | None = _optional_positive_int("VLM_MAX_IMAGE_BYTES")
    vlm_max_context_chars: int | None = _optional_positive_int("VLM_MAX_CONTEXT_CHARS")
    vlm_max_output_tokens: int | None = _optional_positive_int("VLM_MAX_OUTPUT_TOKENS")
    app_auth_secret: str = os.getenv("APP_AUTH_SECRET", "")
    demo_users_json: str = os.getenv("DEMO_USERS_JSON", "")
    auth_database_path: str = os.getenv(
        "AUTH_DATABASE_PATH",
        "data/auth.sqlite3",
    )
    channel_users_json: str = os.getenv("CHANNEL_USERS_JSON", "")
    telegram_bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    telegram_webhook_secret: str = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
    discord_public_key: str = os.getenv("DISCORD_PUBLIC_KEY", "")
    entra_tenant_id: str = os.getenv("ENTRA_TENANT_ID", "")
    entra_client_id: str = os.getenv("ENTRA_CLIENT_ID", "")
    entra_client_secret: str = os.getenv("ENTRA_CLIENT_SECRET", "")
    entra_redirect_uri: str = os.getenv("ENTRA_REDIRECT_URI", "")
    entra_scope: str = os.getenv("ENTRA_SCOPE", "openid profile email")
    entra_user_groups_json: str = os.getenv("ENTRA_USER_GROUPS_JSON", "")
    retrieval_index_path: str = os.getenv(
        "RETRIEVAL_INDEX_PATH",
        "data/retrieval.sqlite3",
    )
    search_max_image_bytes: int = (
        _optional_positive_int("SEARCH_MAX_IMAGE_BYTES") or 5_000_000
    )
    search_visual_min_similarity: float = _visual_similarity_threshold()
    max_request_bytes: int = (
        _optional_positive_int("MAX_REQUEST_BYTES") or 8_000_000
    )
    rate_limit_requests: int = (
        _optional_positive_int("RATE_LIMIT_REQUESTS") or 60
    )
    rate_limit_window_seconds: int = (
        _optional_positive_int("RATE_LIMIT_WINDOW_SECONDS") or 60
    )
    max_model_calls: int = 6
    max_runtime_seconds: int = 60


settings = Settings()
