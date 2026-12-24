import base64
import http.cookiejar
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from functools import partial
from pathlib import Path
from unittest import mock

import serve


class Client:
    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(self, method, path, body=None, headers=None, raw=None):
        handler = dict(headers or {})
        data = raw
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            handler.setdefault("Content-Type", "application/json")
        request = urllib.request.Request(
            self.base + path, data=data, method=method, headers=handler
        )
        try:
            with self.opener.open(request, timeout=10) as response:
                return response.status, response.read(), response.headers
        except urllib.error.HTTPError as error:
            return error.code, error.read(), error.headers

    def json(self, method, path, body=None, headers=None):
        status, data, _ = self.request(method, path, body, headers)
        return status, json.loads(data.decode("utf-8"))


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "post-studio.db"
        self.app = serve.App(self.db_path, os.urandom(32))
        handler = partial(serve.PostStudioHandler, directory=str(serve.PUBLIC))
        self.server = serve.PostStudioServer(("127.0.0.1", 0), handler, self.app)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.temp.cleanup()

    def client(self):
        return Client(self.base)

    def register(self):
        client = self.client()
        status, data, headers = client.request(
            "POST", "/api/auth/setup", {"username": "admin", "password": "correct-horse"}
        )
        self.assertEqual(status, 200, data)
        return client, headers

    def add_bot(self, client, token="123456:ABC-def_123", name="Announcements"):
        status, data = client.json(
            "POST", "/api/bots", {"name": name, "token": token, "makeDefault": False}
        )
        self.assertEqual(status, 200, data)
        return data

    def test_account_setup_login_logout_and_cookie(self):
        client = self.client()
        status, data = client.json("GET", "/api/auth/status")
        self.assertEqual((status, data), (200, {"needsSetup": True}))
        status, data = client.json("GET", "/api/bots")
        self.assertEqual(status, 401)

        status, data = client.json(
            "POST", "/api/auth/setup", {"username": "admin", "password": "short"}
        )
        self.assertEqual(status, 400)

        status, data, headers = client.request(
            "POST", "/api/auth/setup", {"username": "admin", "password": "correct-horse"}
        )
        self.assertEqual(status, 200, data)
        cookie = headers.get("Set-Cookie", "")
        self.assertIn("post_studio_session=", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)

        status, data = client.json("GET", "/api/auth/status")
        self.assertEqual(data, {"needsSetup": False, "username": "admin"})
        status, data = client.json("GET", "/api/bots")
        self.assertEqual((status, data), (200, []))

        status, data = self.client().json(
            "POST", "/api/auth/setup", {"username": "other", "password": "another-password"}
        )
        self.assertEqual(status, 409)

        status, data = client.json("POST", "/api/auth/logout")
        self.assertEqual((status, data), (200, {"ok": True}))
        status, _ = client.json("GET", "/api/bots")
        self.assertEqual(status, 401)

        status, data = client.json(
            "POST", "/api/auth/login", {"username": "admin", "password": "wrong-password"}
        )
        self.assertEqual(status, 401)
        status, data = client.json(
            "POST", "/api/auth/login", {"username": "ADMIN", "password": "correct-horse"}
        )
        self.assertEqual(status, 200)

        second = self.client()
        status, _ = second.json(
            "POST", "/api/auth/login", {"username": "admin", "password": "correct-horse"}
        )
        self.assertEqual(status, 200)
        status, _ = client.json(
            "POST",
            "/api/auth/password",
            {"currentPassword": "wrong-password", "newPassword": "new-password-1"},
        )
        self.assertEqual(status, 400)
        status, _ = client.json(
            "POST",
            "/api/auth/password",
            {"currentPassword": "correct-horse", "newPassword": "new-password-1"},
        )
        self.assertEqual(status, 200)
        status, _ = client.json("GET", "/api/bots")
        self.assertEqual(status, 200)
        status, _ = second.json("GET", "/api/bots")
        self.assertEqual(status, 401)
        status, _ = second.json(
            "POST", "/api/auth/login", {"username": "admin", "password": "new-password-1"}
        )
        self.assertEqual(status, 200)

    def test_bot_crud_encrypts_tokens_at_rest(self):
        client, _ = self.register()
        token = "123456:ABC-def_123"
        status, data = client.json("POST", "/api/bots", {"name": "x", "token": "not-a-token"})
        self.assertEqual(status, 400)
        bot = self.add_bot(client, token=token, name="")
        self.assertEqual(bot, {"id": "123456", "name": "Bot 123456", "isDefault": True})
        second = self.add_bot(client, token="987654:XYZ_abc_987", name="Support")
        self.assertEqual(second, {"id": "987654", "name": "Support", "isDefault": False})

        status, bots = client.json("GET", "/api/bots")
        self.assertEqual([item["id"] for item in bots], ["123456", "987654"])
        self.assertNotIn("token", json.dumps(bots))

        with closing(sqlite3.connect(self.db_path)) as conn:
            blob = conn.execute("SELECT token_ciphertext FROM bots WHERE bot_id='123456'").fetchone()[0]
            password_hash = conn.execute("SELECT password_hash FROM users").fetchone()[0]
        self.assertNotIn(token.encode(), blob)
        self.assertNotIn(b"ABC-def_123", blob)
        self.assertIn("scrypt$", password_hash)
        self.assertNotIn("correct-horse", password_hash)
        self.assertEqual(serve.decrypt_token(self.app.aes, 1, "123456", blob), token)

        status, _ = client.json(
            "POST", "/api/bots", {"name": "Other", "token": token}
        )
        self.assertEqual(status, 409)
        status, _ = client.json(
            "POST", "/api/bots", {"name": "Support", "token": "111111:other_token"}
        )
        self.assertEqual(status, 409)

        status, _ = client.json("POST", "/api/bots/987654/default")
        self.assertEqual(status, 200)
        _, bots = client.json("GET", "/api/bots")
        self.assertEqual([item["id"] for item in bots], ["987654", "123456"])
        self.assertTrue(bots[0]["isDefault"])

        status, updated = client.json(
            "PUT", "/api/bots/987654", {"name": "Support desk", "token": ""}
        )
        self.assertEqual((status, updated["name"]), (200, "Support desk"))
        status, _ = client.json(
            "PUT", "/api/bots/987654", {"token": "123456:ABC-def_123"}
        )
        self.assertEqual(status, 400)
        new_token = "987654:NEW-token_456"
        status, _ = client.json("PUT", "/api/bots/987654", {"token": new_token})
        self.assertEqual(status, 200)
        with closing(sqlite3.connect(self.db_path)) as conn:
            blob = conn.execute("SELECT token_ciphertext FROM bots WHERE bot_id='987654'").fetchone()[0]
        self.assertEqual(serve.decrypt_token(self.app.aes, 1, "987654", blob), new_token)

        status, _ = client.json("DELETE", "/api/bots/987654")
        self.assertEqual(status, 200)
        _, bots = client.json("GET", "/api/bots")
        self.assertEqual(bots, [{"id": "123456", "name": "Bot 123456", "isDefault": True}])

        status, _ = client.json(
            "POST", "/api/bots", {"name": "x", "token": "222222:token"}, headers={"Origin": "http://evil.test"}
        )
        self.assertEqual(status, 403)

    def test_chats_templates_and_posts_crud(self):
        client, _ = self.register()
        self.add_bot(client)
        base = "/api/bots/123456"

        chats = [
            {"id": "-1001", "title": "News", "type": "channel", "rights": ["text", "photo"]},
            {"id": "42", "title": "Alice", "type": "private", "rights": ["text"]},
        ]
        status, _ = client.json("POST", f"{base}/chats", {"changes": chats, "removed": []})
        self.assertEqual(status, 200)
        status, saved = client.json("GET", f"{base}/chats")
        self.assertEqual(status, 200)
        self.assertEqual(len(saved), 2)
        self.assertEqual(next(c for c in saved if c["id"] == "-1001")["rights"], ["text", "photo"])

        status, _ = client.json("POST", f"{base}/chats", {"changes": [], "removed": ["42"]})
        self.assertEqual(status, 200)
        _, saved = client.json("GET", f"{base}/chats")
        self.assertEqual([c["id"] for c in saved], ["-1001"])

        template = {"id": "tpl-1", "name": "Promo", "text": "Hello!"}
        status, _ = client.json("POST", f"{base}/templates", template)
        self.assertEqual(status, 200)
        status, _ = client.json(
            "POST", f"{base}/templates", {"id": "tpl-2", "name": "promo", "text": "Dup"}
        )
        self.assertEqual(status, 409)
        status, _ = client.json(
            "POST", f"{base}/templates", {"id": "tpl-1", "name": "Promo", "text": "Updated"}
        )
        self.assertEqual(status, 200)
        _, templates = client.json("GET", f"{base}/templates")
        self.assertEqual(templates, [{"id": "tpl-1", "name": "Promo", "text": "Updated"}])
        status, _ = client.json("DELETE", f"{base}/templates/tpl-1")
        self.assertEqual(status, 200)
        _, templates = client.json("GET", f"{base}/templates")
        self.assertEqual(templates, [])

        post = {
            "id": "post-1",
            "time": int(time.time() * 1000),
            "chat": "-1001",
            "title": "News",
            "message": "Hello",
            "status": "Unknown",
            "detail": "Check Telegram before resending.",
        }
        status, _ = client.json("POST", f"{base}/posts", post)
        self.assertEqual(status, 200)
        post.update(status="Sent", detail="", filename="offer.pdf")
        status, _ = client.json("POST", f"{base}/posts", post)
        self.assertEqual(status, 200)
        status, posts = client.json("GET", f"{base}/posts")
        self.assertEqual(status, 200)
        self.assertEqual(posts[0]["status"], "Sent")
        self.assertEqual(posts[0]["filename"], "offer.pdf")
        status, _ = client.json("DELETE", f"{base}/posts/post-1")
        self.assertEqual(status, 200)
        _, posts = client.json("GET", f"{base}/posts")
        self.assertEqual(posts, [])

    def test_telegram_proxy_uses_stored_token(self):
        client, _ = self.register()
        token = "123456:ABC-def_123"
        self.add_bot(client, token=token)
        calls = []

        class FakeResponse:
            status = 200

            def read(self):
                return json.dumps(
                    {"ok": True, "result": {"id": 123456, "username": "demo_bot"}}
                ).encode()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(request, timeout=None):
            calls.append((request.full_url, request.data, request.headers))
            return FakeResponse()

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            status, body, _ = client.request(
                "POST",
                "/api/bots/123456/telegram/getMe",
                raw=b"",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["result"]["username"], "demo_bot")
        self.assertEqual(calls[0][0], f"https://api.telegram.org/bot{token}/getMe")

        with mock.patch("urllib.request.urlopen", side_effect=OSError("offline")):
            status, data = client.json("POST", "/api/bots/123456/telegram/getMe")
        self.assertEqual(status, 502)
        self.assertNotIn(token, json.dumps(data))

        status, _ = client.json("POST", "/api/bots/123456/telegram/deleteWebhook")
        self.assertEqual(status, 404)
        status, _ = client.json("POST", "/api/bots/999999/telegram/getMe")
        self.assertEqual(status, 404)

        anonymous = self.client()
        status, data = anonymous.json("POST", "/api/bots/123456/telegram/getMe")
        self.assertEqual(status, 401)
        self.assertNotIn(token, json.dumps(data))

    def test_data_is_isolated_per_user(self):
        owner, _ = self.register()
        self.add_bot(owner)
        owner.json("POST", "/api/bots/123456/templates", {"id": "t1", "name": "T", "text": "Body"})

        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "INSERT INTO users(username, password_hash, created_at) VALUES(?,?,?)",
                ("guest", serve.hash_password("guest-password"), int(time.time())),
            )
            conn.commit()
        guest = self.client()
        status, _ = guest.json(
            "POST", "/api/auth/login", {"username": "guest", "password": "guest-password"}
        )
        self.assertEqual(status, 200)
        status, bots = guest.json("GET", "/api/bots")
        self.assertEqual((status, bots), (200, []))
        status, templates = guest.json("GET", "/api/bots/123456/templates")
        self.assertEqual((status, templates), (200, []))
        status, _ = guest.json("POST", "/api/bots/123456/telegram/getMe")
        self.assertEqual(status, 404)

    def test_static_server_does_not_expose_env_or_data(self):
        client = self.client()
        status, data, _ = client.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Post Studio", data)
        for path in ("/.env", "/serve.py", "/data/secret.key", "/api/unknown"):
            status, _, _ = client.request("GET", path)
            self.assertEqual(status, 404, path)


if __name__ == "__main__":
    unittest.main()
