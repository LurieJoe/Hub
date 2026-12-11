"""Credential lookup — macOS Keychain first, environment variable as fallback.

Nothing secret is ever written to disk by Hub. An account in accounts.json
carries only a `secret_ref` label; the actual password is read on demand.

Add a password once:
    security add-generic-password -s "hub-mail" -a "<secret_ref>" -w

Read it back (what this module does):
    security find-generic-password -s "hub-mail" -a "<secret_ref>" -w
"""

import logging
import os
import subprocess

logger = logging.getLogger("hub")

KEYCHAIN_SERVICE = "hub-mail"


def get_secret(secret_ref: str) -> str | None:
    """Resolve a secret by ref. Keychain, then HUB_SECRET_<REF> env var."""
    if not secret_ref:
        return None

    try:
        result = subprocess.run(
            ["security", "find-generic-password",
             "-s", KEYCHAIN_SERVICE, "-a", secret_ref, "-w"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0:
            secret = result.stdout.rstrip("\n")
            if secret:
                return secret
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        # Not on macOS, or `security` unavailable — fall through to env.
        pass

    env_key = "HUB_SECRET_" + secret_ref.upper().replace("-", "_").replace(".", "_")
    return os.getenv(env_key)


def store_secret(secret_ref: str, password: str) -> bool:
    """Write a password into the Keychain (used by setup.sh)."""
    try:
        result = subprocess.run(
            ["security", "add-generic-password",
             "-s", KEYCHAIN_SERVICE, "-a", secret_ref, "-w", password, "-U"],
            capture_output=True, text=True, timeout=10,
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False
