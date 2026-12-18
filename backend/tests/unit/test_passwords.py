"""Unit tests for scrypt password hashing."""

from __future__ import annotations

import pytest

from app.security.passwords import hash_password, verify_password


class TestHashPassword:
    def test_hash_is_salted_and_verifiable(self):
        first = hash_password("correct horse battery staple")
        second = hash_password("correct horse battery staple")
        assert first.startswith("scrypt$")
        assert first != second  # random salt per hash
        assert verify_password("correct horse battery staple", first)
        assert verify_password("correct horse battery staple", second)

    def test_wrong_password_is_rejected(self):
        stored = hash_password("right-password")
        assert verify_password("wrong-password", stored) is False
        assert verify_password("right-password ", stored) is False
        assert verify_password("", stored) is False

    @pytest.mark.parametrize(
        "stored",
        [
            "",
            "plaintext",
            "bcrypt$2b$12$abcdefghijklmnopqrstuv",
            "scrypt$16384$8$1$not-base64-$$$",
            "scrypt$notanint$8$1$c2FsdA$aGFzaA",
            "scrypt$16384$8$1$c2FsdA",
        ],
    )
    def test_malformed_hashes_are_rejected(self, stored):
        assert verify_password("anything", stored) is False

    def test_tampered_parameters_are_rejected(self):
        stored = hash_password("password-1")
        _, _, r, p, salt, digest = stored.split("$")
        # A huge n would be a denial-of-service vector; it is out of bounds.
        assert verify_password("password-1", f"scrypt${2**21}${r}${p}${salt}${digest}") is False
        assert verify_password("password-1", f"scrypt${2**14}$0$1${salt}${digest}") is False

    def test_empty_password_cannot_be_hashed(self):
        with pytest.raises(ValueError):
            hash_password("")

    def test_non_string_inputs_are_rejected(self):
        assert verify_password(None, hash_password("x")) is False  # type: ignore[arg-type]
        assert verify_password("x", None) is False  # type: ignore[arg-type]
