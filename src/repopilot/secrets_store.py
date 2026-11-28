"""OS-backed secret storage for provider API keys.

On Windows ``keyring`` uses the Windows Credential Manager (DPAPI-protected).
macOS uses Keychain and Linux uses Secret Service. The database never sees a
key, and the API never returns one to the browser.
"""

from __future__ import annotations

from dataclasses import dataclass

import keyring
from keyring.errors import KeyringError

from .config import KEYRING_SERVICE


class SecretStoreError(RuntimeError):
    """Raised when the OS secret store is unavailable or rejects an operation."""


@dataclass
class SecretStore:
    service: str = KEYRING_SERVICE

    def _account(self, provider_id: str) -> str:
        return f"provider:{provider_id}"

    def available(self) -> bool:
        try:
            backend = keyring.get_keyring()
            return backend is not None and getattr(backend, "priority", 0) > 0
        except Exception:
            return False

    def backend_name(self) -> str:
        try:
            return type(keyring.get_keyring()).__name__
        except Exception:
            return "unavailable"

    def set_key(self, provider_id: str, api_key: str) -> None:
        api_key = (api_key or "").strip()
        if not api_key:
            raise SecretStoreError("API key is empty.")
        try:
            keyring.set_password(self.service, self._account(provider_id), api_key)
        except KeyringError as exc:
            raise SecretStoreError(
                "The OS secret store rejected the key. "
                "Check that a keychain/credential service is available."
            ) from exc
        except Exception as exc:  # pragma: no cover - backend-specific
            raise SecretStoreError(f"Could not save the API key: {exc}") from exc

    def get_key(self, provider_id: str) -> str | None:
        try:
            return keyring.get_password(self.service, self._account(provider_id))
        except KeyringError as exc:
            raise SecretStoreError("Could not read from the OS secret store.") from exc
        except Exception:
            return None

    def has_key(self, provider_id: str) -> bool:
        try:
            return bool(self.get_key(provider_id))
        except SecretStoreError:
            return False

    def delete_key(self, provider_id: str) -> None:
        try:
            keyring.delete_password(self.service, self._account(provider_id))
        except keyring.errors.PasswordDeleteError:
            return
        except KeyringError as exc:
            raise SecretStoreError("Could not remove the key from the OS secret store.") from exc
        except Exception:
            return
