#!/usr/bin/env python3
"""Data Transfer / Перенесення даних — fast folder transfer between PCs on a local network.

Run: python pc_transfer.py  (on both computers)
New PC: "Receive" shows a code.  Old PC: "Send" → choose folders, the PC and the code.
Group mode: one folder to many PCs at once, forwarded PC-to-PC over the LAN.
"""

import ctypes
import json
import math
import os
import queue
import random
import re
import select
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

APP_VERSION = "1.2.0"
TCP_PORT = 50505
UDP_PORT = 50506
DISCOVER_MSG = b"PCMOVE_DISCOVER_V1"
CHUNK = 1024 * 1024
SKIP_FILES = {"desktop.ini", "thumbs.db"}

C = dict(
    bg="#f3f5f9", card="#ffffff", accent="#2563eb", accent_dark="#1d4ed8", accent_off="#a9c0f3",
    text="#111827", muted="#6b7280", border="#e3e7ee", ok="#15803d", err="#dc2626", soft="#e8efff",
    btn="#eef1f6", btn_hover="#e2e7ef", btn_icon="#374151", field="#ffffff", trough="#e4e9f2", log="#f7f9fc",
)  # поточна палітра; змінюється темою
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

# ---------------------------------------------------------------- мови

STRINGS = {
    # мережева частина
    "programs_title": ("Встановлені програми на {host}", "Installed programs on {host}"),
    "programs_only_windows": ("(список доступний лише у Windows)", "(available on Windows only)"),
    "programs_total": ("Усього: {n}", "Total: {n}"),
    "programs_file": ("Встановлені програми.txt", "Installed programs.txt"),
    "size_units": ("Б КБ МБ ГБ ТБ", "B KB MB GB TB"),
    "sec": ("{n} с", "{n} s"),
    "min": ("{n} хв", "{n} min"),
    "hour": ("{h} год {m} хв", "{h} h {m} min"),
    "other_pc": ("Інший ПК", "Other PC"),
    "err_empty_path": ("Порожній шлях файлу", "Empty file path"),
    "err_bad_path": ("Недозволений шлях файлу", "Invalid file path"),
    "err_conn_lost": ("З'єднання розірвано", "Connection lost"),
    "err_bad_data": ("Некоректні дані", "Invalid data"),
    "err_no_reply": ("Немає відповіді", "No response"),
    "err_rejected": ("Інший ПК відхилив підключення", "The other PC refused the connection"),
    "err_connect_single": ("Не вдалося підключитися. На іншому ПК має бути відкрито «Отримати».",
                           "Could not connect. Open “Receive” on the other PC."),
    "err_connect": ("Не вдалося підключитися", "Could not connect"),
    "err_place": ("Невідоме місце збереження", "Unknown destination"),
    "err_bad_code": ("Невірний код", "Wrong code"),
    "err_busy": ("Цей ПК уже отримує дані від іншого", "This PC is already receiving from another one"),
    "err_no_access": ("Немає доступу до папки: {err}", "No access to the folder: {err}"),
    "err_not_sent_n": ("Не передано файлів: {n}", "Files not transferred: {n}"),
    "err_recv_cancelled": ("Отримання скасовано.", "Receiving cancelled."),
    "err_interrupted": ("Передачу перервано: {err}", "Transfer interrupted: {err}"),
    "st_transfer": ("Передача {n} файлів…", "Sending {n} files…"),
    "st_relaying": ("Пересилання на {n} ПК…", "Forwarding to {n} PCs…"),
    "st_relayed": ("Готово. Переслано на {ok} з {n} ПК.", "Done. Forwarded to {ok} of {n} PCs."),
    "log_skipped": ("Пропущено (зайнятий або немає доступу): {name}", "Skipped (in use or access denied): {name}"),
    "log_changed": ("Не передано (файл змінювався): {name}", "Not transferred (file was changing): {name}"),
    "log_bad_code": ("Спроба підключення з невірним кодом ({name})", "Connection attempt with a wrong code ({name})"),
    "files_folder": ("Окремі файли", "Separate files"),
    "std_Desktop": ("Робочий стіл", "Desktop"),
    "std_Documents": ("Документи", "Documents"),
    "std_Downloads": ("Завантаження", "Downloads"),
    "std_Pictures": ("Зображення", "Pictures"),
    "std_Music": ("Музика", "Music"),
    "std_Videos": ("Відео", "Videos"),
    # інтерфейс
    "app_name": ("Перенесення даних", "Data Transfer"),
    "home_send": ("Надіслати", "Send"),
    "home_recv": ("Отримати", "Receive"),
    "home_group": ("Розіслати групі", "Send to group"),
    "tip_settings": ("Налаштування", "Settings"),
    "tip_back": ("Назад", "Back"),
    "send_title": ("Надіслати дані", "Send data"),
    "what": ("Що переносити", "What to transfer"),
    "programs_list": ("Список встановлених програм", "List of installed programs"),
    "other_items": ("Інші папки й файли", "Other folders and files"),
    "tip_add_folder": ("Додати папку", "Add folder"),
    "tip_add_files": ("Додати файли", "Add files"),
    "tip_remove": ("Прибрати вибране", "Remove selected"),
    "folder_tag": ("[папка]", "[folder]"),
    "where_send": ("Куди надіслати", "Send to"),
    "pc_or_ip": ("Комп'ютер або IP", "Computer or IP"),
    "code": ("Код", "Code"),
    "tip_find": ("Знайти комп'ютери", "Find computers"),
    "btn_send": ("Надіслати", "Send"),
    "btn_cancel": ("Скасувати", "Cancel"),
    "searching": ("Пошук…", "Searching…"),
    "not_found_single": ("Комп'ютер не знайдено — введіть IP вручну.", "No computers found — enter the IP manually."),
    "preparing": ("Підготовка…", "Preparing…"),
    "found_files": ("{n} файлів, {size}. Підключення…", "{n} files, {size}. Connecting…"),
    "sent_done": ("Готово: передано {n} файлів ({size}) за {time}.", "Done: {n} files ({size}) sent in {time}."),
    "skipped_n": (" Пропущено: {n}.", " Skipped: {n}."),
    "send_cancelled": ("Передачу скасовано.", "Transfer cancelled."),
    "conn_broken": ("З'єднання перервано: {err}", "Connection interrupted: {err}"),
    "error": ("Помилка: {err}", "Error: {err}"),
    "warn_pick_pc": ("Виберіть комп'ютер або введіть його IP-адресу.", "Choose a computer or enter its IP address."),
    "warn_code": ("Введіть 4-значний код з екрана іншого ПК.", "Enter the 4-digit code shown on the other PC."),
    "warn_pick_items": ("Виберіть хоча б одну папку або файл.", "Select at least one folder or file."),
    "progress": ("{done} з {total}   ·   {speed}/с   ·   залишилось ~{eta}",
                 "{done} of {total}   ·   {speed}/s   ·   ~{eta} left"),
    "recv_title": ("Отримати дані", "Receive data"),
    "save_to": ("Куди зберігати", "Save to"),
    "tip_change_folder": ("Змінити папку", "Change folder"),
    "spread": ("Розкласти по стандартних папках цього ПК", "Put standard folders into this PC's own folders"),
    "waiting": ("Очікування…", "Waiting…"),
    "port_busy": ("Не вдалося відкрити порт. Можливо, програма вже запущена.",
                  "Could not open the port. The app may already be running."),
    "receiving": ("Отримання від {name}: {n} файлів, {size}…", "Receiving from {name}: {n} files, {size}…"),
    "recv_done": ("Готово: отримано {n} файлів ({size}) за {time}.", "Done: {n} files ({size}) received in {time}."),
    "dup_n": (" Уже були на цьому ПК: {n}.", " Already on this PC: {n}."),
    "bad_n": (" Не передано: {n}.", " Not transferred: {n}."),
    "tip_open_folder": ("Відкрити папку", "Open folder"),
    "recv_default_dir": ("Перенесені дані", "Transferred data"),
    "group_title": ("Розіслати групі", "Send to group"),
    "what_group": ("Що розіслати", "What to send"),
    "where_group": ("Куди на кожному ПК", "Where on each PC"),
    "other_folder": ("Інша папка", "Other folder"),
    "computers": ("Комп'ютери", "Computers"),
    "tip_select_all": ("Позначити всі", "Select all"),
    "tip_clear": ("Очистити список", "Clear list"),
    "tip_add_ip": ("Додати IP або діапазон (192.168.1.21-30)", "Add IP or range (192.168.1.21-30)"),
    "no_pcs": ("Немає комп'ютерів", "No computers"),
    "btn_group_send": ("Розіслати", "Send"),
    "found_n": ("Знайдено: {n}", "Found: {n}"),
    "not_found_group": ("Комп'ютери не знайдено — додайте IP вручну.", "No computers found — add IPs manually."),
    "warn_ip": ("Введіть IP-адресу або діапазон, наприклад 192.168.1.21-30.",
                "Enter an IP address or range, e.g. 192.168.1.21-30."),
    "warn_add_items": ("Додайте папку або файли.", "Add a folder or files."),
    "warn_path": ("Вкажіть повний шлях до папки, наприклад C:\\Урок.", "Enter a full folder path, e.g. C:\\Lesson."),
    "warn_pick_pcs": ("Позначте хоча б один комп'ютер.", "Select at least one computer."),
    "warn_group_code": ("Введіть 4-значний груповий код.", "Enter the 4-digit group code."),
    "row_waiting": ("очікування", "waiting"),
    "row_done": ("готово", "done"),
    "row_error": ("помилка", "error"),
    "row_cancelled": ("скасовано", "cancelled"),
    "no_files": ("Немає файлів для передачі.", "No files to send."),
    "group_sending": ("{n} файлів, {size}. Розсилка…", "{n} files, {size}. Sending…"),
    "group_progress": ("Готово {ok} з {n}", "Done {ok} of {n}"),
    "group_errors": ("   ·   помилок: {n}", "   ·   errors: {n}"),
    "group_done": ("Розіслано на {ok} з {n} ПК за {time}.", "Sent to {ok} of {n} PCs in {time}."),
    "group_cancelled": ("Розсилку скасовано.", "Sending cancelled."),
    "default_lesson_path": ("C:\\Урок", "C:\\Lesson"),
    "settings": ("Налаштування", "Settings"),
    "language": ("Мова", "Language"),
    "theme": ("Тема", "Theme"),
    "theme_light": ("Світла", "Light"),
    "theme_dark": ("Темна", "Dark"),
    "theme_system": ("Як у системі", "System"),
    "recv_folder": ("Папка для отриманих файлів", "Folder for received files"),
    "group_code": ("Груповий код", "Group code"),
    "autostart": ("Запускати прийом разом із Windows", "Start receiving with Windows"),
    "version": ("Версія {v}", "Version {v}"),
    "save": ("Зберегти", "Save"),
    "code_4": ("Код має складатися з 4 цифр.", "The code must be 4 digits."),
    "ask_stop_send": ("Зупинити передачу?", "Stop the transfer?"),
    "ask_stop_group": ("Зупинити розсилку?", "Stop sending?"),
    "ask_stop_recv": ("Зупинити отримання?", "Stop receiving?"),
    "ask_close": ("Передача ще триває. Закрити програму?", "A transfer is in progress. Close the app?"),
    "pick_folder": ("Виберіть папку", "Choose a folder"),
    "pick_files": ("Виберіть файли", "Choose files"),
    "pick_dest": ("Куди зберігати отримані файли", "Where to save received files"),
}
LANGS = ("uk", "en")
LANG = "uk"


def t(key, **kw):
    """Переклад за ключем; невідомий ключ повертається як є (готовий текст)."""
    pair = STRINGS.get(key)
    if pair is None:
        return key
    text = pair[LANGS.index(LANG)] if LANG in LANGS else pair[0]
    return text.format(**kw) if kw else text


def system_language():
    if sys.platform == "win32":
        try:
            return "uk" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x22 else "en"
        except Exception:
            return "uk"
    import locale
    loc = (locale.getlocale()[0] or os.environ.get("LANG", "")).lower()
    return "uk" if loc.startswith("uk") else "en"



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
    lines = [t("programs_title", host=socket.gethostname()), ""]
    if sys.platform != "win32":
        return "\n".join(lines + [t("programs_only_windows")])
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
    lines += ["", t("programs_total", n=len(found))]
    return "\n".join(lines)


def human_size(n):
    n = float(n)
    units = t("size_units").split()
    for unit in units:
        if n < 1024 or unit == units[-1]:
            return f"{n:.0f} {unit}" if unit == units[0] else f"{n:.1f} {unit}"
        n /= 1024


def human_time(s):
    s = int(s)
    if s < 60:
        return t("sec", n=max(s, 1))
    if s < 3600:
        return t("min", n=s // 60)
    return t("hour", h=s // 3600, m=s % 3600 // 60)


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
    return name[:60] or t("other_pc")


def safe_join(base, rel):
    parts = [clean_name(p) for p in str(rel).replace("\\", "/").split("/") if p not in ("", ".", "..")]
    if not parts:
        raise TransferError(t("err_empty_path"))
    target = Path(base).joinpath(*parts)
    if not str(target.resolve()).startswith(str(Path(base).resolve())):
        raise TransferError(t("err_bad_path"))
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
            raise ConnectionError(t("err_conn_lost"))
        buf += chunk
    return bytes(buf)


def recv_msg(sock):
    n = struct.unpack("!I", recv_exact(sock, 4))[0]
    if n > 1_000_000:
        raise TransferError(t("err_bad_data"))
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
        items.append({"rel": t("programs_file"), "data": data, "size": len(data),
                      "mtime": time.time(), "std": None})
        total += len(data)
    return items, total


def _is_link(p):
    try:
        return os.path.islink(p) or (hasattr(os.path, "isjunction") and os.path.isjunction(p))
    except OSError:
        return True


def parse_host(host):
    """'10.0.0.5' або '10.0.0.5:50600' → (ip, port)."""
    host = str(host).strip()
    if host.count(":") == 1:
        ip, port = host.split(":")
        return ip, int(port)
    return host, TCP_PORT


def expand_hosts(text):
    """'10.0.0.5', '10.0.0.11-20', '10.0.0.11-10.0.0.20' (через кому чи пробіл) → список адрес."""
    out = []
    for part in re.split(r"[,;\s]+", text.strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d{1,3}\.\d{1,3}\.\d{1,3}\.)(\d{1,3})-(?:\d{1,3}\.\d{1,3}\.\d{1,3}\.)?(\d{1,3})", part)
        if m:
            a, b = sorted((int(m.group(2)), int(m.group(3))))
            out += [f"{m.group(1)}{i}" for i in range(max(a, 1), min(b, 254) + 1)]
        elif re.fullmatch(r"[\w.\-]+(:\d{1,5})?", part):
            out.append(part)
        else:
            raise ValueError(part)
    return out


def short_err(e):
    text = str(e) or e.__class__.__name__
    return text if len(text) <= 60 else text[:57] + "…"


def recv_msg_waiting(sock, cancel, idle_limit=300):
    """Чекає на наступне повідомлення, не блокуючи скасування."""
    idle = 0.0
    while True:
        if cancel.is_set():
            raise Cancelled
        ready, _, _ = select.select([sock], [], [], 1.0)
        if ready:
            return recv_msg(sock)
        idle += 1
        if idle > idle_limit:
            raise TransferError(t("err_no_reply"))


def _connect(host, hello, fail_text):
    ip, port = parse_host(host)
    try:
        sock = socket.create_connection((ip, port), timeout=6)
    except OSError:
        raise TransferError(fail_text)
    try:
        sock.settimeout(120)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4 * 1024 * 1024)
        send_msg(sock, hello)
        reply = recv_msg(sock)
    except Exception:
        sock.close()
        raise
    if not reply.get("ok"):
        sock.close()
        raise TransferError(t(reply.get("error") or "err_rejected"))
    return sock


def _stream_items(sock, items, total, emit, cancel):
    """Надсилає файли у відкрите з'єднання. → (прийнято файлів, пропущено, Progress)."""
    send_msg(sock, {"files": len(items), "bytes": total})
    emit("status", text=t("st_transfer", n=len(items)))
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
            emit("log", text=t("log_skipped", name=it["rel"]))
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
    prog.add(0)
    send_msg(sock, {"done": True})
    reply = recv_msg(sock)
    return reply.get("files", 0), skipped, prog


def send_files(host, code, items, total, emit, cancel):
    hello = {"app": "pcmove", "v": 1, "code": code, "name": socket.gethostname()}
    sock = _connect(host, hello, t("err_connect_single"))
    with sock:
        files, skipped, prog = _stream_items(sock, items, total, emit, cancel)
        return files, skipped, time.time() - prog.start, total


# ---------------------------------------------------------------- груповий режим
# Учитель надсилає дані першому ПК зі списку разом з рештою адрес (relay).
# Кожен ПК, отримавши файли, ділить свій список навпіл і пересилає двом наступним —
# виходить дерево, і Wi-Fi учителя використовується лише один раз.
# Звіти про стан кожного ПК повертаються тим самим ланцюжком з'єднань до вчителя.

def group_send(host, code, items, total, place, relay, report, cancel):
    hello = {"app": "pcmove", "v": 2, "mode": "group", "code": code,
             "name": socket.gethostname(), "place": place, "relay": relay}
    sock = _connect(host, hello, t("err_connect"))
    with sock:
        def emit(kind, **d):
            if kind == "progress":
                report(host, "progress", pct=min(99, int(d["done"] * 100 / max(d["total"], 1))))
        _stream_items(sock, items, total, emit, cancel)
        while True:
            m = recv_msg_waiting(sock, cancel)
            if m.get("end"):
                return
            r = m.get("report")
            if isinstance(r, dict):
                extra = {k: v for k, v in r.items() if k not in ("host", "state")}
                if "msg" in extra:
                    extra["msg"] = t(extra["msg"])
                report(r.get("host") or host, r.get("state"), **extra)


def deliver(hosts, code, items, total, place, report, cancel):
    """Доставляє файли на hosts через дерево пересилань; збійний ПК обходить."""
    pending = list(hosts)
    while pending:
        if cancel.is_set():
            raise Cancelled
        head, rest = pending[0], pending[1:]
        finished = set()

        def rep(h, state, **kw):
            if state in ("ok", "error"):
                finished.add(h)
            report(h, state, **kw)

        try:
            group_send(head, code, items, total, place, rest, rep, cancel)
            for h in rest:
                if h not in finished:
                    report(h, "error", msg="err_no_reply")
            return
        except Cancelled:
            raise
        except Exception as e:
            if head not in finished:
                rep(head, "error", msg=short_err(e))
            pending = [h for h in rest if h not in finished]


def resolve_place(place):
    if not isinstance(place, dict):
        raise TransferError(t("err_place"))
    if place.get("kind") == "std" and place.get("key") in STD_INFO:
        return known_folder(place["key"])
    if place.get("kind") == "path":
        p = Path(os.path.expandvars(str(place.get("path", "")))).expanduser()
        if p.is_absolute():
            return p
    raise TransferError(t("err_place"))


def _receive_stream(conn, total, emit, cancel, target_for):
    """Приймає файли. target_for(header) → (шлях, пропустити_як_дубль).
    → (count, bad, dup, saved[(rel, шлях, mtime)], Progress)"""
    prog = Progress(emit, total)
    view = memoryview(bytearray(CHUNK))
    count = bad = dup = 0
    saved = []
    tmp = None
    try:
        while True:
            h = recv_msg(conn)
            if h.get("done"):
                break
            size, rel = int(h["size"]), h["path"]
            target, skip_dup = target_for(h)
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".part")
            left = size
            with open(tmp, "wb") as f:
                while left > 0:
                    if cancel.is_set():
                        raise Cancelled
                    n = conn.recv_into(view, min(CHUNK, left))
                    if n == 0:
                        raise ConnectionError(t("err_conn_lost"))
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
                    m = time.time()
                count += 1
                saved.append((rel, target, m))
            else:
                tmp.unlink(missing_ok=True)
                if skip_dup:
                    dup += 1
                else:
                    bad += 1
                    emit("log", text=t("log_changed", name=rel))
            tmp = None
        send_msg(conn, {"ok": True, "files": count})
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return count, bad, dup, saved, prog


def receive_files(conn, code, get_dest, get_spread, emit, cancel):
    conn.settimeout(120)
    hello = recv_msg(conn)
    if hello.get("app") != "pcmove":
        return
    if str(hello.get("code", "")).strip() != code:
        send_msg(conn, {"ok": False, "error": "err_bad_code"})
        emit("log", text=t("log_bad_code", name=clean_name(hello.get("name"))))
        return
    if hello.get("mode") == "group":
        return _receive_group(conn, hello, code, emit, cancel)
    send_msg(conn, {"ok": True})
    sender = clean_name(hello.get("name"))
    info = recv_msg(conn)
    total = int(info.get("bytes", 0))
    base = Path(get_dest()) / sender
    spread = get_spread()
    emit("start", sender=sender, files=int(info.get("files", 0)), total=total)

    def target_for(h):
        rel, std = h["path"], h.get("std")
        if spread and std in STD_INFO and "/" in rel:
            target = safe_join(known_folder(std), rel.split("/", 1)[1])
            if target.exists():
                try:
                    st = target.stat()
                    if st.st_size == int(h["size"]) and abs(st.st_mtime - float(h.get("mtime", 0))) < 2:
                        return target, True
                except OSError:
                    pass
                return unique_path(target), False
            return target, False
        return safe_join(base, rel), False

    count, bad, dup, _saved, prog = _receive_stream(conn, total, emit, cancel, target_for)
    emit("done", sender=sender, files=count, bad=bad, dup=dup,
         seconds=time.time() - prog.start, total=total, base=str(base))


def _receive_group(conn, hello, code, emit, cancel):
    try:
        base = resolve_place(hello.get("place"))
        base.mkdir(parents=True, exist_ok=True)
    except (TransferError, OSError) as e:
        send_msg(conn, {"ok": False, "error": t("err_no_access", err=short_err(e))})
        return
    send_msg(conn, {"ok": True})
    sender = clean_name(hello.get("name"))
    relay = [str(h) for h in (hello.get("relay") or [])][:512]
    info = recv_msg(conn)
    total = int(info.get("bytes", 0))
    emit("start", sender=sender, files=int(info.get("files", 0)), total=total)
    count, bad, dup, saved, prog = _receive_stream(
        conn, total, emit, cancel, lambda h: (safe_join(base, h["path"]), False))

    lock = threading.Lock()

    def up(obj):
        with lock:
            try:
                send_msg(conn, obj)
            except OSError:
                pass

    up({"report": {"host": "", "state": "ok" if not bad else "error",
                   "msg": "" if not bad else t("err_not_sent_n", n=bad), "files": count}})
    emit("done", sender=sender, files=count, bad=bad, dup=dup,
         seconds=time.time() - prog.start, total=total, base=str(base))
    if relay:
        emit("status", text=t("st_relaying", n=len(relay)))
        items = []
        for rel, path, m in saved:
            try:
                items.append({"rel": rel, "path": str(path), "size": path.stat().st_size, "mtime": m, "std": None})
            except OSError:
                pass
        total2 = sum(it["size"] for it in items)
        results = {}

        def report(h, state, **kw):
            if state in ("ok", "error"):
                results[h] = state
            up({"report": dict(kw, host=h, state=state)})

        def branch(group):
            try:
                deliver(group, code, items, total2, hello.get("place"), report, cancel)
            except Exception as e:
                for h in group:
                    if h not in results:
                        report(h, "error", msg=short_err(e))

        half = (len(relay) + 1) // 2
        threads = [threading.Thread(target=branch, args=(g,), daemon=True)
                   for g in (relay[:half], relay[half:]) if g]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        ok = sum(1 for v in results.values() if v == "ok")
        emit("status", text=t("st_relayed", ok=ok, n=len(relay)))
    up({"end": True})


class ReceiverServer:
    def __init__(self, emit, get_dest, get_spread, code=None, port=TCP_PORT):
        self.emit, self.get_dest, self.get_spread = emit, get_dest, get_spread
        self.code = code or f"{random.randint(0, 9999):04d}"
        self.port = port
        self.stop = threading.Event()
        self.busy = False
        self.tcp = self.udp = None

    def start(self):
        self.tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if sys.platform != "win32":
            self.tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.tcp.bind(("", self.port))
        self.tcp.listen(4)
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
                    send_msg(conn, {"ok": False, "error": "err_busy"})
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
            self.emit("error", text=t("err_recv_cancelled"))
        except Exception as e:
            self.emit("error", text=t("err_interrupted", err=short_err(e)))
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


# ---------------------------------------------------------------- налаштування

def settings_path():
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "PcTransfer" / "settings.json"
    return Path.home() / ".config" / "pc-transfer" / "settings.json"


def load_settings():
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data):
    try:
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def valid_code(code):
    return isinstance(code, str) and len(code) == 4 and code.isdigit()


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "PcTransfer"


def autostart_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --receive'
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return f'"{pyw if pyw.exists() else exe}" "{Path(__file__).resolve()}" --receive'


def set_autostart(enabled):
    if sys.platform != "win32":
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, RUN_NAME)
                except FileNotFoundError:
                    pass
    except OSError:
        pass


# ---------------------------------------------------------------- теми

LIGHT = dict(
    bg="#f3f5f9", card="#ffffff", accent="#2563eb", accent_dark="#1d4ed8", accent_off="#a9c0f3",
    text="#111827", muted="#6b7280", border="#e3e7ee", ok="#15803d", err="#dc2626", soft="#e8efff",
    btn="#eef1f6", btn_hover="#e2e7ef", btn_icon="#374151", field="#ffffff", trough="#e4e9f2", log="#f7f9fc",
)
DARK = dict(
    bg="#15171c", card="#1e2128", accent="#4f8cff", accent_dark="#3b76e6", accent_off="#2a3c63",
    text="#e6e8ee", muted="#9aa1ad", border="#2e323b", ok="#4ade80", err="#f87171", soft="#22314f",
    btn="#2a2e37", btn_hover="#363b47", btn_icon="#d1d5db", field="#16181d", trough="#2e323b", log="#191c22",
)


def system_theme():
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
                return "light" if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] else "dark"
        except OSError:
            return "light"
    if sys.platform == "darwin":
        try:
            out = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"],
                                 capture_output=True, text=True, timeout=2).stdout
        except Exception:
            out = ""
        return "dark" if "Dark" in out else "light"
    return "light"


def set_titlebar(win, dark):
    """Темний заголовок вікна у Windows 10/11."""
    if sys.platform != "win32":
        return
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        val = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break
    except Exception:
        pass


# ---------------------------------------------------------------- іконки

_FOLDER = [("poly", [4, 7, 10, 7, 12, 9, 20, 9, 20, 18, 4, 18])]
ICONS = {
    "back": [("line", [14, 6, 8, 12, 14, 18]), ("line", [8, 12, 19, 12])],
    "search": [("oval", [5, 5, 15, 15]), ("line", [14, 14, 19, 19])],
    "plus": [("line", [12, 6, 12, 18]), ("line", [6, 12, 18, 12])],
    "minus": [("line", [7, 12, 17, 12])],
    "folder": _FOLDER,
    "folder_plus": _FOLDER + [("line", [12, 11.5, 12, 16]), ("line", [9.7, 13.7, 14.3, 13.7])],
    "file_plus": [("poly", [7, 4, 14, 4, 18, 8, 18, 20, 7, 20]), ("line", [14, 4, 14, 8, 18, 8]),
                  ("line", [12.5, 11, 12.5, 17]), ("line", [9.5, 14, 15.5, 14])],
    "trash": [("line", [5, 7, 19, 7]), ("line", [10, 7, 10, 5, 14, 5, 14, 7]),
              ("poly", [7, 7, 8, 19, 16, 19, 17, 7])],
    "check_all": [("rect", [5, 5, 19, 19]), ("line", [8.5, 12, 11, 14.5, 15.5, 9.5])],
    "open": _FOLDER + [("line", [12, 16, 12, 11]), ("line", [9.7, 13.2, 12, 11, 14.3, 13.2])],
}


def draw_icon(cv, name, size, color, ox=0, oy=0):
    k = size / 24
    w = max(1.6, 2 * k)
    if name == "gear":
        cx, cy = ox + 12 * k, oy + 12 * k
        for i in range(8):
            a = math.pi / 4 * i
            cv.create_line(cx + 6.5 * k * math.cos(a), cy + 6.5 * k * math.sin(a),
                           cx + 10 * k * math.cos(a), cy + 10 * k * math.sin(a), fill=color, width=w * 1.5)
        cv.create_oval(cx - 6.5 * k, cy - 6.5 * k, cx + 6.5 * k, cy + 6.5 * k, outline=color, width=w)
        cv.create_oval(cx - 2.5 * k, cy - 2.5 * k, cx + 2.5 * k, cy + 2.5 * k, outline=color, width=w)
        return
    for kind, pts in ICONS[name]:
        xy = [ox + v * k if i % 2 == 0 else oy + v * k for i, v in enumerate(pts)]
        if kind == "line":
            cv.create_line(*xy, fill=color, width=w, capstyle="round", joinstyle="round")
        elif kind == "poly":
            cv.create_polygon(*xy, outline=color, fill="", width=w, joinstyle="round")
        elif kind == "oval":
            cv.create_oval(*xy, outline=color, width=w)
        elif kind == "rect":
            cv.create_rectangle(*xy, outline=color, width=w)


def round_rect(cv, x1, y1, x2, y2, r, fill):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    cv.create_polygon(pts, smooth=True, fill=fill, outline="")


class IconButton(tk.Canvas):
    """Кнопка-іконка з підказкою при наведенні."""

    def __init__(self, parent, icon, command, tip="", size=34):
        super().__init__(parent, width=size, height=size, bg=parent.cget("bg"),
                         highlightthickness=0, bd=0, cursor="hand2")
        self.icon, self.command, self.size, self.tip = icon, command, size, tip
        self.disabled = self.hover = False
        self._tip_win = self._tip_job = None
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonRelease-1>", self._click)
        self._draw()

    def _draw(self):
        self.delete("all")
        s = self.size
        round_rect(self, 0, 0, s, s, 9, C["btn_hover"] if self.hover and not self.disabled else C["btn"])
        isz = s * 0.62
        draw_icon(self, self.icon, isz, C["muted"] if self.disabled else C["btn_icon"], (s - isz) / 2, (s - isz) / 2)

    def state(self, flags):
        if "disabled" in flags:
            self.disabled = True
        elif "!disabled" in flags:
            self.disabled = False
        self.config(cursor="arrow" if self.disabled else "hand2")
        self._draw()

    def _enter(self, _e):
        self.hover = True
        self._draw()
        if self.tip:
            self._tip_job = self.after(450, self._show_tip)

    def _leave(self, _e):
        self.hover = False
        self._draw()
        self._hide_tip()

    def _click(self, e):
        self._hide_tip()
        if not self.disabled and 0 <= e.x <= self.size and 0 <= e.y <= self.size:
            self.command()

    def _show_tip(self):
        self._tip_win = tw = tk.Toplevel(self)
        tw.wm_overrideredirect(True)
        tk.Label(tw, text=self.tip, bg=C["text"], fg=C["card"], font=(FONT, 9), padx=8, pady=4).pack()
        tw.update_idletasks()
        x = self.winfo_rootx() + self.size // 2 - tw.winfo_width() // 2
        tw.wm_geometry(f"+{max(x, 0)}+{self.winfo_rooty() + self.size + 6}")

    def _hide_tip(self):
        if self._tip_job:
            self.after_cancel(self._tip_job)
            self._tip_job = None
        if self._tip_win:
            self._tip_win.destroy()
            self._tip_win = None


# ---------------------------------------------------------------- список комп'ютерів

class HostList(tk.Frame):
    """Прокручуваний список ПК: галочка, назва, адреса, стан."""

    def __init__(self, parent, height=150):
        super().__init__(parent, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        self.canvas = tk.Canvas(self, bg=C["card"], highlightthickness=0, height=height)
        self.sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=C["card"])
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.sb.pack(side="right", fill="y")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.win, width=e.width))
        self.bind("<Enter>", lambda e: self.bind_all("<MouseWheel>", self._wheel))
        self.bind("<Leave>", lambda e: self.unbind_all("<MouseWheel>"))
        self.rows = {}
        self.empty = ttk.Label(self.inner, text=t("no_pcs"), style="Muted.TLabel")
        self.empty.pack(anchor="w", padx=10, pady=8)

    def _wheel(self, e):
        self.canvas.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")

    def add(self, host, name="", checked=True):
        if host in self.rows:
            if name:
                self.rows[host]["name"].config(text=name)
            return
        self.empty.pack_forget()
        row = tk.Frame(self.inner, bg=C["card"])
        row.pack(fill="x", padx=8, pady=1)
        var = tk.BooleanVar(value=checked)
        ttk.Checkbutton(row, variable=var, style="Card.TCheckbutton").pack(side="left")
        name_lbl = ttk.Label(row, text=name or "—", style="Card.TLabel", width=20)
        name_lbl.pack(side="left")
        ttk.Label(row, text=host, style="Muted.TLabel", width=17).pack(side="left")
        status = ttk.Label(row, text="", style="Muted.TLabel")
        status.pack(side="left", padx=(6, 0))
        self.rows[host] = {"frame": row, "var": var, "name": name_lbl, "status": status}

    def set_status(self, host, text, color=None):
        if host in self.rows:
            self.rows[host]["status"].config(text=text, foreground=color or C["muted"])

    def checked(self):
        return [h for h, r in self.rows.items() if r["var"].get()]

    def toggle_all(self):
        state = not all(r["var"].get() for r in self.rows.values())
        for r in self.rows.values():
            r["var"].set(state)

    def clear(self):
        for r in self.rows.values():
            r["frame"].destroy()
        self.rows.clear()
        self.empty.pack(anchor="w", padx=10, pady=8)

    def items(self):
        return [{"host": h, "name": r["name"].cget("text").replace("—", ""), "checked": r["var"].get()}
                for h, r in self.rows.items()]


# ---------------------------------------------------------------- інтерфейс

class App(tk.Tk):
    def __init__(self, start="home", minimized=False):
        super().__init__()
        global LANG
        self.settings = load_settings()
        LANG = self.settings.get("lang") if self.settings.get("lang") in LANGS else system_language()
        self._pick_font()
        self.geometry("820x720")
        self.minsize(740, 660)
        self.q = queue.Queue()
        self.server = None
        self.sending = self.group_sending = False
        self.send_cancel = threading.Event()
        self.group_cancel = threading.Event()
        self.found = {}
        self.lists = {}
        self.recv_spread = False
        self.last_recv_folder = None
        self.recv_dest = Path(self.settings.get("recv_dest") or Path.home() / t("recv_default_dir"))
        self._set_icon()
        self.container = None
        self.current = None
        self._build(start)
        if minimized:
            self.iconify()
        self.after(80, self._poll)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------- побудова й оформлення
    def _dark(self):
        theme = self.settings.get("theme", "system")
        return (system_theme() if theme not in ("light", "dark") else theme) == "dark"

    def _build(self, screen):
        self._stop_server()
        C.update(DARK if self._dark() else LIGHT)
        self.title(t("app_name"))
        self.configure(bg=C["bg"])
        self._styles()
        if self.container:
            self.container.destroy()
        self.lists = {}
        self.container = tk.Frame(self, bg=C["bg"])
        self.container.pack(fill="both", expand=True, padx=26, pady=20)
        self.screens = {"home": self._home(), "send": self._send_screen(), "recv": self._recv_screen(),
                        "group": self._group_screen()}
        self.current = None
        self.show(screen)
        set_titlebar(self, self._dark())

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
        st.configure("TLabel", background=C["bg"], foreground=C["text"])
        st.configure("Title.TLabel", font=(FONT, 20, "bold"))
        st.configure("Card.TLabel", background=C["card"])
        st.configure("Bold.TLabel", background=C["card"], font=(FONT, 10, "bold"))
        st.configure("H.TLabel", background=C["card"], font=(FONT, 12, "bold"))
        st.configure("Muted.TLabel", background=C["card"], foreground=C["muted"])
        st.configure("Code.TLabel", background=C["card"], foreground=C["accent"], font=(FONT, 38, "bold"))
        st.configure("Status.TLabel", foreground=C["muted"])
        st.configure("Accent.TButton", background=C["accent"], foreground="white", borderwidth=0,
                     focusthickness=0, padding=(22, 9), font=(FONT, 10, "bold"))
        st.map("Accent.TButton", background=[("disabled", C["accent_off"]), ("active", C["accent_dark"])],
               foreground=[("disabled", "white")])
        st.configure("TButton", background=C["btn"], foreground=C["text"], borderwidth=0, focusthickness=0,
                     padding=(14, 7))
        st.map("TButton", background=[("active", C["btn_hover"])])
        for kind in ("TCheckbutton", "TRadiobutton"):
            st.configure(f"Card.{kind}", background=C["card"], foreground=C["text"], focusthickness=0)
            st.map(f"Card.{kind}", background=[("active", C["card"])],
                   indicatorbackground=[("selected", C["accent"]), ("!selected", C["field"])],
                   indicatorforeground=[("selected", "white")])
        st.configure("Accent.Horizontal.TProgressbar", troughcolor=C["trough"], background=C["accent"],
                     bordercolor=C["trough"], lightcolor=C["accent"], darkcolor=C["accent"], thickness=10)
        st.configure("TEntry", padding=6, fieldbackground=C["field"], foreground=C["text"],
                     insertcolor=C["text"], bordercolor=C["border"], lightcolor=C["field"], darkcolor=C["field"])
        st.configure("TCombobox", padding=5, fieldbackground=C["field"], foreground=C["text"],
                     background=C["btn"], arrowcolor=C["text"], bordercolor=C["border"],
                     lightcolor=C["field"], darkcolor=C["field"], insertcolor=C["text"])
        st.map("TCombobox", fieldbackground=[("readonly", C["field"])], foreground=[("readonly", C["text"])])
        st.configure("Vertical.TScrollbar", background=C["btn"], troughcolor=C["card"], bordercolor=C["card"],
                     arrowcolor=C["muted"], lightcolor=C["btn"], darkcolor=C["btn"])
        self.option_add("*TCombobox*Listbox.background", C["card"])
        self.option_add("*TCombobox*Listbox.foreground", C["text"])
        self.option_add("*TCombobox*Listbox.selectBackground", C["soft"])
        self.option_add("*TCombobox*Listbox.selectForeground", C["text"])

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
            img.put("#2563eb", to=(0, 0, 32, 32))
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

    def _big_icon(self, parent, kind):
        cv = tk.Canvas(parent, width=56, height=56, bg=C["card"], highlightthickness=0)
        cv.create_oval(2, 2, 54, 54, fill=C["soft"], outline="")
        a = C["accent"]
        if kind == "group":
            for x in (15, 28, 41):
                cv.create_line(28, 19, x, 37, fill=a, width=3, capstyle="round")
                cv.create_oval(x - 5, 35, x + 5, 45, fill=a, outline="")
            cv.create_oval(21, 10, 35, 24, fill=a, outline="")
            return cv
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
        IconButton(row, "back", self._back, tip=t("tip_back")).pack(side="left")
        ttk.Label(row, text=title, style="Title.TLabel").pack(side="left", padx=(12, 0))

    # ---------- головний екран
    def _home(self):
        f = tk.Frame(self.container, bg=C["bg"])
        top = tk.Frame(f, bg=C["bg"])
        top.pack(fill="x", pady=(0, 20))
        ttk.Label(top, text=t("app_name"), style="Title.TLabel").pack(side="left")
        IconButton(top, "gear", self._settings_dialog, tip=t("tip_settings"), size=38).pack(side="right")
        row = tk.Frame(f, bg=C["bg"])
        row.pack(fill="x")
        row.columnconfigure((0, 1, 2), weight=1, uniform="c")
        cards = [("send", t("home_send")), ("recv", t("home_recv")), ("group", t("home_group"))]
        for col, (kind, title) in enumerate(cards):
            outer, inner = self._card(row)
            outer.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 6, 0 if col == 2 else 6))
            icon = self._big_icon(inner, kind)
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

    # ---------- список папок і файлів
    def _files_box(self, parent, which, height):
        lrow = tk.Frame(parent, bg=C["card"])
        lrow.pack(fill="x", pady=(6, 0))
        box = tk.Listbox(lrow, height=height, selectmode="extended", relief="flat", highlightthickness=1,
                         highlightbackground=C["border"], highlightcolor=C["accent"], bg=C["field"],
                         selectbackground=C["soft"], selectforeground=C["text"],
                         activestyle="none", font=(FONT, 10), fg=C["text"])
        box.pack(side="left", fill="both", expand=True)
        btns = tk.Frame(lrow, bg=C["card"])
        btns.pack(side="left", padx=(10, 0), anchor="n")
        for icon, cmd, tip in (("folder_plus", lambda: self._add_folder(which), t("tip_add_folder")),
                               ("file_plus", lambda: self._add_files(which), t("tip_add_files")),
                               ("minus", lambda: self._remove_selected(which), t("tip_remove"))):
            IconButton(btns, icon, cmd, tip=tip).pack(pady=(0, 6))
        self.lists[which] = (box, [])
        return box

    def _add_extra(self, path, kind, which="send"):
        box, paths = self.lists[which]
        path = os.path.normpath(path)
        if any(p == path for p, _k in paths):
            return
        paths.append((path, kind))
        box.insert("end", (t("folder_tag") + "  " if kind == "dir" else "") + path)

    def _add_folder(self, which="send"):
        d = filedialog.askdirectory(title=t("pick_folder"))
        if d:
            self._add_extra(d, "dir", which)

    def _add_files(self, which="send"):
        for f in filedialog.askopenfilenames(title=t("pick_files")):
            self._add_extra(f, "file", which)

    def _remove_selected(self, which="send"):
        box, paths = self.lists[which]
        for i in reversed(box.curselection()):
            box.delete(i)
            del paths[i]

    def _split_sources(self, which, files_prefix, used=()):
        """Папки → sources для collect_items, файли → [(відносний шлях, шлях)]."""
        _box, paths = self.lists[which]
        used = {u.lower() for u in used}
        files_label = t("files_folder").lower()
        sources, files, file_names = [], [], set()
        for p, kind in paths:
            if kind == "file":
                name = clean_name(Path(p).name)
                stem, suffix = Path(name).stem, Path(name).suffix
                n = 2
                while name.lower() in file_names:
                    name = f"{stem} ({n}){suffix}"
                    n += 1
                file_names.add(name.lower())
                files.append((files_prefix + name, p))
                continue
            label = clean_name(Path(p).name or p)
            base, n = label, 2
            while label.lower() in used or (files_prefix and label.lower() == files_label):
                label = f"{base} ({n})"
                n += 1
            used.add(label.lower())
            sources.append((label, p, None))
        return sources, files

    # ---------- екран «Надіслати»
    def _send_screen(self):
        f = tk.Frame(self.container, bg=C["bg"])
        self._header(f, t("send_title"))

        outer, c = self._card(f)
        outer.pack(fill="x")
        ttk.Label(c, text=t("what"), style="H.TLabel").pack(anchor="w")
        grid = tk.Frame(c, bg=C["card"])
        grid.pack(fill="x", pady=(8, 2))
        self.std_vars = {}
        for i, (key, _label, _g, _fb) in enumerate(STANDARD):
            v = tk.BooleanVar(value=key in ("Desktop", "Documents", "Pictures"))
            ttk.Checkbutton(grid, text=t("std_" + key), variable=v, style="Card.TCheckbutton").grid(
                row=i // 3, column=i % 3, sticky="w", padx=(0, 34), pady=3)
            self.std_vars[key] = v
        self.programs_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(c, text=t("programs_list"), variable=self.programs_var,
                        style="Card.TCheckbutton").pack(anchor="w", pady=(2, 10))
        ttk.Label(c, text=t("other_items"), style="Bold.TLabel").pack(anchor="w")
        self._files_box(c, "send", height=4)

        outer2, c2 = self._card(f)
        outer2.pack(fill="x", pady=(12, 0))
        ttk.Label(c2, text=t("where_send"), style="H.TLabel").pack(anchor="w")
        r = tk.Frame(c2, bg=C["card"])
        r.pack(fill="x", pady=(8, 0))
        r.columnconfigure(0, weight=1)
        ttk.Label(r, text=t("pc_or_ip"), style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(r, text=t("code"), style="Muted.TLabel").grid(row=0, column=2, sticky="w", padx=(14, 0))
        self.target_var = tk.StringVar()
        self.target_box = ttk.Combobox(r, textvariable=self.target_var, font=(FONT, 10))
        self.target_box.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        self.find_btn = IconButton(r, "search", self._discover, tip=t("tip_find"))
        self.find_btn.grid(row=1, column=1, padx=(8, 0), pady=(3, 0))
        self.code_var = tk.StringVar()
        ttk.Entry(r, textvariable=self.code_var, width=7, font=(FONT, 12, "bold"), justify="center").grid(
            row=1, column=2, padx=(14, 0), pady=(3, 0))

        bottom = tk.Frame(f, bg=C["bg"])
        bottom.pack(fill="x", pady=(16, 0))
        self.send_bar = ttk.Progressbar(bottom, style="Accent.Horizontal.TProgressbar", maximum=100)
        self.send_bar.pack(fill="x")
        self.send_status = ttk.Label(bottom, text="", style="Status.TLabel", wraplength=700, justify="left")
        self.send_status.pack(anchor="w", pady=(8, 0))
        self.send_btn = ttk.Button(bottom, text=t("btn_send"), style="Accent.TButton", command=self._start_send)
        self.send_btn.pack(anchor="e", pady=(10, 0))
        return f

    # ---------- екран «Отримати»
    def _recv_screen(self):
        f = tk.Frame(self.container, bg=C["bg"])
        self._header(f, t("recv_title"))

        outer, c = self._card(f)
        outer.pack(fill="x")
        ttk.Label(c, text=t("code"), style="Muted.TLabel").pack(anchor="w")
        self.code_lbl = ttk.Label(c, text="— — — —", style="Code.TLabel")
        self.code_lbl.pack(anchor="w")
        self.me_lbl = ttk.Label(c, text="", style="Muted.TLabel")
        self.me_lbl.pack(anchor="w")

        outer2, c2 = self._card(f)
        outer2.pack(fill="x", pady=(12, 0))
        ttk.Label(c2, text=t("save_to"), style="H.TLabel").pack(anchor="w")
        r = tk.Frame(c2, bg=C["card"])
        r.pack(fill="x", pady=(8, 0))
        self.dest_lbl = ttk.Label(r, text=str(self.recv_dest), style="Card.TLabel")
        self.dest_lbl.pack(side="left", fill="x", expand=True)
        IconButton(r, "folder", self._choose_dest, tip=t("tip_change_folder")).pack(side="right")
        self.spread_var = tk.BooleanVar(value=self.recv_spread)
        ttk.Checkbutton(c2, text=t("spread"), variable=self.spread_var, style="Card.TCheckbutton",
                        command=lambda: setattr(self, "recv_spread", self.spread_var.get())).pack(anchor="w", pady=(10, 0))

        outer3, c3 = self._card(f)
        outer3.pack(fill="x", pady=(12, 0))
        self.recv_bar = ttk.Progressbar(c3, style="Accent.Horizontal.TProgressbar", maximum=100)
        self.recv_bar.pack(fill="x")
        srow = tk.Frame(c3, bg=C["card"])
        srow.pack(fill="x", pady=(8, 6))
        self.open_btn = IconButton(srow, "open", self._open_received, tip=t("tip_open_folder"))
        self.recv_status = ttk.Label(srow, text=t("waiting"), style="Muted.TLabel", wraplength=620, justify="left")
        self.recv_status.pack(side="left", fill="x", expand=True)
        self.recv_log = tk.Text(c3, height=4, relief="flat", bg=C["log"], fg=C["muted"], font=(FONT, 9),
                                wrap="word", state="disabled", highlightthickness=0, padx=8, pady=6)
        return f

    # ---------- екран «Розіслати групі»
    def _group_screen(self):
        f = tk.Frame(self.container, bg=C["bg"])
        self._header(f, t("group_title"))

        outer, c = self._card(f)
        outer.pack(fill="x")
        ttk.Label(c, text=t("what_group"), style="H.TLabel").pack(anchor="w")
        self._files_box(c, "group", height=3)

        outer2, c2 = self._card(f)
        outer2.pack(fill="x", pady=(10, 0))
        ttk.Label(c2, text=t("where_group"), style="H.TLabel").pack(anchor="w")
        r = tk.Frame(c2, bg=C["card"])
        r.pack(fill="x", pady=(8, 0))
        place = self.settings.get("group_place") or {}
        self.place_var = tk.StringVar(value=place.get("key") if place.get("kind") == "std" else
                                      ("path" if place.get("kind") == "path" else "Desktop"))
        self.place_path = tk.StringVar(value=place.get("path", t("default_lesson_path")))
        for text, value in ((t("std_Desktop"), "Desktop"), (t("std_Documents"), "Documents"),
                            (t("other_folder"), "path")):
            ttk.Radiobutton(r, text=text, value=value, variable=self.place_var,
                            style="Card.TRadiobutton").pack(side="left", padx=(0, 18))
        self.place_entry = ttk.Entry(r, textvariable=self.place_path, width=22)
        self.place_entry.pack(side="left", fill="x", expand=True)
        self.place_entry.bind("<FocusIn>", lambda e: self.place_var.set("path"))

        outer3, c3 = self._card(f)
        outer3.pack(fill="both", expand=True, pady=(10, 0))
        head = tk.Frame(c3, bg=C["card"])
        head.pack(fill="x")
        ttk.Label(head, text=t("computers"), style="H.TLabel").pack(side="left")
        code = self.settings.get("group_code")
        self.g_code = tk.StringVar(value=code if valid_code(code) else "")
        ttk.Entry(head, textvariable=self.g_code, width=6, font=(FONT, 11, "bold"),
                  justify="center").pack(side="right")
        ttk.Label(head, text=t("code"), style="Muted.TLabel").pack(side="right", padx=(0, 8))
        tools = tk.Frame(c3, bg=C["card"])
        tools.pack(fill="x", pady=(8, 0))
        self.g_find = IconButton(tools, "search", self._group_discover, tip=t("tip_find"))
        self.g_find.pack(side="left")
        IconButton(tools, "check_all", lambda: self.hosts.toggle_all(), tip=t("tip_select_all")).pack(side="left", padx=(6, 0))
        IconButton(tools, "trash", lambda: self.hosts.clear(), tip=t("tip_clear")).pack(side="left", padx=(6, 0))
        self.g_add = tk.StringVar()
        add_entry = ttk.Entry(tools, textvariable=self.g_add, width=20)
        add_entry.pack(side="left", padx=(14, 0), fill="x", expand=True)
        add_entry.bind("<Return>", lambda e: self._add_hosts())
        IconButton(tools, "plus", self._add_hosts, tip=t("tip_add_ip")).pack(side="left", padx=(6, 0))
        self.hosts = HostList(c3, height=120)
        self.hosts.pack(fill="both", expand=True, pady=(8, 0))
        for h in self.settings.get("group_hosts", []):
            if isinstance(h, dict) and h.get("host"):
                self.hosts.add(h["host"], h.get("name", ""), h.get("checked", True))

        bottom = tk.Frame(f, bg=C["bg"])
        bottom.pack(fill="x", pady=(10, 0))
        self.g_btn = ttk.Button(bottom, text=t("btn_group_send"), style="Accent.TButton", command=self._start_group)
        self.g_btn.pack(side="right")
        self.g_status = ttk.Label(bottom, text="", style="Status.TLabel", wraplength=560, justify="left")
        self.g_status.pack(side="left", fill="x", expand=True)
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
        elif name == "group" and not self.hosts.rows:
            self.after(200, self._group_discover)

    def _back(self):
        if self.current == "send" and self.sending:
            if not messagebox.askyesno(t("app_name"), t("ask_stop_send")):
                return
            self.send_cancel.set()
        if self.current == "group" and self.group_sending:
            if not messagebox.askyesno(t("app_name"), t("ask_stop_group")):
                return
            self.group_cancel.set()
        if self.current == "recv":
            if self.server and self.server.busy and not messagebox.askyesno(t("app_name"), t("ask_stop_recv")):
                return
            self._stop_server()
        self.show("home")

    def _on_close(self):
        if self.sending or self.group_sending or (self.server and self.server.busy):
            if not messagebox.askyesno(t("app_name"), t("ask_close")):
                return
        self.send_cancel.set()
        self.group_cancel.set()
        self._stop_server()
        self.destroy()

    # ---------- надсилання
    def _discover(self):
        self.find_btn.state(["disabled"])
        self.send_status.config(text=t("searching"), foreground=C["muted"])

        def work():
            self.q.put(("send", "found", {"found": discover()}))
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
            messagebox.showwarning(t("app_name"), t("warn_pick_pc"))
            return
        if not valid_code(code):
            messagebox.showwarning(t("app_name"), t("warn_code"))
            return
        sources = [(t("std_" + key), known_folder(key), key) for key, *_ in STANDARD if self.std_vars[key].get()]
        extra, files = self._split_sources("send", t("files_folder") + "/", [s[0] for s in sources])
        sources += extra
        if not sources and not files and not self.programs_var.get():
            messagebox.showwarning(t("app_name"), t("warn_pick_items"))
            return
        self.sending = True
        self.send_cancel = threading.Event()
        self.send_bar["value"] = 0
        self.send_btn.config(text=t("btn_cancel"), style="TButton")
        self.find_btn.state(["disabled"])
        threading.Thread(target=self._send_worker,
                         args=(ip, code, sources, files, self.programs_var.get(), self.send_cancel), daemon=True).start()

    def _send_worker(self, ip, code, sources, files, programs, cancel):
        emit = lambda kind, **d: self.q.put(("send", kind, d))
        try:
            emit("status", text=t("preparing"))
            ptxt = installed_programs_text() if programs else None
            items, total = collect_items(sources, ptxt, cancel, files)
            emit("status", text=t("found_files", n=len(items), size=human_size(total)))
            files, skipped, secs, total = send_files(ip, code, items, total, emit, cancel)
            msg = t("sent_done", n=files, size=human_size(total), time=human_time(secs))
            if skipped:
                msg += t("skipped_n", n=skipped)
            emit("done", text=msg)
        except Cancelled:
            emit("error", text=t("send_cancelled"))
        except TransferError as e:
            emit("error", text=str(e))
        except (ConnectionError, OSError) as e:
            emit("error", text=t("conn_broken", err=short_err(e)))
        except Exception as e:
            emit("error", text=t("error", err=short_err(e)))

    def _reset_send(self):
        self.sending = False
        self.send_btn.state(["!disabled"])
        self.send_btn.config(text=t("btn_send"), style="Accent.TButton")
        self.find_btn.state(["!disabled"])

    # ---------- групова розсилка
    def _group_discover(self):
        self.g_find.state(["disabled"])
        self.g_status.config(text=t("searching"), foreground=C["muted"])

        def work():
            self.q.put(("group", "found", {"found": discover()}))
        threading.Thread(target=work, daemon=True).start()

    def _add_hosts(self):
        try:
            hosts = expand_hosts(self.g_add.get())
        except ValueError:
            messagebox.showwarning(t("app_name"), t("warn_ip"))
            return
        for h in hosts:
            self.hosts.add(h)
        self.g_add.set("")

    def _place(self):
        if self.place_var.get() == "path":
            path = self.place_path.get().strip()
            if not re.match(r"^([A-Za-z]:[\\/]|\\\\|/|%|~)", path):
                return None
            return {"kind": "path", "path": path}
        return {"kind": "std", "key": self.place_var.get()}

    def _start_group(self):
        if self.group_sending:
            self.group_cancel.set()
            self.g_btn.state(["disabled"])
            return
        hosts, code = self.hosts.checked(), self.g_code.get().strip()
        sources, files = self._split_sources("group", "")
        if not sources and not files:
            messagebox.showwarning(t("app_name"), t("warn_add_items"))
            return
        place = self._place()
        if not place:
            messagebox.showwarning(t("app_name"), t("warn_path"))
            return
        if not hosts:
            messagebox.showwarning(t("app_name"), t("warn_pick_pcs"))
            return
        if not valid_code(code):
            messagebox.showwarning(t("app_name"), t("warn_group_code"))
            return
        self.settings.update(group_code=code, group_place=place, group_hosts=self.hosts.items())
        save_settings(self.settings)
        for h in self.hosts.rows:
            self.hosts.set_status(h, t("row_waiting") if h in hosts else "")
        self.group_sending = True
        self.group_cancel = threading.Event()
        self.group_targets = hosts
        self.group_results = {}
        self.g_btn.config(text=t("btn_cancel"), style="TButton")
        self.g_find.state(["disabled"])
        threading.Thread(target=self._group_worker,
                         args=(hosts, code, sources, files, place, self.group_cancel), daemon=True).start()

    def _group_worker(self, hosts, code, sources, files, place, cancel):
        emit = lambda kind, **d: self.q.put(("group", kind, d))
        try:
            emit("status", text=t("preparing"))
            items, total = collect_items(sources, None, cancel, files)
            if not items:
                emit("finish", text=t("no_files"), ok=False)
                return
            emit("status", text=t("group_sending", n=len(items), size=human_size(total)))
            start = time.time()
            deliver(hosts, code, items, total, place,
                    lambda h, state, **kw: emit("row", host=h, state=state, **kw), cancel)
            emit("finish", seconds=time.time() - start, ok=True)
        except Cancelled:
            emit("finish", text=t("group_cancelled"), ok=False)
        except Exception as e:
            emit("finish", text=t("error", err=short_err(e)), ok=False)

    def _group_event(self, kind, d):
        if kind == "found":
            self.g_find.state(["!disabled"])
            me = local_ip()
            found = {ip: name for ip, name in d["found"].items() if ip != me}
            key = lambda x: tuple(int(p) for p in x[0].split(".") if p.isdigit())
            for ip, name in sorted(found.items(), key=key):
                self.hosts.add(ip, name)
            self.g_status.config(text=t("found_n", n=len(found)) if found else t("not_found_group"),
                                 foreground=C["muted"])
        elif kind == "status":
            self.g_status.config(text=d["text"], foreground=C["muted"])
        elif kind == "row":
            h, state = d["host"], d["state"]
            if state == "progress":
                self.hosts.set_status(h, f"{d.get('pct', 0)}%")
            elif state == "ok":
                self.group_results[h] = "ok"
                self.hosts.set_status(h, t("row_done"), C["ok"])
            elif state == "error":
                self.group_results[h] = "error"
                self.hosts.set_status(h, t(d.get("msg") or "row_error"), C["err"])
            errors = sum(1 for v in self.group_results.values() if v == "error")
            okn = len(self.group_results) - errors
            self.g_status.config(text=t("group_progress", ok=okn, n=len(self.group_targets))
                                 + (t("group_errors", n=errors) if errors else ""), foreground=C["muted"])
        elif kind == "finish":
            for h in self.group_targets:
                if h not in self.group_results:
                    self.hosts.set_status(h, t("row_cancelled") if not d.get("ok") else t("err_no_reply"), C["err"])
            if d.get("ok"):
                okn = sum(1 for v in self.group_results.values() if v == "ok")
                n = len(self.group_targets)
                self.g_status.config(text=t("group_done", ok=okn, n=n, time=human_time(d["seconds"])),
                                     foreground=C["ok"] if okn == n else C["err"])
            else:
                self.g_status.config(text=d["text"], foreground=C["err"])
            self.group_sending = False
            self.g_btn.state(["!disabled"])
            self.g_btn.config(text=t("btn_group_send"), style="Accent.TButton")
            self.g_find.state(["!disabled"])

    # ---------- налаштування
    def _settings_dialog(self):
        win = tk.Toplevel(self)
        win.title(t("settings"))
        win.configure(bg=C["card"])
        win.resizable(False, False)
        win.transient(self)
        body = tk.Frame(win, bg=C["card"])
        body.pack(padx=26, pady=20)

        def section(text, first=False):
            ttk.Label(body, text=text, style="Bold.TLabel").pack(anchor="w", pady=(0 if first else 16, 6))

        def radios(var, options):
            row = tk.Frame(body, bg=C["card"])
            row.pack(anchor="w")
            for value, text in options:
                ttk.Radiobutton(row, text=text, value=value, variable=var,
                                style="Card.TRadiobutton").pack(side="left", padx=(0, 18))

        lang_var = tk.StringVar(value=LANG)
        section(t("language"), first=True)
        radios(lang_var, (("uk", "Українська"), ("en", "English")))
        theme_var = tk.StringVar(value=self.settings.get("theme", "system"))
        section(t("theme"))
        radios(theme_var, (("light", t("theme_light")), ("dark", t("theme_dark")), ("system", t("theme_system"))))

        section(t("recv_folder"))
        dest_var = tk.StringVar(value=str(self.recv_dest))
        row = tk.Frame(body, bg=C["card"])
        row.pack(fill="x")
        ttk.Label(row, textvariable=dest_var, style="Card.TLabel", width=42).pack(side="left", fill="x", expand=True)

        def pick_dest():
            d = filedialog.askdirectory(title=t("pick_dest"), parent=win)
            if d:
                dest_var.set(os.path.normpath(d))
        IconButton(row, "folder", pick_dest, tip=t("tip_change_folder")).pack(side="right", padx=(10, 0))

        section(t("group_code"))
        code = self.settings.get("group_code")
        code_var = tk.StringVar(value=code if valid_code(code) else "")
        ttk.Entry(body, textvariable=code_var, width=8, font=(FONT, 14, "bold"), justify="center").pack(anchor="w")
        auto_var = tk.BooleanVar(value=bool(self.settings.get("autostart")))
        ttk.Checkbutton(body, text=t("autostart"), variable=auto_var,
                        style="Card.TCheckbutton").pack(anchor="w", pady=(16, 0))

        foot = tk.Frame(body, bg=C["card"])
        foot.pack(fill="x", pady=(20, 0))
        ttk.Label(foot, text=t("version", v=APP_VERSION), style="Muted.TLabel").pack(side="left")

        def save():
            global LANG
            new_code = code_var.get().strip()
            if new_code and not valid_code(new_code):
                messagebox.showwarning(t("app_name"), t("code_4"), parent=win)
                return
            redraw = lang_var.get() != LANG or theme_var.get() != self.settings.get("theme", "system")
            self.settings.update(lang=lang_var.get(), theme=theme_var.get(), recv_dest=dest_var.get(),
                                 group_code=new_code, autostart=auto_var.get())
            save_settings(self.settings)
            set_autostart(auto_var.get())
            self.recv_dest = Path(dest_var.get())
            win.destroy()
            if redraw:
                LANG = lang_var.get()
                self._build(self.current or "home")
            else:
                if valid_code(new_code):
                    self.g_code.set(new_code)
                self.dest_lbl.config(text=str(self.recv_dest))

        ttk.Button(foot, text=t("save"), style="Accent.TButton", command=save).pack(side="right")
        set_titlebar(win, self._dark())
        win.grab_set()

    # ---------- отримання
    def _start_server(self):
        if self.server:
            return
        emit = lambda kind, **d: self.q.put(("recv", kind, d))
        code = self.settings.get("group_code")
        self.server = ReceiverServer(emit, lambda: self.recv_dest, lambda: self.recv_spread,
                                     code=code if valid_code(code) else None)
        try:
            self.server.start()
        except OSError:
            self.server = None
            self.code_lbl.config(text="— — — —")
            self.recv_status.config(text=t("port_busy"), foreground=C["err"])
            return
        self.code_lbl.config(text="  ".join(self.server.code))
        self.me_lbl.config(text=f"{socket.gethostname()}   ·   {local_ip()}")
        self.recv_status.config(text=t("waiting"), foreground=C["muted"])

    def _stop_server(self):
        if self.server:
            self.server.close()
            self.server = None

    def _choose_dest(self):
        d = filedialog.askdirectory(title=t("pick_dest"))
        if d:
            self.recv_dest = Path(os.path.normpath(d))
            self.dest_lbl.config(text=str(self.recv_dest))
            self.settings["recv_dest"] = str(self.recv_dest)
            save_settings(self.settings)

    def _open_received(self):
        if self.last_recv_folder:
            open_folder(self.last_recv_folder)

    def _log(self, text):
        if not self.recv_log.winfo_ismapped():
            self.recv_log.pack(fill="both", expand=True)
        self.recv_log.config(state="normal")
        self.recv_log.insert("end", text + "\n")
        self.recv_log.see("end")
        self.recv_log.config(state="disabled")

    # ---------- події з потоків
    def _poll(self):
        try:
            while True:
                screen, kind, d = self.q.get_nowait()
                try:
                    self._event(screen, kind, d)
                except tk.TclError:
                    pass
        except queue.Empty:
            pass
        self.after(80, self._poll)

    def _progress_text(self, d):
        return t("progress", done=human_size(d["done"]), total=human_size(d["total"]),
                 speed=human_size(d["speed"]), eta=human_time(d["eta"]))

    def _event(self, screen, kind, d):
        if screen == "group":
            return self._group_event(kind, d)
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
                    self.send_status.config(text=t("not_found_single"), foreground=C["muted"])
            elif kind == "status":
                self.send_status.config(text=d["text"], foreground=C["muted"])
            elif kind == "progress":
                self.send_bar["value"] = d["done"] / d["total"] * 100
                self.send_status.config(text=self._progress_text(d), foreground=C["muted"])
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
                self.recv_status.config(text=t("receiving", name=d["sender"], n=d["files"], size=human_size(d["total"])),
                                        foreground=C["muted"])
            elif kind == "progress":
                self.recv_bar["value"] = d["done"] / d["total"] * 100
                self.recv_status.config(text=self._progress_text(d), foreground=C["muted"])
            elif kind == "log":
                self._log(d["text"])
            elif kind == "done":
                self.recv_bar["value"] = 100
                msg = t("recv_done", n=d["files"], size=human_size(d["total"]), time=human_time(d["seconds"]))
                if d["dup"]:
                    msg += t("dup_n", n=d["dup"])
                if d["bad"]:
                    msg += t("bad_n", n=d["bad"])
                self.recv_status.config(text=msg, foreground=C["ok"])
                self.last_recv_folder = d["base"] if Path(d["base"]).exists() else str(self.recv_dest)
                self.open_btn.pack(side="right", padx=(10, 0))
            elif kind == "status":
                self.recv_status.config(text=d["text"])
            elif kind == "error":
                self.recv_status.config(text=d["text"], foreground=C["err"])


def main():
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    receive = "--receive" in sys.argv[1:]
    App(start="recv" if receive else "home", minimized=receive).mainloop()


if __name__ == "__main__":
    main()
