#!/usr/bin/env python3
"""Перенесення даних — швидка передача папок між ПК через локальну мережу.

Запуск: python pc_transfer.py  (на обох комп'ютерах)
Новий ПК: «Отримати» → показує код.  Старий ПК: «Надіслати» → вибрати папки, ПК і код.
"""

import ctypes
import json
import os
import queue
import random
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, font as tkfont

APP_NAME = "Перенесення даних"
TCP_PORT = 50505
UDP_PORT = 50506
DISCOVER_MSG = b"PCMOVE_DISCOVER_V1"
CHUNK = 1024 * 1024
SKIP_FILES = {"desktop.ini", "thumbs.db"}
FILES_LABEL = "Окремі файли"

C = dict(
    bg="#f3f5f9", card="#ffffff", accent="#2563eb", accent_dark="#1d4ed8",
    accent_off="#a9c0f3", text="#111827", muted="#6b7280", border="#e3e7ee",
    ok="#15803d", err="#dc2626", soft="#e8efff", btn="#eef1f6", btn_hover="#e2e7ef",
)
FONT = "Segoe UI"
FONT_CANDIDATES = ["Segoe UI", "Arial", "Calibri", "DejaVu Sans", "Noto Sans", "Liberation Sans"]

# key, назва, GUID папки Windows, запасна назва
STANDARD = [
    ("Desktop", "Робочий стіл", "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "Desktop"),
    ("Documents", "Документи", "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}", "Documents"),
    ("Downloads", "Завантаження", "{374DE290-123F-4565-9164-39C4925E467B}", "Downloads"),
    ("Pictures", "Зображення", "{33E28130-4E1E-4676-835A-98395C3BC3BB}", "Pictures"),
    ("Music", "Музика", "{4BD8D571-6D19-48D3-BE97-422220080E43}", "Music"),
    ("Videos", "Відео", "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}", "Videos"),
]
STD_INFO = {k: (label, guid, fb) for k, label, guid, fb in STANDARD}


class Cancelled(Exception):
    pass


class TransferError(Exception):
    pass


# ---------------------------------------------------------------- утиліти

_folder_cache = {}


def known_folder(key):
    """Справжній шлях до стандартної папки (враховує OneDrive і перенесення)."""
    if key in _folder_cache:
        return _folder_cache[key]
    _label, guid, fallback = STD_INFO[key]
    path = None
    if sys.platform == "win32":
        try:
            class GUID(ctypes.Structure):
                _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                            ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]
            g = GUID()
            ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(guid), ctypes.byref(g))
            p = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0:
                path = Path(p.value)
                ctypes.windll.ole32.CoTaskMemFree(p)
        except Exception:
            path = None
    if path is None:
        path = Path.home() / fallback
    _folder_cache[key] = path
    return path


def installed_programs_text():
    lines = [f"Встановлені програми на {socket.gethostname()}", ""]
    if sys.platform != "win32":
        return "\n".join(lines + ["(список доступний лише у Windows)"])
    import winreg
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]

    def val(key, name):
        try:
            return winreg.QueryValueEx(key, name)[0]
        except OSError:
            return ""

    found = {}
    for root, path in roots:
        try:
            key = winreg.OpenKey(root, path)
        except OSError:
            continue
        with key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                try:
                    with winreg.OpenKey(key, winreg.EnumKey(key, i)) as sub:
                        name = str(val(sub, "DisplayName")).strip()
                        if not name or val(sub, "SystemComponent") == 1 or val(sub, "ParentKeyName"):
                            continue
                        found[name] = (str(val(sub, "DisplayVersion")), str(val(sub, "Publisher")))
                except OSError:
                    continue
    for name in sorted(found, key=str.lower):
        ver, pub = found[name]
        extra = " · ".join(x for x in (ver, pub) if x)
        lines.append(f"{name}" + (f"  ({extra})" if extra else ""))
    lines += ["", f"Усього: {len(found)}"]
    return "\n".join(lines)


def human_size(n):
    n = float(n)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if n < 1024 or unit == "ТБ":
            return f"{n:.0f} {unit}" if unit == "Б" else f"{n:.1f} {unit}"
        n /= 1024


def human_time(s):
    s = int(s)
    if s < 60:
        return f"{max(s, 1)} с"
    if s < 3600:
        return f"{s // 60} хв"
    return f"{s // 3600} год {s % 3600 // 60} хв"


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def clean_name(name):
    bad = '<>:"/\\|?*'
    name = "".join("_" if ch in bad or ord(ch) < 32 else ch for ch in str(name)).strip(" .")
    return name[:60] or "Інший ПК"


def safe_join(base, rel):
    parts = [clean_name(p) for p in str(rel).replace("\\", "/").split("/") if p not in ("", ".", "..")]
    if not parts:
        raise TransferError("Порожній шлях файлу")
    target = Path(base).joinpath(*parts)
    if not str(target.resolve()).startswith(str(Path(base).resolve())):
        raise TransferError("Недозволений шлях файлу")
    return target


def unique_path(p):
    i = 2
    cand = p
    while cand.exists():
        cand = p.with_name(f"{p.stem} ({i}){p.suffix}")
        i += 1
    return cand


def open_folder(path):
    try:
        if sys.platform == "win32":
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass


# ---------------------------------------------------------------- протокол

def send_msg(sock, obj):
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    sock.sendall(struct.pack("!I", len(data)) + data)


def recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(min(n - len(buf), CHUNK))
        if not chunk:
            raise ConnectionError("З'єднання розірвано")
        buf += chunk
    return bytes(buf)


def recv_msg(sock):
    n = struct.unpack("!I", recv_exact(sock, 4))[0]
    if n > 1_000_000:
        raise TransferError("Некоректні дані")
    return json.loads(recv_exact(sock, n).decode("utf-8"))


class Progress:
    def __init__(self, emit, total):
        self.emit, self.total, self.done = emit, max(total, 1), 0
        self.start = time.time()
        self.last = 0.0

    def add(self, n, name=""):
        self.done += n
        now = time.time()
        if now - self.last >= 0.15:
            self.last = now
            speed = self.done / max(now - self.start, 1e-6)
            left = max(self.total - self.done, 0)
            self.emit("progress", done=min(self.done, self.total), total=self.total,
                      speed=speed, eta=left / speed if speed else 0, name=name)


def collect_items(sources, programs_text, cancel, files=()):
    """sources: [(мітка, шлях, std_key або None)], files: [(відносний шлях, шлях)]
    → список файлів і загальний розмір."""
    items, total = [], 0
    for rel, full in files:
        try:
            st = os.stat(full)
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode):
            items.append({"rel": rel, "path": full, "size": st.st_size, "mtime": st.st_mtime, "std": None})
            total += st.st_size
    for label, root, std in sources:
        root = Path(root)
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: None):
            if cancel.is_set():
                raise Cancelled
            dirnames[:] = [d for d in dirnames if not _is_link(os.path.join(dirpath, d))]
            for fn in filenames:
                if fn.lower() in SKIP_FILES:
                    continue
                full = os.path.join(dirpath, fn)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                rel = label + "/" + os.path.relpath(full, root).replace(os.sep, "/")
                items.append({"rel": rel, "path": full, "size": st.st_size, "mtime": st.st_mtime, "std": std})
                total += st.st_size
    if programs_text is not None:
        data = programs_text.encode("utf-8-sig")
        items.append({"rel": "Встановлені програми.txt", "data": data, "size": len(data),
                      "mtime": time.time(), "std": None})
        total += len(data)
    return items, total


def _is_link(p):
    try:
        return os.path.islink(p) or (hasattr(os.path, "isjunction") and os.path.isjunction(p))
    except OSError:
        return True


def send_files(host, code, items, total, emit, cancel):
    try:
        sock = socket.create_connection((host, TCP_PORT), timeout=6)
    except OSError:
        raise TransferError("Не вдалося підключитися. На іншому ПК має бути відкрито «Отримати».")
    with sock:
        sock.settimeout(120)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4 * 1024 * 1024)
        send_msg(sock, {"app": "pcmove", "v": 1, "code": code, "name": socket.gethostname()})
        reply = recv_msg(sock)
        if not reply.get("ok"):
            raise TransferError(reply.get("error", "Інший ПК відхилив підключення"))
        send_msg(sock, {"files": len(items), "bytes": total})
        emit("status", text=f"Передача {len(items)} файлів…")
        prog = Progress(emit, total)
        skipped = 0
        for it in items:
            if cancel.is_set():
                raise Cancelled
            header = {"path": it["rel"], "mtime": it["mtime"], "std": it["std"]}
            if "data" in it:
                send_msg(sock, dict(header, size=it["size"]))
                sock.sendall(it["data"] + b"\x01")
                prog.add(it["size"], it["rel"])
                continue
            try:
                f = open(it["path"], "rb")
            except OSError:
                skipped += 1
                prog.add(it["size"])
                emit("log", text=f"Пропущено (зайнятий або немає доступу): {it['rel']}")
                continue
            with f:
                size = os.fstat(f.fileno()).st_size
                prog.total += size - it["size"]
                send_msg(sock, dict(header, size=size))
                left, ok = size, True
                while left > 0:
                    if cancel.is_set():
                        raise Cancelled
                    try:
                        chunk = f.read(min(CHUNK, left))
                    except OSError:
                        chunk = b""
                    if not chunk:  # файл змінився під час читання — доповнюємо, приймач його видалить
                        ok = False
                        chunk = bytes(min(CHUNK, left))
                    sock.sendall(chunk)
                    left -= len(chunk)
                    prog.add(len(chunk), it["rel"])
                sock.sendall(b"\x01" if ok else b"\x00")
                if not ok:
                    skipped += 1
        send_msg(sock, {"done": True})
        reply = recv_msg(sock)
        return reply.get("files", 0), skipped, time.time() - prog.start, total


def receive_files(conn, code, get_dest, get_spread, emit, cancel):
    conn.settimeout(120)
    hello = recv_msg(conn)
    if hello.get("app") != "pcmove":
        return
    if str(hello.get("code", "")).strip() != code:
        send_msg(conn, {"ok": False, "error": "Невірний код. Перевірте код на іншому ПК."})
        emit("log", text=f"Спроба підключення з невірним кодом ({clean_name(hello.get('name'))})")
        return
    send_msg(conn, {"ok": True})
    sender = clean_name(hello.get("name"))
    info = recv_msg(conn)
    total = int(info.get("bytes", 0))
    base = Path(get_dest()) / sender
    spread = get_spread()
    emit("start", sender=sender, files=int(info.get("files", 0)), total=total)
    prog = Progress(emit, total)
    view = memoryview(bytearray(CHUNK))
    count = bad = dup = 0
    tmp = None
    try:
        while True:
            h = recv_msg(conn)
            if h.get("done"):
                break
            size, rel, std = int(h["size"]), h["path"], h.get("std")
            skip_dup = False
            if spread and std in STD_INFO and "/" in rel:
                target = safe_join(known_folder(std), rel.split("/", 1)[1])
                if target.exists():
                    try:
                        st = target.stat()
                        skip_dup = st.st_size == size and abs(st.st_mtime - float(h.get("mtime", 0))) < 2
                    except OSError:
                        pass
                    if not skip_dup:
                        target = unique_path(target)
            else:
                target = safe_join(base, rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".part")
            left = size
            with open(tmp, "wb") as f:
                while left > 0:
                    if cancel.is_set():
                        raise Cancelled
                    n = conn.recv_into(view, min(CHUNK, left))
                    if n == 0:
                        raise ConnectionError("З'єднання розірвано")
                    f.write(view[:n])
                    left -= n
                    prog.add(n, rel)
            status = recv_exact(conn, 1)
            if status == b"\x01" and not skip_dup:
                os.replace(tmp, target)
                try:
                    m = float(h.get("mtime", time.time()))
                    os.utime(target, (m, m))
                except (OSError, ValueError):
                    pass
                count += 1
            else:
                tmp.unlink(missing_ok=True)
                if skip_dup:
                    dup += 1
                else:
                    bad += 1
                    emit("log", text=f"Не передано (файл змінювався): {rel}")
            tmp = None
        send_msg(conn, {"ok": True, "files": count})
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    emit("done", sender=sender, files=count, bad=bad, dup=dup,
         seconds=time.time() - prog.start, total=total, base=str(base))


class ReceiverServer:
    def __init__(self, emit, get_dest, get_spread):
        self.emit, self.get_dest, self.get_spread = emit, get_dest, get_spread
        self.code = f"{random.randint(0, 9999):04d}"
        self.stop = threading.Event()
        self.busy = False
        self.tcp = self.udp = None

    def start(self):
        self.tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if sys.platform != "win32":
            self.tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.tcp.bind(("", TCP_PORT))
        self.tcp.listen(2)
        self.tcp.settimeout(0.5)
        threading.Thread(target=self._accept_loop, daemon=True).start()
        try:
            self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.udp.bind(("", UDP_PORT))
            self.udp.settimeout(0.5)
            threading.Thread(target=self._udp_loop, daemon=True).start()
        except OSError:
            self.udp = None

    def _accept_loop(self):
        while not self.stop.is_set():
            try:
                conn, _addr = self.tcp.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            if self.busy:
                try:
                    recv_msg(conn)
                    send_msg(conn, {"ok": False, "error": "Цей ПК уже отримує дані від іншого"})
                except Exception:
                    pass
                conn.close()
                continue
            self.busy = True
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        try:
            with conn:
                receive_files(conn, self.code, self.get_dest, self.get_spread, self.emit, self.stop)
        except Cancelled:
            self.emit("error", text="Отримання скасовано.")
        except Exception as e:
            self.emit("error", text=f"Передачу перервано: {e}")
        finally:
            self.busy = False

    def _udp_loop(self):
        while not self.stop.is_set():
            try:
                data, addr = self.udp.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            if data == DISCOVER_MSG:
                reply = json.dumps({"name": socket.gethostname()}, ensure_ascii=False).encode()
                try:
                    self.udp.sendto(reply, addr)
                except OSError:
                    pass

    def close(self):
        self.stop.set()
        for s in (self.tcp, self.udp):
            if s:
                try:
                    s.close()
                except OSError:
                    pass


def discover(timeout=1.5):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(0.25)
    targets = {"255.255.255.255"}
    ip = local_ip()
    if not ip.startswith("127."):
        targets.add(ip.rsplit(".", 1)[0] + ".255")
    for t in targets:
        try:
            s.sendto(DISCOVER_MSG, (t, UDP_PORT))
        except OSError:
            pass
    found = {}
    end = time.time() + timeout
    while time.time() < end:
        try:
            data, addr = s.recvfrom(1024)
            found[addr[0]] = json.loads(data.decode()).get("name", addr[0])
        except socket.timeout:
            continue
        except (OSError, ValueError):
            continue
    s.close()
    return found


# ---------------------------------------------------------------- інтерфейс

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self._pick_font()
        self.title(APP_NAME)
        self.geometry("780x700")
        self.minsize(700, 640)
        self.configure(bg=C["bg"])
        self.q = queue.Queue()
        self.server = None
        self.sending = False
        self.send_cancel = threading.Event()
        self.found = {}
        self.extra_paths = []
        self.recv_dest = Path.home() / "Перенесені дані"
        self.recv_spread = False
        self.last_recv_folder = None
        self._styles()
        self._set_icon()
        self.container = tk.Frame(self, bg=C["bg"])
        self.container.pack(fill="both", expand=True, padx=26, pady=20)
        self.screens = {"home": self._home(), "send": self._send_screen(), "recv": self._recv_screen()}
        self.current = None
        self.show("home")
        self.after(80, self._poll)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------- оформлення
    def _pick_font(self):
        """Перший шрифт зі списку, який є в системі (усі мають українські літери)."""
        global FONT
        families = set(tkfont.families(self))
        FONT = next((f for f in FONT_CANDIDATES if f in families), FONT)
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
            try:
                tkfont.nametofont(name).configure(family=FONT)
            except tk.TclError:
                pass

    def _styles(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure(".", font=(FONT, 10), background=C["bg"], foreground=C["text"])
        st.configure("Title.TLabel", font=(FONT, 20, "bold"))
        st.configure("Sub.TLabel", foreground=C["muted"], font=(FONT, 10))
        st.configure("Card.TLabel", background=C["card"])
        st.configure("Bold.TLabel", background=C["card"], font=(FONT, 10, "bold"))
        st.configure("H.TLabel", background=C["card"], font=(FONT, 12, "bold"))
        st.configure("Muted.TLabel", background=C["card"], foreground=C["muted"])
        st.configure("Code.TLabel", background=C["card"], foreground=C["accent"], font=(FONT, 38, "bold"))
        st.configure("Status.TLabel", foreground=C["muted"])
        st.configure("Accent.TButton", background=C["accent"], foreground="white", borderwidth=0,
                     focusthickness=0, padding=(20, 9), font=(FONT, 10, "bold"))
        st.map("Accent.TButton", background=[("disabled", C["accent_off"]), ("active", C["accent_dark"])],
               foreground=[("disabled", "white")])
        st.configure("TButton", background=C["btn"], borderwidth=0, focusthickness=0, padding=(14, 7))
        st.map("TButton", background=[("active", C["btn_hover"])])
        st.configure("Link.TButton", background=C["bg"], foreground=C["accent"], borderwidth=0,
                     padding=(0, 4), font=(FONT, 10, "bold"))
        st.map("Link.TButton", background=[("active", C["bg"])], foreground=[("active", C["accent_dark"])])
        st.configure("Card.TCheckbutton", background=C["card"], focusthickness=0)
        st.map("Card.TCheckbutton", background=[("active", C["card"])],
               indicatorbackground=[("selected", C["accent"]), ("!selected", "white")],
               indicatorforeground=[("selected", "white")])
        st.configure("Accent.Horizontal.TProgressbar", troughcolor="#e4e9f2", background=C["accent"],
                     bordercolor="#e4e9f2", lightcolor=C["accent"], darkcolor=C["accent"], thickness=10)
        st.configure("TEntry", padding=6, fieldbackground="white", bordercolor=C["border"])
        st.configure("TCombobox", padding=5, fieldbackground="white", bordercolor=C["border"])

    def _set_icon(self):
        ico = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "app.ico"
        if sys.platform == "win32" and ico.exists():
            try:
                self.iconbitmap(default=str(ico))
                return
            except tk.TclError:
                pass
        try:
            img = tk.PhotoImage(width=32, height=32)
            img.put(C["accent"], to=(0, 0, 32, 32))
            img.put("white", to=(14, 6, 18, 26))
            img.put("white", to=(8, 12, 24, 16))
            img.put("white", to=(6, 24, 26, 27))
            self.iconphoto(True, img)
            self._icon_img = img
        except tk.TclError:
            pass

    def _card(self, parent):
        outer = tk.Frame(parent, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        inner = tk.Frame(outer, bg=C["card"])
        inner.pack(fill="both", expand=True, padx=20, pady=16)
        return outer, inner

    def _icon(self, parent, kind):
        cv = tk.Canvas(parent, width=56, height=56, bg=C["card"], highlightthickness=0)
        cv.create_oval(2, 2, 54, 54, fill=C["soft"], outline="")
        a = C["accent"]
        if kind == "send":
            cv.create_line(28, 38, 28, 16, fill=a, width=4, capstyle="round")
            cv.create_line(19, 25, 28, 16, 37, 25, fill=a, width=4, capstyle="round", joinstyle="round")
        else:
            cv.create_line(28, 14, 28, 34, fill=a, width=4, capstyle="round")
            cv.create_line(19, 26, 28, 35, 37, 26, fill=a, width=4, capstyle="round", joinstyle="round")
        cv.create_line(18, 43, 38, 43, fill=a, width=4, capstyle="round")
        return cv

    def _header(self, parent, title):
        row = tk.Frame(parent, bg=C["bg"])
        row.pack(fill="x", pady=(0, 14))
        ttk.Button(row, text="← Назад", style="Link.TButton", command=self._back).pack(anchor="w")
        ttk.Label(row, text=title, style="Title.TLabel").pack(anchor="w")

    # ---------- головний екран
    def _home(self):
        f = tk.Frame(self.container, bg=C["bg"])
        ttk.Label(f, text=APP_NAME, style="Title.TLabel").pack(anchor="w", pady=(0, 20))
        row = tk.Frame(f, bg=C["bg"])
        row.pack(fill="x")
        row.columnconfigure((0, 1), weight=1, uniform="c")
        for col, (kind, title) in enumerate([("send", "Надіслати"), ("recv", "Отримати")]):
            outer, inner = self._card(row)
            outer.grid(row=0, column=col, sticky="nsew", padx=(0, 9) if col == 0 else (9, 0))
            icon = self._icon(inner, kind)
            icon.pack(pady=(26, 12))
            lbl = ttk.Label(inner, text=title, style="H.TLabel")
            lbl.pack(pady=(0, 22))
            go = lambda e, k=kind: self.show(k)
            on = lambda e, o=outer: o.config(highlightbackground=C["accent"])
            off = lambda e, o=outer: o.config(highlightbackground=C["border"])
            for w in (outer, inner, icon, lbl):
                w.bind("<Button-1>", go)
                w.config(cursor="hand2")
            outer.bind("<Enter>", on)
            outer.bind("<Leave>", off)
        return f

    # ---------- екран «Надіслати»
    def _send_screen(self):
        f = tk.Frame(self.container, bg=C["bg"])
        self._header(f, "Надіслати дані")

        outer, c = self._card(f)
        outer.pack(fill="x")
        ttk.Label(c, text="Що переносити", style="H.TLabel").pack(anchor="w")
        grid = tk.Frame(c, bg=C["card"])
        grid.pack(fill="x", pady=(8, 2))
        self.std_vars = {}
        for i, (key, label, _g, _fb) in enumerate(STANDARD):
            v = tk.BooleanVar(value=key in ("Desktop", "Documents", "Pictures"))
            ttk.Checkbutton(grid, text=label, variable=v, style="Card.TCheckbutton").grid(
                row=i // 3, column=i % 3, sticky="w", padx=(0, 34), pady=3)
            self.std_vars[key] = v
        self.programs_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(c, text="Список встановлених програм", variable=self.programs_var,
                        style="Card.TCheckbutton").pack(anchor="w", pady=(2, 10))
        ttk.Label(c, text="Інші папки й файли", style="Bold.TLabel").pack(anchor="w")
        lrow = tk.Frame(c, bg=C["card"])
        lrow.pack(fill="x", pady=(6, 0))
        self.extra_list = tk.Listbox(lrow, height=4, selectmode="extended", relief="flat", highlightthickness=1,
                                     highlightbackground=C["border"], highlightcolor=C["accent"],
                                     selectbackground=C["soft"], selectforeground=C["text"],
                                     activestyle="none", font=(FONT, 10), fg=C["text"])
        self.extra_list.pack(side="left", fill="x", expand=True)
        btns = tk.Frame(lrow, bg=C["card"])
        btns.pack(side="left", padx=(10, 0), anchor="n")
        ttk.Button(btns, text="Папка…", command=self._add_folder).pack(fill="x")
        ttk.Button(btns, text="Файли…", command=self._add_files).pack(fill="x", pady=(6, 0))
        ttk.Button(btns, text="Прибрати", command=self._remove_folder).pack(fill="x", pady=(6, 0))

        outer2, c2 = self._card(f)
        outer2.pack(fill="x", pady=(12, 0))
        ttk.Label(c2, text="Куди надіслати", style="H.TLabel").pack(anchor="w")
        r = tk.Frame(c2, bg=C["card"])
        r.pack(fill="x", pady=(8, 0))
        r.columnconfigure(0, weight=1)
        ttk.Label(r, text="Комп'ютер або IP", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(r, text="Код", style="Muted.TLabel").grid(row=0, column=2, sticky="w", padx=(14, 0))
        self.target_var = tk.StringVar()
        self.target_box = ttk.Combobox(r, textvariable=self.target_var, font=(FONT, 10))
        self.target_box.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        self.find_btn = ttk.Button(r, text="Знайти", command=self._discover)
        self.find_btn.grid(row=1, column=1, padx=(8, 0), pady=(3, 0))
        self.code_var = tk.StringVar()
        ttk.Entry(r, textvariable=self.code_var, width=7, font=(FONT, 12, "bold"), justify="center").grid(
            row=1, column=2, padx=(14, 0), pady=(3, 0))

        bottom = tk.Frame(f, bg=C["bg"])
        bottom.pack(fill="x", pady=(16, 0))
        self.send_bar = ttk.Progressbar(bottom, style="Accent.Horizontal.TProgressbar", maximum=100)
        self.send_bar.pack(fill="x")
        self.send_status = ttk.Label(bottom, text="",
                                     style="Status.TLabel", wraplength=700, justify="left")
        self.send_status.pack(anchor="w", pady=(8, 0))
        self.send_btn = ttk.Button(bottom, text="Надіслати", style="Accent.TButton", command=self._start_send)
        self.send_btn.pack(anchor="e", pady=(10, 0))
        return f

    # ---------- екран «Отримати»
    def _recv_screen(self):
        f = tk.Frame(self.container, bg=C["bg"])
        self._header(f, "Отримати дані")

        outer, c = self._card(f)
        outer.pack(fill="x")
        ttk.Label(c, text="Код", style="Muted.TLabel").pack(anchor="w")
        self.code_lbl = ttk.Label(c, text="— — — —", style="Code.TLabel")
        self.code_lbl.pack(anchor="w")
        self.me_lbl = ttk.Label(c, text="", style="Muted.TLabel")
        self.me_lbl.pack(anchor="w")

        outer2, c2 = self._card(f)
        outer2.pack(fill="x", pady=(12, 0))
        ttk.Label(c2, text="Куди зберігати", style="H.TLabel").pack(anchor="w")
        r = tk.Frame(c2, bg=C["card"])
        r.pack(fill="x", pady=(8, 0))
        self.dest_lbl = ttk.Label(r, text=str(self.recv_dest), style="Card.TLabel")
        self.dest_lbl.pack(side="left", fill="x", expand=True)
        ttk.Button(r, text="Змінити…", command=self._choose_dest).pack(side="right")
        self.spread_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(c2, text="Розкласти по стандартних папках цього ПК",
                        variable=self.spread_var, style="Card.TCheckbutton",
                        command=lambda: setattr(self, "recv_spread", self.spread_var.get())).pack(anchor="w", pady=(10, 0))

        outer3, c3 = self._card(f)
        outer3.pack(fill="x", pady=(12, 0))
        self.recv_bar = ttk.Progressbar(c3, style="Accent.Horizontal.TProgressbar", maximum=100)
        self.recv_bar.pack(fill="x")
        self.recv_status = ttk.Label(c3, text="Очікування…", style="Muted.TLabel",
                                     wraplength=680, justify="left")
        self.recv_status.pack(anchor="w", pady=(8, 6))
        self.recv_log = tk.Text(c3, height=4, relief="flat", bg="#f7f9fc", fg=C["muted"], font=(FONT, 9),
                                wrap="word", state="disabled", highlightthickness=0, padx=8, pady=6)
        self.open_btn = ttk.Button(c3, text="Відкрити папку", command=self._open_received)
        return f

    # ---------- навігація
    def show(self, name):
        if self.current:
            self.screens[self.current].pack_forget()
        self.current = name
        self.screens[name].pack(fill="both", expand=True)
        if name == "recv":
            self._start_server()
        elif name == "send" and not self.target_box["values"]:
            self.after(200, self._discover)

    def _back(self):
        if self.current == "send" and self.sending:
            if not messagebox.askyesno(APP_NAME, "Зупинити передачу?"):
                return
            self.send_cancel.set()
        if self.current == "recv":
            if self.server and self.server.busy and not messagebox.askyesno(APP_NAME, "Зупинити отримання?"):
                return
            self._stop_server()
        self.show("home")

    def _on_close(self):
        if self.sending or (self.server and self.server.busy):
            if not messagebox.askyesno(APP_NAME, "Передача ще триває. Закрити програму?"):
                return
        self.send_cancel.set()
        self._stop_server()
        self.destroy()

    # ---------- надсилання
    def _add_extra(self, path, kind):
        path = os.path.normpath(path)
        if any(p == path for p, _k in self.extra_paths):
            return
        self.extra_paths.append((path, kind))
        self.extra_list.insert("end", ("[папка]  " if kind == "dir" else "") + path)

    def _add_folder(self):
        d = filedialog.askdirectory(title="Виберіть папку")
        if d:
            self._add_extra(d, "dir")

    def _add_files(self):
        for f in filedialog.askopenfilenames(title="Виберіть файли"):
            self._add_extra(f, "file")

    def _remove_folder(self):
        for i in reversed(self.extra_list.curselection()):
            self.extra_list.delete(i)
            del self.extra_paths[i]

    def _discover(self):
        self.find_btn.state(["disabled"])
        self.send_status.config(text="Пошук…", foreground=C["muted"])

        def work():
            found = discover()
            self.q.put(("send", "found", {"found": found}))
        threading.Thread(target=work, daemon=True).start()

    def _target_ip(self):
        text = self.target_var.get().strip()
        if text in self.found:
            return self.found[text]
        return text.split("—")[-1].strip()

    def _start_send(self):
        if self.sending:
            self.send_cancel.set()
            self.send_btn.state(["disabled"])
            return
        ip, code = self._target_ip(), self.code_var.get().strip()
        if not ip:
            messagebox.showwarning(APP_NAME, "Виберіть комп'ютер або введіть його IP-адресу.")
            return
        if not (code.isdigit() and len(code) == 4):
            messagebox.showwarning(APP_NAME, "Введіть 4-значний код з екрана іншого ПК.")
            return
        sources = [(label, known_folder(key), key) for key, label, _g, _fb in STANDARD if self.std_vars[key].get()]
        used = {s[0].lower() for s in sources}
        files, file_names = [], set()
        for p, kind in self.extra_paths:
            if kind == "file":
                name = clean_name(Path(p).name)
                stem, suffix = Path(name).stem, Path(name).suffix
                n = 2
                while name.lower() in file_names:
                    name = f"{stem} ({n}){suffix}"
                    n += 1
                file_names.add(name.lower())
                files.append((f"{FILES_LABEL}/{name}", p))
                continue
            label = clean_name(Path(p).name or p)
            base, n = label, 2
            while label.lower() in used or label.lower() == FILES_LABEL.lower():
                label = f"{base} ({n})"
                n += 1
            used.add(label.lower())
            sources.append((label, p, None))
        if not sources and not files and not self.programs_var.get():
            messagebox.showwarning(APP_NAME, "Виберіть хоча б одну папку або файл.")
            return
        self.sending = True
        self.send_cancel = threading.Event()
        self.send_bar["value"] = 0
        self.send_btn.config(text="Скасувати", style="TButton")
        self.find_btn.state(["disabled"])
        threading.Thread(target=self._send_worker,
                         args=(ip, code, sources, files, self.programs_var.get(), self.send_cancel), daemon=True).start()

    def _send_worker(self, ip, code, sources, files, programs, cancel):
        emit = lambda kind, **d: self.q.put(("send", kind, d))
        try:
            emit("status", text="Підготовка…")
            ptxt = installed_programs_text() if programs else None
            items, total = collect_items(sources, ptxt, cancel, files)
            emit("status", text=f"{len(items)} файлів, {human_size(total)}. Підключення…")
            files, skipped, secs, total = send_files(ip, code, items, total, emit, cancel)
            msg = f"Готово: передано {files} файлів ({human_size(total)}) за {human_time(secs)}."
            if skipped:
                msg += f" Пропущено: {skipped}."
            emit("done", text=msg)
        except Cancelled:
            emit("error", text="Передачу скасовано.")
        except TransferError as e:
            emit("error", text=str(e))
        except (ConnectionError, OSError) as e:
            emit("error", text=f"З'єднання перервано: {e}")
        except Exception as e:
            emit("error", text=f"Помилка: {e}")

    def _reset_send(self):
        self.sending = False
        self.send_btn.state(["!disabled"])
        self.send_btn.config(text="Надіслати", style="Accent.TButton")
        self.find_btn.state(["!disabled"])

    # ---------- отримання
    def _start_server(self):
        if self.server:
            return
        emit = lambda kind, **d: self.q.put(("recv", kind, d))
        self.server = ReceiverServer(emit, lambda: self.recv_dest, lambda: self.recv_spread)
        try:
            self.server.start()
        except OSError:
            self.server = None
            self.code_lbl.config(text="— — — —")
            self.recv_status.config(text="Не вдалося відкрити порт. Можливо, програма вже запущена.",
                                    foreground=C["err"])
            return
        self.code_lbl.config(text="  ".join(self.server.code))
        self.me_lbl.config(text=f"{socket.gethostname()}   ·   {local_ip()}")
        self.recv_status.config(text="Очікування…", foreground=C["muted"])

    def _stop_server(self):
        if self.server:
            self.server.close()
            self.server = None

    def _choose_dest(self):
        d = filedialog.askdirectory(title="Куди зберігати отримані файли")
        if d:
            self.recv_dest = Path(d)
            self.dest_lbl.config(text=d)

    def _open_received(self):
        if self.last_recv_folder:
            open_folder(self.last_recv_folder)

    def _log(self, text):
        if not self.recv_log.winfo_ismapped():
            self.recv_log.pack(fill="both", expand=True, before=self.open_btn if self.open_btn.winfo_ismapped() else None)
        self.recv_log.config(state="normal")
        self.recv_log.insert("end", text + "\n")
        self.recv_log.see("end")
        self.recv_log.config(state="disabled")

    # ---------- події з потоків
    def _poll(self):
        try:
            while True:
                screen, kind, d = self.q.get_nowait()
                self._event(screen, kind, d)
        except queue.Empty:
            pass
        self.after(80, self._poll)

    def _progress_text(self, d):
        return (f"{human_size(d['done'])} з {human_size(d['total'])}   ·   {human_size(d['speed'])}/с   ·   "
                f"залишилось ~{human_time(d['eta'])}")

    def _event(self, screen, kind, d):
        if screen == "send":
            if kind == "found":
                self.find_btn.state(["!disabled"])
                self.found = {f"{name} — {ip}": ip for ip, name in d["found"].items()}
                self.target_box["values"] = list(self.found)
                if self.found:
                    if not self.target_var.get():
                        self.target_box.current(0)
                    self.send_status.config(text="", foreground=C["muted"])
                else:
                    self.send_status.config(text="Комп'ютер не знайдено — введіть IP вручну.", foreground=C["muted"])
            elif kind == "status":
                self.send_status.config(text=d["text"], foreground=C["muted"])
            elif kind == "progress":
                self.send_bar["value"] = d["done"] / d["total"] * 100
                self.send_status.config(text=self._progress_text(d), foreground=C["muted"])
            elif kind == "log":
                pass
            elif kind == "done":
                self.send_bar["value"] = 100
                self.send_status.config(text=d["text"], foreground=C["ok"])
                self._reset_send()
            elif kind == "error":
                self.send_status.config(text=d["text"], foreground=C["err"])
                self._reset_send()
        else:
            if kind == "start":
                self.open_btn.pack_forget()
                self.recv_bar["value"] = 0
                self.recv_status.config(text=f"Отримання від {d['sender']}: {d['files']} файлів, "
                                             f"{human_size(d['total'])}…", foreground=C["muted"])
            elif kind == "progress":
                self.recv_bar["value"] = d["done"] / d["total"] * 100
                self.recv_status.config(text=self._progress_text(d), foreground=C["muted"])
            elif kind == "log":
                self._log(d["text"])
            elif kind == "done":
                self.recv_bar["value"] = 100
                msg = f"Готово: отримано {d['files']} файлів ({human_size(d['total'])}) за {human_time(d['seconds'])}."
                if d["dup"]:
                    msg += f" Уже були на цьому ПК: {d['dup']}."
                if d["bad"]:
                    msg += f" Не передано: {d['bad']}."
                self.recv_status.config(text=msg, foreground=C["ok"])
                self.last_recv_folder = d["base"] if Path(d["base"]).exists() else str(self.recv_dest)
                self.open_btn.pack(anchor="e", pady=(10, 0))
            elif kind == "error":
                self.recv_status.config(text=d["text"], foreground=C["err"])


def main():
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    App().mainloop()


if __name__ == "__main__":
    main()
