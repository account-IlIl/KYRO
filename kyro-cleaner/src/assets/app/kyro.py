"""KYRO entry point: dependency check, then the UI."""
import ctypes
import os
import subprocess
import sys


def _die(message):
    try:
        ctypes.windll.user32.MessageBoxW(None, message, "KYRO", 0x10)
    except Exception:
        print(message, file=sys.stderr)


def is_admin():
    if not sys.platform.startswith("win"):
        return True
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return True


def relaunch_elevated():
    """Re-launch through UAC. True when a new elevated process was started."""
    try:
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
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    # windowed builds have no console streams
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    try:
        import customtkinter  # noqa: F401
    except ImportError as exc:
        _die("Missing dependency: %s\n\nInstall with:\n  pip install customtkinter"
             % exc)
        return 1

    import kyro_ui
    kyro_ui.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
