"""Storage connections: token encryption is bound to user and kind; backend lookup by row."""

import uuid

import pytest

from app.models import Provider
from app.services import crypto, storage


def test_storage_token_round_trips_and_is_bound_to_user_and_kind() -> None:
    user = uuid.uuid4()
    ciphertext, nonce = crypto.encrypt_storage_token("1//refresh-token", user, "gdrive")
    assert b"refresh" not in ciphertext
    assert crypto.decrypt_storage_token(ciphertext, nonce, user, "gdrive") == "1//refresh-token"
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_storage_token(ciphertext, nonce, uuid.uuid4(), "gdrive")
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_storage_token(ciphertext, nonce, user, "other")


def test_storage_ciphertext_cannot_be_read_as_an_llm_provider_key() -> None:
    user = uuid.uuid4()
    ciphertext, nonce = crypto.encrypt_storage_token("secret", user, "google")
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt(ciphertext, nonce, user, Provider.google)


def test_backend_for_without_connection_is_the_named_backend() -> None:
    assert storage.backend_for("local") is storage.backend_named("local")
    assert storage.backend_for("local", None) is storage.backend_named("local")


def test_backend_for_refuses_a_connection_on_a_backend_that_takes_none() -> None:
    with pytest.raises(storage.StorageError):
        storage.backend_for("local", uuid.uuid4())
    with pytest.raises(storage.StorageError):
        storage.backend_for("gdrive", uuid.uuid4())
