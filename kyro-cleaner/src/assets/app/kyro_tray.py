"""Notification-area icon, ctypes only (replaces the pystray + Pillow pair)."""
import ctypes
import os
import sys
import threading
from ctypes import wintypes

IS_WIN = sys.platform.startswith("win")

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_APP = 0x8000
TRAY_CALLBACK = WM_APP + 1

NIM_ADD = 0
NIM_DELETE = 2
NIF_MESSAGE = 0x1
NIF_ICON = 0x2
NIF_TIP = 0x4

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x10
MF_STRING = 0x0
TPM_RETURNCMD = 0x100
TPM_RIGHTBUTTON = 0x2

ID_OPEN = 1
ID_EXIT = 2

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_byte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


def available():
    return IS_WIN


class Tray:
    """One icon, an Open and an Exit menu entry. Runs on its own thread."""

    CLASS_NAME = "KYROTrayWnd"

    def __init__(self, icon_path, tip, on_open, on_exit):
        self.icon_path = icon_path or ""
        self.tip = (tip or "KYRO")[:127]
        self._open = on_open
        self._exit = on_exit
        self._hwnd = None
        self._thread = None
        self._ready = threading.Event()
        self._proc = None            # keeps the WNDPROC alive
        self._cb = None
        self._icon = None

    def start(self):
        if not IS_WIN or not os.path.exists(self.icon_path):
            return False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(3.0)
        return self._hwnd is not None

    def stop(self):
        hwnd = self._hwnd
        if hwnd:
            try:
                ctypes.windll.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass

    # ------------------------------------------------------------------ thread
    def _run(self):
        try:
            self._create()
            self._loop()
        except Exception:
            self._hwnd = None
        finally:
            self._ready.set()

    def _create(self):
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        shell = ctypes.windll.shell32

        u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                       wintypes.WPARAM, wintypes.LPARAM]
        u32.DefWindowProcW.restype = ctypes.c_ssize_t
        u32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        u32.CreateWindowExW.restype = wintypes.HWND
        u32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR,
                                   wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                   wintypes.UINT]
        u32.LoadImageW.restype = wintypes.HANDLE
        u32.DestroyWindow.argtypes = [wintypes.HWND]
        u32.DestroyIcon.argtypes = [wintypes.HICON]
        k32.GetModuleHandleW.restype = wintypes.HMODULE
        shell.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.c_void_p]

        self._proc = WNDPROC(self._on_message)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._proc
        wc.hInstance = k32.GetModuleHandleW(None)
        wc.lpszClassName = self.CLASS_NAME
        u32.RegisterClassExW(ctypes.byref(wc))     # already registered is fine

        hwnd = u32.CreateWindowExW(0, self.CLASS_NAME, "KYRO", 0, 0, 0, 0, 0,
                                   None, None, wc.hInstance, None)
        if not hwnd:
            return

        self._icon = u32.LoadImageW(None, self.icon_path, IMAGE_ICON, 0, 0,
                                    LR_LOADFROMFILE)
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = TRAY_CALLBACK
        nid.hIcon = self._icon
        nid.szTip = self.tip
        if not shell.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
            u32.DestroyWindow(hwnd)
            return
        self._hwnd = hwnd

    def _loop(self):
        msg = wintypes.MSG()
        u32 = ctypes.windll.user32
        u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                    wintypes.UINT, wintypes.UINT]
        u32.GetMessageW.restype = ctypes.c_int
        u32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        u32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        u32.DispatchMessageW.restype = ctypes.c_ssize_t
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))

    def _remove(self):
        if not self._hwnd:
            return
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        try:
            ctypes.windll.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            if self._icon:
                ctypes.windll.user32.DestroyIcon(self._icon)
        except Exception:
            pass

    def _on_message(self, hwnd, msg, wparam, lparam):
        u32 = ctypes.windll.user32
        if msg == TRAY_CALLBACK:
            if lparam in (WM_LBUTTONUP, WM_RBUTTONUP):
                self._menu(hwnd)
            return 0
        if msg == WM_CLOSE:
            u32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            self._remove()
            self._hwnd = None
            u32.PostQuitMessage(0)
            return 0
        return u32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _menu(self, hwnd):
        u32 = ctypes.windll.user32
        u32.CreatePopupMenu.restype = wintypes.HMENU
        u32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT,
                                    ctypes.c_size_t, wintypes.LPCWSTR]
        u32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                       wintypes.LPVOID]
        u32.TrackPopupMenu.restype = ctypes.c_int
        u32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        u32.SetForegroundWindow.argtypes = [wintypes.HWND]
        u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                     wintypes.WPARAM, wintypes.LPARAM]
        u32.DestroyMenu.argtypes = [wintypes.HMENU]

        menu = u32.CreatePopupMenu()
        u32.AppendMenuW(menu, MF_STRING, ID_OPEN, "Open KYRO")
        u32.AppendMenuW(menu, MF_STRING, ID_EXIT, "Exit KYRO")
        point = wintypes.POINT()
        u32.GetCursorPos(ctypes.byref(point))
        u32.SetForegroundWindow(hwnd)          # keeps the menu from sticking
        cmd = u32.TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON,
                                 point.x, point.y, 0, hwnd, None)
        u32.PostMessageW(hwnd, 0, 0, 0)
        u32.DestroyMenu(menu)
        if cmd == ID_OPEN:
            self._open()
        elif cmd == ID_EXIT:
            self._exit()
