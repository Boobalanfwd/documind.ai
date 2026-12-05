import pytest

from documind.application.security import (
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from documind.infrastructure.models import Base
from documind.infrastructure.settings import AuthSettings


def test_password_hash_uses_scrypt_and_rejects_wrong_passwords():
    encoded = hash_password("long-enough password value")
    assert encoded.startswith("scrypt$32768$")
    assert verify_password("long-enough password value", encoded)
    assert not verify_password("incorrect password value", encoded)
    assert not verify_password("x", "not-a-password-hash")


def test_access_token_signature_and_type_are_validated():
    token = create_access_token("user-id", "test-secret-key-which-is-long-enough")
    assert decode_access_token(token, "test-secret-key-which-is-long-enough").user_id == "user-id"
    with pytest.raises(ValueError, match="invalid_access_token"):
        decode_access_token(token, "different-secret-key-which-is-long-enough")


def test_refresh_tokens_are_opaque_and_only_stored_as_hashes():
    first, second = generate_refresh_token(), generate_refresh_token()
    assert first != second
    assert hash_refresh_token(first) != first
    assert len(hash_refresh_token(first)) == 64


def test_production_requires_a_non_default_authentication_secret(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("AUTH_SECRET_KEY", raising=False)
    with pytest.raises(ValueError, match="production_auth_secret_required"):
        AuthSettings().validate_production_secret()


def test_sqlalchemy_metadata_contains_all_phase_eight_entities():
    assert {
        "users",
        "refresh_tokens",
        "workspaces",
        "workspace_members",
        "documents",
        "document_versions",
        "document_chunks",
        "ingestion_jobs",
        "conversations",
        "messages",
        "message_citations",
        "user_feedback",
        "usage_logs",
        "audit_logs",
    } <= set(Base.metadata.tables)
