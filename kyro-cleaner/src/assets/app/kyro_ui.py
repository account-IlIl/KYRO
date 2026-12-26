"""KYRO - CustomTkinter shell for CustomTkinter.

Tokens live in kyro_theme.py. Backend modules stay untouched; this file
only builds widgets over them.
"""
import ctypes
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import warnings
import webbrowser
from datetime import datetime

import customtkinter as ctk
import tkinter.font as tkfont

warnings.filterwarnings("ignore", message=".*Given image is not CTkImage.*")

try:
    import kyro_tray
except Exception:  # tray is optional
    kyro_tray = None

import kyro_cleaner as cleaner
import kyro_memory as memory
import kyro_settings as settings
import kyro_theme as theme
import kyro_updater as updater

TRAY_OK = bool(kyro_tray and kyro_tray.available())

W, H = 1140, 910
MIN_W, MIN_H = 960, 680
VERSION = "1.3.2"

LOG_LINES = 400          # widget keeps the last N lines, not the whole day
LOG_TIMELINE_ROWS = 120  # timeline shows the newest N entries, rest in Raw
BIG_SCAN_SECONDS = 25    # large-file walk is time-boxed; disk stays responsive

# Palette (legacy names kept so existing widgets recolor in place)
INK = theme.BG
SURFACE = theme.SURFACE
SURFACE_ALT = theme.SIDEBAR
RAISED = theme.HOVER
LINE = theme.BORDER
BORDER_STRONG = theme.BORDER_STRONG
TEXT = theme.TEXT
MUTED = theme.MUTED
SECONDARY = theme.SECONDARY
SOFT = theme.SECONDARY
GOOD = theme.SUCCESS
BAD = theme.ERROR
WARN = theme.WARNING
WHITE = theme.ACCENT
ENTRY_BG = theme.SIDEBAR

# One scale for every font and the fixed heights that hold text.
UI_SCALE = 1.15

_PROSE_FAM = None


def _prose_fam():
    global _PROSE_FAM
    if _PROSE_FAM is not None:
        return _PROSE_FAM
    _PROSE_FAM = "Segoe UI"
    try:
        root = tk._default_root
        if root is not None and "Inter" in tkfont.families(root):
            _PROSE_FAM = "Inter"
    except Exception:
        pass
    return _PROSE_FAM


def _f(size, bold=False, mono=False):
    fam = "Consolas" if mono else _prose_fam()
    px_size = max(8, int(round(size * UI_SCALE)))
    return (fam, px_size, "bold") if bold else (fam, px_size)


FONT = _f(12)
FONT_B = _f(12, True)
SMALL = _f(10)
TINY = _f(9)
MONO = _f(11, mono=True)
MONO_B = _f(11, True, mono=True)
MONO_L = _f(21, True, mono=True)
MONO_XL = _f(27, True, mono=True)

ctk.set_appearance_mode("dark")


def asset(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def _set_icon(root):
    path = asset("kyro.ico")
    if sys.platform.startswith("win") and os.path.exists(path):
        try:
            root.iconbitmap(default=path)
        except tk.TclError:
            pass


def _admin():
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


class _SYSTEMTIME(ctypes.Structure):
    _fields_ = [("wYear", ctypes.c_ushort), ("wMonth", ctypes.c_ushort),
                ("wDayOfWeek", ctypes.c_ushort), ("wDay", ctypes.c_ushort),
                ("wHour", ctypes.c_ushort), ("wMinute", ctypes.c_ushort),
                ("wSecond", ctypes.c_ushort),
                ("wMilliseconds", ctypes.c_ushort)]


def _system_time(now):
    return _SYSTEMTIME(now.year, now.month, (now.weekday() + 1) % 7, now.day,
                       now.hour, now.minute, now.second, 0)


def locale_time(now=None):
    """User's short time: 12/24 h and AM/PM exactly as Windows shows it."""
    now = now or datetime.now()
    if sys.platform.startswith("win"):
        try:
            buf = ctypes.create_unicode_buffer(64)
            n = ctypes.windll.kernel32.GetTimeFormatEx(
                None, 0x00000002, ctypes.byref(_system_time(now)), None,
                buf, 64)                       # TIME_NOSECONDS, user locale
            if n:
                return buf.value
        except Exception:
            pass
    return now.strftime("%I:%M %p").lstrip("0")


def locale_date(now=None):
    """User's short date, as set in the Windows region panel."""
    now = now or datetime.now()
    if sys.platform.startswith("win"):
        try:
            buf = ctypes.create_unicode_buffer(64)
            n = ctypes.windll.kernel32.GetDateFormatEx(
                None, 0x00000001, ctypes.byref(_system_time(now)), None,
                buf, 64)                       # DATE_SHORTDATE, user locale
            if n:
                return buf.value
        except Exception:
            pass
    return now.strftime("%m/%d/%Y")


def _dark_titlebar(root):
    """Ask DWM for the dark caption (Win10 1809+ / Win11). Works for the
    main CTk root (whose winfo_id is a child frame) and plain Toplevels."""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        root.update_idletasks()
        u32 = ctypes.windll.user32
        wid = root.winfo_id()
        if isinstance(root, tk.Toplevel):
            hwnd = wid
        else:
            hwnd = u32.GetParent(wid) or wid
        on = ctypes.c_int(1)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(on), ctypes.sizeof(on))
        caption = ctypes.c_int(0x00120f0f)   # COLORREF for #0f0f12
        text = ctypes.c_int(0x00f8f6f6)      # COLORREF for #f6f6f8
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 36, ctypes.byref(text), ctypes.sizeof(text))
    except Exception:
        pass


# --------------------------------------------------------------------------
# Cached images (Tk loads the PNGs itself; no Pillow in the exe)
# --------------------------------------------------------------------------
_img = {}


def photo(name):
    """Tk image kept referenced for the life of the process."""
    if name not in _img:
        try:
            _img[name] = tk.PhotoImage(file=asset(name))
        except Exception:
            _img[name] = None
    return _img[name]


def cover(img, w, h):
    """Largest integer downscale of img that still fills w x h."""
    if img is None:
        return None
    factor = 1
    while (img.width() // (factor + 1) >= w
           and img.height() // (factor + 1) >= h):
        factor += 1
    return img if factor == 1 else img.subsample(factor)


COL_KEY = "#ff00ff"


def _colorkey_widget(widget, key=COL_KEY):
    """Layered-window colorkey: exact `key` pixels become transparent."""
    try:
        widget.update_idletasks()
        u32 = ctypes.windll.user32
        u32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                          ctypes.c_ssize_t]
        u32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        u32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u32.SetLayeredWindowAttributes.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_ubyte, ctypes.c_uint32]
        r = int(key[1:3], 16)
        g = int(key[3:5], 16)
        b = int(key[5:7], 16)
        hwnd = widget.winfo_id()
        style = u32.GetWindowLongPtrW(hwnd, -20)
        u32.SetWindowLongPtrW(hwnd, -20, style | 0x80000)
        u32.SetLayeredWindowAttributes(hwnd, r | (g << 8) | (b << 16), 0, 1)
    except Exception:
        pass


# --------------------------------------------------------------------------
# Small widgets
# --------------------------------------------------------------------------
class Tooltip:
    def __init__(self, widget, text):
        self.widget, self.text, self.tip = widget, text, None
        widget.bind("<Enter>", self._show)
        widget.bind("<Leave>", self._hide)

    def _show(self, _):
        if self.tip or not self.text:
            return
        x = self.widget.winfo_rootx() + 16
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry("+%d+%d" % (x, y))
        tk.Label(self.tip, text=self.text, font=TINY, bg=RAISED, fg=TEXT,
                 bd=1, relief="solid", justify="left", padx=8, pady=5,
                 wraplength=390).pack()

    def _hide(self, _):
        if self.tip is not None:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = None


class Splash:
    """Logo + progress bar intro. No text ticks, no fake log lines."""
    SPAN = 2.0
    LOGO = 260

    def __init__(self, root, on_done):
        self.on_done = on_done
        self.done = False
        self.W, self.H = 700, 500
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        # transparent window: only the logo, text and bar float over the
        # desktop instead of a black slab. Magenta is the key color.
        key = "#ff00ff" if sys.platform.startswith("win") else INK
        self.win.configure(bg=key)
        self.win.attributes("-topmost", True)
        sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        self.win.geometry("%dx%d+%d+%d" % (self.W, self.H, (sw - self.W) // 2,
                                           (sh - self.H) // 2))
        self.c = tk.Canvas(self.win, width=self.W, height=self.H, bg=key,
                           highlightthickness=0)
        self.c.pack(fill="both", expand=True)

        cx = self.W // 2
        bg = photo("splash_bg.png")
        self.bar_x0, self.bar_x1, self.bar_y = cx - 150, cx + 150, 406
        self.bar_w = 6
        if bg is not None:
            self._logo_photo = bg
            self.c.create_image(0, 0, anchor="nw", image=bg)
        else:
            self._logo_photo = self._mark(cx, 196)
            if self._logo_photo is None:
                self.c.create_text(cx, 196, text="KYRO", fill=TEXT,
                                   font=_f(46, True, mono=True))
            self.c.create_text(cx, 350, text="System cleaner",
                               fill=MUTED, font=_f(12, True))
            self.c.create_line(cx - 150, 376, cx + 150, 376, fill=LINE)
            self.c.create_line(self.bar_x0, self.bar_y, self.bar_x1, self.bar_y,
                               fill=RAISED, width=self.bar_w, capstyle=tk.ROUND)
            self.c.create_text(cx, 448, text="v" + VERSION, fill=LINE,
                               font=_f(9, mono=True))
        self.fill = self.c.create_rectangle(
            self.bar_x0, self.bar_y - 3, self.bar_x0, self.bar_y + 3,
            fill=WHITE, outline="")

        self._apply_transparency(key)
        self.t0 = time.perf_counter()
        self._animate()

    def _apply_transparency(self, key):
        """Colorkey the splash window and its canvas so `key` pixels vanish."""
        if key == INK:
            return
        try:
            self.win.update()
            self.win.wm_attributes("-transparentcolor", key)
            for widget in (self.win, self.c):
                _colorkey_widget(widget)
        except Exception:
            pass

    def _mark(self, cx, cy):
        mark = photo("logo_260.png")
        if mark is None:
            return None
        self._logo_photo = mark
        self.c.create_image(cx, cy, image=mark)
        return mark

    def _animate(self):
        raw = min(1.0, (time.perf_counter() - self.t0) / self.SPAN)
        p = raw * raw * (3.0 - 2.0 * raw)
        x = self.bar_x0 + (self.bar_x1 - self.bar_x0) * p
        self.c.coords(self.fill, self.bar_x0, self.bar_y - 3, x, self.bar_y + 3)
        if raw < 1.0:
            self.win.after(16, self._animate)
        else:
            self.win.after(240, self._finish)

    def _finish(self):
        if self.done:
            return
        self.done = True
        try:
            self.win.destroy()
        except Exception:
            pass
        self.on_done()


# --------------------------------------------------------------------------
# First-run intro
# --------------------------------------------------------------------------
class Welcome:
    """One-time modal: startup-with-Windows and close-to-tray defaults."""

    W, H = 640, 440

    def __init__(self, root, startup_on, tray_on, tray_ok, on_done, admin=True):
        self.on_done = on_done
        self.tray_ok = bool(tray_ok)
        self.admin = bool(admin)

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.configure(bg=LINE)
        self.win.attributes("-topmost", True)
        self.win.transient(root)

        try:
            root.update_idletasks()
            rx, ry = root.winfo_rootx(), root.winfo_rooty()
            rw, rh = root.winfo_width(), root.winfo_height()
        except Exception:
            rx = ry = rw = rh = 0
        x = max(0, rx + (rw - self.W) // 2)
        y = max(0, ry + (rh - self.H) // 2)
        self.win.geometry("%dx%d+%d+%d" % (self.W, self.H, x, y))

        outer = tk.Frame(self.win, bg=LINE)
        outer.pack(fill="both", expand=True)
        shell = ctk.CTkFrame(outer, fg_color=SURFACE, corner_radius=0)
        shell.pack(fill="both", expand=True, padx=1, pady=1)

        head = ctk.CTkFrame(shell, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(24, 0))
        self._mark = photo("logo_66.png")
        if self._mark is not None:
            tk.Label(head, image=self._mark, bg=SURFACE, bd=0).pack(side="left")
        col = ctk.CTkFrame(head, fg_color="transparent")
        col.pack(side="left", padx=(14, 0))
        ctk.CTkLabel(col, text="Before you start", font=_f(18, True, mono=True),
                     text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(col, text="Two defaults keep it cleaning in the background",
                     font=TINY, text_color=MUTED).pack(anchor="w", pady=(2, 0))

        ctk.CTkFrame(shell, height=1, fg_color=LINE, corner_radius=0).pack(
            fill="x", padx=24, pady=(16, 0))

        body = ctk.CTkFrame(shell, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(10, 0))

        self.startup_var = tk.BooleanVar(value=bool(startup_on))
        startup_note = ("KYRO registers a standard-privilege logon task, so it opens at "
                        "sign-in without a UAC prompt, ready to scan and clean "
                        "when you ask.")
        self._row(body, self.startup_var, "Start with Windows", startup_note,
                  True)

        self.tray_var = tk.BooleanVar(value=bool(tray_on) and self.tray_ok)
        note = ("The X button hides KYRO to the notification area instead of "
                "quitting. Right-click the tray icon and pick Exit to fully "
                "close.")
        if not self.tray_ok:
            note = "Tray support is not available in this build; X quits."
        self._row(body, self.tray_var, "Close to tray", note, self.tray_ok)

        foot = ctk.CTkFrame(shell, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=24, pady=(8, 20))
        ctk.CTkLabel(foot, text="Both can be changed later in Settings",
                     font=TINY, text_color=MUTED).pack(side="left")
        ctk.CTkButton(foot, text="Continue", command=self._finish, width=150,
                      height=44, corner_radius=8, fg_color=WHITE,
                      hover_color="#dedee4", text_color=INK,
                      font=_f(10, True)).pack(side="right")

        try:
            self.win.grab_set()
        except Exception:
            pass
        self.win.after(40, self._focus)

    def _row(self, master, var, title, text, enabled):
        row = ctk.CTkFrame(master, fg_color="transparent")
        row.pack(fill="x", pady=(10, 8))
        box = ctk.CTkCheckBox(
            row, text="", variable=var, width=24, checkbox_width=22,
            checkbox_height=22, corner_radius=6, border_width=2,
            fg_color=WHITE, hover_color=SOFT, border_color=LINE,
            checkmark_color=INK)
        box.pack(side="left", anchor="n", pady=(2, 0))
        if not enabled:
            box.configure(state="disabled")
        col = ctk.CTkFrame(row, fg_color="transparent")
        col.pack(side="left", fill="x", expand=True, padx=(12, 0))
        ctk.CTkLabel(col, text=title, font=_f(10, True),
                     text_color=TEXT if enabled else MUTED,
                     anchor="w").pack(fill="x")
        ctk.CTkLabel(col, text=text, font=TINY, text_color=MUTED, anchor="w",
                     justify="left", wraplength=500).pack(fill="x", pady=(3, 0))

    def _focus(self):
        try:
            self.win.lift()
            self.win.focus_force()
        except Exception:
            pass

    def _finish(self):
        try:
            self.win.grab_release()
        except Exception:
            pass
        try:
            self.win.destroy()
        except Exception:
            pass
        self.on_done(bool(self.startup_var.get()),
                     bool(self.tray_var.get()) and self.tray_ok)


# --------------------------------------------------------------------------
# App
# --------------------------------------------------------------------------
def _defrag_denied(text):
    low = (text or "").lower()
    return ("insufficient privileges" in low or "0x89000024" in low
            or "access is denied" in low or "requires elevation" in low)


class App:
    def __init__(self, root):
        self.root = root
        fresh = not settings.config_exists()
        self.cfg = settings.load()
        self.admin = _admin()
        self._ui_q = queue.Queue()
        self._busy = False
        self._head_photo = None
        self._head_w = 0
        self._head_job = None
        self._last_total = 0
        self._tray = None
        self._welcome = None
        self._closed = False
        self._drain_job = None
        self._defrag_proc = None
        self._defrag_cancel = False
        self._startup_busy = False
        self.startup_checked = False
        self._mem_busy = False
        self._mem_job = None
        self._update_dialog = None
        self._update_cancel = threading.Event()
        self._update_latest = ""
        self._update_checked_at = ""

        self.clean_cats = cleaner.default_categories()
        self.clean_vars = {}
        self.clean_cbs = {}
        self.clean_size_lbls = {}
        self._clean_last = {}
        self._pending = {}
        self._scan_cancel = None
        # stamp this extraction so a later run can prove leftovers are ours;
        # opening KYRO never deletes anything on its own
        cleaner.mark_own_extraction()

        self.drives = settings.drive_roots()
        paths = [d["path"] for d in self.drives]
        if self.drives and self.cfg.get("disk") not in paths:
            sys_drive = (os.environ.get("SystemDrive") or "C:") + "\\"
            self.cfg["disk"] = next((p for p in paths
                                     if p.upper() == sys_drive.upper()), paths[0])
        if fresh:
            self.cfg["start_with_windows"] = True
        # task/run state is checked off-thread in _startup_migrate
        self.startup_kind = ""

        root.title("KYRO - PC Cleaner")
        root.geometry("%dx%d" % (W, H))
        root.minsize(MIN_W, MIN_H)
        root.configure(fg_color=INK)
        _set_icon(root)

        self.pages = {}
        self.tab_btns = {}
        self.tab_markers = {}

        self._build_chrome()
        self._build_cleaner()
        self._build_memory()
        self._build_disk()
        self._build_settings()
        self._build_log()
        self._switch_tab("clean")

        root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(420, self._maybe_welcome)
        self.root.after(1200, self._startup_migrate)
        self.root.after(200, self._load_drive_usage)
        self.root.after(2500, self._check_updates_async)
        self._drain()
        self._log("session started")

    # ---------------------------------------------------------------- shell
    def _build_chrome(self):
        head = ctk.CTkFrame(self.root, height=56, fg_color=SURFACE_ALT,
                            corner_radius=0)
        head.pack(side="top", fill="x")
        head.pack_propagate(False)
        left = ctk.CTkFrame(head, fg_color="transparent")
        left.pack(side="left", padx=16, pady=10)
        mark = photo("logo_32.png")
        if mark is not None:
            tk.Label(left, image=mark, bg=SURFACE_ALT, bd=0).pack(side="left")
        ctk.CTkLabel(left, text="KYRO", font=_f(13, True, mono=True),
                     text_color=TEXT).pack(side="left", padx=(10, 0))
        ctk.CTkLabel(left, text="/ System utility", font=_f(11),
                     text_color=MUTED).pack(side="left", padx=(6, 0))
        right = ctk.CTkFrame(head, fg_color="transparent")
        right.pack(side="right", padx=16, pady=8)
        self.status_lbl = ctk.CTkLabel(right, text="Ready",
                                       font=_f(11, True, mono=True),
                                       text_color=TEXT, anchor="e")
        self.status_lbl.pack(anchor="e")
        self.status_sub_lbl = ctk.CTkLabel(right, text=self._idle_sub(),
                                           font=_f(9), text_color=MUTED,
                                           anchor="e")
        self.status_sub_lbl.pack(anchor="e")

        ctk.CTkFrame(self.root, height=1, fg_color=LINE, corner_radius=0).pack(
            side="top", fill="x")

        body = ctk.CTkFrame(self.root, fg_color="transparent", corner_radius=0)
        body.pack(side="top", fill="both", expand=True)

        side = ctk.CTkFrame(body, width=200, fg_color=SURFACE_ALT,
                            corner_radius=0)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        ctk.CTkFrame(body, width=1, fg_color=LINE, corner_radius=0).pack(
            side="left", fill="y")
        inner = ctk.CTkFrame(side, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=12, pady=14)
        ctk.CTkLabel(inner, text="Workspace", font=_f(9),
                     text_color=MUTED, anchor="w").pack(fill="x", pady=(0, 8))

        self._nav_icons = {}
        for key, label in (("clean", "Cleaner"), ("memory", "Memory"),
                           ("disk", "Disk"), ("log", "Log"),
                           ("settings", "Settings")):
            icon_key = "cleaner" if key == "clean" else key
            muted = photo("icon_%s.png" % icon_key)
            bright = photo("icon_%s_on.png" % icon_key)
            self._nav_icons[key] = (muted, bright)
            kw = {}
            if muted is not None:
                kw.update(image=muted, compound="left")
            btn = ctk.CTkButton(inner, text=label, anchor="w", height=40,
                                corner_radius=8, fg_color="transparent",
                                hover_color=RAISED, text_color=SECONDARY,
                                font=_f(11, True),
                                command=lambda k=key: self._switch_tab(k),
                                **kw)
            btn.pack(fill="x", pady=2)
            self.tab_btns[key] = btn

        ctk.CTkFrame(inner, fg_color="transparent", height=1).pack(
            fill="both", expand=True)

        self.foot_link = self._button(inner, "Support", self._open_site,
                                      height=36)
        self.foot_link.pack(fill="x", pady=(0, 10))
        self.admin_lbl = ctk.CTkLabel(
            inner, text="Administrator" if self.admin else "Standard user",
            font=SMALL, text_color=MUTED, anchor="w")
        self.admin_lbl.pack(fill="x")
        repo_lbl = ctk.CTkLabel(inner, text="Open source", font=SMALL,
                                text_color=MUTED, anchor="w", cursor="hand2")
        repo_lbl.pack(fill="x", pady=(2, 0))
        repo_lbl.bind("<Button-1>", lambda _: self._open_repo())
        repo_lbl.bind("<Enter>", lambda _: repo_lbl.configure(text_color=TEXT))
        repo_lbl.bind("<Leave>", lambda _: repo_lbl.configure(text_color=MUTED))
        ctk.CTkLabel(inner, text="Made by ox0n", font=SMALL,
                     text_color=MUTED, anchor="w").pack(fill="x", pady=(2, 0))

        self.content = ctk.CTkFrame(body, fg_color="transparent",
                                    corner_radius=0)
        self.content.pack(side="left", fill="both", expand=True)

        self._bg_job = None
        self._bg_bucket = ""
        self._bg_size = None
        self._page_scrollers = {}
        self._active_scroller = None
        self.bg_canvas = tk.Canvas(self.content, bg=theme.BG,
                                   highlightthickness=0, bd=0)
        self.bg_canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.bg_canvas.bind("<Configure>", self._on_bg_resize)
        self.bg_canvas.bind("<MouseWheel>", self._bg_wheel)

        ctk.CTkFrame(self.root, height=1, fg_color=LINE, corner_radius=0).pack(
            side="bottom", fill="x")
        foot = ctk.CTkFrame(self.root, height=30, fg_color=SURFACE_ALT,
                            corner_radius=0)
        foot.pack(side="bottom", fill="x")
        foot.pack_propagate(False)
        ctk.CTkLabel(foot, text="●", font=_f(9), text_color=GOOD).pack(
            side="left", padx=(16, 6))
        self.foot_status = ctk.CTkLabel(foot, text="System ready", font=SMALL,
                                        text_color=MUTED, anchor="w")
        self.foot_status.pack(side="left")
        ctk.CTkLabel(foot, text="Local processing", font=SMALL,
                     text_color=MUTED, anchor="e").pack(side="right", padx=16)

    def _open_repo(self):
        try:
            webbrowser.open("https://github.com/account-IlIl/KYRO")
        except Exception:
            pass

    def _switch_tab(self, key):
        self._tab = key
        self._active_scroller = self._page_scrollers.get(key)
        if self._mem_job:
            try:
                self.root.after_cancel(self._mem_job)
            except Exception:
                pass
            self._mem_job = None
        for page in self.pages.values():
            page.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        for k, btn in self.tab_btns.items():
            on = k == key
            muted, bright = self._nav_icons.get(k, (None, None))
            kw = {"fg_color": theme.SELECTED if on else "transparent",
                  "text_color": TEXT if on else SECONDARY}
            if on and bright is not None:
                kw["image"] = bright
            elif muted is not None:
                kw["image"] = muted
            try:
                btn.configure(**kw)
            except Exception:
                pass
        if key == "memory":
            self._mem_refresh()
            self._mem_job = self.root.after(2500, self._mem_tick)
        elif key == "disk":
            self._refresh_disk_ui()

    def _set_status(self, main, sub=None):
        try:
            self.status_lbl.configure(text=main)
            if sub is not None:
                self.status_sub_lbl.configure(text=sub)
            self.foot_status.configure(
                text="System ready" if main == "Ready" else main)
        except Exception:
            pass

    def _page_head(self, page, title, desc):
        ctk.CTkLabel(page, text=title, font=_f(22, True), fg_color=INK,
                     text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(page, text=desc, font=_f(11), fg_color=INK,
                     text_color=MUTED).pack(anchor="w", pady=(2, 0))

    def _button(self, master, text, cmd, primary=False, width=0, height=38):
        kw = dict(text=text, command=cmd, height=height, corner_radius=8,
                  font=_f(10, True), border_spacing=6)
        if width:
            kw["width"] = width
        if primary:
            kw.update(fg_color=WHITE, hover_color="#E4E4E7", text_color=INK,
                      border_width=0)
        else:
            kw.update(fg_color=SURFACE, hover_color=RAISED,
                      text_color=TEXT, border_width=1,
                      border_color=BORDER_STRONG)
        return ctk.CTkButton(master, **kw)

    def _card(self, master, **kw):
        return ctk.CTkFrame(master, fg_color=SURFACE, border_width=1,
                            border_color=LINE, corner_radius=12, **kw)

    # ---------------------------------------------------------- backdrop layer
    def _on_bg_resize(self, event):
        if event.widget is not self.bg_canvas or event.width < 80:
            return
        if self._bg_job:
            try:
                self.root.after_cancel(self._bg_job)
            except Exception:
                pass
        w, h = event.width, event.height
        self._bg_job = self.root.after(150, lambda: self._apply_bg(w, h))

    def _apply_bg(self, w, h):
        self._bg_job = None
        if self._closed or w < 80 or h < 80:
            return
        aspect = w / h
        bucket = "wide" if aspect > 1.25 else "tall" if aspect < 0.85 else "sq"
        if (bucket == self._bg_bucket and self._bg_size
                and abs(w - self._bg_size[0]) < 25
                and abs(h - self._bg_size[1]) < 25):
            return
        img = cover(photo("bg_backdrop_%s.png" % bucket), w, h)
        if img is None:
            return
        try:
            self.bg_canvas.delete("bg")
            self.bg_canvas.create_image(w // 2, h // 2, image=img,
                                        anchor="center", tags="bg")
            self._bg_photo = img  # keep referenced or Tk blanks the item
            self._bg_bucket = bucket
            self._bg_size = (w, h)
        except Exception:
            pass

    def _bg_wheel(self, event):
        sc = getattr(self, "_active_scroller", None)
        if sc is None:
            return
        n = int(event.delta / 120)
        if n == 0:
            n = 1 if event.delta > 0 else -1
        try:
            sc.yview_scroll(-n, "units")
        except Exception:
            pass

    # ---------------------------------------------------------------- cleaner
    def _build_cleaner(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent", corner_radius=0)
        self.pages["clean"] = page
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(20, 16))
        self._page_head(body, "System cleaner", "Cached files in fixed locations on this PC")

        scroll = ctk.CTkScrollableFrame(
            body, fg_color="transparent", scrollbar_button_color=SURFACE_ALT,
            scrollbar_button_hover_color=LINE)
        scroll.pack(fill="both", expand=True, pady=(14, 0))

        row = ctk.CTkFrame(scroll, fg_color="transparent")
        row.pack(fill="x")

        def stat2(title):
            c = self._card(row, height=108)
            c.pack(side="left", fill="x", expand=True, padx=(0, 6))
            c.pack_propagate(False)
            ctk.CTkLabel(c, text=title, font=TINY, text_color=MUTED,
                         anchor="w").pack(anchor="w", padx=16, pady=(14, 0))
            lbl = ctk.CTkLabel(c, text="-", font=MONO_L, text_color=TEXT,
                               anchor="w")
            lbl.pack(anchor="w", padx=16, pady=(2, 0))
            return c, lbl

        c1, self.stat_bytes = stat2("Reclaimable space")
        c2, self.stat_files = stat2("Files detected")
        c2.pack_configure(padx=(6, 0))
        self.stat_lastline = ctk.CTkLabel(
            c1, text=self._last_run_text(), font=TINY,
            text_color=MUTED, anchor="w")
        self.stat_lastline.pack(anchor="w", padx=16, pady=(2, 14))
        ctk.CTkLabel(c2, text="%d cleanup categories" % len(self.clean_cats),
                     font=TINY, text_color=MUTED, anchor="w").pack(
            anchor="w", padx=16, pady=(2, 14))
        self.break_labels = {}
        self.break_canvas = None

        card = self._card(scroll)
        card.pack(fill="x", pady=(12, 0))
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=14)
        ctk.CTkLabel(inner, text="Space breakdown", font=_f(9),
                     text_color=MUTED, anchor="w").pack(anchor="w")
        self.break_canvas = tk.Canvas(inner, height=14, bg=SURFACE,
                                      highlightthickness=0, bd=0)
        self.break_canvas.pack(fill="x", pady=(10, 8))
        self.break_canvas.bind("<Configure>", lambda e: self._draw_breakdown())
        legend = ctk.CTkFrame(inner, fg_color="transparent")
        legend.pack(fill="x")
        for name in ("Temporary", "Browser", "Apps", "Other"):
            lbl = ctk.CTkLabel(legend, text="● " + name, font=TINY,
                               text_color=MUTED, anchor="w")
            lbl.pack(side="left", padx=(0, 16))
            self.break_labels[name] = lbl

        card = ctk.CTkFrame(scroll, fg_color=theme.DENSE_SURFACE,
                            border_width=1, border_color=LINE,
                            corner_radius=12)
        card.pack(fill="both", expand=True, pady=(12, 0))
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(head, text="Cleanup categories", font=_f(12, True),
                     text_color=TEXT, anchor="w").pack(side="left")
        self.btn_none = self._button(head, "Clear",
                                     lambda: self._clean_select(False),
                                     width=70, height=32)
        self.btn_none.pack(side="right")
        self.btn_all = self._button(head, "Select all",
                                    lambda: self._clean_select(True),
                                    width=92, height=32)
        self.btn_all.pack(side="right", padx=(0, 12))

        lst = ctk.CTkFrame(card, fg_color="transparent")
        lst.pack(fill="both", expand=True, padx=16, pady=(8, 12))
        for cat in self.clean_cats:
            line = ctk.CTkFrame(lst, fg_color="transparent", height=38)
            line.pack(fill="x", pady=1)
            var = tk.BooleanVar(value=cat.default)
            self.clean_vars[cat.key] = var
            name = cat.label + ("  [admin]" if cat.admin else "")
            cb = ctk.CTkCheckBox(line, text=name, variable=var, font=FONT,
                                 text_color=MUTED if cat.admin else TEXT,
                                 fg_color=WHITE, hover_color=SOFT,
                                 border_color=BORDER_STRONG,
                                 checkmark_color=INK,
                                 checkbox_width=20, checkbox_height=20,
                                 corner_radius=6,
                                 command=lambda: self._update_selinfo())
            cb.pack(side="left")
            self.clean_cbs[cat.key] = cb
            if cat.admin and not self.admin:
                var.set(False)
                cb.configure(state="disabled")
            size = ctk.CTkLabel(line, text="-", font=MONO_B, text_color=TEXT)
            size.pack(side="right")
            self.clean_size_lbls[cat.key] = size
            Tooltip(cb, cat.desc)

        self.clean_status = ctk.CTkLabel(body, text="Press Scan to measure", font=TINY,
                                         fg_color=INK,
                                         text_color=MUTED, anchor="w")
        self.clean_status.pack(fill="x", pady=(8, 0))

        bar = ctk.CTkFrame(body, fg_color="transparent")
        bar.pack(fill="x", pady=(8, 0))
        self.clean_selinfo = ctk.CTkLabel(bar, text="", font=SMALL, fg_color=INK,
                                          text_color=MUTED, anchor="w")
        self.clean_selinfo.pack(side="left")
        self.clean_btn = self._button(bar, "Clean selected", self._clean_run,
                                      primary=True, width=150, height=38)
        self.clean_btn.pack(side="right")
        self.scan_btn = self._button(bar, "Scan", self._clean_scan, width=112,
                                     height=38)
        self.scan_btn.pack(side="right", padx=(12, 0))

        self.admin_link = None
        if not self.admin:
            self.admin_link = self._button(bar, "Run as admin", self._run_as_admin,
                                           width=160, height=38)
            self.admin_link.pack(side="right", padx=(12, 0))
        self.clean_btn.configure(state="disabled")
        self._scanned = False
        self._update_selinfo()
        self._page_scrollers["clean"] = getattr(scroll, "_parent_canvas", scroll)

    def _breakdown_groups(self):
        rest = [c.key for c in self.clean_cats
                if c.key not in ("temp", "browser", "apps")]
        return (("Temporary", ["temp"]), ("Browser", ["browser"]),
                ("Apps", ["apps"]), ("Other", rest))

    def _draw_breakdown(self):
        if getattr(self, "break_canvas", None) is None:
            return
        try:
            w = self.break_canvas.winfo_width()
        except Exception:
            return
        if w < 2:
            return
        shades = ["#FAFAFA", "#A1A1AA", "#62626B", "#3A3A41"]
        groups = self._breakdown_groups()
        totals = []
        for _name, keys in groups:
            totals.append(sum(self._clean_last.get(k, (0, 0))[1] for k in keys))
        total = sum(totals)
        cv = self.break_canvas
        cv.delete("seg")
        if total <= 0:
            cv.create_rectangle(0, 0, w, 14, fill=theme.SELECTED, outline="",
                                tags="seg")
        else:
            cum = 0
            x = 0
            for n, b in zip(shades, totals):
                cum += b
                x2 = round(w * cum / total)
                if b > 0:
                    cv.create_rectangle(x, 0, max(x2, x + 1), 14, fill=n,
                                        outline="", tags="seg")
                x = x2
        for (name, _keys), b in zip(groups, totals):
            lbl = self.break_labels.get(name)
            if lbl is not None:
                try:
                    if total > 0:
                        lbl.configure(text="\u25cf %s (%.1f%%)" % (
                            name, 100.0 * b / total))
                    else:
                        lbl.configure(text="\u25cf %s  %s" % (name, cleaner.human(b)))
                except Exception:
                    pass

    def _update_selinfo(self):
        try:
            sel = [c for c in self.clean_cats
                   if self.clean_vars.get(c.key) is not None
                   and self.clean_vars[c.key].get()
                   and (self.admin or not c.admin)]
        except Exception:
            return
        est = sum(self._clean_last.get(c.key, (0, 0))[1] for c in sel)
        if len(sel) == 0:
            text = "Nothing selected"
        elif getattr(self, "_scanned", False):
            text = "%d selected \u00b7 ~%s" % (len(sel), cleaner.human(est))
        else:
            text = "%d selected" % len(sel)
        try:
            self.clean_selinfo.configure(text=text)
            if not self._busy and getattr(self, "_scanned", False) and sel:
                self.clean_btn.configure(state="normal")
            elif not self._busy:
                self.clean_btn.configure(state="disabled")
        except Exception:
            pass

    def _clean_select(self, on):
        for cat in self.clean_cats:
            if cat.admin and not self.admin:
                continue
            if on and cat.kind == "recyclebin":
                continue  # emptied only through its own confirmation
            self.clean_vars[cat.key].set(on)
        self._update_selinfo()

    def _set_clean_lock(self, locked):
        bad = {k for k, v in getattr(self, "_pending", {}).items()
               if not cleaner.cleanable_status(v.status)}
        for key, cb in getattr(self, "clean_cbs", {}).items():
            cat = next((c for c in self.clean_cats if c.key == key), None)
            off = (locked or key in bad
                   or (cat is not None and cat.admin and not self.admin))
            try:
                cb.configure(state="disabled" if off else "normal")
            except Exception:
                pass

    def _clean_buttons(self, on):
        state = "normal" if on else "disabled"
        for b in (self.scan_btn, self.btn_all, self.btn_none):
            try:
                b.configure(state=state)
            except Exception:
                pass
        if on:
            self._update_selinfo()
        else:
            try:
                self.clean_btn.configure(state="disabled")
            except Exception:
                pass

    def _cancel_scan(self):
        if self._scan_cancel is not None:
            self._scan_cancel.set()

    def _clean_scan(self):
        if self._busy:
            return
        self._busy = True
        self._scan_cancel = threading.Event()
        cancel = self._scan_cancel
        self._set_status("Scanning", "read-only pass over cache roots")
        self.clean_status.configure(text="scanning...", text_color=SOFT)
        self._clean_buttons(False)
        self._set_clean_lock(True)
        try:
            self.scan_btn.configure(text="Cancel scan",
                                    command=self._cancel_scan, state="normal")
        except Exception:
            pass

        def work():
            res, files = {}, 0
            for cat in self.clean_cats:
                if cancel.is_set():
                    break
                try:
                    self._post(lambda lbl=cat.label: self.clean_status.configure(
                        text="scanning: %s..." % lbl, text_color=SOFT))
                    idx = cat.scan_index(cancel=cancel, deadline=time.monotonic() + 90)
                except Exception:
                    idx = cleaner.IndexResult([], "failed", 1, [])
                res[cat.key] = idx
                if idx.status == "complete":
                    files += len(idx.candidates)
            self._post(lambda: self._clean_scan_done(res, files, cancel.is_set()))

        threading.Thread(target=work, daemon=True).start()

    def _failed_index(self):
        return cleaner.IndexResult([], "failed", 1, [])

    def _clean_scan_done(self, res, files, cancelled=False):
        self._busy = False
        self._scan_cancel = None
        try:
            self.scan_btn.configure(text="Scan", command=self._clean_scan,
                                    state="normal")
        except Exception:
            pass
        if cancelled:
            self._pending = {}
            self._clean_last = {}
            self._scanned = False
            for cat in self.clean_cats:
                self.clean_size_lbls[cat.key].configure(text="-")
            self.stat_bytes.configure(text="-")
            self.stat_files.configure(text="-")
            self._draw_breakdown()
            self.clean_status.configure(
                text="scan cancelled - nothing was removed", text_color=BAD)
            self._set_clean_lock(False)
            self._clean_buttons(True)
            self._update_selinfo()
            self._set_status("Ready", self._idle_sub())
            return
        self._pending = res
        last, total, reviewed_files = {}, 0, 0
        failed_labels, partial_labels, error_total = [], [], 0
        for cat in self.clean_cats:
            idx = res.get(cat.key) or self._failed_index()
            error_total += idx.errors or 0
            if idx.status == "failed":
                last[cat.key] = (0, 0)
                failed_labels.append(cat.label)
                self.clean_size_lbls[cat.key].configure(text="-")
                if cat.key in self.clean_vars:
                    self.clean_vars[cat.key].set(False)
                continue
            nbytes = sum(c.size for c in idx.candidates)
            last[cat.key] = (len(idx.candidates), nbytes)
            total += nbytes
            reviewed_files += len(idx.candidates)
            if idx.status == "partial":
                partial_labels.append(cat.label)
                label = cleaner.human(nbytes) + " (partial)"
            else:
                label = cleaner.human(nbytes)
            self.clean_size_lbls[cat.key].configure(text=label)
        self._clean_last = last
        self._last_total = total
        self._scanned = bool(reviewed_files or total
                             or (not failed_labels and not partial_labels))
        self.stat_bytes.configure(text=cleaner.human(total) if total else "-")
        self.stat_files.configure(text="{:,}".format(reviewed_files)
                                  if reviewed_files else "-")
        self._draw_breakdown()
        if failed_labels:
            self.clean_status.configure(
                text="scan complete - %s could not be read (may need admin)"
                     % ", ".join(failed_labels), text_color=WARN)
        elif partial_labels:
            self.clean_status.configure(
                text="scan incomplete for %s - reviewed files below can "
                     "still be cleaned" % ", ".join(partial_labels),
                text_color=WARN)
        elif error_total:
            self.clean_status.configure(
                text="scan complete - %s detected (%d locations skipped)"
                     % (cleaner.human(total), error_total), text_color=GOOD)
        elif total or reviewed_files:
            self.clean_status.configure(
                text="scan complete - %s in reviewed files - tick what to remove"
                     % cleaner.human(total), text_color=GOOD)
        else:
            self.clean_status.configure(
                text="scan complete - nothing eligible found", text_color=GOOD)
        self._set_clean_lock(False)
        self._clean_buttons(True)
        self._update_selinfo()
        self._set_status("Ready", self._idle_sub())

    def _last_run_text(self):
        last = self.cfg.get("last_cleanup") if isinstance(self.cfg, dict) else None
        if not last:
            return "Last run: never"
        try:
            when = datetime.fromtimestamp(int(last["time"])).strftime("%d %b %Y %H:%M")
            return "Last run: %s \u00b7 %d files \u00b7 %s removed" % (
                when, int(last.get("files", 0)),
                cleaner.human(int(last.get("bytes", 0))))
        except Exception:
            return "Last run: never"

    def _discard_pending(self, message):
        self._pending = {}
        self._clean_last = {}
        self._scanned = False
        for cat in self.clean_cats:
            self.clean_size_lbls[cat.key].configure(text="-")
        self.stat_bytes.configure(text="-")
        self.stat_files.configure(text="-")
        self._draw_breakdown()
        self.clean_status.configure(text=message, text_color=BAD)
        self._update_selinfo()

    def _open_recycle_bin(self):
        try:
            os.startfile("shell:RecycleBinFolder")
        except Exception:
            pass

    def _check_leftovers(self):
        def work():
            found = cleaner.find_own_leftovers()
            self._post(lambda: self._leftovers_found(found))

        threading.Thread(target=work, daemon=True).start()

    def _leftovers_found(self, found):
        if self._closed:
            return
        from tkinter import messagebox
        if not found:
            messagebox.showinfo(
                "KYRO",
                "No verified KYRO leftover folders found.\nFolders without "
                "a KYRO stamp are never touched.",
                parent=self.root)
            return
        total = sum(b for _p, b, _t in found)
        names = "\n".join("  - " + os.path.basename(p) for p, _b, _t in found)
        if not messagebox.askyesno(
                "KYRO",
                "Verified KYRO leftovers from earlier runs:\n\n%s\n\n%d "
                "folders, %s total.\n\nRemove them now?"
                % (names, len(found), cleaner.human(total)),
                parent=self.root):
            return
        removed = cleaner.remove_verified_leftovers([p for p, _b, _t in found])
        line = "removed %d verified leftover folders (%s)" % (
            removed, cleaner.human(total))
        self._log(line)
        self.settings_state.configure(text=line, text_color=GOOD)

    def _idle_sub(self):
        return ("%s  •  %s" % ("Admin" if self.admin else "Standard user",
                               locale_time()))

    def _clean_run(self):
        if self._busy:
            return
        sel_all = [c for c in self.clean_cats
                   if self.clean_vars[c.key].get()
                   and (self.admin or not c.admin)]
        if not sel_all:
            self.clean_status.configure(text="nothing selected", text_color=BAD)
            return
        # only categories from a complete scan may clean, from that index
        sel, stale = [], []
        for c in sel_all:
            idx = self._pending.get(c.key)
            if idx is not None and cleaner.cleanable_status(idx.status):
                sel.append(c)
            else:
                stale.append(c.label)
        if stale:
            self.clean_status.configure(
                text="rescan needed for: %s" % ", ".join(stale), text_color=BAD)
            return
        file_sel = [c for c in sel if c.kind != "recyclebin"]
        recycle_sel = any(c.kind == "recyclebin" for c in sel)
        from tkinter import messagebox
        # running browsers are skipped, never force-quit
        if any(c.key == "browser" for c in file_sel):
            running = cleaner.browser_processes()
            if running:
                names = ", ".join(sorted({p[2] for p in running}))
                if not messagebox.askyesno(
                        "KYRO",
                        "%s is running. Its cache stays untouched while it runs."
                        "\n\nClean the other selected categories and skip the "
                        "%s cache?" % (names, names), parent=self.root):
                    self._discard_pending(
                        "clean cancelled - nothing was removed")
                    return
                file_sel, skipped_labels = cleaner.skip_running_browsers(
                    file_sel, running)
                self._log("skipped while running: " + ", ".join(skipped_labels))
                self.clean_vars["browser"].set(False)
        # freeze the reviewed candidates before asking
        frozen = [(c, list(self._pending[c.key].candidates)) for c in file_sel]
        recycle_info = cleaner.recycle_drives() if recycle_sel else []
        if frozen:
            n_files = sum(len(cands) for _c, cands in frozen)
            est = sum(cand.size for _c, cands in frozen for cand in cands)
            names = "\n".join("  - " + c.label for c, _cands in frozen)
            partial_names = [c.label for c, _cd in frozen
                                 if self._pending[c.key].status == "partial"]
            if partial_names:
                names += ("\n\nScan was incomplete for: %s - only the "
                            "reviewed files will be removed.") % ", ".join(partial_names)
            if not messagebox.askyesno(
                    "KYRO",
                    "Remove the reviewed files now?\n\n%s\n\n%d files, %s "
                    "(logical sizes). Files changed since the scan will be "
                    "skipped.\nThis cannot be undone."
                    % (names, n_files, cleaner.human(est)),
                    parent=self.root):
                self._discard_pending("clean cancelled - scan again to clean")
                return
        if recycle_sel:
            fresh_items = sum(i for _d, i, _s in recycle_info)
            fresh_bytes = sum(s for _d, _i, s in recycle_info)
            drives_txt = ", ".join("%s (%d items, %s)" % (
                d, i, cleaner.human(s)) for d, i, s in recycle_info) or "no drives"
            if not messagebox.askyesno(
                    "KYRO",
                    "Empty the Recycle Bin now?\n\n%s\n\n%d items, %s.\nThis "
                    "permanently deletes them and cannot be undone."
                    % (drives_txt, fresh_items, cleaner.human(fresh_bytes)),
                    parent=self.root):
                if messagebox.askyesno(
                        "KYRO", "Open the Recycle Bin in Explorer instead?",
                        parent=self.root):
                    self._open_recycle_bin()
                self._discard_pending("clean cancelled - nothing was removed")
                return
        drives = sorted({os.path.splitdrive(cand.path)[0]
                         for _c, cands in frozen for cand in cands})
        drives = [d for d in drives if d]
        before_free = {}
        for d in drives:
            try:
                before_free[d] = shutil.disk_usage(d + "\\").free
            except Exception:
                pass
        self._busy = True
        self._set_status("Cleaning", "manual run")
        self.clean_status.configure(text="cleaning...", text_color=SOFT)
        self._clean_buttons(False)
        self._set_clean_lock(True)

        def work():
            removed = freed = errors = 0
            skipped, reasons = [], {}
            for c, cands in frozen:
                try:
                    out = c.clean_candidates(cands, skipped)
                except Exception:
                    errors += 1
                    continue
                removed += out["removed"]
                freed += out["freed"]
                errors += out["errors"]
                for _p, r in out["skipped"]:
                    reasons[r] = reasons.get(r, 0) + 1
            recycle_state, recycle_removed, recycle_freed = None, 0, 0
            if recycle_sel:
                try:
                    recycle_removed, recycle_freed, _rerr, recycle_state = \
                        cleaner.empty_recycle()
                except Exception:
                    recycle_state = "failed"
            holders = cleaner.file_holders(skipped) if skipped else []
            deltas = {}
            for d, before in before_free.items():
                try:
                    deltas[d] = shutil.disk_usage(d + "\\").free - before
                except Exception:
                    pass
            self._post(lambda: self._clean_done(
                removed, freed, errors, reasons, holders, deltas,
                recycle_state, recycle_removed, recycle_freed))

        threading.Thread(target=work, daemon=True).start()

    def _clean_done(self, removed, freed, errors, reasons=None, holders=None,
                    deltas=None, recycle_state=None, recycle_removed=0,
                    recycle_freed=0):
        reasons = reasons or {}
        line = "manual: removed %d files (%s logical size)" % (
            removed, cleaner.human(freed))
        if recycle_state:
            line += " \u00b7 recycle bin: %s" % recycle_state
            if recycle_removed:
                line += " (%d items, %s)" % (recycle_removed,
                                              cleaner.human(recycle_freed))
        if errors:
            friendly = {"locked": "in use", "changed": "changed since scan",
                        "missing": "already gone", "protected": "read-only",
                        "link": "link", "outside": "outside approved folders",
                        "excluded": "active app folder", "ineligible": "not eligible"}
            detail = ", ".join("%d %s" % (n, friendly.get(r, r))
                               for r, n in sorted(reasons.items()))
            line += " \u00b7 %d skipped (%s)" % (errors, detail)
        partial = bool(errors) or recycle_state in ("failed", "partial")
        self.clean_status.configure(
            text=line, text_color=WARN if partial else GOOD)
        self._log(line)
        for d in sorted(deltas or {}):
            delta = deltas[d]
            self._log("drive %s free space %s %s (observed)" % (
                d, "increased by" if delta >= 0 else "decreased by",
                cleaner.human(abs(delta))))
        self._busy = False
        self._clean_buttons(True)
        self._set_clean_lock(False)
        self._set_status("Ready", self._idle_sub())
        settings.record_last_cleanup(self.cfg, removed + recycle_removed,
                                     freed + recycle_freed)
        self.stat_lastline.configure(text=self._last_run_text())
        self._pending = {}
        if holders:
            self._log("skipped files held by: " + ", ".join(holders))
            from tkinter import messagebox
            messagebox.showwarning(
                "KYRO",
                "Some files were skipped because these applications are "
                "using them:\n\n" + "\n".join("  - " + h for h in holders) +
                "\n\nClose them, scan again, then clean to remove those files.",
                parent=self.root)
        self.root.after(650, self._clean_scan)

    # ---------------------------------------------------------------- memory
    def _build_memory(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent", corner_radius=0)
        self.pages["memory"] = page
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(20, 16))
        self._page_head(
            body, "Memory manager",
            "Monitor and manage system memory")

        scroll = ctk.CTkScrollableFrame(
            body, fg_color="transparent", scrollbar_button_color=SURFACE_ALT,
            scrollbar_button_hover_color=LINE)
        scroll.pack(fill="both", expand=True, pady=(14, 0))

        card = self._card(scroll)
        card.pack(fill="x")
        grow = ctk.CTkFrame(card, fg_color="transparent")
        grow.pack(fill="x", padx=20, pady=18)
        self.gauge = tk.Canvas(grow, width=176, height=176, bg=SURFACE,
                               highlightthickness=0, bd=0)
        self.gauge.pack(side="left")
        stats = ctk.CTkFrame(grow, fg_color="transparent")
        stats.pack(side="left", fill="both", expand=True, padx=(24, 0))

        def stat(title):
            ctk.CTkLabel(stats, text=title, font=TINY, text_color=MUTED,
                         anchor="w").pack(fill="x", pady=(10, 0))
            lbl = ctk.CTkLabel(stats, text="-", font=MONO_L, text_color=TEXT,
                               anchor="w")
            lbl.pack(fill="x")
            return lbl

        self.mem_total = stat("Total")
        self.mem_used = stat("In use")
        self.mem_free = stat("Available")

        card = self._card(scroll)
        card.pack(fill="x", pady=(12, 0))
        ctk.CTkLabel(card, text="Operations", font=_f(9),
                     text_color=MUTED, anchor="w").pack(
            fill="x", padx=16, pady=(16, 4))
        for line in (
                "Trim process working sets (EmptyWorkingSet)",
                "Purge the standby memory list - admin only (NtSetSystemInformation)",
                "Flush the system file cache - admin only (SetSystemFileCacheSize)"):
            ctk.CTkLabel(card, text=line, font=TINY, text_color=SECONDARY,
                         anchor="w", justify="left").pack(
                fill="x", padx=16, pady=(0, 3))
        self.mem_note = ctk.CTkLabel(
            card, text="", font=TINY, text_color=MUTED, anchor="w",
            justify="left", wraplength=620)
        self.mem_note.pack(fill="x", padx=16, pady=(10, 4))
        ctk.CTkLabel(
            card, text="Windows manages memory automatically; manual trimming "
                       "can temporarily reduce performance, and more free RAM "
                       "does not always mean a faster PC. Protected processes "
                       "cannot be opened and are skipped.",
            font=TINY, text_color=MUTED, anchor="w", justify="left",
            wraplength=620).pack(fill="x", padx=16, pady=(0, 14))

        bar = ctk.CTkFrame(body, fg_color="transparent")
        bar.pack(fill="x", pady=(12, 0))
        self.mem_btn = self._button(bar, "Free memory", self._mem_clean,
                                    primary=True, width=160, height=38)
        self.mem_btn.pack(side="right")
        self.mem_refresh_btn = self._button(bar, "Refresh", self._mem_refresh,
                                            width=118, height=38)
        self.mem_refresh_btn.pack(side="right", padx=(6, 0))
        self.mem_status = ctk.CTkLabel(bar, text="ready", font=TINY,
                                       text_color=MUTED, anchor="w",
                                       justify="left", wraplength=560)
        self.mem_status.pack(side="left")

        self._mem_refresh()
        self._page_scrollers["memory"] = getattr(scroll, "_parent_canvas", scroll)

    def _draw_gauge(self, pct_text, fraction):
        if getattr(self, "gauge", None) is None:
            return
        cv = self.gauge
        try:
            cv.delete("gauge")
            cv.create_arc(14, 14, 162, 162, start=90, extent=-270,
                          style="arc", outline=theme.SELECTED, width=12,
                          tags="gauge")
            if fraction > 0:
                cv.create_arc(14, 14, 162, 162, start=90,
                              extent=-270 * max(0.0, min(1.0, fraction)),
                              style="arc", outline=TEXT, width=12,
                              tags="gauge")
            cv.create_text(88, 84, text=pct_text, fill=TEXT, tags="gauge",
                           font=_f(24, True, mono=True))
            cv.create_text(88, 112, text="in use", fill=MUTED, tags="gauge",
                           font=_f(10))
        except Exception:
            pass

    def _mem_refresh(self):
        if self._closed:
            return
        total, avail = memory.memory_stats() or (0, 0)
        used = max(0, total - avail)
        self.mem_total.configure(text=memory.human(total) if total else "-")
        self.mem_used.configure(text=memory.human(used) if total else "-")
        self.mem_free.configure(text=memory.human(avail) if total else "-")
        if total:
            pct = int(round(used * 100.0 / total))
            self._draw_gauge("%d%%" % pct, used / total)
            self.mem_note.configure(
                text="%d%% in use - %s available of %s" % (
                    pct, memory.human(avail), memory.human(total)))
        else:
            self._draw_gauge("-", 0)
            self.mem_note.configure(text="memory stats unavailable")

    def _mem_tick(self):
        self._mem_job = None
        if self._closed or getattr(self, "_tab", "clean") != "memory":
            return
        self._mem_refresh()
        self._mem_job = self.root.after(2500, self._mem_tick)

    def _mem_clean(self):
        if self._mem_busy:
            return
        self._mem_busy = True
        self.mem_btn.configure(state="disabled", text="Freeing")
        self.mem_refresh_btn.configure(state="disabled")
        self.mem_status.configure(text="trimming working sets ...",
                                  text_color=MUTED)
        self._set_status("Freeing memory",
                         "working sets, standby list, file cache")
        self._log("memory pass started")

        def work():
            result = memory.clean()
            self._post(lambda: self._mem_done(result))

        threading.Thread(target=work, daemon=True).start()

    def _mem_done(self, result):
        self._mem_busy = False
        if self._closed:
            return
        self.mem_btn.configure(state="normal", text="Free memory")
        self.mem_refresh_btn.configure(state="normal")
        self._mem_refresh()
        parts = ["trimmed %d processes (%d skipped)" % (
            result.get("trimmed", 0), result.get("skipped", 0))]
        parts.append("standby purged" if result.get("standby")
                     else "standby list not purged")
        parts.append("file cache flushed" if result.get("file_cache")
                     else "file cache not flushed")
        if result.get("measurable"):
            freed = result.get("freed") or 0
            if freed > 0:
                head = "available RAM up %s during pass" % memory.human(freed)
            elif freed < 0:
                head = "available RAM down %s during pass" % memory.human(-freed)
            else:
                head = "available RAM unchanged during pass"
            if not result.get("any_success"):
                head += " - no step reported success"
            color = GOOD if (result.get("any_success") and freed >= 0) else MUTED
        else:
            head = "RAM change not measured (stats unavailable)"
            color = BAD
        line = head + " - " + ", ".join(parts)
        if not self.admin and not (result.get("standby")
                                    and result.get("file_cache")):
            line += " - run as admin for standby + file cache"
        self.mem_status.configure(text=line, text_color=color)
        self._log(line)
        self._set_status("Ready", self._idle_sub())

    # ---------------------------------------------------------------- settings
    def _build_settings(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent", corner_radius=0)
        self.pages["settings"] = page
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=28, pady=(14, 12))
        self._page_head(body, "Preferences",
                        "Startup, tray, updates and about")

        scroll = ctk.CTkScrollableFrame(
            body, fg_color="transparent", scrollbar_button_color=SURFACE,
            scrollbar_button_hover_color=LINE)
        scroll.pack(fill="both", expand=True, pady=(12, 0))

        # startup
        card = self._card(scroll)
        card.pack(fill="x", pady=(0, 8))
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(top, text="Start with Windows", font=_f(10, True),
                     text_color=TEXT).pack(side="left")
        self.startup_var = tk.BooleanVar(value=bool(self.cfg.get("start_with_windows")))
        self.startup_switch = ctk.CTkSwitch(
            top, text="", variable=self.startup_var, command=self._toggle_startup,
            switch_width=50, switch_height=26, progress_color=SOFT,
            button_color=WHITE, button_hover_color=WHITE, fg_color=RAISED)
        self.startup_switch.pack(side="right")
        self.startup_note = ctk.CTkLabel(
            card, text="Logon task at standard privilege",
            font=TINY, text_color=MUTED, anchor="w", justify="left",
            wraplength=640)
        self.startup_note.pack(fill="x", padx=16, pady=(2, 8))

        # tray
        card = self._card(scroll)
        card.pack(fill="x", pady=(0, 8))
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(top, text="Close to tray", font=_f(10, True),
                     text_color=TEXT).pack(side="left")
        self.tray_var = tk.BooleanVar(value=bool(self.cfg.get("close_to_tray")))
        self.tray_switch = ctk.CTkSwitch(
            top, text="", variable=self.tray_var, command=self._toggle_tray,
            switch_width=50, switch_height=26, progress_color=SOFT,
            button_color=WHITE, button_hover_color=WHITE, fg_color=RAISED)
        self.tray_switch.pack(side="right")
        self.tray_note = ctk.CTkLabel(
            card, text="", font=TINY, text_color=MUTED, anchor="w",
            justify="left", wraplength=640)
        self.tray_note.pack(fill="x", padx=16, pady=(2, 8))

        # updates
        card = self._card(scroll)
        card.pack(fill="x", pady=(0, 8))
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(top, text="Check for updates", font=_f(10, True),
                     text_color=TEXT).pack(side="left")
        self.update_var = tk.BooleanVar(value=bool(self.cfg.get("check_for_updates", True)))
        self.update_switch = ctk.CTkSwitch(
            top, text="", variable=self.update_var, command=self._toggle_update_check,
            switch_width=50, switch_height=26, progress_color=SOFT,
            button_color=WHITE, button_hover_color=WHITE, fg_color=RAISED)
        self.update_switch.pack(side="right")
        self.update_note = ctk.CTkLabel(
            card, text="", font=TINY, text_color=MUTED, anchor="w",
            justify="left", wraplength=640)
        self.update_note.pack(fill="x", padx=16, pady=(2, 0))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(6, 8))
        self.update_check_btn = self._button(row, "Check now", self._check_now,
                                             width=124, height=34)
        self.update_check_btn.pack(side="left")

        # about
        card = self._card(scroll)
        card.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(card, text="About", font=_f(10, True), anchor="w",
                     text_color=TEXT).pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(card, text="KYRO %s — free and open-source PC cleaner "
                     "by ox0n.\nMIT License." % VERSION,
                     font=TINY, text_color=MUTED, anchor="w",
                     justify="left").pack(fill="x", padx=16, pady=(2, 0))
        repo_lbl = ctk.CTkLabel(card, text="github.com/account-IlIl/KYRO",
                                font=TINY, text_color=SECONDARY, anchor="w",
                                cursor="hand2")
        repo_lbl.pack(fill="x", padx=16, pady=(4, 0))
        repo_lbl.bind("<Button-1>", lambda _: self._open_repo())
        repo_lbl.bind("<Enter>", lambda _: repo_lbl.configure(text_color=TEXT))
        repo_lbl.bind("<Leave>", lambda _: repo_lbl.configure(text_color=MUTED))
        ctk.CTkLabel(card, text="Made by ox0n", font=TINY,
                     text_color=MUTED, anchor="w").pack(
            fill="x", padx=16, pady=(4, 4))
        self._button(card, "Check leftover KYRO files",
                     self._check_leftovers, width=210, height=34).pack(
            anchor="w", padx=16, pady=(0, 12))

        self.settings_state = ctk.CTkLabel(body, text="", font=TINY,
                                           text_color=MUTED, anchor="w")
        self.settings_state.pack(fill="x", pady=(6, 0))

        self._refresh_settings_ui()
        self._page_scrollers["settings"] = getattr(scroll, "_parent_canvas", scroll)

    def _build_disk(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent", corner_radius=0)
        self.pages["disk"] = page
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(20, 16))
        self._page_head(body, "Storage manager",
                        "Drives, largest files and optimization")

        scroll = ctk.CTkScrollableFrame(
            body, fg_color="transparent", scrollbar_button_color=SURFACE_ALT,
            scrollbar_button_hover_color=LINE)
        scroll.pack(fill="both", expand=True, pady=(14, 0))

        card = self._card(scroll)
        card.pack(fill="x")
        ctk.CTkLabel(card, text="Drive", font=_f(10, True), anchor="w",
                     text_color=TEXT).pack(fill="x", padx=16, pady=(12, 0))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(8, 0))
        values = [d["path"] for d in self.drives] or ["-"]
        self.disk_menu = ctk.CTkOptionMenu(
            row, values=values, width=156, height=38, corner_radius=8,
            font=MONO_B, fg_color=ENTRY_BG, button_color=RAISED,
            button_hover_color=LINE, text_color=TEXT, dropdown_fg_color=SURFACE,
            dropdown_hover_color=RAISED, dropdown_text_color=TEXT,
            command=self._on_disk_change)
        self.disk_menu.pack(side="left")
        self.disk_refresh = self._button(row, "Refresh", self._refresh_drives,
                                         width=112, height=38)
        self.disk_refresh.pack(side="left", padx=(6, 0))
        self.disk_scan_btn = self._button(row, "Scan disk", self._scan_disk,
                                          width=134, height=38)
        self.disk_scan_btn.pack(side="right")
        self.disk_opt_btn = self._button(row, "Optimize", self._optimize_click,
                                         width=128, height=38)
        self.disk_opt_btn.pack(side="right", padx=(0, 6))
        self.disk_stats = ctk.CTkLabel(card, text="", font=MONO,
                                       text_color=SOFT, anchor="w")
        self.disk_stats.pack(fill="x", padx=16, pady=(8, 0))
        self.disk_bar = ctk.CTkProgressBar(card, height=8, fg_color=RAISED,
                                           progress_color=WHITE)
        self.disk_bar.set(0)
        self.disk_bar.pack(fill="x", padx=16, pady=(6, 0))
        self.disk_result = ctk.CTkLabel(card, text="", font=TINY,
                                        text_color=MUTED, anchor="w",
                                        justify="left", wraplength=620)
        self.disk_result.pack(fill="x", padx=16, pady=(6, 12))

        card = self._card(scroll)
        card.pack(fill="x", pady=(12, 0))
        self._section_label(card, "Largest files")
        files_box = ctk.CTkFrame(card, fg_color="transparent")
        files_box.pack(fill="x", padx=12)
        self.big_file_btns = [self._big_row(files_box) for _ in range(8)]

        self._section_label(card, "Largest folders")
        dirs_box = ctk.CTkFrame(card, fg_color="transparent")
        dirs_box.pack(fill="x", padx=12)
        self.big_dir_btns = [self._big_row(dirs_box) for _ in range(6)]

        self.big_note = ctk.CTkLabel(
            card, text="scan disk to list the biggest files and folders",
            font=TINY, text_color=MUTED, anchor="w", justify="left",
            wraplength=620)
        self.big_note.pack(fill="x", padx=16, pady=(4, 12))

        self._refresh_disk_ui()
        self._page_scrollers["disk"] = getattr(scroll, "_parent_canvas", scroll)

    def _section_label(self, parent, text):
        wrap = ctk.CTkFrame(parent, fg_color="transparent")
        wrap.pack(fill="x", padx=16, pady=(8, 2))
        ctk.CTkLabel(wrap, text=text, font=_f(9),
                     text_color=MUTED, anchor="w").pack(side="left")
        ctk.CTkLabel(wrap, text="click a row to open", font=TINY,
                     text_color=MUTED, anchor="e").pack(side="right")

    def _big_row(self, parent):
        btn = ctk.CTkButton(
            parent, text="-", anchor="w", height=30, corner_radius=4,
            fg_color="transparent", hover_color=RAISED, text_color=SOFT,
            font=_f(10, mono=True), command=lambda: None)
        btn._target = ""
        btn.configure(command=lambda b=btn: self._reveal_target(b))
        return btn

    def _reveal_target(self, btn):
        path = getattr(btn, "_target", "")
        if not path:
            return
        try:
            if os.path.isdir(path):
                os.startfile(path)
            else:
                subprocess.Popen(["explorer", "/select,", path])
        except Exception:
            pass

    def _clear_big(self):
        for btn in self.big_file_btns + self.big_dir_btns:
            btn._target = ""
            btn.configure(text="")
            if btn.winfo_manager():
                btn.pack_forget()

    def _refresh_settings_ui(self):
        self.startup_var.set(bool(self.cfg.get("start_with_windows")))
        entry = "enabled" if self.cfg.get("start_with_windows") else "off"
        if self.startup_kind == "task":
            how = "Logon task at standard privilege - no UAC prompt."
        elif self.startup_kind == "run":
            how = "HKCU Run entry - starts at sign-in."
        elif not self.startup_checked and self.cfg.get("start_with_windows"):
            how = "Checking the logon entry..."
        else:
            how = "No logon entry."
        self.startup_note.configure(text=how + "  current: " + entry)
        self.tray_var.set(bool(self.cfg.get("close_to_tray")) and TRAY_OK)
        tray_entry = "enabled" if (self.cfg.get("close_to_tray") and TRAY_OK) else "off"
        self.tray_note.configure(
            text="X hides KYRO to the notification area. Right-click the tray "
                 "icon and pick Exit to fully close.  current: " + tray_entry)
        if not TRAY_OK:
            self.tray_switch.configure(state="disabled")
            self.tray_note.configure(
                text="Tray support is not available in this build; X quits.")
        self.update_var.set(bool(self.cfg.get("check_for_updates", True)))
        if not self.cfg.get("check_for_updates", True):
            upd = "Update checks are off."
        elif self._update_checked_at:
            upd = "Last checked %s  -  latest release %s." % (
                self._update_checked_at, self._update_latest or VERSION)
        else:
            upd = "Checked on launch against GitHub Releases."
        self.update_note.configure(text=upd)
        self.settings_state.configure(text="saved to " + settings.PATH)

    def _refresh_disk_ui(self):
        if getattr(self, "disk_menu", None) is None:
            return
        if self.drives:
            cur = self.cfg.get("disk") or self.drives[0]["path"]
            self.disk_menu.set(cur)
            self._show_drive_usage(cur)
            if not (self.disk_result.cget("text") or "").strip():
                self.disk_result.configure(
                    text="scan disk sizes cleaner roots and lists the biggest files")

    def _save(self):
        settings.save(self.cfg)

    def _toggle_startup(self):
        if self._startup_busy:
            return
        on = bool(self.startup_var.get())
        self._startup_busy = True
        self.startup_switch.configure(state="disabled")
        self.startup_note.configure(text="updating the logon entry...")

        def work():
            ok, err = settings.set_startup(on)
            kind = settings.startup_kind()
            self._post(lambda: self._startup_toggled(on, ok, err, kind))

        threading.Thread(target=work, daemon=True).start()

    def _startup_toggled(self, on, ok, err, kind):
        self._startup_busy = False
        self.startup_checked = True
        if self._closed:
            return
        self.startup_switch.configure(state="normal")
        if not ok:
            self.startup_var.set(bool(self.cfg.get("start_with_windows")))
            self.startup_note.configure(
                text="startup failed: " + (err or "unknown error"))
            return
        self.cfg["start_with_windows"] = on
        self._save()
        self.startup_kind = kind
        self._log("startup with Windows " + ("enabled" if on else "disabled"))
        self._refresh_settings_ui()

    def _toggle_tray(self):
        on = bool(self.tray_var.get()) and TRAY_OK
        self.cfg["close_to_tray"] = on
        self._save()
        self._log("close to tray " + ("enabled" if on else "disabled"))
        self._refresh_settings_ui()

    # ---------------------------------------------------------------- updates
    def _toggle_update_check(self):
        on = bool(self.update_var.get())
        self.cfg["check_for_updates"] = on
        self._save()
        self._log("update checks " + ("on" if on else "off"))
        self._refresh_settings_ui()
        if on:
            self._check_updates_async()

    def _check_now(self):
        self._check_updates_async(manual=True)

    def _check_updates_async(self, manual=False):
        if self._closed:
            return
        if not manual:
            if os.environ.get("KYRO_NO_UPDATE_CHECK"):
                return
            if not self.cfg.get("check_for_updates", True):
                return

        def work():
            try:
                # force=True: every launch revalidates via ETag (304 = free)
                info, latest, err = updater.check_for_update(
                    VERSION, settings.APP_DIR, force=True)
            except Exception as e:
                info, latest, err = None, None, str(e)
            self._update_latest = latest or ""
            self._update_checked_at = locale_date() + "  " + locale_time()
            if err and not info:
                self._post(lambda: self._update_check_failed(err, manual))
            elif info:
                self._post(lambda: self._show_update_dialog(info))
            elif manual:
                self._post(lambda: self._update_up_to_date(latest))

        threading.Thread(target=work, daemon=True,
                         name="kyro-update-check").start()

    def _update_check_failed(self, err, manual):
        if self._closed:
            return
        self._log("[update] check failed: %s" % err)
        self._refresh_settings_ui()
        if manual:
            from tkinter import messagebox
            messagebox.showwarning(
                "KYRO", "Update check failed:\n\n%s" % err, parent=self.root)

    def _update_up_to_date(self, latest):
        if self._closed:
            return
        self._refresh_settings_ui()
        from tkinter import messagebox
        text = "You're up to date.\n\nKYRO %s is the latest release." % VERSION
        if latest and latest != VERSION:
            text += "\n(latest: %s)" % latest
        messagebox.showinfo("KYRO", text, parent=self.root)

    def _show_update_dialog(self, info):
        if self._update_dialog is not None:
            try:
                self._update_dialog.lift()
                return
            except Exception:
                self._update_dialog = None
        win = ctk.CTkToplevel(self.root)
        self._update_dialog = win
        win.configure(bg=LINE)
        win.title("KYRO update available")
        win.transient(self.root)
        win.resizable(False, False)
        try:
            self.root.update_idletasks()
            rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
            rw, rh = self.root.winfo_width(), self.root.winfo_height()
            x = max(0, rx + (rw - 660) // 2)
            y = max(0, ry + (rh - 340) // 2)
            win.geometry("660x340+%d+%d" % (x, y))
        except Exception:
            win.geometry("660x340")

        outer = tk.Frame(win, bg=LINE)
        outer.pack(fill="both", expand=True)
        shell = ctk.CTkFrame(outer, fg_color=SURFACE, corner_radius=0)
        shell.pack(fill="both", expand=True, padx=1, pady=1)
        body = ctk.CTkFrame(shell, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(20, 18))

        ctk.CTkLabel(body, text="KYRO %s -> %s is available" % (VERSION, info.version),
                     font=_f(15, True), text_color=TEXT, anchor="w").pack(fill="x")
        ctk.CTkLabel(body, text=info.name or info.tag, font=TINY,
                     text_color=MUTED, anchor="w").pack(fill="x", pady=(2, 0))

        installed = updater.is_installed_for(sys.executable)
        frozen = updater.is_frozen()
        if installed:
            mode, primary_text = "setup", "Download & Install"
        elif frozen:
            mode, primary_text = "portable", "Download & Replace"
        else:
            mode, primary_text = "setup", "Download Installer"
        found = updater.asset_for(info, mode)
        size_txt = ""
        if found and found[1].get("size"):
            size_txt = "Download size: %.1f MB. " % (found[1]["size"] / 1e6)
        ctk.CTkLabel(body, text=size_txt + "Your settings and history are kept. "
                     "KYRO closes to finish updating - relaunch it when the "
                     "installer completes.",
                     font=TINY, text_color=MUTED, anchor="w", justify="left",
                     wraplength=500).pack(fill="x", pady=(8, 0))

        self._update_status_var = tk.StringVar(value="")
        ctk.CTkLabel(body, textvariable=self._update_status_var, font=TINY,
                     text_color=SOFT, anchor="w", justify="left",
                     wraplength=500).pack(fill="x", pady=(6, 0))
        self._update_bar = ctk.CTkProgressBar(
            body, height=8, fg_color=RAISED, progress_color=WHITE)
        self._update_bar.set(0)

        def close_dialog(cancel=False):
            if cancel:
                self._update_cancel.set()
            self._update_dialog = None
            try:
                win.destroy()
            except Exception:
                pass

        btns = ctk.CTkFrame(body, fg_color="transparent")
        btns.pack(side="bottom", fill="x", pady=(14, 0))
        buttons = []
        primary = self._button(
            btns, primary_text,
            lambda: self._start_update_download(info, mode),
            primary=True, width=176, height=38)
        primary.pack(side="left")
        buttons.append(primary)
        if installed and frozen:
            alt = self._button(btns, "Portable EXE instead",
                               lambda: self._start_update_download(info, "portable"),
                               width=184, height=38)
            alt.pack(side="left", padx=(6, 0))
            buttons.append(alt)

        def skip():
            updater.skip_version(settings.APP_DIR, info.version)
            self._log("[update] skipped version %s" % info.version)
            close_dialog()

        skip_btn = self._button(btns, "Skip this version", skip,
                                width=132, height=38)
        skip_btn.pack(side="left", padx=(6, 0))
        buttons.append(skip_btn)
        later_btn = self._button(btns, "Later", lambda: close_dialog(cancel=True),
                                 width=80, height=38)
        later_btn.pack(side="right")
        buttons.append(later_btn)
        self._update_buttons = buttons
        win.protocol("WM_DELETE_WINDOW", lambda: close_dialog(cancel=True))
        win.lift()
        win.after(80, lambda: _dark_titlebar(win))
        try:
            win.focus_force()
        except Exception:
            pass

    def _start_update_download(self, info, mode):
        self._update_cancel.clear()
        for b in getattr(self, "_update_buttons", []):
            try:
                b.configure(state="disabled")
            except Exception:
                pass
        try:
            self._update_bar.pack(fill="x", pady=(8, 0))
            self._update_bar.set(0)
            self._update_status_var.set("Downloading...")
        except Exception:
            pass

        def work():
            try:
                sums = updater.fetch_sums(info)
                if not sums:
                    raise RuntimeError(
                        "release has no SHA256SUMS.txt - download aborted")
                tmpdir = tempfile.mkdtemp(prefix="kyro-update-")

                def grab(kind):
                    found = updater.asset_for(info, kind)
                    if not found:
                        raise RuntimeError("release has no %s asset" % kind)
                    name, asset = found
                    dest = os.path.join(tmpdir, name)
                    sha = updater.download_asset(
                        asset["url"], dest, cancel=self._update_cancel,
                        progress_cb=lambda d, t: self._post(
                            lambda d=d, t=t: self._update_progress(d, t)))
                    expected = sums.get(name)
                    if not expected:
                        raise RuntimeError(
                            "no checksum for %s in SHA256SUMS.txt - aborted" % name)
                    if sha.lower() != expected.lower():
                        raise RuntimeError(
                            "checksum mismatch for %s - download aborted" % name)
                    return dest

                dest = grab(mode)
                self._post(lambda: self._apply_update(mode, dest))
            except InterruptedError:
                self._post(lambda: self._update_failed("download cancelled"))
            except Exception as e:
                self._post(lambda e=e: self._update_failed(str(e)))

        threading.Thread(target=work, daemon=True,
                         name="kyro-update-download").start()

    def _update_progress(self, done, total):
        try:
            if self._update_dialog is None:
                return
            if total:
                self._update_bar.set(done / total)
            text = "Downloading... %.1f MB" % (done / 1e6)
            if total:
                text += " / %.1f MB" % (total / 1e6)
            self._update_status_var.set(text)
        except Exception:
            pass

    def _update_failed(self, msg):
        if self._closed:
            return
        self._log("[update] failed: %s" % msg)
        try:
            if self._update_dialog is not None:
                self._update_status_var.set("Update failed: %s" % msg)
                self._update_bar.pack_forget()
                for b in getattr(self, "_update_buttons", []):
                    b.configure(state="normal")
        except Exception:
            pass

    def _apply_update(self, mode, path):
        win = getattr(self, "_update_dialog", None)
        self._update_dialog = None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
        if mode == "setup":
            self._log("[update] closing KYRO to launch the installer "
                      "(silent upgrade)...")
            self._quit()
            updater.launch_setup_installer(path)
        else:
            targets = updater.portable_targets(sys.executable)
            target = next(iter(targets.values()))
            try:
                updater.portable_replace({path: target}, os.getpid(), target)
                self._log("[update] portable update staged - KYRO will restart")
            except Exception as e:
                self._log("[update] portable replace failed to stage: %s" % e)
            self._quit()

    def _load_drive_usage(self):
        """Size the drives off the UI thread; a slow disk must not stall start."""
        roots = [d["path"] for d in self.drives]
        if not roots:
            return
        box = []
        lock = threading.Lock()
        state = {"done": 0}

        def one(path):
            u = settings.drive_usage(path)
            with lock:
                state["done"] += 1
                if u:
                    box.append(u)
                ready = state["done"] == len(roots)
            if ready:
                self._post(lambda: self._drives_loaded(list(box)))

        for r in roots:
            threading.Thread(target=one, args=(r,), daemon=True).start()

    def _drives_loaded(self, out):
        if self._closed:
            return
        if out:
            self.drives = out
        paths = [d["path"] for d in self.drives] or ["-"]
        try:
            self.disk_menu.configure(values=paths)
        except Exception:
            return
        if self.cfg.get("disk") not in paths:
            self.cfg["disk"] = self.drives[0]["path"] if self.drives else ""
            self._save()
        cur = self.cfg.get("disk") or paths[0]
        self.disk_menu.set(cur)
        self._show_drive_usage(cur)

    def _refresh_drives(self):
        self.drives = settings.drive_roots()
        self._clear_big()
        self.disk_result.configure(
            text="drive list refreshed - press scan disk to size it")
        self._load_drive_usage()

    def _on_disk_change(self, value):
        if value and value != "-":
            self.cfg["disk"] = value
            self._save()
            self._show_drive_usage(value)
            self._clear_big()
            self.big_note.configure(text="scan disk to list the biggest files and folders")
            self.disk_result.configure(text="ready to scan")

    def _show_drive_usage(self, path):
        d = next((x for x in self.drives if x["path"] == path), None)
        if not d:
            self.disk_stats.configure(text="drive unavailable")
            return
        pct = (d["used"] / d["total"] * 100.0) if d["total"] else 0
        bar = getattr(self, "disk_bar", None)
        if not d["total"]:
            if bar is not None:
                bar.set(0)
            self.disk_stats.configure(text="%s   measuring ..." % d["path"])
            return
        if bar is not None:
            bar.set(d["used"] / d["total"])
        self.disk_stats.configure(
            text="%s   total %s   used %s (%.0f%%)   free %s" % (
                d["path"], cleaner.human(d["total"]), cleaner.human(d["used"]),
                pct, cleaner.human(d["free"])))

    def _scan_disk(self):
        if self._busy:
            return
        path = self.cfg.get("disk") or (self.drives[0]["path"] if self.drives else "")
        if not path or path == "-":
            self.disk_result.configure(text="no drive selected")
            return
        self._busy = True
        self.disk_scan_btn.configure(state="disabled")
        self.disk_opt_btn.configure(state="disabled")
        self._show_drive_usage(path)
        self.disk_result.configure(
            text="scanning %s - cleaner roots, then the largest files "
                 "(up to %d s) ..." % (path, BIG_SCAN_SECONDS))
        drive = os.path.splitdrive(os.path.realpath(path))[0].upper()

        def work():
            total = files = 0
            hits = []
            for cat in self.clean_cats:
                if cat.kind == "recyclebin":
                    continue
                roots = []
                for r in cat.roots:
                    try:
                        if os.path.splitdrive(os.path.realpath(r))[0].upper() == drive:
                            roots.append(r)
                    except Exception:
                        pass
                if not roots:
                    continue
                c, b = cat.scan_roots(roots)
                if b:
                    hits.append((cat.label, b))
                total += b
                files += c
            big = ([], [], 0, False)
            try:
                big = cleaner.big_files(path, seconds=BIG_SCAN_SECONDS)
            except Exception:
                pass
            self._post(lambda: self._disk_done(path, total, files, hits, big))

        threading.Thread(target=work, daemon=True).start()

    def _disk_done(self, path, total, files, hits, big):
        self._busy = False
        self.disk_scan_btn.configure(state="normal")
        self.disk_opt_btn.configure(state="normal")
        listed = ", ".join("%s %s" % (name, cleaner.human(b)) for name, b in hits[:4])
        if len(hits) > 4:
            listed += ", +%d more" % (len(hits) - 4)
        self.disk_result.configure(
            text="%s  ->  %s reclaimable in cleaner roots (%d files)" % (
                path, cleaner.human(total), files) + ("\n" + listed if listed else ""))
        self._fill_big(big)
        self._log("disk scan %s: %s in cleaner roots (%d files)" % (
            path, cleaner.human(total), files))

    def _fill_big(self, big):
        def _fit(text, limit=96):
            if len(text) <= limit:
                return text
            head = (limit - 1) // 2
            return text[:head] + "\u2026" + text[-(limit - head - 1):]

        files_top, dirs_top, scanned, truncated = big
        for i, btn in enumerate(self.big_file_btns):
            if i < len(files_top):
                size, fp = files_top[i]
                btn._target = fp
                btn.configure(
                    text=_fit("%8s   %s   -   %s" % (
                        cleaner.human(size), os.path.basename(fp),
                        os.path.dirname(fp))),
                    text_color=SOFT)
                if not btn.winfo_manager():
                    btn.pack(fill="x")
            else:
                btn._target = ""
                btn.configure(text="", text_color=MUTED)
                if btn.winfo_manager():
                    btn.pack_forget()
        for i, btn in enumerate(self.big_dir_btns):
            if i < len(dirs_top):
                size, fp = dirs_top[i]
                btn._target = fp
                btn.configure(text=_fit("%8s   %s" % (cleaner.human(size), fp)),
                              text_color=SOFT)
                if not btn.winfo_manager():
                    btn.pack(fill="x")
            else:
                btn._target = ""
                btn.configure(text="", text_color=MUTED)
                if btn.winfo_manager():
                    btn.pack_forget()
        if scanned:
            note = "%s files measured" % "{:,}".format(scanned)
            if truncated:
                note += " - %d s cap reached, list is partial" % BIG_SCAN_SECONDS
            note += " - click a row to open"
        else:
            note = "no readable files found under this drive"
        self.big_note.configure(text=note)

    # ------------------------------------------------------------- optimize
    def _optimize_click(self):
        if self._defrag_proc is not None:
            self._stop_optimize()
            return
        self._optimize()

    def _optimize(self):
        if self._busy:
            self.disk_result.configure(text="scan in progress - wait for it to finish")
            return
        path = self.cfg.get("disk") or (self.drives[0]["path"] if self.drives else "")
        if not path or path == "-":
            self.disk_result.configure(text="no drive selected")
            return
        if not self.admin:
            self.disk_result.configure(
                text="optimization needs admin - press Run as admin on the CLEANER tab")
            from tkinter import messagebox as mb
            if mb.askyesno(
                    "KYRO",
                    "Disk optimization needs administrator rights.\n\n"
                    "Restart KYRO as admin now?",
                    parent=self.root):
                self._run_as_admin()
            return
        cmd = cleaner.optimize_command(path)
        if not cmd:
            self.disk_result.configure(
                text="optimization is for internal fixed drives only")
            return
        drive = os.path.splitdrive(os.path.abspath(path))[0].upper()
        from tkinter import messagebox
        if not messagebox.askyesno(
                "KYRO",
                "Optimize %s now?\n\nWindows defrag /O picks the right pass "
                "for the drive (defrag on a hard disk, retrim on an SSD). It "
                "can take several minutes and uses the disk heavily. STOP "
                "cancels it." % drive,
                parent=self.root):
            return
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="oem", errors="replace", bufsize=1,
                creationflags=0x08000000)
        except OSError as exc:
            code = getattr(exc, "winerror", None)
            denied = code in (5, 740) or "access is denied" in str(exc).lower()
            if denied:
                self.disk_result.configure(
                    text="optimize needs admin - press Run as admin on the CLEANER tab")
                from tkinter import messagebox as mb
                if mb.askyesno(
                        "KYRO",
                        "Windows blocked the defrag process (access denied).\n\n"
                        "Restart KYRO as admin now?",
                        parent=self.root):
                    self._run_as_admin()
            else:
                self.disk_result.configure(
                    text="optimize failed to start: " + (str(exc) or type(exc).__name__))
            return
        except Exception as exc:
            self.disk_result.configure(
                text="optimize failed to start: " + (str(exc) or type(exc).__name__))
            return
        self._defrag_proc = proc
        self._defrag_cancel = False
        self._busy = True
        self.disk_scan_btn.configure(state="disabled")
        self.disk_opt_btn.configure(text="Stop")
        self.disk_result.configure(text="optimizing %s ..." % drive)
        self._set_status("Optimizing", "%s - Windows defrag /O" % drive)
        self._log("disk optimize started on %s" % drive)

        def work():
            tail = ""
            try:
                for line in proc.stdout:
                    line = " ".join(str(line).split())
                    if line:
                        tail = (tail + " " + line)[-600:]
                        self._post(lambda l=line: self._optimize_line(l))
                code = proc.wait()
            except Exception as exc:
                code, tail = -1, str(exc)
            self._post(lambda: self._optimize_done(drive, code, tail))

        threading.Thread(target=work, daemon=True).start()

    def _stop_optimize(self):
        proc = self._defrag_proc
        if proc is None:
            return
        self._defrag_cancel = True
        try:
            proc.terminate()
        except Exception:
            pass
        self.disk_result.configure(text="stopping optimization ...")

    def _optimize_line(self, line):
        self.disk_result.configure(text=line[:160])

    def _optimize_done(self, drive, code, tail):
        self._defrag_proc = None
        self._busy = False
        self.disk_opt_btn.configure(text="Optimize", state="normal")
        self.disk_scan_btn.configure(state="normal")
        self._load_drive_usage()
        if self._defrag_cancel:
            line = "optimize %s stopped by user" % drive
            self.disk_result.configure(text=line)
        elif code == 0 and _defrag_denied(tail):
            line = "optimize needs admin - press Run as admin on the CLEANER tab"
            self.disk_result.configure(text=line)
            from tkinter import messagebox as mb
            if mb.askyesno(
                    "KYRO",
                    "Windows refused the defrag pass because KYRO is not "
                    "elevated.\n\nRestart KYRO as admin now?",
                    parent=self.root):
                self._log(line)
                self._defrag_cancel = False
                self._run_as_admin()
                return
        elif code == 0:
            line = "optimize %s finished - Windows reports the drive optimized" % drive
            self.disk_result.configure(text=line)
        else:
            line = "optimize %s exited %s%s" % (
                drive, code, (" - " + tail[:120]) if tail else "")
            self.disk_result.configure(text=line)
        self._log(line)
        self._defrag_cancel = False
        self._set_status("Ready", self._idle_sub())

    # ---------------------------------------------------------------- log
    def _build_log(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent", corner_radius=0)
        self.pages["log"] = page
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(20, 16))
        self._page_head(body, "Activity history",
                        "Cleanup, disk, memory and update events")

        box = self._card(body)
        box.pack(fill="both", expand=True, pady=(14, 0))
        head = ctk.CTkFrame(box, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(12, 0))
        self.log_view_lbl = ctk.CTkLabel(head, text="Timeline", font=_f(9),
                                         text_color=MUTED, anchor="w")
        self.log_view_lbl.pack(side="left")
        self.log_btn_raw = self._button(head, "Raw log",
                                        lambda: self._set_log_view("raw"),
                                        width=90, height=32)
        self.log_btn_raw.pack(side="right")
        self.log_btn_timeline = self._button(
            head, "Timeline", lambda: self._set_log_view("timeline"),
            width=90, height=32)
        self.log_btn_timeline.pack(side="right", padx=(0, 6))

        self.log_timeline = ctk.CTkScrollableFrame(
            box, fg_color="transparent", scrollbar_button_color=SURFACE_ALT,
            scrollbar_button_hover_color=LINE)
        self.log_timeline.pack(fill="both", expand=True, padx=8, pady=(8, 12))
        self._log_rows = []
        self._log_last_date = None

        self.log_box = ctk.CTkTextbox(box, fg_color=ENTRY_BG, border_width=1,
                                      border_color=LINE, corner_radius=6,
                                      text_color=SOFT, font=MONO, wrap="word",
                                      scrollbar_button_color=RAISED,
                                      scrollbar_button_hover_color=LINE)
        self.log_box.configure(state="disabled")

        bar = ctk.CTkFrame(body, fg_color="transparent")
        bar.pack(fill="x", pady=(10, 0))
        self._button(bar, "Clear log", self._clear_log, width=132, height=38).pack(
            side="left")
        self._button(bar, "Open settings folder", self._open_settings_dir,
                     width=204, height=38).pack(side="left", padx=(8, 0))

        for line in self.cfg.get("history") or []:
            self._append_log(line)
        self._set_log_view("timeline")
        self._page_scrollers["log"] = getattr(self.log_timeline, "_parent_canvas", self.log_timeline)

    def _set_log_view(self, mode):
        self._log_view = mode
        try:
            if mode == "raw":
                self.log_timeline.pack_forget()
                self.log_box.pack(fill="both", expand=True, padx=12, pady=(8, 12))
                self.log_box.see("end")
                self.log_view_lbl.configure(text="Raw log")
            else:
                self.log_box.pack_forget()
                self.log_timeline.pack(fill="both", expand=True, padx=8,
                                       pady=(8, 12))
                self.log_view_lbl.configure(text="Timeline")
            on = theme.SELECTED
            self.log_btn_timeline.configure(fg_color=on if mode == "timeline" else "transparent")
            self.log_btn_raw.configure(fg_color=on if mode == "raw" else "transparent")
        except Exception:
            pass

    def _append_log(self, line):
        box = self.log_box
        box.configure(state="normal")
        box.insert("end", line + "\n")
        total = int(box.index("end-1c").split(".")[0])
        if total > LOG_LINES:
            box.delete("1.0", "%d.0" % (total - LOG_LINES + 1))
        box.see("end")
        box.configure(state="disabled")
        self._append_timeline(line)

    def _append_timeline(self, line):
        tl = getattr(self, "log_timeline", None)
        if tl is None:
            return
        parts = line.split("  ", 2)
        if len(parts) >= 3:
            date, timestr, msg = parts[0], parts[1], parts[2]
        else:
            date, timestr, msg = "", "", line
        if date and date != getattr(self, "_log_last_date", None):
            heading = ctk.CTkLabel(tl, text=date, font=_f(10, True),
                                   text_color=TEXT, anchor="w",
                                   fg_color=theme.DENSE_SURFACE)
            heading.pack(fill="x", padx=8, pady=(10, 4))
            self._log_last_date = date
        low = msg.lower()
        if "freed" in low or "completed" in low or "purged" in low or "flushed" in low:
            color = GOOD
        elif any(w in low for w in ("skipped", "failed", "needs admin", "declined")):
            color = theme.WARNING
        else:
            color = MUTED
        row = ctk.CTkFrame(tl, fg_color=theme.DENSE_SURFACE)
        row.pack(fill="x", padx=8, pady=1)
        ctk.CTkLabel(row, text="●", font=_f(9), text_color=color,
                     fg_color=theme.DENSE_SURFACE).pack(
            side="left", padx=(2, 8))
        ctk.CTkLabel(row, text=timestr, font=TINY, text_color=MUTED,
                     anchor="w", width=74,
                     fg_color=theme.DENSE_SURFACE).pack(side="left")
        ctk.CTkLabel(row, text=msg, font=SMALL, text_color=SOFT, anchor="w",
                     justify="left", wraplength=600,
                     fg_color=theme.DENSE_SURFACE).pack(
            side="left", fill="x", expand=True)
        self._log_rows.append(row)
        while len(self._log_rows) > LOG_TIMELINE_ROWS:
            old = self._log_rows.pop(0)
            try:
                old.destroy()
            except Exception:
                pass
        try:
            tl._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass

    def _clear_log(self):
        self.cfg["history"] = []
        self._save()
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
        try:
            for child in list(self.log_timeline.winfo_children()):
                child.destroy()
        except Exception:
            pass
        self._log_rows = []
        self._log_last_date = None

    def _log(self, line):
        stamp = locale_date() + "  " + locale_time()
        settings.add_history(self.cfg, line, stamp)
        self._append_log("%s  %s" % (stamp, line))

    def _open_settings_dir(self):
        try:
            os.makedirs(settings.APP_DIR, exist_ok=True)
            os.startfile(settings.APP_DIR)
        except Exception:
            pass

    def _run_as_admin(self):
        if self.admin:
            return
        try:
            import kyro
            started = kyro.relaunch_elevated()
        except Exception:
            started = False
        if started:
            self._quit()
        else:
            self.clean_status.configure(text="elevation was declined",
                                        text_color=BAD)

    def _open_site(self):
        try:
            webbrowser.open("https://ox0n.cloud/")
        except Exception:
            pass

    # ---------------------------------------------------------------- loop
    def _post(self, fn):
        if self._closed:
            return
        self._ui_q.put(fn)

    def _drain(self):
        if self._closed:
            return
        got = 0
        while True:
            try:
                fn = self._ui_q.get_nowait()
            except queue.Empty:
                break
            got += 1
            try:
                fn()
            except Exception:
                pass
        delay = 40 if (self._busy or got) else 600
        if not self._closed:
            self._drain_job = self.root.after(delay, self._drain)

    # ---------------------------------------------------------------- welcome
    def _startup_migrate(self):
        """Ensure the logon task off the UI thread; log only when it changes."""
        if (self._closed or self._welcome is not None
                or self._startup_busy
                or not self.cfg.get("start_with_windows")):
            return
        before = self.startup_kind

        def work():
            kind = settings.migrate_startup()
            self._post(lambda: self._startup_migrated(before, kind))

        threading.Thread(target=work, daemon=True).start()

    def _startup_migrated(self, before, kind):
        if self._closed:
            return
        self.startup_checked = True
        self.startup_kind = kind
        self._refresh_settings_ui()
        if before != kind and kind == "task":
            self._log("startup task refreshed (standard privilege, no UAC prompt)")

    def _maybe_welcome(self):
        if not self.cfg.get("first_run", True):
            return
        self._welcome = Welcome(
            self.root, bool(self.cfg.get("start_with_windows")),
            bool(self.cfg.get("close_to_tray")), TRAY_OK,
            self._welcome_done, admin=self.admin)

    def _welcome_done(self, startup_on, tray_on):
        self._welcome = None
        self.cfg["start_with_windows"] = bool(startup_on)
        self.cfg["close_to_tray"] = bool(tray_on) and TRAY_OK
        self.cfg["first_run"] = False
        self._save()
        self.startup_kind = ""
        self.startup_checked = False
        self._log("intro shown - startup %s, close to tray %s" % (
            "on" if self.cfg["start_with_windows"] else "off",
            "on" if self.cfg["close_to_tray"] else "off"))
        self._refresh_settings_ui()
        self.startup_note.configure(text="updating the logon entry...")

        def work():
            ok, err = (settings.set_startup(bool(startup_on))
                       if sys.platform.startswith("win") else (True, ""))
            kind = settings.startup_kind()
            self._post(lambda: self._welcome_startup_done(
                bool(startup_on), ok, err, kind))

        threading.Thread(target=work, daemon=True).start()

    def _welcome_startup_done(self, on, ok, err, kind):
        if self._closed:
            return
        self.startup_checked = True
        if not ok:
            self.cfg["start_with_windows"] = False
            self._save()
            self.startup_kind = ""
            self._refresh_settings_ui()
            self.startup_note.configure(
                text="startup failed: " + (err or "unknown error"))
            return
        self.startup_kind = kind
        self._refresh_settings_ui()

    # ---------------------------------------------------------------- tray
    def _tray_ok(self):
        return TRAY_OK

    def _ensure_tray(self):
        if self._tray is not None:
            return
        if not TRAY_OK:
            raise RuntimeError("tray unavailable")
        tray = kyro_tray.Tray(asset("kyro.ico"), "KYRO - PC Cleaner",
                              lambda: self._post(self._show_window),
                              lambda: self._post(self._quit))
        if not tray.start():
            raise RuntimeError("tray failed to start")
        self._tray = tray

    def _show_window(self):
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
            _dark_titlebar(self.root)
        except Exception:
            pass

    def _hide_to_tray(self):
        self._save()
        try:
            self._ensure_tray()
        except Exception:
            self._quit()
            return
        self.root.withdraw()
        self._log("hidden to tray")

    def _quit(self):
        self._closed = True
        self._update_cancel.set()
        if getattr(self, "_bg_job", None):
            try:
                self.root.after_cancel(self._bg_job)
            except Exception:
                pass
            self._bg_job = None
        for attr in ("_drain_job", "_head_job"):
            job = getattr(self, attr, None)
            if job:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
                setattr(self, attr, None)
        proc = self._defrag_proc
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
            self._defrag_proc = None
        try:
            settings.save(self.cfg)
        except Exception:
            pass
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
            self._tray = None
        try:
            self.root.destroy()
        except Exception:
            pass

    def _on_close(self):
        if self.cfg.get("close_to_tray") and self._tray_ok():
            self._hide_to_tray()
        else:
            self._quit()


def run():
    root = ctk.CTk()
    root.withdraw()

    def launch():
        App(root)
        root.deiconify()
        root.lift()
        root.focus_force()
        _dark_titlebar(root)

    Splash(root, launch)
    try:
        root.mainloop()
    finally:
        try:
            root.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    run()
