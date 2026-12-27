"""Encrypt OAuth tokens at rest. Plaintext tokens never touch the database or logs."""

from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


class TokenCipher:
    def __init__(self, key: str) -> None:
        self._fernet = Fernet(key.encode())

    def encrypt(self, plaintext: str) -> bytes:
        return self._fernet.encrypt(plaintext.encode())

    def decrypt(self, ciphertext: bytes) -> str:
        try:
            return self._fernet.decrypt(ciphertext).decode()
        except InvalidToken as e:  # key rotated or data corrupted
            raise ValueError("stored token cannot be decrypted") from e


@lru_cache
def get_cipher() -> TokenCipher:
    return TokenCipher(get_settings().fernet_key)
