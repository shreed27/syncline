"""Customer secrets (AI keys, Slack, Linear and Jira tokens), encrypted before they reach the database.

SECRETS_KEY in the server's environment is the master key: 32 random bytes, base64. Each workspace gets its own key,
derived from it, and each value is bound to its workspace and field, so a value copied to another workspace won't open.
To rotate: put the new key first and keep the old one after a comma, run `python -m app.vault`, then drop the old one.
"""
import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import settings

PREFIX = "enc:v1:"
PLAIN_FIELDS = {"askKeyHash"}  # already a one-way hash


class VaultError(RuntimeError):
    pass


def _masters() -> list[bytes]:
    out = []
    for k in settings.env("SECRETS_KEY").split(","):
        if k.strip():
            raw = base64.urlsafe_b64decode(k.strip() + "=" * (-len(k.strip()) % 4))
            if len(raw) != 32:
                raise VaultError("SECRETS_KEY must be 32 bytes, base64-encoded. Make one with: python -m app.vault new")
            out.append(raw)
    return out


def _aead(master: bytes, ws_id: str) -> AESGCM:
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=f"syncline:{ws_id}".encode()).derive(master))


def seal(ws_id: str, path: str, value: str) -> str:
    masters = _masters()
    if not masters:
        if settings.HOSTED:
            raise VaultError("SECRETS_KEY is not set, so customer keys can't be stored safely.")
        return value  # local development without a key: stored as before
    nonce = os.urandom(12)
    return PREFIX + base64.urlsafe_b64encode(nonce + _aead(masters[0], ws_id).encrypt(nonce, value.encode(), f"{ws_id}/{path}".encode())).decode()


def open_(ws_id: str, path: str, value: str) -> str:
    if not value.startswith(PREFIX):
        return value  # saved before encryption was added
    raw = base64.urlsafe_b64decode(value[len(PREFIX):])
    for m in _masters():
        try:
            return _aead(m, ws_id).decrypt(raw[:12], raw[12:], f"{ws_id}/{path}".encode()).decode()
        except InvalidTag:
            continue
    raise VaultError("A saved key can't be opened with this server's SECRETS_KEY.")


def _walk(fn, ws_id: str, data: dict, path: str = "") -> dict:
    """`fn` over every text value, at any depth. Other values (including Firestore's delete marker) pass through."""
    out = {}
    for k, v in data.items():
        p = f"{path}.{k}" if path else k
        out[k] = v if p in PLAIN_FIELDS else _walk(fn, ws_id, v, p) if isinstance(v, dict) else fn(ws_id, p, v) if isinstance(v, str) else v
    return out


def seal_all(ws_id: str, data: dict) -> dict:
    return _walk(seal, ws_id, data)


def open_all(ws_id: str, data: dict) -> dict:
    return _walk(open_, ws_id, data)


def _main() -> None:
    """`new` prints a key. With no argument, re-encrypts every workspace's secrets with the current key."""
    import sys
    if sys.argv[1:] == ["new"]:
        print(base64.urlsafe_b64encode(os.urandom(32)).decode())
        return
    if not _masters():
        sys.exit("Set SECRETS_KEY first. Make one with: python -m app.vault new")
    from .firebase import db
    n = 0
    for ws in db.collection("workspaces").stream():
        ref = ws.reference.collection("private").document("secrets")
        snap = ref.get()
        if snap.exists:
            ref.set(seal_all(ws.id, open_all(ws.id, snap.to_dict() or {})))
            n += 1
    print(f"Encrypted the saved keys of {n} workspaces.")


if __name__ == "__main__":
    _main()
