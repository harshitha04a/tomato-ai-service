
import hashlib
import hmac
import secrets

from app.core.config import settings


def generate_api_key() -> str:
    """Generate a cryptographically secure API key."""

    return f"{settings.api_key_prefix}{secrets.token_urlsafe(32)}"


def hash_api_key(api_key: str) -> str:
    """Return the SHA-256 hash of an API key."""

    return hashlib.sha256(
        api_key.encode("utf-8")
    ).hexdigest()


def verify_api_key(raw_key: str, stored_hash: str) -> bool:
    """Compare a supplied key with its stored hash."""

    return hmac.compare_digest(
        hash_api_key(raw_key),
        stored_hash,
    )


def get_key_prefix(api_key: str) -> str:
    """Return a non-secret prefix for identifying a key."""

    return api_key[:16]
