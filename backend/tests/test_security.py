from uuid import uuid4

from app.core.security import create_access_token, create_refresh_token, decode_access_token, hash_password, hash_refresh_token, verify_password


def test_password_hash_verifies_without_storing_plaintext() -> None:
    password = "a-strong-test-password"
    password_hash = hash_password(password)

    assert password_hash != password
    assert verify_password(password, password_hash)
    assert not verify_password("incorrect-password", password_hash)


def test_access_token_round_trip() -> None:
    user_id = uuid4()
    token = create_access_token(user_id)

    assert decode_access_token(token) == user_id


def test_invalid_access_token_is_rejected() -> None:
    assert decode_access_token("not-a-valid-token") is None



def test_refresh_tokens_are_random_and_stored_as_hashes() -> None:
    first = create_refresh_token()
    second = create_refresh_token()

    assert first != second
    assert len(hash_refresh_token(first)) == 64
    assert hash_refresh_token(first) != first
    assert hash_refresh_token(first) == hash_refresh_token(first)
