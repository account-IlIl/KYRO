"""KYRO - standalone entry point.

Scans a fixed set of temp/cache locations and deletes only what you tick.
Starts as a normal user; RUN AS ADMIN on the CLEANER tab relaunches it elevated.
Without elevation the admin-only categories (Windows Update cache, Prefetch)
are skipped and some cache reads show 0.
No license, no network, no input hooks. Requires: customtkinter pillow.
"""
import os
import subprocess
import sys


def _die(message):
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("KYRO", message)
        root.destroy()
    except Exception:
        print(message, file=sys.stderr)


def is_admin():
    if not sys.platform.startswith("win"):
        return True
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return True


def relaunch_elevated():
    """Re-launch through UAC. True when a new elevated process was started."""
    try:
        import ctypes
        exe = sys.executable
        args = list(sys.argv[1:])
        if not getattr(sys, "frozen", False):
            if exe.lower().endswith("python.exe"):
                pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
                if os.path.exists(pyw):
                    exe = pyw
            args.insert(0, os.path.abspath(__file__))
        params = subprocess.list2cmdline(args)
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params,
                                                 None, 1)
        return int(rc) > 32
    except Exception:
        return False


def main():
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    try:
        import customtkinter  # noqa: F401
        from PIL import Image  # noqa: F401
    except ImportError as exc:
        _die("Missing dependency: %s\n\nInstall with:\n  pip install customtkinter pillow"
             % exc)
        return 1

    import kyro_ui
    kyro_ui.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
