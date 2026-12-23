import calendar
import tkinter as tk
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from tkinter import ttk, filedialog, font, messagebox, simpledialog
from urllib.parse import urlsplit
import re

from PIL import Image, ImageOps, ImageTk


def configure_fonts(root):
    installed = set(font.families(root))
    family = next((name for name in ("Khmer UI", "Noto Sans Khmer", "Leelawadee UI", "DaunPenh")
                   if name in installed), font.nametofont("TkDefaultFont", root=root).actual("family"))
    table = font.Font(root=root, family=family, size=10)
    style = ttk.Style(root)
    style.configure("Treeview", font=(family, 10), rowheight=table.metrics("linespace") + 8)
    style.configure("Content.TLabel", font=(family, 10))
    return family


class DatePicker(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        initial = datetime.now() + timedelta(minutes=5)
        self.day = initial.date()
        self.button = ttk.Button(self, text=self.day.strftime("%d %b %Y"), command=self.open)
        self.button.pack(side="left", padx=(0, 8))
        self.hour = self.spin(initial.hour, 23)
        ttk.Label(self, text=":").pack(side="left")
        self.minute = self.spin(initial.minute, 59)
        ttk.Label(self, text="  Local time").pack(side="left")

    def spin(self, value, maximum):
        widget = ttk.Spinbox(self, from_=0, to=maximum, width=4, format="%02.0f",
                             wrap=True, state="readonly")
        widget.set(f"{value:02d}")
        widget.pack(side="left")
        return widget

    def value(self):
        return datetime.combine(self.day, datetime.min.time()).replace(
            hour=int(self.hour.get()), minute=int(self.minute.get()))

    def open(self):
        popup = tk.Toplevel(self)
        popup.title("Choose date")
        popup.transient(self.winfo_toplevel())
        popup.resizable(False, False)
        popup.grab_set()
        popup.bind("<Escape>", lambda _: popup.destroy())

        def choose(day):
            self.day = day
            self.button.configure(text=day.strftime("%d %b %Y"))
            popup.destroy()

        def render(first):
            for child in popup.winfo_children():
                child.destroy()
            ttk.Button(popup, text="<", width=5, command=lambda: render(
                (first - timedelta(days=1)).replace(day=1))).grid(row=0, column=0)
            ttk.Label(popup, text=first.strftime("%B %Y")).grid(row=0, column=1, columnspan=5, pady=10)
            ttk.Button(popup, text=">", width=5, command=lambda: render(
                (first + timedelta(days=32)).replace(day=1))).grid(row=0, column=6)
            for col, label in enumerate(calendar.day_abbr):
                ttk.Label(popup, text=label).grid(row=1, column=col)
            for i, day in enumerate(calendar.Calendar().itermonthdates(first.year, first.month)):
                if day.month == first.month:
                    tk.Button(popup, text=day.day, width=5, relief="flat",
                              bg="#abe1ff" if day == self.day else "white",
                              command=lambda d=day: choose(d)).grid(row=2+i//7, column=i%7)
            ttk.Button(popup, text="Today", command=lambda: choose(datetime.now().date())).grid(
                row=8, column=0, columnspan=7, pady=6)
        render(self.day.replace(day=1))


class Composer(ttk.Frame):
    def __init__(self, parent, phone, family):
        super().__init__(parent)
        self.media = self.thumbnail = None
        typography = dict(font=(family, 12), spacing1=3, spacing2=6, spacing3=3, wrap="word")
        self.text = tk.Text(self, width=30, height=4, undo=True, **typography)
        self.text.pack(fill="both", expand=True)
        self.text.bind("<<Modified>>", self.preview)
        tools = ttk.Frame(self)
        tools.pack(fill="x", pady=5)
        for label, action in [("Image", lambda: self.attach("photo")), ("File", lambda: self.attach("document")),
                              ("Link", self.link), ("Clear attachment", self.clear)]:
            ttk.Button(tools, text=label, width=len(label)+3, command=action).pack(side="left", padx=2)
        self.detail = ttk.Label(self, style="Content.TLabel")
        self.detail.pack(anchor="w")
        self.date = DatePicker(self)
        self.date.pack(anchor="w", pady=8)
        shell = tk.Frame(phone, bg="#203344", padx=7, pady=9)
        shell.pack(fill="both", expand=True)
        self.header = tk.Label(shell, bg="#347da4", fg="white", font=(family, 12, "bold"),
                               text="Mobile preview", anchor="w", padx=12, pady=10, width=20)
        self.header.pack(fill="x")
        backdrop = tk.Frame(shell, bg="#d6e8e0", padx=10, pady=14)
        backdrop.pack(fill="both", expand=True)
        self.bubble = tk.Text(backdrop, **typography, width=25, height=10,
                              relief="flat", padx=9, pady=8, bg="white", fg="#192d3d", cursor="arrow")
        self.bubble.pack(fill="both", expand=True)
        self.bubble.tag_configure("link", foreground="#127fc1", underline=True)
        self.bubble.tag_configure("file", foreground="#176295", font=(family, 12, "bold"))
        self.preview()

    def link(self):
        url = simpledialog.askstring("Insert link", "Web address (https://...)", parent=self)
        if not url:
            return
        url = url.strip()
        try:
            parsed = urlsplit(url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname or re.search(r"\s", url):
                raise ValueError
        except ValueError:
            return messagebox.showerror("Link", "Enter a valid HTTP or HTTPS address.")
        self.text.insert("insert", "\n" + url + "\n")

    def attach(self, kind):
        path = filedialog.askopenfilename(parent=self, filetypes=(
            [("Pictures", "*.jpg *.jpeg *.png")] if kind == "photo" else [("All files", "*.*")]))
        if not path:
            return
        limit = 10 if kind == "photo" else 50
        try:
            with open(path, "rb") as source:
                data = source.read(limit * 1_000_000 + 1)
            if not 0 < len(data) <= limit * 1_000_000:
                raise ValueError(f"Choose a nonempty file up to {limit} MB.")
            thumbnail = None
            if kind == "photo":
                with Image.open(BytesIO(data), formats=["JPEG", "PNG"]) as picture:
                    if sum(picture.size) > 10000 or max(picture.size) > 20 * min(picture.size):
                        raise ValueError("Image dimensions exceed Telegram limits. Use File instead.")
                    picture.thumbnail((210, 175))
                    thumbnail = ImageTk.PhotoImage(ImageOps.exif_transpose(picture))
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            return messagebox.showerror("Attachment", str(exc))
        self.media = kind, Path(path).name, data
        self.thumbnail = thumbnail
        self.preview()

    def clear(self):
        self.media = self.thumbnail = None
        self.preview()

    def preview(self, event=None):
        if event and not self.text.edit_modified():
            return
        self.text.edit_modified(False)
        text = self.text.get("1.0", "end-1c")
        name = self.media[1] if self.media else "Text"
        self.detail.configure(text=f"{len(text)} / {1024 if self.media else 4096}    {name[:36]}")
        box = self.bubble
        box.configure(state="normal")
        box.delete("1.0", "end")
        if self.thumbnail:
            box.image_create("end", image=self.thumbnail)
            box.insert("end", "\n")
        elif self.media:
            box.insert("end", "File: " + name + "\n\n", "file")
        for part in re.split(r"(https?://\S+)", text, flags=re.I):
            box.insert("end", part, "link" if part.lower().startswith(("http://", "https://")) else ())
        box.configure(state="disabled")
