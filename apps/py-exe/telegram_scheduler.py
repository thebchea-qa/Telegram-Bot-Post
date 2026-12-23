"""Windows Telegram sender. Requires Python 3.10+ and Pillow."""

import msvcrt
import os
import queue
import re
import sqlite3
import threading
import tkinter as tk
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk
from composer import Composer, configure_fonts
from storage import Storage
from telegram_api import UNKNOWN, TelegramError, call, discover, send, validate


TITLE = "Telegram Post Sender"
FORMAT = "%Y-%m-%d %H:%M"


class Sender:
    def __init__(self, root, storage: Storage):
        self.root, self.storage = root, storage
        self.results = queue.SimpleQueue()
        self.busy = False
        self.lookup = queue.SimpleQueue()
        self.loading = False
        self.bot_id = None
        self.chats = {}
        self.token = storage.load_token()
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
        self.send_button = ttk.Button(center, text="Send now", command=self.send_now)
        self.send_button.pack(side="right")
        actions = ttk.Frame(panel)
        actions.grid(row=2, column=0, sticky="ew", pady=8)
        ttk.Label(actions, text="Delivery history").pack(side="left")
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
        for key, started, chat, message, status, filename in self.storage.history():
            preview = (f"[{filename}] " if filename else "") + " ".join(message.split())[:100]
            self.listing.insert("", "end", iid=str(key), values=(
                datetime.fromtimestamp(started).strftime(FORMAT), chat, preview, status))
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
                TITLE, "Use this new bot for future messages?"):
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
        self.storage.save_token(token)
        self.token = token
        saved = self.storage.chats(self.bot_id)
        self.run_lookup("Token verified. Checking chats...", lambda: discover(token, bot["id"], saved),
                        lambda result: self.display_chats(*result))

    def display_chats(self, rows, notes, manual=False):
        selected = set(self.targets.selection())
        if not manual:
            self.chats.clear()
        self.storage.remember_chats(self.bot_id, (row[0] for row in rows))
        for key, name, kind, rights in rows:
            self.chats[key] = name, kind, rights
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

    def send_now(self):
        if self.busy:
            return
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
        deliveries = self.storage.start_delivery(targets, message, media)
        self.busy = True
        self.send_button.configure(state="disabled")
        threading.Thread(target=self.deliver, args=(self.token, deliveries, message, media),
                         daemon=True).start()
        self.root.after(100, self.finish_send)
        self.editor.text.delete("1.0", "end")
        self.editor.clear()
        self.refresh()
        self.note.set(f"Sending to {len(targets)} destination(s)…")

    def remove(self):
        selected = self.listing.selection()
        if not selected:
            return
        if not self.storage.remove(int(selected[0])):
            return messagebox.showinfo(TITLE, "This post is already being sent.")
        self.refresh()
        self.note.set("Row removed from delivery history.")

    def deliver(self, token, deliveries, message, media):
        for key, chat in deliveries:
            try:
                status = send(token, chat, message, media)
            except Exception:
                status = UNKNOWN
            self.results.put((status, key))
        self.results.put(None)

    def finish_send(self):
        while not self.results.empty():
            result = self.results.get()
            if result is None:
                self.busy = False
                self.send_button.configure(state="normal")
                return
            status, key = result
            self.storage.finish_delivery(key, status)
            self.listing.set(str(key), "Status", status)
            self.note.set(status)
        self.root.after(100, self.finish_send)

    def close(self):
        if self.busy:
            return messagebox.showinfo(TITLE, "Wait for the current send to finish.")
        self.root.destroy()


def main():
    root = tk.Tk()
    root.withdraw()

    def failure(*_):
        messagebox.showerror(TITLE, "Sender stopped after an error. Check the local data folder "
                             "and verify delivery in Telegram before resending.")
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
                messagebox.showinfo(TITLE, "Another instance is open or the data folder is locked.")
                root.destroy()
                return
            with closing(sqlite3.connect(folder / "schedule.db")) as db:
                Sender(root, Storage(db))
                root.deiconify()
                root.mainloop()
    except (OSError, sqlite3.Error, ValueError):
        failure()


if __name__ == "__main__":
    main()
