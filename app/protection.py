"""Opt-in, PIN-protected storage and short-lived browser sessions."""
import hashlib
import json
import os
import secrets
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse

from . import storage

live_connections = {}

MAGIC = b"COURTDESK1:"
IDLE = 15 * 60
sessions = {}
key = None
failed_attempts = []


def enabled():
    return (storage.current_path(storage.DATA_DIR) / "lock.json").is_file()


def seal(data):
    if not enabled():
        return data
    if key is None:
        raise PermissionError("Desk is locked.")
    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, data, MAGIC)


def read(path):
    data = path.read_bytes()
    if not data.startswith(MAGIC):
        return data
    if key is None:
        raise PermissionError("Unlock the desk first.")
    payload = data[len(MAGIC):]
    try:
        return AESGCM(key).decrypt(payload[:12], payload[12:], MAGIC)
    except InvalidTag as exc:
        raise ValueError("Encrypted file failed verification.") from exc


def derive(pin, salt):
    return hashlib.scrypt(pin.encode(), salt=salt, dklen=32, n=2**15, r=8, p=1, maxmem=64*1024*1024)


def migrate():
    paths = [storage.SETTINGS_FILE, storage.CASES_FILE, storage.DOCUMENTS_FILE]
    paths.extend(storage.DATA_DIR.glob("*before-restore-*.json"))
    paths.extend((storage.current_path(storage.DATA_DIR) / "backups").glob("*.json"))
    paths.extend((storage.current_path(storage.DATA_DIR) / "workspaces").glob("*/*"))
    for path in paths:
        if path.is_symlink() or not path.is_file() or path.name == "lock.json":
            continue
        if path.suffix in (".json", ".webm", ".m4a"):
            with path.open("rb") as stream:
                if stream.read(len(MAGIC)) == MAGIC:
                    continue
            storage._atomic_write(path, seal(path.read_bytes()))


def expire():
    global key
    for token, last in list(sessions.items()):
        if time.monotonic() - last >= IDLE:
            sessions.pop(token, None)
    if enabled():
        for task, owner in list(live_connections.items()):
            if owner not in sessions:
                task.cancel()
    if not sessions:
        key = None


async def access(request):
    global key
    expire()
    token = request.cookies.get("desk_session")
    if request.method == "GET":
        return JSONResponse({"enabled": enabled(), "locked": enabled() and token not in sessions})
    body = await request.json()
    if body.get("action") == "lock":
        sessions.pop(token, None)
        expire()
        result = JSONResponse({"ok": True})
        result.delete_cookie("desk_session")
        return result
    pin = str(body.get("pin", ""))
    path = storage.current_path(storage.DATA_DIR) / "lock.json"
    setup = body.get("action") == "enable"
    if setup == enabled():
        return JSONResponse({"error": "Refresh the desk before continuing."}, 409)
    failed_attempts[:] = [t for t in failed_attempts if time.monotonic() - t < 60]
    if len(failed_attempts) >= 5:
        return JSONResponse({"error": "Wait one minute before trying again."}, 429)
    if setup:
        if len(pin) < 8:
            return JSONResponse({"error": "Use at least eight characters."}, 400)
        storage.ensure_storage()
        salt = os.urandom(16)
        candidate = derive(pin, salt)
        nonce = os.urandom(12)
        proof = AESGCM(candidate).encrypt(nonce, b"desk", MAGIC)
        storage._atomic_write(path, json.dumps({"salt": salt.hex(), "proof": (nonce+proof).hex()}).encode())
    else:
        config = json.loads(path.read_text())
        candidate = derive(pin, bytes.fromhex(config["salt"]))
        proof = bytes.fromhex(config["proof"])
        try:
            AESGCM(candidate).decrypt(proof[:12], proof[12:], MAGIC)
        except InvalidTag:
            failed_attempts.append(time.monotonic())
            return JSONResponse({"error": "Incorrect PIN or passphrase."}, 403)
    expire()
    key = candidate
    try:
        migrate()
    except OSError:
        expire()
        return JSONResponse({"error": "Encryption incomplete. Check disk access and unlock again."}, 503)
    token = secrets.token_urlsafe(32)
    sessions[token] = time.monotonic()
    result = JSONResponse({"ok": True})
    result.set_cookie("desk_session", token, httponly=True, samesite="strict")
    return result


class AccessGuard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        connection = HTTPConnection(scope)
        path = scope["path"]
        host = connection.headers.get("host", "")
        origin = connection.headers.get("origin")
        trusted = connection.url.hostname in ("localhost", "127.0.0.1", "::1", "testserver")
        if origin and origin not in ("http://" + host, "https://" + host):
            trusted = False
        if connection.headers.get("sec-fetch-site") == "cross-site" and path != "/":
            trusted = False
        expire()
        token = connection.cookies.get("desk_session")
        protected = path.startswith(("/api/", "/ws/")) and path != "/api/access"
        if not trusted or (protected and enabled() and token not in sessions):
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await JSONResponse({"error": "Unlock the court desk."}, 401)(scope, receive, send)
        if protected and token in sessions:
            sessions[token] = time.monotonic()
        async def private_response(message):
            if message["type"] == "http.response.start":
                message["headers"].append((b"cache-control", b"no-store"))
            await send(message)
        await self.app(scope, receive, private_response if protected else send)


def credential_name():
    return "CourtStenographer/" + hashlib.sha256(str(storage.DATA_DIR).encode()).hexdigest()


def save_key(value):
    import win32cred
    win32cred.CredWrite(dict(Type=win32cred.CRED_TYPE_GENERIC, TargetName=credential_name(),
                             CredentialBlob=value.encode("utf-16-le"), UserName="Gemini",
                             Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE), 0)


def load_key():
    import win32cred
    return win32cred.CredRead(credential_name(), win32cred.CRED_TYPE_GENERIC)["CredentialBlob"].decode("utf-16-le")


def delete_key():
    import win32cred
    win32cred.CredDelete(credential_name(), win32cred.CRED_TYPE_GENERIC)
