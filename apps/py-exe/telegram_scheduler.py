"""Windows Telegram scheduler. Requires Python 3.10+ and Pillow."""

import ctypes as ct
import msvcrt
import os
import queue
import re
import sqlite3
import threading
import time
import tkinter as tk
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk
from composer import Composer, configure_fonts
from telegram_api import UNKNOWN, TelegramError, call, discover, send, validate


TITLE = "Telegram Post Scheduler (Python)"
FORMAT = "%Y-%m-%d %H:%M"


class Blob(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]


def protect(data, decrypt=False):
    """Use Windows DPAPI with the current Windows user's credentials."""
    buf = ct.create_string_buffer(data)
    source = Blob(len(data), ct.addressof(buf))
    target = Blob()
    api = ct.WinDLL("crypt32", use_last_error=True)
    operation = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not operation(ct.byref(source), None, None, None, None, 1, ct.byref(target)):
        raise ct.WinError(ct.get_last_error())
    try:
        return ct.string_at(target.data, target.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(target.data))


def setup(db):
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS bot (id INTEGER PRIMARY KEY, token BLOB)")
        db.execute("""CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY, due INTEGER, chat TEXT, message TEXT, status TEXT
        )""")
        db.execute("CREATE TABLE IF NOT EXISTS chats (bot INTEGER, chat TEXT, PRIMARY KEY(bot, chat))")
        db.execute("CREATE TABLE IF NOT EXISTS media (id INTEGER PRIMARY KEY, kind TEXT, name TEXT, data BLOB)")
        if "attachment" not in {row[1] for row in db.execute("PRAGMA table_info(posts)")}:
            db.execute("ALTER TABLE posts ADD COLUMN attachment INTEGER")
        # An interrupted request might already have reached Telegram.
        db.execute("UPDATE posts SET status=? WHERE status='Sending'", (UNKNOWN,))


def claim_next(db, now):
    with db:
        row = db.execute(
            "SELECT id, chat, message, attachment FROM posts WHERE status='Queued' AND due<=? "
            "ORDER BY due, id LIMIT 1", (now,)
        ).fetchone()
        if row:
            db.execute("UPDATE posts SET status='Sending' WHERE id=?", (row[0],))
            media = db.execute("SELECT kind, name, data FROM media WHERE id=?", (row[3],)).fetchone()
            if row[3] is not None and not media:
                db.execute("UPDATE posts SET status='Attachment missing' WHERE id=?", (row[0],))
                return None
            return (*row[:3], media)


class Scheduler:
    def __init__(self, root, db):
        self.root, self.db = root, db
        self.results = queue.SimpleQueue()
        self.busy = False
        self.lookup = queue.SimpleQueue()
        self.loading = False
        self.bot_id = None
        self.chats = {}
        saved = db.execute("SELECT token FROM bot WHERE id=1").fetchone()
        self.token = protect(saved[0], decrypt=True).decode() if saved else ""
        root.title(TITLE)
        family = configure_fonts(root)
        root.minsize(1000, 610)
        root.geometry(f"{min(1180, root.winfo_screenwidth()-40)}x{min(760, root.winfo_screenheight()-100)}")
        root.protocol("WM_DELETE_WINDOW", self.close)
        panel = ttk.Frame(root, padding=16)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(1, weight=2)
        panel.rowconfigure(3, weight=1)
        bar = ttk.Frame(panel)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(bar, text="Bot token  ").pack(side="left")
        self.secret = ttk.Entry(bar, show="*")
        self.secret.pack(side="left", fill="x", expand=True)
        self.secret.insert(0, self.token)
        ttk.Button(bar, text="Save token", command=self.save_token).pack(side="left", padx=8)
        self.identity = ttk.Label(bar, text="No bot verified", width=26)
        self.identity.pack(side="left")
        body = ttk.Frame(panel)
        body.grid(row=1, column=0, sticky="nsew")
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=2)
        self.destinations(body)
        phone = ttk.Frame(body)
        phone.grid(row=0, column=2, sticky="ns")
        center = ttk.LabelFrame(body, text=" Message ", padding=8)
        center.grid(row=0, column=1, sticky="nsew", padx=12)
        self.editor = Composer(center, phone, family)
        self.editor.pack(fill="both", expand=True)
        self.selected = ttk.Label(center, text="0 selected")
        self.selected.pack(side="left")
        ttk.Button(center, text="Send immediately", command=lambda: self.schedule(True)).pack(side="right")
        ttk.Button(center, text="Schedule", command=self.schedule).pack(side="right", padx=6)
        actions = ttk.Frame(panel)
        actions.grid(row=2, column=0, sticky="ew", pady=8)
        ttk.Label(actions, text="Keep the app open and PC awake. Overdue posts send on restart.").pack(side="left")
        ttk.Button(actions, text="Remove selected", command=self.remove).pack(side="right")
        self.listing = ttk.Treeview(panel, height=4, columns=("Time", "Chat", "Message", "Status"),
                                    show="headings", selectmode="browse")
        for name, width in zip(self.listing["columns"], (145, 130, 240, 160)):
            self.listing.heading(name, text=name)
            self.listing.column(name, width=width)
        self.listing.grid(row=3, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(panel, command=self.listing.yview)
        scroll.grid(row=3, column=1, sticky="ns")
        self.listing.configure(yscrollcommand=scroll.set)
        self.note = tk.StringVar(value="Select a post to see its delivery status.")
        ttk.Label(panel, textvariable=self.note, wraplength=690, style="Content.TLabel").grid(
            row=4, column=0, sticky="w", pady=6)
        self.listing.bind("<<TreeviewSelect>>", self.show_status)
        self.refresh()
        self.timer = root.after(1000, self.tick)
        if self.token:
            self.save_token()

    def destinations(self, body):
        left = ttk.LabelFrame(body, text=" Destinations ", padding=8)
        left.grid(row=0, column=0, sticky="nsew")
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)
        self.chat_note = ttk.Label(left, text="Save token to load chats.", wraplength=265)
        self.chat_note.grid(row=0, column=0, columnspan=2, sticky="w", pady=4)
        self.targets = ttk.Treeview(left, columns=("Name", "Type", "ID"), show="headings",
                                    height=5, selectmode="extended")
        for name, width in zip(self.targets["columns"], (108, 80, 116)):
            self.targets.heading(name, text=name)
            self.targets.column(name, width=width)
        self.targets.grid(row=1, column=0, sticky="nsew")
        track = ttk.Scrollbar(left, command=self.targets.yview)
        track.grid(row=1, column=1, sticky="ns")
        self.targets.configure(yscrollcommand=track.set)
        self.targets.bind("<<TreeviewSelect>>", self.selection_changed)
        self.targets.bind("<Button-1>", self.toggle_target)
        controls = ttk.Frame(left)
        controls.grid(row=2, column=0, columnspan=2, sticky="ew", pady=5)
        for label, action in [("All", lambda: self.targets.selection_set(self.targets.get_children())),
                              ("None", lambda: self.targets.selection_set(())),
                              ("Refresh", self.save_token)]:
            ttk.Button(controls, text=label, command=action).pack(side="left")
        ttk.Label(left, text="Missing chat? Enter @channel or chat ID:").grid(row=3, column=0, sticky="w")
        manual = ttk.Frame(left)
        manual.grid(row=4, column=0, columnspan=2, sticky="ew", pady=4)
        self.chat = ttk.Entry(manual)
        self.chat.pack(side="left", fill="x", expand=True)
        ttk.Button(manual, text="Add chat", command=self.add_chat).pack(side="left")

    def toggle_target(self, event):
        row = self.targets.identify_row(event.y)
        if row:
            self.targets.selection_toggle(row)
            return "break"

    def selection_changed(self, event):
        selected = self.targets.selection()
        self.selected.configure(text=f"{len(selected)} selected")
        label = self.chats[selected[0]][0] if selected else "Mobile preview"
        self.editor.header.configure(text=label[:25])

    def refresh(self):
        selected = self.listing.selection()
        self.listing.delete(*self.listing.get_children())
        for key, due, chat, message, status, filename in self.db.execute(
                "SELECT p.id,due,chat,message,status,m.name FROM posts p LEFT JOIN media m "
                "ON m.id=p.attachment ORDER BY due,p.id"):
            preview = (f"[{filename}] " if filename else "") + " ".join(message.split())[:100]
            self.listing.insert("", "end", iid=str(key), values=(
                datetime.fromtimestamp(due).strftime(FORMAT), chat, preview, status))
        if selected and self.listing.exists(selected[0]):
            self.listing.selection_set(selected[0])

    def show_status(self, event):
        selected = self.listing.selection()
        if selected:
            self.note.set(self.listing.set(selected[0], "Status"))

    def save_token(self):
        if self.loading:
            return
        token = self.secret.get().strip()
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
            return messagebox.showerror(TITLE, "Paste a bot token from @BotFather.")
        if self.token and token != self.token and not messagebox.askyesno(
                TITLE, "Use this new bot for all queued posts?"):
            return
        self.run_lookup("Checking bot token...", lambda: call(token, "getMe"),
                        lambda bot: self.verified(token, bot))

    def run_lookup(self, label, task, callback):
        self.loading = True
        self.secret.configure(state="disabled")
        self.chat_note.configure(text=label)

        def worker():
            try:
                self.lookup.put((callback, task(), None))
            except TelegramError as exc:
                self.lookup.put((None, None, str(exc)))
            except (OSError, KeyError, TypeError, ValueError):
                self.lookup.put((None, None, "Telegram unavailable. Check connection and retry."))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(100, self.finish_lookup)

    def finish_lookup(self):
        if self.lookup.empty():
            self.root.after(100, self.finish_lookup)
            return
        callback, data, error = self.lookup.get()
        self.loading = False
        self.secret.configure(state="normal")
        if error:
            self.chat_note.configure(text=error[:110])
        else:
            callback(data)

    def verified(self, token, bot):
        if self.bot_id != bot["id"]:
            self.targets.delete(*self.targets.get_children())
            self.chats.clear()
        self.bot_id = bot["id"]
        self.identity.configure(text="@" + bot["username"])
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO bot VALUES (1, ?)", (protect(token.encode()),))
        self.token = token
        saved = [row[0] for row in self.db.execute("SELECT chat FROM chats WHERE bot=?", (self.bot_id,))]
        self.run_lookup("Token verified. Checking chats...", lambda: discover(token, bot["id"], saved),
                        lambda result: self.display_chats(*result))

    def display_chats(self, rows, notes, manual=False):
        selected = set(self.targets.selection())
        if not manual:
            self.chats.clear()
        with self.db:
            for key, name, kind, rights in rows:
                self.chats[key] = name, kind, rights
                self.db.execute("INSERT OR IGNORE INTO chats VALUES (?, ?)", (self.bot_id, key))
                if manual:
                    selected.add(key)
                    self.chat.delete(0, "end")
        self.targets.delete(*self.targets.get_children())
        for key, (name, kind, _) in self.chats.items():
            self.targets.insert("", "end", iid=key, values=(name, kind, key))
        self.targets.selection_set(list(selected.intersection(self.chats)))
        if manual:
            self.targets.see(rows[0][0])
        self.chat_note.configure(text=f"{len(self.chats)} available. Click rows to toggle.")
        self.note.set(notes[0] if notes else "Chats checked. Private users must start the bot first.")

    def add_chat(self):
        if self.loading or not self.bot_id or self.secret.get().strip() != self.token:
            return messagebox.showinfo(TITLE, "Save the token and wait for validation first.")
        chat = self.chat.get().strip()
        if not re.fullmatch(r"@[A-Za-z0-9_]+|-?[1-9][0-9]*", chat):
            return messagebox.showerror(TITLE, "Enter @channelusername or a numeric chat ID.")
        self.run_lookup("Checking chat...", lambda: validate(self.token, self.bot_id, chat),
                        lambda row: self.display_chats([row], [], manual=True))

    def schedule(self, immediate=False):
        if self.loading or not self.bot_id or self.secret.get().strip() != self.token:
            return messagebox.showinfo(TITLE, "Save the token and wait for validation first.")
        targets = self.targets.selection()
        if not targets:
            return messagebox.showerror(TITLE, "Select one or more destinations.")
        message = self.editor.text.get("1.0", "end-1c")
        media = self.editor.media
        limit = 1024 if media else 4096
        if (not media and not message.strip()) or len(message) > limit:
            return messagebox.showerror(TITLE, f"Add text or an attachment. Character limit: {limit}.")
        kind = media[0] if media else "text"
        for chat in targets:
            name, _, rights = self.chats[chat]
            if kind not in rights:
                return messagebox.showerror(TITLE, f"{name} does not allow this bot to send {kind}.")
        try:
            local = self.editor.date.value()
            due = int(time.time()) if immediate else int(local.timestamp())
            if not immediate and (due <= time.time() or datetime.fromtimestamp(due) != local
                                  or local.replace(fold=1).timestamp() != due):
                raise ValueError
        except (ValueError, OverflowError, OSError):
            return messagebox.showerror(TITLE, "Pick a future local time outside daylight-saving changes.")
        with self.db:
            attachment = None
            if media:
                attachment = self.db.execute("INSERT INTO media VALUES (NULL, ?, ?, ?)", media).lastrowid
            self.db.executemany("INSERT INTO posts(due,chat,message,status,attachment) "
                                "VALUES (?,?,?,'Queued',?)",
                                [(due, chat, message, attachment) for chat in targets])
        self.editor.text.delete("1.0", "end")
        self.editor.clear()
        self.refresh()
        self.note.set(f"Queued for {len(targets)} destination(s).")

    def remove(self):
        selected = self.listing.selection()
        if not selected:
            return
        if self.listing.set(selected[0], "Status") == "Sending":
            return messagebox.showinfo(TITLE, "This post is already being sent.")
        with self.db:
            self.db.execute("DELETE FROM posts WHERE id=?", selected)
            self.db.execute("DELETE FROM media WHERE id NOT IN "
                            "(SELECT attachment FROM posts WHERE attachment IS NOT NULL)")
        self.refresh()
        self.note.set("Row removed from local schedule.")

    def deliver(self, token, key, chat, message, media):
        status = UNKNOWN
        try:
            status = send(token, chat, message, media)
        finally:
            self.results.put((status, key))

    def tick(self):
        if self.busy and not self.results.empty():
            status, key = self.results.get()
            self.busy = False
            with self.db:
                self.db.execute("UPDATE posts SET status=? WHERE id=?", (status, key))
            self.refresh()
            self.note.set(status)
        if not self.busy and self.token:
            row = claim_next(self.db, int(time.time()))
            if row:
                self.refresh()
                threading.Thread(target=self.deliver, args=(self.token, *row), daemon=True).start()
                self.busy = True
        self.timer = self.root.after(1000, self.tick)

    def close(self):
        if self.busy:
            return messagebox.showinfo(TITLE, "Wait for the current send to finish.")
        self.root.after_cancel(self.timer)
        self.root.destroy()


def main():
    root = tk.Tk()
    root.withdraw()

    def failure(*_):
        messagebox.showerror(TITLE, "Scheduler stopped after an error. Check the local data folder "
                             "and verify delivery in Telegram before rescheduling.")
        root.destroy()

    root.report_callback_exception = failure
    try:
        folder = Path(os.environ["LOCALAPPDATA"]) / "TelegramSchedulerPython"
        folder.mkdir(exist_ok=True)
        with (folder / "app.lock").open("a+b") as lock:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                messagebox.showinfo(TITLE, "Another scheduler is open or the data folder is locked.")
                root.destroy()
                return
            with closing(sqlite3.connect(folder / "schedule.db")) as db:
                setup(db)
                Scheduler(root, db)
                root.deiconify()
                root.mainloop()
    except (OSError, sqlite3.Error, ValueError):
        failure()


if __name__ == "__main__":
    main()
