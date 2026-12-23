import sqlite3
import tkinter as tk
import unittest
from unittest.mock import patch

from storage import Storage
from telegram_api import UNKNOWN
from telegram_scheduler import Sender


class SenderTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.storage = Storage(self.db)

    def test_startup_never_retries_old_posts(self):
        self.db.executemany("INSERT INTO posts(status,due) VALUES (?,0)",
                            [("Queued",), ("Sending",), ("Sent",)])
        self.storage.setup()
        self.assertEqual(self.db.execute("SELECT status FROM posts ORDER BY id").fetchall(),
                         [("Not sent",), (UNKNOWN,), ("Sent",)])

    @patch("telegram_scheduler.send", side_effect=["Sent", OSError()])
    def test_send_now(self, send):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        app = Sender(root, self.storage)
        app.token = "123:mock"
        app.secret.insert(0, app.token)
        app.bot_id = 123
        app.display_chats([(chat, chat, "group", {"text"}) for chat in ("-1", "-2")], [])
        app.targets.selection_set(("-1", "-2"))
        app.editor.text.insert("1.0", "Hello")
        app.send_button.invoke()
        root.after(3000, root.quit)

        def check():
            if app.busy:
                root.after(20, check)
            else:
                root.quit()

        check()
        root.mainloop()
        self.assertFalse(app.busy)
        self.assertEqual(send.call_count, 2)
        self.assertEqual(app.listing.set("1", "Status"), "Sent")
        self.assertEqual(app.listing.set("2", "Status"), UNKNOWN)
        self.assertEqual(self.db.execute("SELECT chat,status FROM posts ORDER BY id").fetchall(),
                         [("-1", "Sent"), ("-2", UNKNOWN)])

    def test_shared_attachment_lifetime(self):
        media = ("document", "sample.txt", b"example")
        first, second = self.storage.start_delivery(["-1", "-2"], "Hi", media)
        self.assertFalse(self.storage.remove(first[0]))
        for key, _ in (first, second):
            self.storage.finish_delivery(key, "Sent")
            self.assertTrue(self.storage.remove(key))
            remaining = self.db.execute("SELECT count(*) FROM media").fetchone()[0]
            self.assertEqual(remaining, 1 if key == first[0] else 0)

    def test_saved_chats_are_per_bot(self):
        self.storage.remember_chats(1, ["123", "123"])
        self.storage.remember_chats(2, ["456"])
        self.assertEqual(self.storage.chats(1), ["123"])
        self.assertEqual(self.storage.chats(2), ["456"])

    def test_token_round_trip(self):
        self.storage.save_token("123:mock")
        self.assertEqual(self.storage.load_token(), "123:mock")
        self.assertNotIn(b"123:mock", self.db.execute("SELECT token FROM bot").fetchone()[0])
