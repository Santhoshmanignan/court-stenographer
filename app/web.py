"""Hosted entry point. Desktop lock and local data are never mounted here."""

import asyncio
import hashlib
import os
import secrets
import re
import tempfile
import zlib
from contextlib import asynccontextmanager
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
import httpx
import psycopg
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles

from . import main, storage

HERE = Path(__file__).parent
COOKIE = "__Host-court"
AI = {
    "/api/test-model",
    "/api/settings/test-key",
    "/api/transcribe-audio",
    "/api/format-transcript",
    "/api/draft-document",
    "/ws/live-transcribe",
}


def database():
    return psycopg.AsyncConnection.connect(
        os.environ["DATABASE_URL"], prepare_threshold=None, connect_timeout=10
    )


@asynccontextmanager
async def lifespan(app):
    for name in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "DESK_KEY"):
        if not os.getenv(name):
            raise RuntimeError(f"Missing {name}")
    AESGCM(bytes.fromhex(os.environ["DESK_KEY"]))
    async with await database() as db:
        await db.execute((HERE / "schema.sql").read_text())
    yield


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def error(message, status=400):
    return JSONResponse({"error": message}, status)


async def provider(path, body, token=None):
    headers = {"apikey": os.environ["SUPABASE_PUBLISHABLE_KEY"]}
    if token:
        headers["Authorization"] = "Bearer " + token
    async with httpx.AsyncClient(timeout=15) as client:
        result = await client.request(
            ("GET" if body is None else "PUT") if token else "POST",
            os.environ["SUPABASE_URL"].rstrip("/") + "/auth/v1/" + path,
            headers=headers,
            json=body,
        )
        result.raise_for_status()
        return result.json() if result.content else {}


passwords = PasswordHasher(parallelism=1)
password_slots = asyncio.Semaphore(2)
dummy_hash = passwords.hash(secrets.token_hex(32))


async def throttle(action, name):
    async with await database() as db:
        await db.execute("DELETE FROM desk.auth_limits WHERE expires <= now()")
        for bucket, limit in [
            (action, 20 if action == "signup" else 100),
            (action + ":" + name, 10),
        ]:
            row = await db.execute(
                """INSERT INTO desk.auth_limits VALUES (%s,now()+interval '10 minutes',1)
                ON CONFLICT(bucket) DO UPDATE SET attempts=desk.auth_limits.attempts+1
                WHERE desk.auth_limits.attempts < %s RETURNING attempts""",
                (bucket, limit),
            )
            if not await row.fetchone():
                return error("Too many attempts. Wait 10 minutes and try again.", 429)


async def change_password(request):
    data = await request.json()
    current, new = data.get("current"), data.get("new")
    if not isinstance(current, str) or not 1 <= len(current) <= 256:
        return error("Enter your current password.")
    if not isinstance(new, str) or not 12 <= len(new) <= 256:
        return error("Use a password of 12–256 characters.")
    if new != data.get("confirm") or new == current:
        return error("Choose a different password and enter it twice.")
    owner = request.state.owner
    blocked = await throttle("change", str(owner))
    if blocked:
        return blocked
    async with await database() as db:
        row = await db.execute(
            "SELECT password_hash FROM desk.usernames WHERE owner=%s", (owner,)
        )
        local = await row.fetchone()
    if local:
        async with password_slots:
            try:
                await asyncio.to_thread(passwords.verify, local[0], current)
            except VerifyMismatchError:
                return error("Current password incorrect.")
            hashed = await asyncio.to_thread(passwords.hash, new)
    else:
        try:
            auth = await provider("token?grant_type=password", {
                "email": request.state.email, "password": current
            })
            if str(auth["user"]["id"]) != str(owner):
                return error("Sign in again.", 401)
            await provider("user", {"password": new}, auth["access_token"])
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                return error("Too many attempts. Try again later.", 429)
            return error("Check your current password and choose a strong new password.")
        except (httpx.HTTPError, KeyError):
            return error("Account service unavailable. Try again later.", 503)
    async with await database() as db:
        if local:
            result = await db.execute(
                "UPDATE desk.usernames SET password_hash=%s WHERE owner=%s AND password_hash=%s",
                (hashed, owner, local[0]),
            )
            if not result.rowcount:
                return error("Password already changed. Sign in again.", 409)
        await db.execute(
            "DELETE FROM desk.sessions WHERE owner=%s AND token<>%s",
            (owner, digest(request.cookies[COOKIE])),
        )
    return JSONResponse({"message": "Password changed. Other sessions signed out."})


async def username_account(action, name, password):
    if action not in ("login", "signup"):
        return error("Username accounts have no email recovery.")
    if not isinstance(name, str) or not re.fullmatch(
        r"[A-Za-z0-9_]{3,32}", name.strip()
    ):
        return error("Use 3–32 letters A–Z, numbers or underscores for your username.")
    name = name.strip().lower()
    if not 12 <= len(password) <= 256:
        return error("Use a password of 12–256 characters.")
    # Enforce shared and per-name limits across workers before expensive hashing.
    blocked = await throttle(action, name)
    if blocked:
        return blocked
    async with await database() as db:
        row = await db.execute(
            "SELECT owner,password_hash FROM desk.usernames WHERE username=%s", (name,)
        )
        existing = await row.fetchone()
    async with password_slots:
        if action == "signup":
            hashed = await asyncio.to_thread(passwords.hash, password)
        else:
            try:
                await asyncio.to_thread(
                    passwords.verify, existing[1] if existing else dummy_hash, password
                )
            except VerifyMismatchError:
                return error(
                    "Username or password incorrect. New here? Choose Create account."
                )
    if action == "signup":
        async with await database() as db:
            row = await db.execute(
                """INSERT INTO desk.usernames(username,password_hash) VALUES (%s,%s)
                ON CONFLICT DO NOTHING RETURNING owner""",
                (name, hashed),
            )
            if not await row.fetchone():
                return error("That username is taken. Choose another or sign in.", 409)
        return JSONResponse(
            {"message": "Username created. Sign in with your new password."}
        )
    if not existing:
        return error("Username or password incorrect.")
    return await start_session(existing[0], name)


async def account(request):
    if int(request.headers.get("content-length", "-1")) not in range(1, 8193):
        return error("Invalid request.")
    action = request.path_params["action"]
    data = await request.json()
    email = str(data.get("email", "")).strip()
    password = str(data.get("password", ""))
    if "username" in data:
        return await username_account(action, data["username"], password)
    credentials = {"email": email, "password": password}
    try:
        if action == "recover":
            await provider("recover", {"email": email})
            return JSONResponse(
                {
                    "message": "Open the reset link in your email or enter the recovery code below."
                }
            )
        if action in ("signup", "reset") and len(password) < 12:
            return error("Use at least 12 characters.")
        if action == "signup":
            await provider("signup", credentials)
            return JSONResponse(
                {"message": "Check your email to confirm, then sign in."}
            )
        if action == "reset":
            token = data.get("recovery_token")
            if token:
                if (
                    not isinstance(token, str)
                    or not token.isascii()
                    or not token.isprintable()
                ):
                    return error("Invalid recovery link.")
                user = await provider("user", None, token)
                if user["email"].casefold() != email.casefold():
                    return error("Enter the email address that received the link.")
            else:
                result = await provider(
                    "verify",
                    {"email": email, "token": data["code"], "type": "recovery"},
                )
                token = result["access_token"]
            updated = await provider("user", {"password": password}, token)
            async with await database() as db:
                await db.execute(
                    "DELETE FROM desk.sessions WHERE owner=%s", (updated["id"],)
                )
            return JSONResponse({"message": "Password changed. Sign in again."})
        if action != "login":
            return error("Unknown action.")
        user = (await provider("token?grant_type=password", credentials))["user"]
    except httpx.HTTPStatusError as exc:
        response = exc.response
        try:
            details = response.json()
        except ValueError:
            details = {}
        code = details.get("error_code") if isinstance(details, dict) else None
        if code == "over_email_send_rate_limit" or (
            response.status_code == 429 and "email rate limit" in response.text.lower()
        ):
            return error(
                "Email sending limit reached. Check your inbox and spam folder. Try again in an hour or create a separate username account.",
                429,
            )
        if response.status_code == 429:
            return error("Too many attempts. Please wait and try again later.", 429)
        if code == "email_address_not_authorized":
            return error(
                "Email delivery is restricted. Ask the site owner to configure a custom email sender.",
                403,
            )
        if code == "email_not_confirmed":
            return error(
                "Confirm your email before signing in. Check your spam folder too."
            )
        if code == "invalid_credentials":
            return error(
                "Email or password incorrect. If this is your first visit, choose Create account first."
            )
        if response.status_code >= 500:
            return error("The account service is unavailable. Try again later.", 503)
        return error("Check your email, password or recovery code and try again.")
    except (httpx.HTTPError, KeyError):
        return error("Check your details, email confirmation or code and try again.")
    if not user.get("email_confirmed_at"):
        return error("Confirm your email first.")
    return await start_session(user["id"], user["email"])


async def start_session(owner, identifier):
    token = secrets.token_urlsafe(32)
    async with await database() as db:
        await db.execute(
            "DELETE FROM desk.sessions WHERE touched < now()-interval '15 minutes' OR created < now()-interval '12 hours'"
        )
        await db.execute(
            "INSERT INTO desk.sessions(token,owner,email) VALUES(%s,%s,%s)",
            (digest(token), owner, identifier),
        )
    response = JSONResponse({"ok": True})
    response.set_cookie(
        COOKIE, token, secure=True, httponly=True, samesite="strict", max_age=43200
    )
    return response


async def identify(request):
    token = digest(request.cookies.get(COOKIE, ""))
    async with await database() as db:
        # Polls check validity without extending idle sessions.
        touch = "touched" if request.url.path == "/api/access" else "now()"
        cursor = await db.execute(
            f"""UPDATE desk.sessions SET touched={touch}
            WHERE token=%s AND touched>now()-interval '15 minutes'
            AND created>now()-interval '12 hours' RETURNING owner,email""",
            (token,),
        )
        row = await cursor.fetchone()
    if row:
        request.state.owner, request.state.email = row
        request.state.tab = digest(token)
        return True
    return False


async def download(request):
    from starlette.responses import FileResponse

    filename = request.path_params["filename"]
    if filename not in (
        "Court-Stenographer-Windows.zip",
        "Court-Stenographer-Ubuntu.zip",
    ):
        return Response(status_code=404)
    return FileResponse(HERE.parent / "downloads" / filename, filename=filename)


async def index(request):
    downloads = (HERE / "downloads.html").read_text()
    if COOKIE not in request.cookies or not await identify(request):
        return HTMLResponse(
            (HERE / "login.html").read_text().replace("</main>", downloads + "</main>")
        )
    page = (main.STATIC_DIR / "index.html").read_text()
    page = page.replace(
        '<script src="/static/app.js">',
        f'<script>window.deskTab="{request.state.tab}"</script><script src="/static/app.js">',
    )
    page = page.replace("on this computer", "in your cloud account").replace(
        "on this PC", "in your cloud account"
    )
    page = page.replace(
        "Local only keeps new dictation and document processing in your cloud account.",
        "Disabling Gemini still saves work to your cloud account.",
    )
    page = page.replace(
        "> Local only</label>", "> Disable Gemini (cloud saving stays on)</label>"
    )
    page = re.sub(
        r"Paste your Gemini API key once below[^\n]+",
        "Leave this blank to use the shared key. A personal key is encrypted in your cloud account and overrides the shared key.",
        page,
    )
    page = page.replace(
        "Gemini AI Setup (One-Time)", "Gemini AI · Optional personal key"
    )
    page = page.replace(
        "Keep audio for this case in your cloud account",
        "Save audio to your cloud account (8 MB per clip)",
    )
    marker = '<section id="tab-settings" class="tab-panel">'
    controls = (HERE / "password.html").read_text()
    return HTMLResponse(page.replace(marker, marker + controls + downloads))


async def access(request):
    if request.method == "POST":
        if (await request.json()).get("action") != "lock":
            return error("Use your account password.")
        async with await database() as db:
            await db.execute(
                "DELETE FROM desk.sessions WHERE token=%s",
                (digest(request.cookies[COOKIE]),),
            )
        result = JSONResponse({"ok": True})
        result.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict")
        return result
    return JSONResponse(
        {"enabled": True, "locked": False, "email": request.state.email}
    )


async def reserve(owner):
    # Count attempts, including failed calls. The global ceiling also covers new accounts.
    async with await database() as db:
        for name, limit in ((str(owner), 60), ("all", 300)):
            cursor = await db.execute(
                """INSERT INTO desk.usage(account,calls) VALUES(%s,1)
                ON CONFLICT(account,day) DO UPDATE SET calls=desk.usage.calls+1
                WHERE desk.usage.calls < %s RETURNING calls""",
                (name, limit),
            )
            if not await cursor.fetchone():
                await db.rollback()
                return False
    return True


@asynccontextmanager
async def files(request, root, write):
    owner = request.state.owner
    cipher = AESGCM(bytes.fromhex(os.environ["DESK_KEY"]))
    async with await database() as db:
        if write:
            await db.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (str(owner),)
            )
        path = request.url.path
        if path == "/api/clips":
            folder = "workspaces/" + digest(request.query_params.get("case", "")) + "/%"
            pattern = "path LIKE %s AND path NOT LIKE '%%.json'"
        elif (
            path in AI
            or path == "/api/settings"
            and not write
            or path.startswith("/api/export")
        ):
            folder, pattern = "settings.json", "path=%s"
        elif path == "/api/workspace":
            folder = (
                "workspaces/"
                + digest(request.query_params.get("case", ""))
                + "/draft.json"
            )
            pattern = "path=%s"
        else:
            folder, pattern = "workspaces/%", "path NOT LIKE %s"
        rows = await db.execute(
            "SELECT path,content FROM desk.files WHERE owner=%s AND " + pattern,
            (owner, folder),
        )
        previous = {}
        for name, blob in await rows.fetchall():
            target = root / name
            if not target.resolve().is_relative_to(root):
                raise ValueError("Unexpected path")
            target.parent.mkdir(exist_ok=True, parents=True)
            data = zlib.decompress(
                cipher.decrypt(blob[:12], blob[12:], f"{owner}/{name}".encode())
            )
            target.write_bytes(data)
            previous[name] = hashlib.sha256(data).digest()
        if not write:
            await db.close()
        yield
        if not write:
            return
        for prefix in ("cases-", "documents-"):
            for old in sorted((root / "backups").glob(prefix + "*.json"))[:-20]:
                old.unlink()
        for item in root.rglob("*"):
            if not item.is_file():
                continue
            name = item.relative_to(root).as_posix()
            data = item.read_bytes()
            if previous.pop(name, None) == hashlib.sha256(data).digest():
                continue
            nonce = os.urandom(12)
            blob = nonce + cipher.encrypt(
                nonce, zlib.compress(data), f"{owner}/{name}".encode()
            )
            await db.execute(
                """INSERT INTO desk.files VALUES(%s,%s,%s)
                ON CONFLICT(owner,path) DO UPDATE SET content=excluded.content""",
                (owner, name, blob),
            )
        for name in previous:
            await db.execute(
                "DELETE FROM desk.files WHERE owner=%s AND path=%s", (owner, name)
            )
        size = await db.execute(
            "SELECT sum(octet_length(content)) FROM desk.files WHERE owner=%s", (owner,)
        )
        if ((await size.fetchone())[0] or 0) > 32 * 1024**2:
            raise StorageFull()


class StorageFull(Exception):
    pass


def guarded(endpoint):
    async def handle(request):
        ws = request.scope["type"] == "websocket"
        tab = request.headers.get("x-desk-tab") or request.query_params.get("tab")
        if not await identify(request) or tab != request.state.tab:
            return (
                await request.close(code=1008) if ws else error("Sign in again.", 401)
            )
        path = request.url.path
        if not ws and request.method == "POST":
            limit = (
                8 * 1024**2
                if path in ("/api/clips", "/api/transcribe-audio")
                else 1024**2
            )
            if int(request.headers.get("content-length", "-1")) not in range(limit + 1):
                return error(
                    f"Choose a smaller upload (maximum {limit // 1024**2} MB).", 413
                )
        if path == "/api/access":
            return await access(request)
        if path == "/api/change-password":
            return await endpoint(request)
        if path == "/api/keepalive":
            return JSONResponse({"ok": True})
        write = (
            not ws
            and request.method in ("POST", "DELETE")
            and path.startswith(
                (
                    "/api/cases",
                    "/api/documents",
                    "/api/revisions",
                    "/api/workspace",
                    "/api/clips",
                    "/api/settings",
                )
            )
        )
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            token = storage.web_root.set(root)
            try:
                async with files(request, root, write and path not in AI):
                    if path in AI:
                        settings = storage.get_settings_raw()
                        if (
                            not settings["local_only"]
                            and not settings["gemini_api_key"]
                            and settings["resolved_api_key"]
                        ):
                            if not await reserve(request.state.owner):
                                return (
                                    await request.close(code=1008)
                                    if ws
                                    else error("Shared daily AI limit reached.", 429)
                                )
                    if ws:
                        try:
                            return await asyncio.wait_for(endpoint(request), 900)
                        except TimeoutError:
                            return
                    result = await endpoint(request)
                    if "x-saved-path" in result.headers:
                        del result.headers["x-saved-path"]
                    return result
            except StorageFull:
                return error(
                    "32 MB account limit reached. Remove recordings before saving.", 413
                )
            finally:
                storage.web_root.reset(token)

    return handle


class Guard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        origin = headers.get(b"origin")
        ws = scope["type"] == "websocket"
        if (
            ws or scope["method"] not in ("GET", "HEAD") or origin
        ) and origin != b"https://" + headers.get(b"host", b""):
            if ws:
                return await send({"type": "websocket.close", "code": 1008})
            return await error("Invalid origin.", 403)(scope, receive, send)

        async def secure(message):
            if message["type"] == "http.response.start":
                message["headers"].extend(
                    [
                        (b"cache-control", b"no-store"),
                        (b"x-frame-options", b"DENY"),
                        (b"referrer-policy", b"no-referrer"),
                        (b"x-content-type-options", b"nosniff"),
                    ]
                )
            await send(message)

        await self.app(scope, receive, secure)


routes = [
    Route("/", index),
    Route("/api/change-password", guarded(change_password), methods=["POST"]),
    Route("/downloads/{filename}", download),
    Route("/account/{action}", account, methods=["POST"]),
    Route("/ready", lambda request: Response("OK")),
    Mount("/static", StaticFiles(directory=main.STATIC_DIR)),
]
for route in main.routes:
    if isinstance(route, WebSocketRoute):
        routes.append(WebSocketRoute(route.path, guarded(route.endpoint)))
    elif isinstance(route, Route) and route.path.startswith("/api/"):
        routes.append(
            Route(route.path, guarded(route.endpoint), methods=list(route.methods))
        )
app = Starlette(routes=routes, lifespan=lifespan)
app.add_middleware(Guard)
