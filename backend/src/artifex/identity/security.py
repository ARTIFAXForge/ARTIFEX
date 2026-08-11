from __future__ import annotations

from hashlib import sha256
import re
import secrets

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from email_validator import EmailNotValidError, validate_email


PASSWORD_MIN_LENGTH = 15
PASSWORD_MAX_LENGTH = 128
_ARGON2ID_HASH_PATTERN = re.compile(
    r"^\$argon2id\$v=19\$m=\d+,t=\d+,p=\d+\$"
    r"[A-Za-z0-9+/]+\$[A-Za-z0-9+/]+$"
)


class InvalidEmailError(ValueError):
    pass


class InvalidPasswordError(ValueError):
    pass


def normalize_email(value: str) -> str:
    try:
        result = validate_email(
            value.strip(),
            check_deliverability=False,
            allow_smtputf8=False,
        )
    except EmailNotValidError as error:
        raise InvalidEmailError("邮箱格式不合法") from error
    return result.normalized.lower()


def validate_password(value: str) -> None:
    if len(value) < PASSWORD_MIN_LENGTH:
        raise InvalidPasswordError(f"密码至少需要 {PASSWORD_MIN_LENGTH} 个字符")
    if len(value) > PASSWORD_MAX_LENGTH:
        raise InvalidPasswordError(f"密码最多允许 {PASSWORD_MAX_LENGTH} 个字符")


class PasswordHasher:
    """Argon2id password hashing using PHC encoded strings."""

    def __init__(self) -> None:
        # One application-scoped dummy value keeps unknown-account verification
        # timing close to a real login without deriving an extra hash per request.
        self._dummy_hash = self.hash("artifex-dummy-password")

    @property
    def dummy_hash(self) -> str:
        return self._dummy_hash

    def hash(self, password: str) -> str:
        validate_password(password)
        return self._kdf(secrets.token_bytes(16)).derive_phc_encoded(
            password.encode("utf-8")
        )

    @staticmethod
    def verify(password: str, password_hash: str) -> bool:
        try:
            Argon2id.verify_phc_encoded(password.encode("utf-8"), password_hash)
        except (InvalidKey, ValueError):
            return False
        return True

    @staticmethod
    def is_usable_hash(password_hash: str) -> bool:
        """Reject missing, placeholder, or malformed local password state."""
        return _ARGON2ID_HASH_PATTERN.fullmatch(password_hash) is not None

    @staticmethod
    def _kdf(salt: bytes) -> Argon2id:
        return Argon2id(
            salt=salt,
            length=32,
            iterations=2,
            lanes=1,
            memory_cost=19 * 1024,
        )


def new_secret(bytes_count: int = 32) -> str:
    return secrets.token_urlsafe(bytes_count)


def hash_secret(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def new_identifier(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(16)}"


def new_slug(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(6)}"


__all__ = [
    "InvalidEmailError",
    "InvalidPasswordError",
    "PASSWORD_MAX_LENGTH",
    "PASSWORD_MIN_LENGTH",
    "PasswordHasher",
    "hash_secret",
    "new_identifier",
    "new_secret",
    "new_slug",
    "normalize_email",
    "validate_password",
]
