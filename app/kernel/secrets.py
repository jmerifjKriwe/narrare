"""Two tiers of API-key storage: the OS keychain first, Fernet as the fallback.

``save_key`` returns exactly what the provider row's ``api_key`` column
holds: an empty string in the keyring tier (the plaintext lives in the OS
keychain under this app's service name and the provider row's id) or Fernet
ciphertext in the Fernet tier (whose key is the ``NARRE_SECRET_KEY``
environment variable). With neither a usable keychain nor
``NARRE_SECRET_KEY``, storing is refused by name — there is no silent third
tier and no auto-generated key file. A key its tier can no longer produce —
a restored database whose keychain was cleared, a rotated
``NARRE_SECRET_KEY`` — fails ``load_key`` with ``KeyUnavailableError``,
whose message names the row's id and never the key.

The module never touches the database: the caller (the settings service)
writes ``api_key`` with the returned column value and ``api_key_hint`` with
the last four characters — a hint, not a secret. ``NARRE_KEYRING=off`` forces
the Fernet tier, so tests and the E2E stack never touch a developer's real
keychain.
"""

from contextlib import suppress
from logging import getLogger
from os import environ
from uuid import UUID  # noqa: TC003

import keyring
from cryptography.fernet import Fernet, InvalidToken
from keyring.backends.null import Keyring as NullKeyring
from keyring.errors import PasswordDeleteError

from app.kernel.errors import CodedError, DomainError, ErrorCode, coded_detail

logger = getLogger("narrare")
SERVICE = "narrare"
"""The keyring service name; the entry's username is the provider row's id."""

_PROBE = "__narrare_tier_probe__"
"""A username no provider row has: reading it only asks the backend to answer."""


class NoKeyStoreError(DomainError, RuntimeError):
    """Neither a usable OS keychain nor ``NARRE_SECRET_KEY``: storing is refused.

    No auto-generated key file exists below the two tiers (design D3), so the
    caller cannot store an ``api_key`` at all until one of them is configured.
    """

    status = 503


class KeyUnavailableError(CodedError, RuntimeError):
    """The stored key cannot be produced again: gone from the keychain, or
    undecryptable ciphertext. The message names the row's id — and never the
    key — so a caller can say which configuration lost its key while the
    masked list keeps showing the hint.
    """

    status = 503
    code = ErrorCode.KEY_UNAVAILABLE

    def payload(self) -> dict[str, object]:
        return coded_detail(self.code, str(self))


def _keyring_usable() -> bool:
    """Whether the OS keychain can really hold entries for this process.

    ``NARRE_KEYRING=off`` forces the Fernet tier (the knob tests use). A
    fail or vault backend raises on every operation, and the null backend
    accepts writes that go nowhere — either way a saved key would be silently
    lost, so neither counts as a keychain.
    """
    if environ.get("NARRE_KEYRING", "").strip().lower() == "off":
        return False
    backend = keyring.get_keyring()
    if isinstance(backend, NullKeyring):
        return False
    try:
        backend.get_password(SERVICE, _PROBE)
    except Exception:
        # The backend announced itself but cannot answer (fail, vault, or a
        # keychain this process may not reach): not a place to store a key.
        return False
    return True


def _fernet() -> Fernet | None:
    """The Fernet tier's cipher, or ``None`` when ``NARRE_SECRET_KEY`` is unset."""
    secret = environ.get("NARRE_SECRET_KEY")
    if not secret:
        return None
    return Fernet(secret.encode())


PROBE_KEY_STORE_REMEDY = (
    "the API key has nowhere to be stored yet: no OS keychain is available and"
    " NARRE_SECRET_KEY is not set — set NARRE_SECRET_KEY, or make a keychain"
    " available, and probe again"
)
"""The probe problem a carried key meets when neither tier is configured:
one sentence for every probe door (the language model's and the embedding
endpoint's), so the remedy never drifts between the two faces."""


def can_store_key() -> bool:
    """Whether a plaintext key can be stored at all: one of the two tiers is there.

    The probe asks this before provisioning does: a form that carries a key
    and finds no store learns it at the probe — as the probe problem naming
    the remedy (a usable keychain or ``NARRE_SECRET_KEY``) — while the save's
    own :class:`NoKeyStoreError` stays the 503 that guards the race between
    probe and commit.
    """
    return _keyring_usable() or _fernet() is not None


def save_key(profile_id: UUID, plaintext: str) -> str:
    """Store the key in the best available tier and name what it returned.

    The return value is what the ``api_key`` column holds: ``""`` when the
    keychain took the plaintext, Fernet ciphertext otherwise. Raises
    :class:`NoKeyStoreError` when no tier can store a key.
    """
    if _keyring_usable():
        keyring.set_password(SERVICE, str(profile_id), plaintext)
        return ""
    fernet = _fernet()
    if fernet is None:
        raise NoKeyStoreError(
            "no OS keychain is available and NARRE_SECRET_KEY is not set; "
            "an API key cannot be stored"
        )
    return fernet.encrypt(plaintext.encode()).decode()


def load_key(profile_id: UUID, column: str) -> str:
    """Produce the plaintext again from whichever tier stored it.

    ``column`` is the row's ``api_key`` value, which names its tier: empty
    means the keychain holds the key, anything else is ciphertext to decrypt.
    Raises :class:`KeyUnavailableError` — the message names the row's id —
    when the tier cannot produce the key. The id is a provider row's today
    (models carry no key of their own any more); the wording names no table,
    so both histories read it the same way.
    """
    entry = str(profile_id)
    if not column:
        stored: str | None = None
        if _keyring_usable():
            with suppress(Exception):
                stored = keyring.get_password(SERVICE, entry)
        if stored is not None:
            return stored
        raise KeyUnavailableError(f"the keychain no longer holds the key stored under {entry}")
    fernet = _fernet()
    if fernet is None:
        raise KeyUnavailableError(
            f"cannot decrypt the key stored under {entry}: NARRE_SECRET_KEY is not set"
        )
    try:
        return fernet.decrypt(column.encode()).decode()
    except InvalidToken:
        raise KeyUnavailableError(f"cannot decrypt the key stored under {entry}") from None


def erase_key(profile_id: UUID) -> None:
    """Remove the keychain entry this provider row's key lives in, if any.

    The Fernet tier has no keychain entry (the ciphertext sits in the
    column, which the caller deletes with the row), and a missing entry is
    not an error: erasing a provider row that never stored a key stays
    quiet. The caller deletes the row first and erases second — the erase
    is the one side effect no transaction can roll back.
    """
    if not _keyring_usable():
        return
    with suppress(PasswordDeleteError, KeyError):
        keyring.delete_password(SERVICE, str(profile_id))


def _log_compensation_failure(stage: str, profile_id: UUID, failure: BaseException) -> None:
    logger.error("key store %s failed for %s (%s)", stage, profile_id, type(failure).__name__)


def _keychain(profile_id: UUID, plaintext: str | None) -> None:
    if not _keyring_usable():
        raise NoKeyStoreError("no OS keychain is available")
    if plaintext is None:
        with suppress(PasswordDeleteError, KeyError):
            keyring.delete_password(SERVICE, str(profile_id))
    else:
        keyring.set_password(SERVICE, str(profile_id), plaintext)


def erase_new_key(profile_id: UUID) -> None:
    rollback_key(profile_id, "", None, None, "")


def previous_key(profile_id: UUID, column: str, hint: str | None) -> str | None:
    if column or hint is None:
        return None
    try:
        return load_key(profile_id, "")
    except Exception as failure:
        _log_compensation_failure("capture", profile_id, failure)
        return None


def rollback_key(
    profile_id: UUID,
    prior_column: str,
    prior_hint: str | None,
    prior_key: str | None,
    written_column: str | None,
) -> None:
    if written_column != "":
        return
    previous_key = not prior_column and prior_hint is not None
    try:
        if previous_key and prior_key is not None:
            _keychain(profile_id, prior_key)
        else:
            _keychain(profile_id, None)
    except Exception as failure:
        stage = "restore" if previous_key and prior_key is not None else "erase"
        _log_compensation_failure(stage, profile_id, failure)
