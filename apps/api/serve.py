"""Post Studio server: SQLite storage, accounts, encrypted bot tokens and Telegram proxy."""

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import traceback
import urllib.error
import urllib.request
from contextlib import contextmanager
from functools import partial
from http.cookies import CookieError, SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    raise SystemExit(
        "Missing server dependencies. Run: python -m pip install -r apps/api/requirements.txt"
    )


ROOT = Path(__file__).resolve().parent
LEGACY_WEB = ROOT.parent / "web"
DATA_DIR = ROOT / "data"
DEFAULT_DB = DATA_DIR / "post-studio.db"
LEGACY_DB = LEGACY_WEB / "data" / DEFAULT_DB.name

SESSION_COOKIE = "post_studio_session"
SESSION_TTL = 30 * 24 * 60 * 60
MIN_PASSWORD_LENGTH = 8
MAX_JSON_BODY = 2 * 1024 * 1024
MAX_UPLOAD_BODY = 60 * 1024 * 1024

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
TOKEN_RE = re.compile(r"^\d+:[A-Za-z0-9_-]+$")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
BOT_ID_RE = re.compile(r"^\d+$")
ALLOWED_TELEGRAM_METHODS = {
    "getMe",
    "getChat",
    "getChatMember",
    "getUpdates",
    "sendMessage",
    "sendPhoto",
    "sendDocument",
}
POST_STATUSES = {"Unknown", "Sent", "Rejected"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  password_hash TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at INTEGER NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS bots (
  row_id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  bot_id TEXT NOT NULL,
  name TEXT NOT NULL,
  token_ciphertext BLOB NOT NULL,
  position INTEGER NOT NULL,
  created_at INTEGER NOT NULL,
  UNIQUE(user_id, bot_id)
);
CREATE TABLE IF NOT EXISTS chats (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  bot_id TEXT NOT NULL,
  chat_id TEXT NOT NULL,
  title TEXT NOT NULL,
  type TEXT NOT NULL,
  rights TEXT NOT NULL,
  PRIMARY KEY(user_id, bot_id, chat_id)
);
CREATE TABLE IF NOT EXISTS templates (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  bot_id TEXT NOT NULL,
  id TEXT NOT NULL,
  name TEXT NOT NULL,
  text TEXT NOT NULL,
  PRIMARY KEY(user_id, bot_id, id)
);
CREATE UNIQUE INDEX IF NOT EXISTS templates_unique_name
  ON templates(user_id, bot_id, name COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS posts (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  bot_id TEXT NOT NULL,
  id TEXT NOT NULL,
  time INTEGER NOT NULL,
  chat TEXT NOT NULL,
  title TEXT NOT NULL,
  message TEXT NOT NULL,
  filename TEXT,
  status TEXT NOT NULL,
  detail TEXT NOT NULL,
  PRIMARY KEY(user_id, bot_id, id)
);
CREATE INDEX IF NOT EXISTS posts_time ON posts(user_id, bot_id, time DESC);
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def load_env_file(path):
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].strip()
        if key:
            os.environ.setdefault(key, value)


def load_secret_key(data_dir):
    env = os.environ.get("POST_STUDIO_SECRET_KEY", "").strip()
    if env:
        try:
            key = base64.urlsafe_b64decode(env + "=" * (-len(env) % 4))
        except Exception:
            key = b""
        if len(key) != 32:
            raise SystemExit(
                "POST_STUDIO_SECRET_KEY must be a URL-safe base64 encoded 32-byte key."
            )
        return key
    path = Path(data_dir) / "secret.key"
    if path.exists():
        try:
            key = base64.urlsafe_b64decode(path.read_text(encoding="utf-8").strip())
        except Exception:
            key = b""
        if len(key) != 32:
            raise SystemExit(f"Encryption key file {path} is damaged.")
        return key
    path.parent.mkdir(parents=True, exist_ok=True)
    key = os.urandom(32)
    path.write_text(base64.urlsafe_b64encode(key).decode("ascii"), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    print(f"Generated local encryption key at {path}. Back it up.")
    return key


def hash_password(password):
    salt = os.urandom(16)
    n, r, p = 2**15, 8, 1
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32, maxmem=64 * 1024 * 1024
    )
    return "$".join(
        (
            "scrypt",
            str(n),
            str(r),
            str(p),
            base64.urlsafe_b64encode(salt).decode("ascii"),
            base64.urlsafe_b64encode(digest).decode("ascii"),
        )
    )


def verify_password(password, encoded):
    try:
        scheme, n_text, r_text, p_text, salt_text, digest_text = encoded.split("$")
        if scheme != "scrypt":
            return False
        n, r, p = int(n_text), int(r_text), int(p_text)
        salt = base64.urlsafe_b64decode(salt_text)
        expected = base64.urlsafe_b64decode(digest_text)
    except Exception:
        return False
    candidate = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=len(expected),
        maxmem=64 * 1024 * 1024,
    )
    return hmac.compare_digest(candidate, expected)


class LoginThrottle:
    WINDOW = 60
    LIMIT = 10

    def __init__(self):
        self.failures = {}
        self.lock = threading.Lock()

    def _recent(self, key):
        now = time.time()
        recent = [stamp for stamp in self.failures.get(key, []) if now - stamp < self.WINDOW]
        self.failures[key] = recent
        return recent

    def blocked(self, key):
        with self.lock:
            return len(self._recent(key)) >= self.LIMIT

    def fail(self, key):
        with self.lock:
            self._recent(key).append(time.time())

    def clear(self, key):
        with self.lock:
            self.failures.pop(key, None)


class App:
    def __init__(self, db_path, secret_key, allowed_origins, static_dir):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.aes = AESGCM(secret_key)
        self.allowed_origins = allowed_origins
        self.static_dir = static_dir
        self.throttle = LoginThrottle()
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def encrypt_token(aes, user_id, bot_id, token):
    nonce = os.urandom(12)
    ciphertext = aes.encrypt(nonce, token.encode("utf-8"), f"{user_id}:{bot_id}".encode("utf-8"))
    return nonce + ciphertext


def decrypt_token(aes, user_id, bot_id, blob):
    nonce, ciphertext = blob[:12], blob[12:]
    return aes.decrypt(nonce, ciphertext, f"{user_id}:{bot_id}".encode("utf-8")).decode("utf-8")


def mark_default(conn, user_id, bot_id):
    rows = conn.execute(
        "SELECT bot_id FROM bots WHERE user_id=? ORDER BY position, row_id", (user_id,)
    ).fetchall()
    ids = [row["bot_id"] for row in rows]
    if bot_id not in ids:
        raise ApiError(404, "Bot not found.")
    ids.remove(bot_id)
    ids.insert(0, bot_id)
    for position, current in enumerate(ids):
        conn.execute(
            "UPDATE bots SET position=? WHERE user_id=? AND bot_id=?",
            (position, user_id, current),
        )


def renumber_bots(conn, user_id):
    rows = conn.execute(
        "SELECT bot_id FROM bots WHERE user_id=? ORDER BY position, row_id", (user_id,)
    ).fetchall()
    for position, row in enumerate(rows):
        conn.execute(
            "UPDATE bots SET position=? WHERE user_id=? AND bot_id=?",
            (position, user_id, row["bot_id"]),
        )


def bots_for(conn, user_id):
    rows = conn.execute(
        "SELECT bot_id, name FROM bots WHERE user_id=? ORDER BY position, row_id", (user_id,)
    ).fetchall()
    return [
        {"id": row["bot_id"], "name": row["name"], "isDefault": index == 0}
        for index, row in enumerate(rows)
    ]


def check_username(value):
    if not isinstance(value, str) or not USERNAME_RE.fullmatch(value.strip()):
        raise ApiError(
            400, "Use 3–32 letters, numbers, dots, dashes or underscores for the username."
        )
    return value.strip()


def check_password(value):
    if not isinstance(value, str) or len(value) < MIN_PASSWORD_LENGTH:
        raise ApiError(400, f"Use a password of at least {MIN_PASSWORD_LENGTH} characters.")
    if len(value) > 200:
        raise ApiError(400, "Use a password of at most 200 characters.")
    return value


def check_bot_name(value):
    if not isinstance(value, str):
        raise ApiError(400, "Enter a valid bot name.")
    label = value.strip()
    if len(label) > 80 or TOKEN_RE.search(label):
        raise ApiError(400, "Use a short bot name without credentials.")
    return label


def require_bot_id(value):
    if not BOT_ID_RE.fullmatch(value):
        raise ApiError(400, "Invalid bot ID.")
    return value


def require_text(data, key, max_length, *, required=True, default=""):
    value = data.get(key, default if not required else None)
    if value is None:
        if required:
            raise ApiError(400, f"Missing {key}.")
        return None
    if not isinstance(value, str):
        raise ApiError(400, f"Invalid {key}.")
    if required and not value.strip():
        raise ApiError(400, f"Missing {key}.")
    if len(value) > max_length:
        raise ApiError(400, f"{key} is too long.")
    return value


class PostStudioHandler(SimpleHTTPRequestHandler):
    server_version = "PostStudio"

    @property
    def app(self):
        return self.server.app

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("HEAD")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _dispatch(self, method):
        path = urlsplit(self.path).path
        if path == "/api" or path.startswith("/api/"):
            if method == "HEAD":
                self.json_response(405, {"error": "Method not allowed."})
                return
            self._handle_api(method)
        elif self.app.static_dir is None:
            self.send_error(404)
        elif method == "GET":
            super().do_GET()
        elif method == "HEAD":
            super().do_HEAD()
        else:
            self.send_error(405)

    def json_response(self, status, data, headers=None):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _origin_ok(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True
        if origin in self.app.allowed_origins:
            return True
        host = self.headers.get("Host")
        return bool(host) and origin in {f"http://{host}", f"https://{host}"}

    def _is_https(self):
        forwarded = self.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()
        if forwarded:
            return forwarded == "https"
        return self.headers.get("Origin", "").startswith("https://")

    def _read_body(self, limit):
        length = self.headers.get("Content-Length")
        if length is None:
            return b""
        try:
            size = int(length)
        except ValueError:
            raise ApiError(400, "Invalid Content-Length.")
        if size < 0 or size > limit:
            self.close_connection = True
            raise ApiError(413, "Request is too large.")
        return self.rfile.read(size) if size else b""

    def _read_json(self):
        if self.headers.get_content_type() != "application/json":
            raise ApiError(400, "Send JSON with Content-Type: application/json.")
        raw = self._read_body(MAX_JSON_BODY)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "Invalid JSON body.")
        if not isinstance(data, dict):
            raise ApiError(400, "JSON body must be an object.")
        return data

    def _session_hash(self):
        raw = self.headers.get("Cookie")
        if not raw:
            return None
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
        except CookieError:
            return None
        morsel = cookie.get(SESSION_COOKIE)
        if not morsel or not morsel.value:
            return None
        return hashlib.sha256(morsel.value.encode("utf-8")).hexdigest()

    def _current_user(self):
        token_hash = self._session_hash()
        if not token_hash:
            return None
        with self.app.connect() as conn:
            row = conn.execute(
                "SELECT u.id, u.username FROM sessions s JOIN users u ON u.id = s.user_id "
                "WHERE s.token_hash=? AND s.expires_at>?",
                (token_hash, int(time.time())),
            ).fetchone()
        return {"id": row["id"], "username": row["username"]} if row else None

    def _require_user(self):
        user = self._current_user()
        if not user:
            raise ApiError(401, "Sign in again.")
        return user

    def _cookie_header(self, token, max_age):
        parts = [
            f"{SESSION_COOKIE}={token}",
            "Path=/",
            "HttpOnly",
            "SameSite=Strict",
            f"Max-Age={max_age}",
        ]
        if self._is_https():
            parts.append("Secure")
        return "; ".join(parts)

    def _start_session(self, conn, user_id):
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        conn.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
        conn.execute(
            "INSERT INTO sessions(token_hash, user_id, expires_at, created_at) VALUES(?,?,?,?)",
            (hashlib.sha256(token.encode("utf-8")).hexdigest(), user_id, now + SESSION_TTL, now),
        )
        return token

    def _handle_api(self, method):
        try:
            if method != "GET" and not self._origin_ok():
                self.close_connection = True
                raise ApiError(403, "Cross-site request blocked.")
            path = urlsplit(self.path).path
            segments = [unquote(segment) for segment in path.split("/") if segment]
            self._route(method, segments[1:])
        except ApiError as error:
            self.json_response(error.status, {"error": error.message})
        except sqlite3.IntegrityError:
            self.json_response(409, {"error": "That record conflicts with existing data."})
        except Exception:
            self.log_error("%s", traceback.format_exc())
            self.json_response(500, {"error": "Server error. Try again."})

    def _route(self, method, parts):
        if not parts:
            raise ApiError(404, "Not found.")

        if parts[0] == "auth":
            return self._route_auth(method, parts[1:])

        if parts[0] == "bots":
            if len(parts) == 1:
                if method == "GET":
                    user = self._require_user()
                    with self.app.connect() as conn:
                        return self.json_response(200, bots_for(conn, user["id"]))
                if method == "POST":
                    return self._create_bot()
            if len(parts) == 2:
                bot_id = require_bot_id(parts[1])
                if method == "PUT":
                    return self._update_bot(bot_id)
                if method == "DELETE":
                    return self._delete_bot(bot_id)
            if len(parts) == 3 and parts[2] == "default" and method == "POST":
                return self._set_default_bot(require_bot_id(parts[1]))
            if len(parts) == 4 and parts[2] == "telegram" and method == "POST":
                return self._telegram_proxy(require_bot_id(parts[1]), parts[3])
            if len(parts) >= 3:
                return self._route_bot_data(method, require_bot_id(parts[1]), parts[2:])

        raise ApiError(404, "Not found.")

    def _route_auth(self, method, parts):
        if parts == ["status"] and method == "GET":
            user = self._current_user()
            with self.app.connect() as conn:
                needs_setup = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
            body = {"needsSetup": needs_setup}
            if user:
                body["username"] = user["username"]
            return self.json_response(200, body)

        if parts == ["setup"] and method == "POST":
            data = self._read_json()
            username = check_username(data.get("username"))
            password = check_password(data.get("password"))
            with self.app.connect() as conn:
                if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
                    raise ApiError(409, "An account already exists. Sign in instead.")
                try:
                    cursor = conn.execute(
                        "INSERT INTO users(username, password_hash, created_at) VALUES(?,?,?)",
                        (username, hash_password(password), int(time.time())),
                    )
                except sqlite3.IntegrityError:
                    raise ApiError(409, "An account already exists. Sign in instead.")
                token = self._start_session(conn, cursor.lastrowid)
            return self.json_response(
                200, {"username": username},
                headers={"Set-Cookie": self._cookie_header(token, SESSION_TTL)},
            )

        if parts == ["login"] and method == "POST":
            data = self._read_json()
            username = data.get("username")
            password = data.get("password")
            if not isinstance(username, str) or not isinstance(password, str):
                raise ApiError(400, "Enter your username and password.")
            username = username.strip()
            client = self.client_address[0]
            if self.app.throttle.blocked(client):
                raise ApiError(429, "Too many sign-in attempts. Wait a minute and try again.")
            with self.app.connect() as conn:
                row = conn.execute(
                    "SELECT id, username, password_hash FROM users WHERE username=?",
                    (username,),
                ).fetchone()
            if not row or not verify_password(password, row["password_hash"]):
                self.app.throttle.fail(client)
                raise ApiError(401, "Incorrect username or password.")
            self.app.throttle.clear(client)
            with self.app.connect() as conn:
                token = self._start_session(conn, row["id"])
            return self.json_response(
                200, {"username": row["username"]},
                headers={"Set-Cookie": self._cookie_header(token, SESSION_TTL)},
            )

        if parts == ["logout"] and method == "POST":
            token_hash = self._session_hash()
            if token_hash:
                with self.app.connect() as conn:
                    conn.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))
            return self.json_response(
                200, {"ok": True},
                headers={"Set-Cookie": self._cookie_header("", 0)},
            )

        if parts == ["password"] and method == "POST":
            user = self._require_user()
            data = self._read_json()
            current = data.get("currentPassword")
            new_password = check_password(data.get("newPassword"))
            if not isinstance(current, str):
                raise ApiError(400, "Enter your current password.")
            if current == new_password:
                raise ApiError(400, "Choose a different new password.")
            current_hash = self._session_hash()
            with self.app.connect() as conn:
                row = conn.execute(
                    "SELECT password_hash FROM users WHERE id=?", (user["id"],)
                ).fetchone()
                if not row or not verify_password(current, row["password_hash"]):
                    raise ApiError(400, "Current password is incorrect.")
                conn.execute(
                    "UPDATE users SET password_hash=? WHERE id=?",
                    (hash_password(new_password), user["id"]),
                )
                conn.execute(
                    "DELETE FROM sessions WHERE user_id=? AND token_hash<>?",
                    (user["id"], current_hash or ""),
                )
            return self.json_response(200, {"ok": True})

        raise ApiError(404, "Not found.")

    def _create_bot(self):
        user = self._require_user()
        data = self._read_json()
        token = data.get("token")
        if not isinstance(token, str):
            raise ApiError(400, "Enter a valid token from @BotFather.")
        token = token.strip()
        if not TOKEN_RE.fullmatch(token):
            raise ApiError(400, "Enter a valid token from @BotFather.")
        bot_id = token.partition(":")[0]
        label = check_bot_name(data.get("name", "")) or f"Bot {bot_id}"
        make_default = data.get("makeDefault", False)
        if not isinstance(make_default, bool):
            raise ApiError(400, "Invalid default setting.")
        with self.app.connect() as conn:
            if conn.execute(
                "SELECT 1 FROM bots WHERE user_id=? AND bot_id=?", (user["id"], bot_id)
            ).fetchone():
                raise ApiError(409, "This bot is already saved. Choose Edit to change it.")
            if conn.execute(
                "SELECT 1 FROM bots WHERE user_id=? AND name=? COLLATE NOCASE",
                (user["id"], label),
            ).fetchone():
                raise ApiError(409, "Choose a unique bot name.")
            position = conn.execute(
                "SELECT COALESCE(MAX(position)+1, 0) FROM bots WHERE user_id=?", (user["id"],)
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO bots(user_id, bot_id, name, token_ciphertext, position, created_at) "
                "VALUES(?,?,?,?,?,?)",
                (
                    user["id"], bot_id, label,
                    encrypt_token(self.app.aes, user["id"], bot_id, token),
                    position, int(time.time()),
                ),
            )
            if make_default:
                mark_default(conn, user["id"], bot_id)
            bot = next(
                (item for item in bots_for(conn, user["id"]) if item["id"] == bot_id), None
            )
        return self.json_response(200, bot)

    def _update_bot(self, bot_id):
        user = self._require_user()
        data = self._read_json()
        with self.app.connect() as conn:
            row = conn.execute(
                "SELECT name, token_ciphertext FROM bots WHERE user_id=? AND bot_id=?",
                (user["id"], bot_id),
            ).fetchone()
            if not row:
                raise ApiError(404, "Bot not found.")
            name = row["name"]
            if "name" in data:
                candidate = check_bot_name(data.get("name"))
                if candidate:
                    name = candidate
            blob = row["token_ciphertext"]
            if data.get("token"):
                token = data.get("token")
                if not isinstance(token, str):
                    raise ApiError(400, "Enter a valid token from @BotFather.")
                token = token.strip()
                if not TOKEN_RE.fullmatch(token):
                    raise ApiError(400, "Enter a valid token from @BotFather.")
                if token.partition(":")[0] != bot_id:
                    raise ApiError(400, "This token belongs to a different bot.")
                blob = encrypt_token(self.app.aes, user["id"], bot_id, token)
            if conn.execute(
                "SELECT 1 FROM bots WHERE user_id=? AND name=? COLLATE NOCASE AND bot_id<>?",
                (user["id"], name, bot_id),
            ).fetchone():
                raise ApiError(409, "Choose a unique bot name.")
            conn.execute(
                "UPDATE bots SET name=?, token_ciphertext=? WHERE user_id=? AND bot_id=?",
                (name, blob, user["id"], bot_id),
            )
            bot = next(
                item for item in bots_for(conn, user["id"]) if item["id"] == bot_id
            )
        return self.json_response(200, bot)

    def _set_default_bot(self, bot_id):
        user = self._require_user()
        with self.app.connect() as conn:
            mark_default(conn, user["id"], bot_id)
        return self.json_response(200, {"ok": True})

    def _delete_bot(self, bot_id):
        user = self._require_user()
        with self.app.connect() as conn:
            cursor = conn.execute(
                "DELETE FROM bots WHERE user_id=? AND bot_id=?", (user["id"], bot_id)
            )
            if not cursor.rowcount:
                raise ApiError(404, "Bot not found.")
            renumber_bots(conn, user["id"])
        return self.json_response(200, {"ok": True})

    def _telegram_proxy(self, bot_id, method):
        if method not in ALLOWED_TELEGRAM_METHODS:
            raise ApiError(404, "Unknown Telegram method.")
        user = self._require_user()
        with self.app.connect() as conn:
            row = conn.execute(
                "SELECT token_ciphertext FROM bots WHERE user_id=? AND bot_id=?",
                (user["id"], bot_id),
            ).fetchone()
        if not row:
            raise ApiError(404, "Bot not found.")
        try:
            token = decrypt_token(self.app.aes, user["id"], bot_id, row["token_ciphertext"])
        except Exception:
            raise ApiError(500, "Stored bot token cannot be decrypted. Re-add the bot.")
        body = self._read_body(MAX_UPLOAD_BODY)
        content_type = self.headers.get("Content-Type")
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/{method}", data=body, method="POST"
        )
        if content_type:
            request.add_header("Content-Type", content_type)
        try:
            with urllib.request.urlopen(request, timeout=100) as response:
                payload = response.read()
                status = response.status
        except urllib.error.HTTPError as error:
            payload = error.read()
            status = error.code
        except Exception:
            return self.json_response(
                502,
                {
                    "ok": False,
                    "error_code": 502,
                    "description": "Could not reach Telegram. Check your connection.",
                },
            )
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def _route_bot_data(self, method, bot_id, parts):
        user = self._require_user()
        if parts[0] == "chats" and len(parts) == 1:
            if method == "GET":
                with self.app.connect() as conn:
                    rows = conn.execute(
                        "SELECT chat_id, title, type, rights FROM chats "
                        "WHERE user_id=? AND bot_id=? ORDER BY title COLLATE NOCASE",
                        (user["id"], bot_id),
                    ).fetchall()
                return self.json_response(
                    200,
                    [
                        {
                            "id": row["chat_id"],
                            "title": row["title"],
                            "type": row["type"],
                            "rights": json.loads(row["rights"]),
                        }
                        for row in rows
                    ],
                )
            if method == "POST":
                return self._update_chats(user["id"], bot_id)
        if parts[0] == "templates":
            if len(parts) == 1:
                if method == "GET":
                    with self.app.connect() as conn:
                        rows = conn.execute(
                            "SELECT id, name, text FROM templates "
                            "WHERE user_id=? AND bot_id=? ORDER BY name COLLATE NOCASE",
                            (user["id"], bot_id),
                        ).fetchall()
                    return self.json_response(
                        200,
                        [{"id": row["id"], "name": row["name"], "text": row["text"]} for row in rows],
                    )
                if method == "POST":
                    return self._save_template(user["id"], bot_id)
            if len(parts) == 2 and method == "DELETE":
                template_id = parts[1]
                if not ID_RE.fullmatch(template_id):
                    raise ApiError(400, "Invalid template ID.")
                with self.app.connect() as conn:
                    conn.execute(
                        "DELETE FROM templates WHERE user_id=? AND bot_id=? AND id=?",
                        (user["id"], bot_id, template_id),
                    )
                return self.json_response(200, {"ok": True})
        if parts[0] == "posts":
            if len(parts) == 1:
                if method == "GET":
                    with self.app.connect() as conn:
                        rows = conn.execute(
                            "SELECT id, time, chat, title, message, filename, status, detail "
                            "FROM posts WHERE user_id=? AND bot_id=? ORDER BY time DESC LIMIT 500",
                            (user["id"], bot_id),
                        ).fetchall()
                    posts = []
                    for row in rows:
                        post = {
                            "id": row["id"],
                            "time": row["time"],
                            "chat": row["chat"],
                            "title": row["title"],
                            "message": row["message"],
                            "status": row["status"],
                            "detail": row["detail"],
                        }
                        if row["filename"] is not None:
                            post["filename"] = row["filename"]
                        posts.append(post)
                    return self.json_response(200, posts)
                if method == "POST":
                    return self._save_post(user["id"], bot_id)
            if len(parts) == 2 and method == "DELETE":
                post_id = parts[1]
                if not ID_RE.fullmatch(post_id):
                    raise ApiError(400, "Invalid post ID.")
                with self.app.connect() as conn:
                    conn.execute(
                        "DELETE FROM posts WHERE user_id=? AND bot_id=? AND id=?",
                        (user["id"], bot_id, post_id),
                    )
                return self.json_response(200, {"ok": True})
        raise ApiError(404, "Not found.")

    def _update_chats(self, user_id, bot_id):
        data = self._read_json()
        changes = data.get("changes")
        removed = data.get("removed")
        if not isinstance(changes, list) or not isinstance(removed, list):
            raise ApiError(400, "Invalid chat update.")
        if len(changes) > 100 or len(removed) > 100:
            raise ApiError(400, "Too many chats in one update.")
        cleaned = []
        for chat in changes:
            if not isinstance(chat, dict):
                raise ApiError(400, "Invalid chat entry.")
            chat_id = require_text(chat, "id", 64)
            title = require_text(chat, "title", 200)
            chat_type = require_text(chat, "type", 32)
            rights = chat.get("rights")
            if not isinstance(rights, list) or len(rights) > 20 or not all(
                isinstance(item, str) and len(item) <= 32 for item in rights
            ):
                raise ApiError(400, "Invalid chat permissions.")
            cleaned.append((chat_id, title, chat_type, json.dumps(rights)))
        removed_ids = []
        for value in removed:
            if not isinstance(value, str) or not value or len(value) > 64:
                raise ApiError(400, "Invalid removed chat ID.")
            removed_ids.append(value)
        with self.app.connect() as conn:
            for value in removed_ids:
                conn.execute(
                    "DELETE FROM chats WHERE user_id=? AND bot_id=? AND chat_id=?",
                    (user_id, bot_id, value),
                )
            for chat_id, title, chat_type, rights in cleaned:
                conn.execute(
                    "INSERT INTO chats(user_id, bot_id, chat_id, title, type, rights) "
                    "VALUES(?,?,?,?,?,?) ON CONFLICT(user_id, bot_id, chat_id) DO UPDATE SET "
                    "title=excluded.title, type=excluded.type, rights=excluded.rights",
                    (user_id, bot_id, chat_id, title, chat_type, rights),
                )
        return self.json_response(200, {"ok": True})

    def _save_template(self, user_id, bot_id):
        data = self._read_json()
        template_id = data.get("id")
        if not isinstance(template_id, str) or not ID_RE.fullmatch(template_id):
            raise ApiError(400, "Invalid template ID.")
        name = require_text(data, "name", 80).strip()
        text = require_text(data, "text", 4096)
        with self.app.connect() as conn:
            if conn.execute(
                "SELECT 1 FROM templates WHERE user_id=? AND bot_id=? AND name=? COLLATE NOCASE "
                "AND id<>?",
                (user_id, bot_id, name, template_id),
            ).fetchone():
                raise ApiError(409, "Choose a unique template name.")
            conn.execute(
                "INSERT INTO templates(user_id, bot_id, id, name, text) VALUES(?,?,?,?,?) "
                "ON CONFLICT(user_id, bot_id, id) DO UPDATE SET "
                "name=excluded.name, text=excluded.text",
                (user_id, bot_id, template_id, name, text),
            )
        return self.json_response(200, {"ok": True})

    def _save_post(self, user_id, bot_id):
        data = self._read_json()
        post_id = data.get("id")
        if not isinstance(post_id, str) or not ID_RE.fullmatch(post_id):
            raise ApiError(400, "Invalid post ID.")
        time_value = data.get("time")
        if isinstance(time_value, bool) or not isinstance(time_value, int) or time_value < 0:
            raise ApiError(400, "Invalid post time.")
        status = data.get("status")
        if status not in POST_STATUSES:
            raise ApiError(400, "Invalid post status.")
        chat = require_text(data, "chat", 64)
        title = require_text(data, "title", 200)
        message = data.get("message", "")
        if not isinstance(message, str) or len(message) > 4096:
            raise ApiError(400, "Invalid post message.")
        detail = data.get("detail", "")
        if not isinstance(detail, str) or len(detail) > 500:
            raise ApiError(400, "Invalid post detail.")
        filename = data.get("filename")
        if filename is not None and (not isinstance(filename, str) or len(filename) > 255):
            raise ApiError(400, "Invalid filename.")
        with self.app.connect() as conn:
            conn.execute(
                "INSERT INTO posts(user_id, bot_id, id, time, chat, title, message, filename, "
                "status, detail) VALUES(?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(user_id, bot_id, id) DO UPDATE SET time=excluded.time, "
                "chat=excluded.chat, title=excluded.title, message=excluded.message, "
                "filename=excluded.filename, status=excluded.status, detail=excluded.detail",
                (
                    user_id, bot_id, post_id, time_value, chat, title, message,
                    filename, status, detail,
                ),
            )
        return self.json_response(200, {"ok": True})


class PostStudioServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, handler, app):
        super().__init__(address, handler)
        self.app = app


def build_server(host, port, db_path, secret_key, allowed_origins, static_dir):
    app = App(db_path, secret_key, allowed_origins, static_dir)
    handler = partial(PostStudioHandler, directory=static_dir)
    return PostStudioServer((host, port), handler, app)


def main():
    load_env_file(ROOT / ".env")
    load_env_file(LEGACY_WEB / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument(
        "--static-dir", type=Path, help="Optional built frontend directory for local development."
    )
    args = parser.parse_args()
    if args.static_dir is not None and not (args.static_dir / "index.html").is_file():
        parser.error("--static-dir must contain the frontend index.html")
    allowed_origins = frozenset(
        value.strip()
        for value in os.environ.get("POST_STUDIO_ALLOWED_ORIGINS", "").split(",")
        if value.strip()
    )
    for origin in allowed_origins:
        parsed = urlsplit(origin)
        if parsed.scheme != "https" or not parsed.hostname or origin != f"https://{parsed.netloc}" \
                or parsed.username is not None or "*" in parsed.netloc:
            parser.error("POST_STUDIO_ALLOWED_ORIGINS must contain exact HTTPS origins")

    default_db = LEGACY_DB if LEGACY_DB.is_file() and not DEFAULT_DB.exists() else DEFAULT_DB
    db_path = Path(os.environ.get("POST_STUDIO_DB", str(default_db)))
    # Preserve locally generated keys for databases created by the old web layout.
    legacy_key = LEGACY_DB.parent / "secret.key"
    key_dir = DATA_DIR
    if db_path.resolve() == LEGACY_DB or (
        not (DATA_DIR / "secret.key").exists() and legacy_key.is_file()
    ):
        key_dir = LEGACY_DB.parent
    server = build_server(
        args.host, args.port, db_path, load_secret_key(key_dir), allowed_origins, args.static_dir
    )
    print(f"Post Studio: http://{args.host}:{server.server_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
