"""Settings, startup registration and drive helpers for KYRO."""
import json
import os
import shutil
import subprocess
import sys
import time

IS_WIN = sys.platform.startswith("win")
_BASE = os.environ.get("APPDATA") or os.path.expanduser("~")
APP_DIR = os.path.join(_BASE, "kyro")
PATH = os.path.join(APP_DIR, "cleaner.json")
LEGACY_APP_DIR = os.path.join(_BASE, "laced")
LEGACY_PATH = os.path.join(LEGACY_APP_DIR, "cleaner.json")

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "KYRO"
LEGACY_RUN_NAME = "laced-cleaner"

DEFAULTS = {
    "start_with_windows": False,
    "close_to_tray": True,
    "check_for_updates": True,
    "first_run": True,
    "history": [],
    "disk": "",
    "last_cleanup": None,
}


def config_exists():
    """True when either the current or the legacy settings file is present."""
    return os.path.exists(PATH) or os.path.exists(LEGACY_PATH)


def _clean(cfg):
    out = dict(DEFAULTS)
    if isinstance(cfg, dict):
        out.update({k: v for k, v in cfg.items() if k in DEFAULTS or k == "history"})
    out["start_with_windows"] = bool(out.get("start_with_windows"))
    out["close_to_tray"] = bool(out.get("close_to_tray"))
    out["check_for_updates"] = bool(out.get("check_for_updates"))
    out["first_run"] = bool(out.get("first_run"))
    hist = out.get("history")
    out["history"] = [str(x) for x in hist][-200:] if isinstance(hist, list) else []
    out["disk"] = str(out.get("disk") or "")
    last = out.get("last_cleanup")
    try:
        out["last_cleanup"] = {
            "time": int(last["time"]), "files": int(last["files"]),
            "bytes": int(last["bytes"])} if isinstance(last, dict) else None
    except Exception:
        out["last_cleanup"] = None
    return out


def load():
    cfg = None
    source = None
    for path in (PATH, LEGACY_PATH):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                cfg = _clean(json.load(fh))
                source = path
                break
        except Exception:
            continue
    if cfg is None:
        return dict(DEFAULTS)
    if source == LEGACY_PATH and not os.path.exists(PATH):
        save(cfg)  # carry the old laced/ settings into the new folder once
    return cfg


def save(cfg):
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        tmp = PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(_clean(cfg), fh, indent=2)
        os.replace(tmp, PATH)
        return True
    except Exception:
        return False


def add_history(cfg, line, stamp):
    hist = list(cfg.get("history") or [])
    hist.append("%s  %s" % (stamp, line))
    cfg["history"] = hist[-200:]
    save(cfg)


def record_last_cleanup(cfg, files, byte_count, when=None):
    """Persist a completed cleanup run. A scan alone never calls this."""
    cfg["last_cleanup"] = {
        "time": int((when or time.time())), "files": int(files),
        "bytes": int(byte_count)}
    save(cfg)
    return cfg["last_cleanup"]


# --------------------------------------------------------------------------
# Start with Windows
# Logon task (standard privilege, no UAC prompt) with an HKCU Run fallback.
# --------------------------------------------------------------------------
TASK_NAME = "KYRO"
NO_WINDOW = 0x08000000


def _exec_parts():
    """Command, optional arguments and working dir for the logon action."""
    if getattr(sys, "frozen", False):
        exe = os.path.abspath(sys.executable)
        return exe, "", os.path.dirname(exe)
    py = sys.executable
    pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
    if os.path.exists(pyw):
        py = pyw
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kyro.py")
    return py, '"%s"' % script, os.path.dirname(script)


def launch_command():
    exe, args, _workdir = _exec_parts()
    return ('"%s" %s' % (exe, args)).strip()


def _current_sid():
    """Token user SID (S-1-5-...), empty when it cannot be read."""
    if not IS_WIN:
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        adv = ctypes.windll.advapi32
        k32 = ctypes.windll.kernel32
        TOKEN_QUERY = 0x0008
        TOKEN_USER = 1
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                         ctypes.POINTER(wintypes.HANDLE)]
        adv.OpenProcessToken.restype = wintypes.BOOL
        adv.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                            ctypes.c_void_p, wintypes.DWORD,
                                            ctypes.POINTER(wintypes.DWORD)]
        adv.GetTokenInformation.restype = wintypes.BOOL
        adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p,
                                               ctypes.POINTER(ctypes.c_wchar_p)]
        adv.ConvertSidToStringSidW.restype = wintypes.BOOL
        k32.LocalFree.argtypes = [ctypes.c_void_p]
        token = wintypes.HANDLE()
        if not adv.OpenProcessToken(k32.GetCurrentProcess(), TOKEN_QUERY,
                                    ctypes.byref(token)):
            return ""
        try:
            size = wintypes.DWORD(0)
            adv.GetTokenInformation(token, TOKEN_USER, None, 0,
                                    ctypes.byref(size))
            if size.value <= 0:
                return ""
            buf = ctypes.create_string_buffer(size.value)
            if not adv.GetTokenInformation(token, TOKEN_USER, buf, size,
                                           ctypes.byref(size)):
                return ""
            sid_ptr = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
            out = ctypes.c_wchar_p()
            if not adv.ConvertSidToStringSidW(sid_ptr, ctypes.byref(out)):
                return ""
            try:
                return out.value or ""
            finally:
                k32.LocalFree(ctypes.cast(out, ctypes.c_void_p))
        finally:
            k32.CloseHandle(token)
    except Exception:
        return ""


def _xml_escape(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def task_xml(sid):
    """Task Scheduler XML: standard privilege, battery-safe, no time limit."""
    exe, args, workdir = _exec_parts()
    arg_line = ""
    if args:
        arg_line = "      <Arguments>%s</Arguments>\n" % _xml_escape(args)
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\n'
        '<Task version="1.2" '
        'xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
        '  <RegistrationInfo>\n'
        '    <Description>KYRO Cleaner - starts at sign-in at standard '
        'privilege.</Description>\n'
        '  </RegistrationInfo>\n'
        '  <Triggers>\n'
        '    <LogonTrigger>\n'
        '      <Enabled>true</Enabled>\n'
        '      <UserId>%s</UserId>\n'
        '      <Delay>PT20S</Delay>\n'
        '    </LogonTrigger>\n'
        '  </Triggers>\n'
        '  <Principals>\n'
        '    <Principal id="Author">\n'
        '      <UserId>%s</UserId>\n'
        '      <LogonType>InteractiveToken</LogonType>\n'
        '      <RunLevel>LeastPrivilege</RunLevel>\n'
        '    </Principal>\n'
        '  </Principals>\n'
        '  <Settings>\n'
        '    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n'
        '    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n'
        '    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n'
        '    <AllowHardTerminate>true</AllowHardTerminate>\n'
        '    <StartWhenAvailable>true</StartWhenAvailable>\n'
        '    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>\n'
        '    <IdleSettings>\n'
        '      <StopOnIdleEnd>false</StopOnIdleEnd>\n'
        '      <RestartOnIdle>false</RestartOnIdle>\n'
        '    </IdleSettings>\n'
        '    <AllowStartOnDemand>true</AllowStartOnDemand>\n'
        '    <Enabled>true</Enabled>\n'
        '    <Hidden>false</Hidden>\n'
        '    <RunOnlyIfIdle>false</RunOnlyIfIdle>\n'
        '    <WakeToRun>false</WakeToRun>\n'
        '    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>\n'
        '    <Priority>7</Priority>\n'
        '  </Settings>\n'
        '  <Actions Context="Author">\n'
        '    <Exec>\n'
        '      <Command>%s</Command>\n'
        '%s'
        '      <WorkingDirectory>%s</WorkingDirectory>\n'
        '    </Exec>\n'
        '  </Actions>\n'
        '</Task>\n'
    ) % (sid, sid, _xml_escape(exe), arg_line, _xml_escape(workdir))


def _schtasks(args, timeout=15):
    try:
        proc = subprocess.run(
            ["schtasks"] + args, capture_output=True, text=True,
            timeout=timeout, creationflags=NO_WINDOW if IS_WIN else 0)
        return proc.returncode == 0, (proc.stdout or proc.stderr or "").strip()
    except Exception as exc:
        return False, str(exc)


def _task_query():
    """'present' / 'absent' / 'unknown' for the logon task."""
    if not IS_WIN:
        return "absent"
    ok, out = _schtasks(["/Query", "/TN", TASK_NAME])
    if ok:
        return "present"
    low = (out or "").lower()
    if "cannot find" in low or "does not exist" in low:
        return "absent"
    return "unknown"


def task_state():
    return _task_query() == "present"


def _run_state():
    """Run value name, '' when absent, None when it cannot be read."""
    if not IS_WIN:
        return ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            for name in (RUN_NAME, LEGACY_RUN_NAME):
                try:
                    winreg.QueryValueEx(key, name)
                    return name
                except FileNotFoundError:
                    pass
            return ""
    except FileNotFoundError:
        return ""
    except Exception:
        return None


def startup_kind():
    if not IS_WIN:
        return ""
    if task_state():
        return "task"
    return "run" if _run_state() else ""


def startup_state():
    return bool(startup_kind())


def startup_registered():
    """True/False for any logon entry, or None when state is unreadable."""
    if not IS_WIN:
        return False
    task = _task_query()
    run = _run_state()
    if task == "present" or run:
        return True
    if task == "absent" and run == "":
        return False
    return None


def _is_admin():
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _add_run():
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, launch_command())
            for name in (LEGACY_RUN_NAME,):
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
        return True, ""
    except Exception as exc:
        return False, str(exc)


def _remove_run():
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            for name in (RUN_NAME, LEGACY_RUN_NAME):
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


def _create_task():
    """Register the logon task. XML first, legacy /TR shape as fallback."""
    sid = _current_sid()
    path = ""
    if sid:
        try:
            import tempfile
            fd, path = tempfile.mkstemp(prefix="kyro-task-", suffix=".xml")
            with os.fdopen(fd, "w", encoding="utf-16") as fh:
                fh.write(task_xml(sid))
            ok, _msg = _schtasks(["/Create", "/TN", TASK_NAME, "/XML", path,
                                  "/F"], timeout=20)
            if ok:
                return True, ""
        except Exception:
            pass
        finally:
            if path:
                try:
                    os.remove(path)
                except OSError:
                    pass
    return _schtasks(["/Create", "/TN", TASK_NAME,
                      "/TR", launch_command(),
                      "/SC", "ONLOGON", "/RL", "LIMITED", "/F"])


def migrate_startup():
    """Refresh the logon entry so it points at this exe. Returns the active kind.

    Re-registering also migrates older highest-privilege tasks down to
    standard privilege; the on/off preference in settings is untouched.
    """
    if not IS_WIN:
        return ""
    ok, _err = _create_task()
    if ok:
        _remove_run()
        return "task"
    return "task" if task_state() else ("run" if _run_state() else "")


def set_startup(on):
    """Toggle the logon entry and verify the result before claiming success."""
    if not IS_WIN:
        return False, "startup is Windows-only"
    if on:
        ok, err = _create_task()
        if not ok:
            rok, rerr = _add_run()     # task scheduler blocked -> old fallback
            if not rok:
                return False, (err or rerr or "could not register startup")
        else:
            _remove_run()
        if startup_registered() is True:
            return True, ""
        return False, "registration could not be confirmed"
    _del_ok, del_err = _schtasks(["/Delete", "/TN", TASK_NAME, "/F"])
    _remove_run()
    state = startup_registered()
    if state is False:
        return True, ""
    if state is True:
        return False, (del_err or "logon entry is still registered")
    return False, "could not confirm the logon entry was removed"


# --------------------------------------------------------------------------
# Drives
# --------------------------------------------------------------------------
def _local_drive(path):
    """Fixed disks only; removable and network volumes can stall for seconds."""
    drive = os.path.splitdrive(path)[0]
    if len(drive) != 2 or drive[1] != ":":
        return True
    try:
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 3
    except Exception:
        return True


def drive_roots():
    """Drive list without touching the disks (fast)."""
    roots = []
    try:
        if hasattr(os, "listdrives"):
            roots = list(os.listdrives())
        else:
            import ctypes
            mask = ctypes.windll.kernel32.GetLogicalDrives()
            roots = ["%s:\\" % chr(65 + i) for i in range(26) if mask & (1 << i)]
    except Exception:
        roots = []
    if not roots:
        roots = [os.path.abspath(os.sep)]
    out = [{"path": r, "total": 0, "used": 0, "free": 0}
           for r in roots if _local_drive(r)]
    return out or [{"path": roots[0], "total": 0, "used": 0, "free": 0}]


def drive_usage(path):
    """Size a single drive; None when it cannot be read."""
    try:
        u = shutil.disk_usage(path)
    except OSError:
        return None
    return {"path": path, "total": u.total, "used": u.used, "free": u.free}


def drives():
    """Drive list with usage. Blocks, so the UI calls it on a thread."""
    out = []
    for d in drive_roots():
        u = drive_usage(d["path"])
        if u:
            out.append(u)
    return out
