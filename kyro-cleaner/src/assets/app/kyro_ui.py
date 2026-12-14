"""KYRO - CTheme shell for CustomTkinter.

Palette, fonts, backdrop, grid, cards and tab strip follow
E:\\Laced_Projects\\CTheme (Ink/Surface/Line/Text/Muted, Segoe UI + Consolas).
"""
import ctypes
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime

import customtkinter as ctk

try:
    import kyro_tray
except Exception:  # tray is optional
    kyro_tray = None

import kyro_cleaner as cleaner
import kyro_memory as memory
import kyro_settings as settings
import kyro_updater as updater

TRAY_OK = bool(kyro_tray and kyro_tray.available())

W, H = 1140, 880
MIN_W, MIN_H = 1000, 820
VERSION = "1.1.0"

LOG_LINES = 400          # widget keeps the last N lines, not the whole day
BIG_SCAN_SECONDS = 25    # large-file walk is time-boxed; disk stays responsive

# CTheme palette
INK = "#060608"
SURFACE = "#0f0f12"
SURFACE_ALT = "#16161a"
RAISED = "#1c1c21"
LINE = "#484852"
TEXT = "#f6f6f8"
MUTED = "#9898a4"
SOFT = "#cdcdd4"
GOOD = "#e6e6ec"
BAD = "#d4d4dc"
WHITE = "#ffffff"
ENTRY_BG = "#0a0a0d"

# One scale for every font and the fixed heights that hold text.
UI_SCALE = 1.15


def _f(size, bold=False, mono=False):
    fam = "Consolas" if mono else "Segoe UI"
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
    """Ask DWM for the dark caption CTheme uses (Win10 1809+ / Win11)."""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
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
                self.c.create_text(cx, 196, text="K Y R O", fill=TEXT,
                                   font=_f(46, True, mono=True))
            self.c.create_text(cx, 350, text="S Y S T E M   C L E A N E R",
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
            u32 = ctypes.windll.user32
            u32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                              ctypes.c_ssize_t]
            u32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
            u32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            u32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
            u32.SetLayeredWindowAttributes.argtypes = [
                ctypes.c_void_p, ctypes.c_uint32, ctypes.c_ubyte,
                ctypes.c_uint32]
            r, g, b = 255, 0, 255
            colorkey = r | (g << 8) | (b << 16)
            for widget in (self.win, self.c):
                hwnd = widget.winfo_id()
                style = u32.GetWindowLongPtrW(hwnd, -20)
                u32.SetWindowLongPtrW(hwnd, -20, style | 0x80000)
                u32.SetLayeredWindowAttributes(hwnd, colorkey, 0, 1)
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
        head.pack(fill="x", padx=26, pady=(22, 0))
        self._mark = photo("logo_66.png")
        if self._mark is not None:
            tk.Label(head, image=self._mark, bg=SURFACE, bd=0).pack(side="left")
        col = ctk.CTkFrame(head, fg_color="transparent")
        col.pack(side="left", padx=(14, 0))
        ctk.CTkLabel(col, text="WELCOME TO KYRO", font=_f(18, True, mono=True),
                     text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(col, text="Two defaults keep it cleaning in the background.",
                     font=TINY, text_color=MUTED).pack(anchor="w", pady=(2, 0))

        ctk.CTkFrame(shell, height=1, fg_color=LINE, corner_radius=0).pack(
            fill="x", padx=26, pady=(16, 0))

        body = ctk.CTkFrame(shell, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=26, pady=(10, 0))

        self.startup_var = tk.BooleanVar(value=bool(startup_on) and self.admin)
        startup_note = ("KYRO registers an admin logon task, so it opens at "
                        "sign-in without a UAC prompt, ready to scan and clean "
                        "when you ask.")
        if not self.admin:
            startup_note = ("Needs admin. Press RUN AS ADMIN on the CLEANER tab, then "
                            "turn it on in SETTINGS.")
        self._row(body, self.startup_var, "START WITH WINDOWS", startup_note,
                  self.admin)

        self.tray_var = tk.BooleanVar(value=bool(tray_on) and self.tray_ok)
        note = ("The X button hides KYRO to the notification area instead of "
                "quitting. Right-click the tray icon and pick Exit to fully "
                "close.")
        if not self.tray_ok:
            note = "Tray support is not available in this build; X quits."
        self._row(body, self.tray_var, "CLOSE TO TRAY", note, self.tray_ok)

        foot = ctk.CTkFrame(shell, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=26, pady=(8, 20))
        ctk.CTkLabel(foot, text="Both can be changed later in SETTINGS.",
                     font=TINY, text_color=MUTED).pack(side="left")
        ctk.CTkButton(foot, text="CONTINUE", command=self._finish, width=150,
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
        self.clean_size_lbls = {}
        self._clean_last = {}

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
        self._build_settings()
        self._build_log()
        self._switch_tab("clean")

        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.bind("<Configure>", self._on_configure)
        self.root.after(80, lambda: self._apply_head_art(self.root.winfo_width()))
        self.root.after(420, self._maybe_welcome)
        self.root.after(1200, self._startup_migrate)
        self.root.after(1500, self._self_clean)
        self.root.after(200, self._load_drive_usage)
        self.root.after(2500, self._check_updates_async)
        self._drain()
        self._log("session started")

    # ---------------------------------------------------------------- shell
    def _build_chrome(self):
        head = ctk.CTkFrame(self.root, height=134, fg_color=INK, corner_radius=0)
        head.pack(side="top", fill="x")
        head.pack_propagate(False)

        # art + text live on one canvas: no opaque widget boxes over the photo
        self.head_canvas = tk.Canvas(head, bg=INK, highlightthickness=0, bd=0)
        self.head_canvas.place(x=0, y=0, relwidth=1, relheight=1)
        try:
            hs = float(ctk.ScalingTracker.get_widget_scaling(self.root))
        except Exception:
            hs = 1.0
        px = lambda v: int(round(v * hs))
        self.head_canvas.create_text(px(28), px(14), anchor="nw", text="KYRO",
                                     fill=WHITE, font=_f(27, True, mono=True))
        self.head_canvas.create_text(px(30), px(64), anchor="nw",
                                     text="Free and completely open-source PC cleaner - by Synth",
                                     fill=SOFT, font=_f(10))
        self.crumb_id = self.head_canvas.create_text(
            px(30), px(100), anchor="nw", text="ACTIVE VIEW   /   CLEANER",
            fill=MUTED, font=_f(9, mono=True))

        # brand mark replaces the old status card; status text floats left of it
        self._px = px
        self._brand_photo = photo("logo_96.png")
        if self._brand_photo is not None:
            self.brand_id = self.head_canvas.create_image(
                0, 0, anchor="ne", image=self._brand_photo)
        else:
            self.brand_id = None
        self.status_id = self.head_canvas.create_text(
            0, 0, anchor="ne", text="READY", fill=TEXT,
            font=_f(11, True, mono=True))
        self.status_sub_id = self.head_canvas.create_text(
            0, 0, anchor="ne", text="", fill=MUTED,
            font=_f(9), width=px(360), justify="right")
        self._place_brand(self.root.winfo_width() or W)

        ctk.CTkFrame(self.root, height=1, fg_color=LINE, corner_radius=0).pack(
            side="top", fill="x")

        strip = ctk.CTkFrame(self.root, height=60, fg_color=SURFACE_ALT, corner_radius=0)
        strip.pack(side="top", fill="x")
        strip.pack_propagate(False)
        for i, (key, label) in enumerate((("clean", "CLEANER"),
                                          ("memory", "MEMORY"),
                                          ("settings", "SETTINGS"),
                                          ("log", "LOG"))):
            holder = ctk.CTkFrame(strip, fg_color="transparent", width=136,
                                  height=60, corner_radius=0)
            holder.pack(side="left", padx=(10 if i == 0 else 6, 0))
            holder.pack_propagate(False)
            btn = ctk.CTkButton(holder, text=label, width=136, height=44,
                                corner_radius=8, fg_color="transparent",
                                hover_color=RAISED, text_color=MUTED,
                                font=_f(9, True),
                                command=lambda k=key: self._switch_tab(k))
            btn.pack(side="top", pady=(6, 0))
            mark = ctk.CTkFrame(holder, height=2, fg_color=SURFACE_ALT,
                                corner_radius=0)
            mark.pack(side="bottom", fill="x", padx=8, pady=(0, 4))
            self.tab_btns[key] = btn
            self.tab_markers[key] = mark

        ctk.CTkFrame(self.root, height=1, fg_color=LINE, corner_radius=0).pack(
            side="top", fill="x")

        # footer: one clickable site link
        ctk.CTkFrame(self.root, height=1, fg_color=LINE, corner_radius=0).pack(
            side="bottom", fill="x")
        foot = ctk.CTkFrame(self.root, height=38, fg_color=SURFACE_ALT,
                            corner_radius=0)
        foot.pack(side="bottom", fill="x")
        foot.pack_propagate(False)
        self.foot_link = ctk.CTkLabel(foot, text="discord.teamlaced.org",
                                      font=_f(10, mono=True), text_color=MUTED,
                                      cursor="hand2")
        self.foot_link.pack(expand=True)
        self.foot_link.bind("<Button-1>", lambda _: self._open_site())
        self.foot_link.bind("<Enter>",
                            lambda _: self.foot_link.configure(text_color=WHITE))
        self.foot_link.bind("<Leave>",
                            lambda _: self.foot_link.configure(text_color=MUTED))

        self.content = ctk.CTkFrame(self.root, fg_color="transparent",
                                    corner_radius=0)
        self.content.pack(side="top", fill="both", expand=True)

    def _place_brand(self, w):
        """Pin the mark and the status text to the header's right edge."""
        w = int(w or 0)
        if w < 8:
            return
        px = self._px
        if self.brand_id is not None:
            self.head_canvas.coords(self.brand_id, w - px(28), px(20))
        edge = w - px(28) - (px(118) if self.brand_id is not None else 0)
        self.head_canvas.coords(self.status_id, edge, px(40))
        self.head_canvas.coords(self.status_sub_id, edge, px(66))

    def _apply_head_art(self, w):
        self._head_job = None
        w = int(w or 0)
        if w < 8 or w == self._head_w:
            return
        try:
            sc = float(ctk.ScalingTracker.get_widget_scaling(self.root))
        except Exception:
            sc = 1.0
        h = int(round(134 * sc))
        img = cover(photo("bg_head.png"), w, h)
        if img is None:
            return
        self._head_w = w
        self._head_photo = img
        self.head_canvas.delete("art")
        self.head_canvas.create_image(w // 2, h // 2, anchor="center",
                                      image=img, tags="art")
        self.head_canvas.tag_lower("art")
        self._place_brand(w)

    def _on_configure(self, event):
        if event.widget is not self.root:
            return
        w = event.width
        if w < 8:
            return
        self._place_brand(w)
        if w == self._head_w:
            return
        if self._head_job:
            try:
                self.root.after_cancel(self._head_job)
            except Exception:
                pass
        self._head_job = self.root.after(160, lambda: self._apply_head_art(w))

    def _switch_tab(self, key):
        self._tab = key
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
            btn.configure(fg_color=RAISED if on else "transparent",
                          text_color=WHITE if on else MUTED)
            self.tab_markers[k].configure(fg_color=WHITE if on else SURFACE_ALT)
        self.head_canvas.itemconfigure(self.crumb_id,
                                       text="ACTIVE VIEW   /   " + key.upper())
        if key == "memory":
            self._mem_refresh()
            self._mem_job = self.root.after(2500, self._mem_tick)
    def _set_status(self, main, sub=None):
        self.head_canvas.itemconfigure(self.status_id, text=main)
        if sub is not None:
            self.head_canvas.itemconfigure(self.status_sub_id, text=sub)

    def _page_head(self, page, title, desc):
        ctk.CTkLabel(page, text=title, font=_f(18, True),
                     text_color=WHITE).pack(anchor="w")
        ctk.CTkLabel(page, text=desc, font=SMALL, text_color=MUTED).pack(
            anchor="w", pady=(2, 0))
        ctk.CTkFrame(page, height=1, fg_color=LINE, corner_radius=0).pack(
            fill="x", pady=(8, 0))

    def _button(self, master, text, cmd, primary=False, width=0, height=38):
        kw = dict(text=text, command=cmd, height=height, corner_radius=8,
                  font=_f(10, True), border_spacing=6)
        if width:
            kw["width"] = width
        if primary:
            kw.update(fg_color=WHITE, hover_color="#dedee4", text_color=INK,
                      border_width=0)
        else:
            kw.update(fg_color="transparent", hover_color=RAISED,
                      text_color=TEXT, border_width=1, border_color=LINE)
        return ctk.CTkButton(master, **kw)

    def _card(self, master, **kw):
        return ctk.CTkFrame(master, fg_color=SURFACE, border_width=1,
                            border_color=LINE, corner_radius=10, **kw)

    # ---------------------------------------------------------------- cleaner
    def _build_cleaner(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent", corner_radius=0)
        self.pages["clean"] = page
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=28, pady=(18, 20))
        self._page_head(body, "CLEANER",
                        "Measure temp and cache locations, then delete only what you tick.")

        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x", pady=(12, 0))

        def stat(title, value_font):
            c = self._card(row, height=100)
            c.pack(side="left", fill="x", expand=True, padx=(0, 10))
            c.pack_propagate(False)
            ctk.CTkLabel(c, text=title, font=TINY, text_color=MUTED,
                         anchor="w").place(x=14, y=12)
            lbl = ctk.CTkLabel(c, text="-", font=value_font, text_color=TEXT,
                               anchor="w")
            lbl.place(x=14, y=38)
            return lbl

        self.stat_bytes = stat("RECLAIMABLE", MONO_L)
        self.stat_files = stat("FILES IN SCOPE", MONO_L)
        self.stat_last = stat("LAST RUN", _f(13, True, mono=True))
        self.stat_last.configure(text="never")

        card = self._card(body)
        card.pack(fill="both", expand=True, pady=(12, 0))
        scroll = ctk.CTkScrollableFrame(
            card, fg_color="transparent", scrollbar_button_color=SURFACE_ALT,
            scrollbar_button_hover_color=LINE)
        scroll.pack(fill="both", expand=True, padx=10, pady=8)

        for cat in self.clean_cats:
            line = ctk.CTkFrame(scroll, fg_color="transparent", height=38)
            line.pack(fill="x", pady=1, padx=4)
            var = tk.BooleanVar(value=cat.default)
            self.clean_vars[cat.key] = var
            name = cat.label + ("  [admin]" if cat.admin else "")
            cb = ctk.CTkCheckBox(line, text=name, variable=var, font=FONT,
                                 text_color=MUTED if cat.admin else SOFT,
                                 fg_color=WHITE, hover_color=SOFT,
                                 border_color=LINE, checkmark_color=INK,
                                 checkbox_width=20, checkbox_height=20,
                                 corner_radius=4)
            cb.pack(side="left")
            if cat.admin and not self.admin:
                var.set(False)
                cb.configure(state="disabled")
            size = ctk.CTkLabel(line, text="-", font=MONO_B, text_color=TEXT)
            size.pack(side="right")
            self.clean_size_lbls[cat.key] = size
            Tooltip(cb, cat.desc)

        bar = ctk.CTkFrame(body, fg_color="transparent")
        bar.pack(fill="x", pady=(10, 0))
        self.btn_all = self._button(bar, "ALL", lambda: self._clean_select(True),
                                    width=76, height=38)
        self.btn_all.pack(side="left")
        self.btn_none = self._button(bar, "NONE", lambda: self._clean_select(False),
                                     width=76, height=38)
        self.btn_none.pack(side="left", padx=(6, 0))
        self.clean_status = ctk.CTkLabel(bar, text="press SCAN to measure", font=TINY,
                                         text_color=MUTED, anchor="w")
        self.clean_status.pack(side="left", padx=(14, 0))
        self.clean_btn = self._button(bar, "CLEAN SELECTED", self._clean_run,
                                      primary=True, width=172, height=38)
        self.clean_btn.pack(side="right")
        self.scan_btn = self._button(bar, "SCAN", self._clean_scan, width=104,
                                     height=38)
        self.scan_btn.pack(side="right", padx=(6, 0))

        self.admin_link = None
        if not self.admin:
            self.admin_link = ctk.CTkButton(
                bar, text="RUN AS ADMIN", command=self._run_as_admin,
                width=168, height=38, corner_radius=8,
                font=_f(10, True), border_spacing=6,
                fg_color="transparent", hover_color=RAISED,
                text_color=WHITE, border_width=1, border_color=WHITE)
            self.admin_link.pack(side="right", padx=(0, 10))
        self.clean_btn.configure(state="disabled")

    def _clean_select(self, on):
        for cat in self.clean_cats:
            if cat.admin and not self.admin:
                continue
            self.clean_vars[cat.key].set(on)

    def _clean_buttons(self, on):
        state = "normal" if on else "disabled"
        for b in (self.scan_btn, self.clean_btn, self.btn_all, self.btn_none):
            try:
                b.configure(state=state)
            except Exception:
                pass

    def _clean_scan(self):
        if self._busy:
            return
        self._busy = True
        self._set_status("SCANNING", "read-only pass over cache roots")
        self.clean_status.configure(text="scanning...", text_color=SOFT)
        self._clean_buttons(False)

        def work():
            res, files = {}, 0
            for cat in self.clean_cats:
                try:
                    c, b = cat.scan()
                except Exception:
                    c, b = 0, 0
                res[cat.key] = (c, b)
                files += c
            self._post(lambda: self._clean_scan_done(res, files))

        threading.Thread(target=work, daemon=True).start()

    def _clean_scan_done(self, res, files):
        self._clean_last = res
        total = 0
        for cat in self.clean_cats:
            _c, b = res.get(cat.key, (0, 0))
            self.clean_size_lbls[cat.key].configure(text=cleaner.human(b))
            total += b
        self._last_total = total
        self.stat_bytes.configure(text=cleaner.human(total))
        self.stat_files.configure(text="{:,}".format(files))
        self.clean_status.configure(
            text="scan complete - %s reclaimable - tick what to remove"
                 % cleaner.human(total), text_color=GOOD)
        self._busy = False
        self._clean_buttons(True)
        self._set_status("READY", self._idle_sub())

    def _idle_sub(self):
        return ("%s  •  %s" % ("ADMIN" if self.admin else "STANDARD USER",
                               locale_time()))

    def _clean_run(self):
        if self._busy:
            return
        sel = [c for c in self.clean_cats
               if self.clean_vars[c.key].get() and (self.admin or not c.admin)]
        if not sel:
            self.clean_status.configure(text="nothing selected", text_color=BAD)
            return
        force_browsers = False
        if any(c.key == "browser" for c in sel):
            running = cleaner.browser_processes()
            if running:
                names = ", ".join(sorted({p[2] for p in running}))
                from tkinter import messagebox
                if messagebox.askyesno(
                        "KYRO",
                        "%s is running.\n\nForce-quit it and clean its cache?"
                        % names, parent=self.root):
                    force_browsers = True
                else:
                    sel = [c for c in sel if c.key != "browser"]
                    if not sel:
                        self.clean_status.configure(text="nothing selected",
                                                    text_color=BAD)
                        return
        est = sum(self._clean_last.get(c.key, (0, 0))[1] for c in sel)
        names = "\n".join("  - " + c.label for c in sel)
        from tkinter import messagebox
        extra = ("\n\nRunning browsers will be force-closed first."
                 if force_browsers else "")
        if not messagebox.askyesno("KYRO",
                                   "Delete these now?\n\n%s\n\nAbout %s will be freed. "
                                   "This cannot be undone.%s" % (names, cleaner.human(est),
                                                                extra),
                                   parent=self.root):
            return
        self._busy = True
        self._set_status("CLEANING", "manual run")
        self.clean_status.configure(text="cleaning...", text_color=SOFT)
        self._clean_buttons(False)

        def work():
            if force_browsers:
                killed, failed = cleaner.close_browsers()
                time.sleep(0.6)  # give the killed processes a moment
                self._post(lambda k=killed, f=failed: self._log(
                    "force-closed %d browser processes%s" % (
                        k, " (%d failed)" % f if f else "")))
            removed = freed = errors = 0
            skipped = []
            for c in sel:
                try:
                    r, f, e = c.clean(skipped)
                    removed += r
                    freed += f
                    errors += e
                except Exception:
                    errors += 1
            holders = cleaner.file_holders(skipped) if skipped else []
            self._post(lambda: self._clean_done(removed, freed, errors, "manual",
                                               holders))

        threading.Thread(target=work, daemon=True).start()

    def _clean_done(self, removed, freed, errors, source, holders=None):
        extra = "  (%d skipped/in use)" % errors if errors else ""
        line = "%s: freed %s from %d files%s" % (
            source, cleaner.human(freed), removed, extra)
        self.clean_status.configure(text=line, text_color=GOOD)
        self._log(line)
        self._busy = False
        self._clean_buttons(True)
        self._set_status("READY", self._idle_sub())
        self.stat_last.configure(text=locale_date() + "  " + locale_time())
        if holders:
            self._log("skipped files held by: " + ", ".join(holders))
            from tkinter import messagebox
            messagebox.showwarning(
                "KYRO",
                "Some files were skipped because these applications are "
                "using them:\n\n" + "\n".join("  - " + h for h in holders) +
                "\n\nClose them and clean again to remove those files.",
                parent=self.root)
        self.root.after(650, self._clean_scan)

    # ---------------------------------------------------------------- memory
    def _build_memory(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent", corner_radius=0)
        self.pages["memory"] = page
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=28, pady=(18, 20))
        self._page_head(
            body, "MEMORY",
            "Trim working sets, purge standby memory and flush the file cache.")

        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x", pady=(12, 0))

        def stat(title):
            c = self._card(row, height=100)
            c.pack(side="left", fill="x", expand=True, padx=(0, 10))
            c.pack_propagate(False)
            ctk.CTkLabel(c, text=title, font=TINY, text_color=MUTED,
                         anchor="w").place(x=14, y=12)
            lbl = ctk.CTkLabel(c, text="-", font=MONO_L, text_color=TEXT,
                               anchor="w")
            lbl.place(x=14, y=38)
            return lbl

        self.mem_total = stat("TOTAL RAM")
        self.mem_used = stat("IN USE")
        self.mem_free = stat("FREE")

        card = self._card(body)
        card.pack(fill="both", expand=True, pady=(12, 0))
        ctk.CTkLabel(card, text="WHAT THE PASS DOES", font=_f(9, True),
                     text_color=MUTED, anchor="w").pack(
            fill="x", padx=18, pady=(16, 4))
        for line in (
                "Trims every process working set (EmptyWorkingSet).",
                "Purges the standby list - admin only (NtSetSystemInformation).",
                "Flushes the system file cache - admin only (SetSystemFileCacheSize)."):
            ctk.CTkLabel(card, text=line, font=TINY, text_color=SOFT,
                         anchor="w", justify="left").pack(
                fill="x", padx=18, pady=(0, 3))
        self.mem_note = ctk.CTkLabel(
            card, text="", font=TINY, text_color=MUTED, anchor="w",
            justify="left", wraplength=1020)
        self.mem_note.pack(fill="x", padx=18, pady=(10, 4))
        ctk.CTkLabel(
            card, text="Windows reclaims memory on its own; this asks it to "
                       "do it now. Protected processes cannot be opened and "
                       "are skipped.",
            font=TINY, text_color=MUTED, anchor="w", justify="left",
            wraplength=1020).pack(fill="x", padx=18, pady=(0, 10))

        bar = ctk.CTkFrame(body, fg_color="transparent")
        bar.pack(fill="x", pady=(10, 0))
        self.mem_btn = self._button(bar, "FREE MEMORY", self._mem_clean,
                                    primary=True, width=172, height=38)
        self.mem_btn.pack(side="right")
        self.mem_refresh_btn = self._button(bar, "REFRESH", self._mem_refresh,
                                            width=112, height=38)
        self.mem_refresh_btn.pack(side="right", padx=(6, 0))
        self.mem_status = ctk.CTkLabel(bar, text="ready", font=TINY,
                                       text_color=MUTED, anchor="w",
                                       justify="left", wraplength=620)
        self.mem_status.pack(side="left")

        self._mem_refresh()

    def _mem_refresh(self):
        if self._closed:
            return
        total, avail = memory.memory_stats()
        used = max(0, total - avail)
        self.mem_total.configure(text=memory.human(total) if total else "-")
        self.mem_used.configure(text=memory.human(used) if total else "-")
        self.mem_free.configure(text=memory.human(avail) if total else "-")
        if total:
            pct = int(round(used * 100.0 / total))
            self.mem_note.configure(
                text="%d%% in use - %s available of %s" % (
                    pct, memory.human(avail), memory.human(total)))
        else:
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
        self.mem_btn.configure(state="disabled", text="FREEING...")
        self.mem_refresh_btn.configure(state="disabled")
        self.mem_status.configure(text="trimming working sets ...",
                                  text_color=MUTED)
        self._set_status("FREEING MEMORY",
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
        self.mem_btn.configure(state="normal", text="FREE MEMORY")
        self.mem_refresh_btn.configure(state="normal")
        self._mem_refresh()
        parts = ["trimmed %d processes" % result.get("trimmed", 0)]
        parts.append("standby purged" if result.get("standby")
                     else "standby skipped (needs admin)")
        parts.append("file cache flushed" if result.get("file_cache")
                     else "file cache skipped (needs admin)")
        line = "freed %s - %s" % (
            memory.human(result.get("freed", 0)), ", ".join(parts))
        if not self.admin:
            line += " - RUN AS ADMIN for standby + file cache"
        self.mem_status.configure(text=line, text_color=GOOD)
        self._log(line)
        self._set_status("READY", self._idle_sub())

    # ---------------------------------------------------------------- settings
    def _build_settings(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent", corner_radius=0)
        self.pages["settings"] = page
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=28, pady=(14, 12))
        self._page_head(body, "SETTINGS",
                        "Startup, drive selection and disk tools.")

        scroll = ctk.CTkScrollableFrame(
            body, fg_color="transparent", scrollbar_button_color=SURFACE,
            scrollbar_button_hover_color=LINE)
        scroll.pack(fill="both", expand=True, pady=(12, 0))

        # startup
        card = self._card(scroll)
        card.pack(fill="x", pady=(0, 8))
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(top, text="START WITH WINDOWS", font=_f(10, True),
                     text_color=TEXT).pack(side="left")
        self.startup_var = tk.BooleanVar(value=bool(self.cfg.get("start_with_windows")))
        self.startup_switch = ctk.CTkSwitch(
            top, text="", variable=self.startup_var, command=self._toggle_startup,
            switch_width=50, switch_height=26, progress_color=SOFT,
            button_color=WHITE, button_hover_color=WHITE, fg_color=RAISED)
        self.startup_switch.pack(side="right")
        self.startup_note = ctk.CTkLabel(
            card, text="Logon task with highest privileges.",
            font=TINY, text_color=MUTED, anchor="w")
        self.startup_note.pack(fill="x", padx=16, pady=(2, 8))

        # tray
        card = self._card(scroll)
        card.pack(fill="x", pady=(0, 8))
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(top, text="CLOSE TO TRAY", font=_f(10, True),
                     text_color=TEXT).pack(side="left")
        self.tray_var = tk.BooleanVar(value=bool(self.cfg.get("close_to_tray")))
        self.tray_switch = ctk.CTkSwitch(
            top, text="", variable=self.tray_var, command=self._toggle_tray,
            switch_width=50, switch_height=26, progress_color=SOFT,
            button_color=WHITE, button_hover_color=WHITE, fg_color=RAISED)
        self.tray_switch.pack(side="right")
        self.tray_note = ctk.CTkLabel(
            card, text="", font=TINY, text_color=MUTED, anchor="w",
            justify="left", wraplength=1000)
        self.tray_note.pack(fill="x", padx=16, pady=(2, 8))

        # updates
        card = self._card(scroll)
        card.pack(fill="x", pady=(0, 8))
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(top, text="CHECK FOR UPDATES", font=_f(10, True),
                     text_color=TEXT).pack(side="left")
        self.update_var = tk.BooleanVar(value=bool(self.cfg.get("check_for_updates", True)))
        self.update_switch = ctk.CTkSwitch(
            top, text="", variable=self.update_var, command=self._toggle_update_check,
            switch_width=50, switch_height=26, progress_color=SOFT,
            button_color=WHITE, button_hover_color=WHITE, fg_color=RAISED)
        self.update_switch.pack(side="right")
        self.update_note = ctk.CTkLabel(
            card, text="", font=TINY, text_color=MUTED, anchor="w",
            justify="left", wraplength=1000)
        self.update_note.pack(fill="x", padx=16, pady=(2, 0))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(6, 8))
        self.update_check_btn = self._button(row, "CHECK NOW", self._check_now,
                                             width=110, height=34)
        self.update_check_btn.pack(side="left")

        # disk
        card = self._card(scroll)
        card.pack(fill="x", pady=(0, 8))
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(top, text="DISK", font=_f(10, True),
                     text_color=TEXT).pack(side="left")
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
        self.disk_scan_btn = self._button(row, "SCAN DISK", self._scan_disk,
                                          width=124, height=38)
        self.disk_scan_btn.pack(side="right")
        self.disk_opt_btn = self._button(row, "OPTIMIZE", self._optimize_click,
                                         width=118, height=38)
        self.disk_opt_btn.pack(side="right", padx=(0, 6))
        self.disk_refresh = self._button(row, "REFRESH", self._refresh_drives,
                                         width=100, height=38)
        self.disk_refresh.pack(side="right", padx=(0, 6))
        self.disk_stats = ctk.CTkLabel(card, text="", font=MONO,
                                       text_color=SOFT, anchor="w")
        self.disk_stats.pack(fill="x", padx=16, pady=(6, 0))
        self.disk_result = ctk.CTkLabel(card, text="", font=TINY,
                                        text_color=MUTED, anchor="w",
                                        justify="left", wraplength=1020)
        self.disk_result.pack(fill="x", padx=16, pady=(0, 8))

        self._section_label(card, "LARGEST FILES")
        files_box = ctk.CTkFrame(card, fg_color="transparent")
        files_box.pack(fill="x", padx=12)
        self.big_file_btns = [self._big_row(files_box) for _ in range(8)]

        self._section_label(card, "LARGEST FOLDERS")
        dirs_box = ctk.CTkFrame(card, fg_color="transparent")
        dirs_box.pack(fill="x", padx=12)
        self.big_dir_btns = [self._big_row(dirs_box) for _ in range(6)]

        self.big_note = ctk.CTkLabel(
            card, text="scan disk to list the biggest files and folders",
            font=TINY, text_color=MUTED, anchor="w", justify="left",
            wraplength=1020)
        self.big_note.pack(fill="x", padx=16, pady=(4, 10))

        self.settings_state = ctk.CTkLabel(body, text="", font=TINY,
                                           text_color=MUTED, anchor="w")
        self.settings_state.pack(fill="x", pady=(6, 0))

        self._refresh_settings_ui()

    def _section_label(self, parent, text):
        wrap = ctk.CTkFrame(parent, fg_color="transparent")
        wrap.pack(fill="x", padx=16, pady=(8, 2))
        ctk.CTkLabel(wrap, text=text, font=_f(9, True),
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
            how = "Logon task with highest privileges - no UAC prompt."
        elif self.startup_kind == "run":
            how = "HKCU Run entry - Windows shows a UAC prompt at sign-in."
        elif not self.startup_checked and self.cfg.get("start_with_windows"):
            how = "Checking the logon entry..."
        else:
            how = "No logon entry."
        self.startup_note.configure(text=how + "  current: " + entry)
        if not self.admin:
            self.startup_switch.configure(state="disabled")
            self.startup_note.configure(
                text="Needs admin - press RUN AS ADMIN on the CLEANER tab.  current: "
                     + entry)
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
        if self.drives:
            cur = self.cfg.get("disk") or self.drives[0]["path"]
            self.disk_menu.set(cur)
            self._show_drive_usage(cur)
            if not self.disk_result.cget("text"):
                self.disk_result.configure(
                    text="scan disk sizes cleaner roots and lists the biggest files")
        self.settings_state.configure(text="saved to " + settings.PATH)

    def _save(self):
        settings.save(self.cfg)

    def _toggle_startup(self):
        if self._startup_busy:
            return
        on = bool(self.startup_var.get())
        if on and not self.admin:
            from tkinter import messagebox
            if messagebox.askyesno(
                    "KYRO",
                    "Starting with Windows needs administrator rights.\n\n"
                    "Restart KYRO as admin now?", parent=self.root):
                self._run_as_admin()
            else:
                self.startup_var.set(False)
            return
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
        win = tk.Toplevel(self.root)
        self._update_dialog = win
        win.configure(bg=LINE)
        win.title("KYRO update available")
        win.transient(self.root)
        win.resizable(False, False)
        try:
            self.root.update_idletasks()
            rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
            rw, rh = self.root.winfo_width(), self.root.winfo_height()
            x = max(0, rx + (rw - 560) // 2)
            y = max(0, ry + (rh - 330) // 2)
            win.geometry("560x330+%d+%d" % (x, y))
        except Exception:
            win.geometry("560x330")

        outer = tk.Frame(win, bg=LINE)
        outer.pack(fill="both", expand=True)
        shell = ctk.CTkFrame(outer, fg_color=SURFACE, corner_radius=0)
        shell.pack(fill="both", expand=True, padx=1, pady=1)
        body = ctk.CTkFrame(shell, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=26, pady=(20, 18))

        ctk.CTkLabel(body, text="KYRO %s -> %s is available" % (VERSION, info.version),
                     font=_f(15, True), text_color=TEXT, anchor="w").pack(fill="x")
        ctk.CTkLabel(body, text=info.name or info.tag, font=TINY,
                     text_color=MUTED, anchor="w").pack(fill="x", pady=(2, 0))

        installed = updater.is_installed()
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
            primary=True, width=180, height=38)
        primary.pack(side="left")
        buttons.append(primary)
        if installed and frozen:
            alt = self._button(btns, "Portable EXE instead",
                               lambda: self._start_update_download(info, "portable"),
                               width=190, height=38)
            alt.pack(side="left", padx=(6, 0))
            buttons.append(alt)

        def skip():
            updater.skip_version(settings.APP_DIR, info.version)
            self._log("[update] skipped version %s" % info.version)
            close_dialog()

        skip_btn = self._button(btns, "Skip this version", skip,
                                width=140, height=38)
        skip_btn.pack(side="left", padx=(6, 0))
        buttons.append(skip_btn)
        later_btn = self._button(btns, "Later", lambda: close_dialog(cancel=True),
                                 width=90, height=38)
        later_btn.pack(side="right")
        buttons.append(later_btn)
        self._update_buttons = buttons
        win.protocol("WM_DELETE_WINDOW", lambda: close_dialog(cancel=True))
        win.lift()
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
            targets = updater.portable_targets()
            target = targets[updater.PORTABLE_EXE]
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
        if not d["total"]:
            self.disk_stats.configure(text="%s   measuring ..." % d["path"])
            return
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
                c = b = 0
                for f in cleaner.iter_files(roots):
                    try:
                        b += os.path.getsize(f)
                        c += 1
                    except OSError:
                        pass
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
        files_top, dirs_top, scanned, truncated = big
        for i, btn in enumerate(self.big_file_btns):
            if i < len(files_top):
                size, fp = files_top[i]
                btn._target = fp
                btn.configure(
                    text="%8s   %s   -   %s" % (
                        cleaner.human(size), os.path.basename(fp),
                        os.path.dirname(fp)),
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
                btn.configure(text="%8s   %s" % (cleaner.human(size), fp),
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
                text="optimization needs admin - press RUN AS ADMIN on the CLEANER tab")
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
                    text="optimize needs admin - press RUN AS ADMIN on the CLEANER tab")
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
        self.disk_opt_btn.configure(text="STOP")
        self.disk_result.configure(text="optimizing %s ..." % drive)
        self._set_status("OPTIMIZING", "%s - Windows defrag /O" % drive)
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
        self.disk_opt_btn.configure(text="OPTIMIZE", state="normal")
        self.disk_scan_btn.configure(state="normal")
        self._load_drive_usage()
        if self._defrag_cancel:
            line = "optimize %s stopped by user" % drive
            self.disk_result.configure(text=line)
        elif code == 0 and _defrag_denied(tail):
            line = "optimize needs admin - press RUN AS ADMIN on the CLEANER tab"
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
        self._set_status("READY", self._idle_sub())

    # ---------------------------------------------------------------- log
    def _build_log(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent", corner_radius=0)
        self.pages["log"] = page
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=28, pady=(18, 20))
        self._page_head(body, "LOG", "Cleanup history, disk scans and optimizations.")

        box = self._card(body)
        box.pack(fill="both", expand=True, pady=(12, 0))
        self.log_box = ctk.CTkTextbox(box, fg_color=ENTRY_BG, border_width=1,
                                      border_color=LINE, corner_radius=6,
                                      text_color=SOFT, font=MONO, wrap="word",
                                      scrollbar_button_color=RAISED,
                                      scrollbar_button_hover_color=LINE)
        self.log_box.pack(fill="both", expand=True, padx=12, pady=12)
        self.log_box.configure(state="disabled")

        bar = ctk.CTkFrame(body, fg_color="transparent")
        bar.pack(fill="x", pady=(10, 0))
        self._button(bar, "CLEAR LOG", self._clear_log, width=124, height=38).pack(
            side="left")
        self._button(bar, "OPEN SETTINGS FOLDER", self._open_settings_dir,
                     width=214, height=38).pack(side="left", padx=(8, 0))

        for line in self.cfg.get("history") or []:
            self._append_log(line)

    def _append_log(self, line):
        box = self.log_box
        box.configure(state="normal")
        box.insert("end", line + "\n")
        total = int(box.index("end-1c").split(".")[0])
        if total > LOG_LINES:
            box.delete("1.0", "%d.0" % (total - LOG_LINES + 1))
        box.see("end")
        box.configure(state="disabled")

    def _log(self, line):
        stamp = locale_date() + "  " + locale_time()
        settings.add_history(self.cfg, line, stamp)
        self._append_log("%s  %s" % (stamp, line))

    def _clear_log(self):
        self.cfg["history"] = []
        self._save()
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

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
            webbrowser.open("https://discord.teamlaced.org")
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

    def _self_clean(self):
        """Drop stale _MEI* folders left in temp by crashed runs."""

        def work():
            try:
                dirs, freed = cleaner.clean_own_leftovers()
            except Exception:
                return
            if dirs:
                self._post(lambda: self._log(
                    "cleared %d leftover temp folders (%s)" % (
                        dirs, cleaner.human(freed))))

        threading.Thread(target=work, daemon=True).start()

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
            self._log("startup task refreshed (admin logon, no UAC prompt)")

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
