"""SQLite operations for the desktop app. All writes run on the UI thread."""

import sqlite3
import time

from credentials import protect
from telegram_api import UNKNOWN


class Storage:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.setup()

    def setup(self):
        # Keep the legacy 'due' column for existing databases; new rows use send time.
        with self.db as db:
            db.execute("CREATE TABLE IF NOT EXISTS bot (id INTEGER PRIMARY KEY, token BLOB)")
            db.execute("""CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY, due INTEGER, chat TEXT, message TEXT, status TEXT,
                attachment INTEGER
            )""")
            db.execute("CREATE TABLE IF NOT EXISTS chats (bot INTEGER, chat TEXT, PRIMARY KEY(bot, chat))")
            db.execute("CREATE TABLE IF NOT EXISTS media (id INTEGER PRIMARY KEY, kind TEXT, name TEXT, data BLOB)")
            if "attachment" not in {row[1] for row in db.execute("PRAGMA table_info(posts)")}:
                db.execute("ALTER TABLE posts ADD COLUMN attachment INTEGER")
            db.execute("CREATE INDEX IF NOT EXISTS post_attachment ON posts(attachment)")
            db.execute("UPDATE posts SET status=? WHERE status='Sending'", (UNKNOWN,))
            db.execute("UPDATE posts SET status='Not sent' WHERE status='Queued'")

    def load_token(self) -> str:
        saved = self.db.execute("SELECT token FROM bot WHERE id=1").fetchone()
        return protect(saved[0], decrypt=True).decode() if saved else ""

    def save_token(self, token: str):
        with self.db as db:
            db.execute("INSERT OR REPLACE INTO bot VALUES (1, ?)", (protect(token.encode()),))

    def chats(self, bot_id: int) -> list[str]:
        return [row[0] for row in self.db.execute("SELECT chat FROM chats WHERE bot=?", (bot_id,))]

    def remember_chats(self, bot_id: int, chat_ids):
        with self.db as db:
            db.executemany("INSERT OR IGNORE INTO chats VALUES (?, ?)",
                           ((bot_id, chat) for chat in chat_ids))

    def history(self):
        return self.db.execute("""
            SELECT p.id, p.due, p.chat, p.message, p.status, m.name
            FROM posts p LEFT JOIN media m ON m.id=p.attachment ORDER BY p.id DESC
        """)

    def start_delivery(self, targets, message: str, media=None):
        """Create the batch atomically, sharing one attachment across destinations."""
        started = int(time.time())
        deliveries = []
        with self.db as db:
            attachment = None
            if media:
                attachment = db.execute("INSERT INTO media VALUES (NULL, ?, ?, ?)", media).lastrowid
            for chat in targets:
                key = db.execute("""
                    INSERT INTO posts(due,chat,message,status,attachment)
                    VALUES (?,?,?,'Sending',?)
                """, (started, chat, message, attachment)).lastrowid
                deliveries.append((key, chat))
        return deliveries

    def finish_delivery(self, key: int, status: str):
        with self.db as db:
            db.execute("UPDATE posts SET status=? WHERE id=?", (status, key))

    def remove(self, key: int) -> bool:
        with self.db as db:
            row = db.execute("SELECT attachment FROM posts WHERE id=? AND status!='Sending'", (key,)).fetchone()
            if not row:
                return False
            db.execute("DELETE FROM posts WHERE id=?", (key,))
            if row[0] is not None:
                db.execute("""DELETE FROM media WHERE id=?
                              AND NOT EXISTS (SELECT 1 FROM posts WHERE attachment=media.id)""", row)
        return True
