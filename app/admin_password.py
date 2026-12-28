"""Password records shared by the offline installer and the console."""
import hashlib
import hmac
import re
import secrets

ROUNDS = 600_000
LEGACY = r"[0-9a-f]{64}"
# Colons are literal in Compose env files and systemd EnvironmentFile.
# Only accept known work factors, never arbitrary costs from configuration.
PREFIX = f"pbkdf2_sha256:{ROUNDS}:"
FORMAT = rf"(?:{LEGACY}|{PREFIX}[0-9a-f]{{32}}:[0-9a-f]{{64}})"


def derive(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ROUNDS)


def encode(password):
    salt = secrets.token_bytes(16)
    return PREFIX + salt.hex() + ":" + derive(password, salt).hex()


def matches(password, record):
    if not isinstance(password, str) or not password or not re.fullmatch(FORMAT, record):
        return False
    try:
        if record.startswith(PREFIX):
            _, _, salt, expected = record.split(":")
            return len(password) <= 256 and hmac.compare_digest(
                derive(password, bytes.fromhex(salt)), bytes.fromhex(expected))
        return hmac.compare_digest(hashlib.sha256(password.encode()).hexdigest(), record)
    except UnicodeEncodeError:
        return False
