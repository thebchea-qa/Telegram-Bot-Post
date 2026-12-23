import tkinter as tk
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
