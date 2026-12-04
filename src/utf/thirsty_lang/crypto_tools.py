"""Bounded cryptographic operations shared by the reference and Node hosts."""

import hashlib
import hmac
import secrets
import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

MODULE = "thirst::crypto"
MAX_CRYPTO_BYTES = 1_048_576
MAX_KEY_TEXT = 256
MAX_SIGNATURE_TEXT = 512
RANDOM_TARGET_PREFIX = MODULE + ".random_bytes:"
UUID_TARGET = MODULE + ".uuid4"
_SIGNATURE_PREFIX = "ed25519:"


def _octets(value: object) -> bytes:
    if type(value) is bytes:
        if len(value) <= MAX_CRYPTO_BYTES:
            return value
    elif type(value) is str:
        if len(value) <= MAX_CRYPTO_BYTES:
            try:
                data = value.encode("utf-8")
            except UnicodeError:
                raise ValueError("Crypto input must be valid UTF-8 text") from None
            if len(data) <= MAX_CRYPTO_BYTES:
                return data
    else:
        raise TypeError("Expected text or immutable bytes")
    raise ValueError("Crypto input exceeds 1048576 bytes")


def _key_bytes(key: object) -> bytes:
    if type(key) is bytes and len(key) == 32:
        return key
    if type(key) is str and len(key) <= MAX_KEY_TEXT:
        try:
            data = bytes.fromhex(key)
        except ValueError:
            pass
        else:
            if len(data) == 32:
                return data
    raise ValueError("Expected a 32-byte Ed25519 key")


def sha256(data: object) -> str:
    return hashlib.sha256(_octets(data)).hexdigest()


def hmac_sha256(key: object, data: object) -> str:
    secret = _octets(key)
    if not secret:
        raise ValueError("HMAC requires a nonempty key")
    return hmac.digest(secret, _octets(data), "sha256").hex()


def verify_hmac(key: object, data: object, mac: object) -> bool:
    expected = hmac_sha256(key, data)
    return (
        type(mac) is str
        and len(mac) == len(expected)
        and mac.isascii()
        and hmac.compare_digest(expected, mac)
    )


def _private_key(key: object) -> "Ed25519PrivateKey":
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.from_private_bytes(_key_bytes(key))


def sign(data: object, key: object) -> str:
    message = _octets(data)
    return _SIGNATURE_PREFIX + _private_key(key).sign(message).hex()


def public_key(key: object) -> str:
    return _private_key(key).public_key().public_bytes_raw().hex()


def verify(data: object, signature: object, key: object) -> bool:
    message = _octets(data)
    if (
        type(signature) is not str
        or len(signature) > MAX_SIGNATURE_TEXT
        or not signature.startswith(_SIGNATURE_PREFIX)
    ):
        return False
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        proof = bytes.fromhex(signature[len(_SIGNATURE_PREFIX) :])
        if len(proof) != 64:
            return False
        verifier = Ed25519PublicKey.from_public_bytes(_key_bytes(key))
        verifier.verify(proof, message)
    except (ValueError, InvalidSignature):
        return False
    return True


def checked_random_size(n: object) -> int:
    if type(n) is not int or not 0 <= n <= MAX_CRYPTO_BYTES:
        raise ValueError("random_bytes length must be an integer from 0 to 1048576")
    return n


def random_bytes(n: object) -> str:
    return secrets.token_bytes(checked_random_size(n)).hex()


def uuid4() -> str:
    return str(uuid.uuid4())


COMPUTATIONS: dict[str, Callable[..., str | bool]] = {
    "sha256": sha256,
    "hmac": hmac_sha256,
    "hmac_sha256": hmac_sha256,
    "verify_hmac": verify_hmac,
    "sign": sign,
    "ed25519_sign": sign,
    "public_key": public_key,
    "verify": verify,
    "ed25519_verify": verify,
}
