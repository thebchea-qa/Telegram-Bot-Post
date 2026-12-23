"""Serve Post Studio on loopback and verify the private dashboard password."""

import argparse
import hmac
import json
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parent
AUTH_PATH = "/_local/dashboard-auth"


def setting_value(value):
    match = re.fullmatch(r"""(?:"([^"]*)"|'([^']*)'|([^#'"]*))\s*(?:#.*)?""", value.strip())
    if not match:
        raise ValueError
    quoted_double, quoted_single, plain = match.groups()
    if quoted_double is not None:
        return quoted_double
    return quoted_single if quoted_single is not None else plain.strip()


def dashboard_password(lines):
    values = [
        match[1] for line in lines
        if (match := re.fullmatch(r"\s*(?:export\s+)?DASHBOARD_PASSWORD\s*=\s*(.*)", line))
    ]
    if len(values) != 1:
        raise ValueError
    password = setting_value(values[0])
    if not password.strip():
        raise ValueError
    return password.encode("utf-8")


def configured_bots(lines):
    groups = {}
    for line in lines:
        match = re.fullmatch(r"\s*BOT_(\d+)_(NAME|TOKEN)\s*=\s*(.*)", line)
        if match:
            number, field, value = match.groups()
            groups.setdefault(int(number), {})[field] = value
    bots, warnings, ids = [], [], set()
    for number, fields in sorted(groups.items()):
        try:
            token = setting_value(fields.get("TOKEN", ""))
            if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token) or ":replace_with_" in token:
                raise ValueError
            bot_id = token.partition(":")[0]
            if bot_id in ids:
                warnings.append(f"BOT_{number}_TOKEN repeats a bot ID and was skipped.")
                continue
            name = setting_value(fields.get("NAME", "")) or f"Bot {bot_id}"
            if len(name) > 80 or re.search(r"\d+:[A-Za-z0-9_-]+", name):
                raise ValueError
        except ValueError:
            warnings.append(f"Check BOT_{number}_NAME and BOT_{number}_TOKEN in .env.")
            continue
        bots.append({"name": name, "token": token})
        ids.add(bot_id)
    return bots, warnings


def env_lines():
    return (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines()


class Handler(SimpleHTTPRequestHandler):
    def json_response(self, status, body):
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == AUTH_PATH:
            try:
                dashboard_password(env_lines())
            except (OSError, ValueError):
                self.json_response(503, {"error": "Set DASHBOARD_PASSWORD in apps/web/.env."})
            else:
                self.json_response(200, {"mode": "env"})
            return
        super().do_GET()

    def do_POST(self):
        if self.path != AUTH_PATH:
            self.send_error(404)
            return
        port = self.server.server_port
        host = self.headers.get("Host")
        if host not in {f"localhost:{port}", f"127.0.0.1:{port}"} or \
                self.headers.get("Origin") != f"http://{host}":
            self.json_response(403, {"error": "Open Post Studio directly on localhost."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError
            password = json.loads(self.rfile.read(size))
            if not isinstance(password, str):
                raise ValueError
        except (UnicodeError, ValueError):
            self.json_response(400, {"error": "Enter a valid password."})
            return
        try:
            lines = env_lines()
            expected = dashboard_password(lines)
            matches = hmac.compare_digest(password.encode("utf-8"), expected)
        except (OSError, ValueError):
            self.json_response(503, {"error": "Check DASHBOARD_PASSWORD in apps/web/.env."})
            return
        if not matches:
            self.json_response(401, {"error": "Incorrect dashboard password."})
            return
        bots, warnings = configured_bots(lines)
        self.json_response(200, {"ok": True, "bots": bots, "warnings": warnings})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    handler = partial(Handler, directory=str(ROOT / "public"))
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        print(f"Post Studio: http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
