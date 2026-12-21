"""Web workspace authentication aligned with AstrBot & SOLIS editor."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..core.storage import WardrobeStorage

TOKEN_TTL_SECONDS = 24 * 3600
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_SECONDS = 300


class WardrobeAuth:
    """Optional secondary password guard on top of AstrBot Dashboard auth."""

    def __init__(self, storage: "WardrobeStorage", config_password: str = "") -> None:
        self.storage = storage
        self.config_password = (config_password or "").strip()
        self.tokens: dict[str, float] = {}
        self.failures: list[float] = []
        self.lock_until = 0.0

    def stored_hash(self) -> dict[str, str]:
        val = self.storage.kv_get("web_password", {})
        return val if isinstance(val, dict) else {}

    def has_password(self) -> bool:
        return bool(self.config_password or self.stored_hash().get("hash"))

    def set_password(self, raw: str) -> None:
        clean = (raw or "").strip()
        if not clean:
            self.storage.kv_delete("web_password")
            self.tokens.clear()
            return
        salt = secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac("sha256", clean.encode("utf-8"), salt.encode("utf-8"), 100_000)
        self.storage.kv_set("web_password", {"salt": salt, "hash": digest.hex()})

    def verify(self, raw: str) -> bool:
        clean = (raw or "").strip()
        if not clean:
            return False
        stored = self.stored_hash()
        if stored.get("hash"):
            digest = hashlib.pbkdf2_hmac(
                "sha256",
                clean.encode("utf-8"),
                str(stored.get("salt", "")).encode("utf-8"),
                100_000,
            ).hex()
            if hmac.compare_digest(digest, str(stored["hash"])):
                return True
        if self.config_password:
            return hmac.compare_digest(clean, self.config_password)
        return False

    def locked(self) -> int:
        if self.lock_until and time.time() < self.lock_until:
            return int(self.lock_until - time.time())
        return 0

    def note_failure(self) -> None:
        now = time.time()
        self.failures = [ts for ts in self.failures if now - ts < LOCKOUT_SECONDS]
        self.failures.append(now)
        if len(self.failures) >= MAX_FAILED_ATTEMPTS:
            self.lock_until = now + LOCKOUT_SECONDS
            self.failures.clear()

    def issue_token(self) -> str:
        token = secrets.token_urlsafe(24)
        self.tokens[token] = time.time() + TOKEN_TTL_SECONDS
        self._prune()
        return token

    def revoke(self, token: str) -> None:
        self.tokens.pop(token, None)

    def check(self, token: str) -> bool:
        if not self.has_password():
            return True
        self._prune()
        exp = self.tokens.get(str(token or ""))
        return bool(exp and exp > time.time())

    def _prune(self) -> None:
        now = time.time()
        expired = [k for k, exp in self.tokens.items() if exp <= now]
        for k in expired:
            self.tokens.pop(k, None)
