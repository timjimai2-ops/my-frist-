"""Ephemeral reviewer for tests only. No private material is written to disk."""
from base64 import b64encode
from functools import wraps
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from app.services.data_warehouse import revision


def signed_fixture(test):
    @wraps(test)
    def run(*args, **kwargs):
        key = Ed25519PrivateKey.generate()
        trust = {"isolated-test-reviewer": key.public_key().public_bytes_raw()}

        def sign(message):
            return b64encode(key.sign(message)).decode()

        with patch.object(revision, "APPROVERS", trust), patch.object(revision, "signature_for", sign):
            return test(*args, **kwargs)
    return run
