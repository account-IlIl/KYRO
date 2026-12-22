"""Cache cleaning, disk analysis and defrag helpers."""
import glob
import heapq
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

IS_WIN = sys.platform.startswith("win")
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return "%.0f %s" % (n, unit) if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1024.0


def _expand(p):
    return os.path.expandvars(p)


def _glob_dirs(patterns):
    out = []
    for p in patterns:
        for hit in glob.glob(_expand(p)):
            if os.path.isdir(hit):
                out.append(hit)
    return out


def _within(path, roots):
    for r in roots:
        try:
            if os.path.commonpath([path, r]) == r:
                return True
        except ValueError:  # different drive
            continue
    return False


def _plain_dir(path):
    """False for junctions and symlinks, so os.walk cannot loop."""
    if not IS_WIN:
        return True
    try:
        attrs = os.stat(path, follow_symlinks=False).st_file_attributes
    except (OSError, AttributeError):
        return False
    return not (attrs & _REPARSE)


def iter_files(roots):
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for dirpath, dirs, files in os.walk(root, onerror=lambda e: None):
            if IS_WIN:
                dirs[:] = [d for d in dirs
                           if _plain_dir(os.path.join(dirpath, d))]
            for fn in files:
                yield os.path.join(dirpath, fn)


# --------------------------------------------------------------------------
# Sizing: robocopy dry run first, plain walk when that fails
# --------------------------------------------------------------------------
# /L lists only, nothing is copied. /XJ keeps junctions out of the walk.
_ROBO_DEST = r"C:\__kyro_robo_null__"
_ROBO_FLAGS = ["/L", "/S", "/E", "/XJ", "/BYTES", "/NJH", "/NFL", "/NDL",
               "/R:0", "/W:0"]


def _robocopy_size(path, timeout=120):
    """(files, bytes) via robocopy, or (-1, -1) when it gives nothing."""
    kw = {}
    if IS_WIN:
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.run(["robocopy", path, _ROBO_DEST] + _ROBO_FLAGS,
                           capture_output=True, text=True,
                           timeout=max(1.0, float(timeout)), **kw)
    except Exception:
        return -1, -1
    out = p.stdout or ""
    fm = re.search(r"Files\s*:\s*(\d+)", out)
    bm = re.search(r"Bytes\s*:\s*(\d+)", out)
    if not bm:
        return -1, -1
    return (int(fm.group(1)) if fm else 0), int(bm.group(1))


def _walk_size(path):
    count = total = 0
    for f in iter_files([path]):
        try:
            total += os.path.getsize(f)
            count += 1
        except OSError:
            pass
    return count, total


def dir_size(path, timeout=120):
    """(files, bytes) under one folder. Robocopy on Windows, walk fallback."""
    if not path or not os.path.isdir(path):
        return 0, 0
    if IS_WIN:
        count, total = _robocopy_size(path, timeout)
        if total >= 0:
            return count, total
    return _walk_size(path)


def root_sizes(roots, timeout=120):
    """(files, bytes) summed over roots, measured in parallel."""
    roots = [r for r in roots if r and os.path.isdir(r)]
    if not roots:
        return 0, 0
    if len(roots) == 1:
        return dir_size(roots[0], timeout)
    # subprocess-bound sizing: threads still get real overlap here
    with ThreadPoolExecutor(max_workers=min(6, len(roots))) as ex:
        sized = list(ex.map(lambda p: dir_size(p, timeout), roots))
    return sum(c for c, _b in sized), sum(b for _c, b in sized)


# --------------------------------------------------------------------------
# Running browsers (so the cache is actually closable before it is deleted)
# --------------------------------------------------------------------------
BROWSER_EXES = {
    "chrome.exe": "Chrome",
    "msedge.exe": "Edge",
    "brave.exe": "Brave",
    "firefox.exe": "Firefox",
    "opera.exe": "Opera",
    "vivaldi.exe": "Vivaldi",
}


def browser_processes():
    """[(pid, exe, label)] for running browsers. Empty off Windows."""
    if not IS_WIN:
        return []
    out = []
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        ps = ctypes.WinDLL("psapi", use_last_error=True)
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        arr = (wintypes.DWORD * 4096)()
        used = wintypes.DWORD()
        if not ps.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr),
                                ctypes.byref(used)):
            return []
        count = used.value // ctypes.sizeof(wintypes.DWORD)
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        for i in range(count):
            pid = int(arr[i])
            if not pid:
                continue
            h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not h:
                continue
            try:
                size.value = 1024
                if not k32.QueryFullProcessImageNameW(h, 0, buf,
                                                     ctypes.byref(size)):
                    continue
                name = os.path.basename(buf.value).lower()
            finally:
                k32.CloseHandle(h)
            label = BROWSER_EXES.get(name)
            if label:
                out.append((pid, name, label))
    except Exception:
        return []
    return out


def close_browsers(procs=None):
    """Force-terminate browser processes. Returns (killed, failed)."""
    if not IS_WIN:
        return 0, 0
    procs = browser_processes() if procs is None else procs
    killed = failed = 0
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        PROCESS_TERMINATE = 0x0001
        for pid, _name, _label in procs:
            h = k32.OpenProcess(PROCESS_TERMINATE, False, pid)
            if not h:
                failed += 1
                continue
            try:
                if k32.TerminateProcess(h, 1):
                    killed += 1
                else:
                    failed += 1
            finally:
                k32.CloseHandle(h)
    except Exception:
        pass
    return killed, failed


def file_holders(paths, limit=25):
    """App names holding these files open, via the Restart Manager."""
    if not IS_WIN or not paths:
        return []
    paths = [p for p in paths[:limit] if os.path.exists(p)]
    if not paths:
        return []
    try:
        import ctypes
        from ctypes import wintypes

        class RM_UNIQUE_PROCESS(ctypes.Structure):
            _fields_ = [("dwProcessId", wintypes.DWORD),
                        ("ProcessStartTime", wintypes.FILETIME)]

        class RM_PROCESS_INFO(ctypes.Structure):
            _fields_ = [
                ("Process", RM_UNIQUE_PROCESS),
                ("strAppName", wintypes.WCHAR * 256),
                ("strServiceShortName", wintypes.WCHAR * 64),
                ("ApplicationType", ctypes.c_uint),
                ("AppStatus", wintypes.DWORD),
                ("TSSessionId", wintypes.DWORD),
                ("bRestartable", wintypes.BOOL),
            ]

        rm = ctypes.WinDLL("rstrtmgr", use_last_error=True)
        session = wintypes.DWORD()
        key = ctypes.create_unicode_buffer(33)
        if rm.RmStartSession(ctypes.byref(session), 0, key) != 0:
            return []
        try:
            arr = (wintypes.LPCWSTR * len(paths))(*paths)
            if rm.RmRegisterResources(session, len(paths), arr,
                                      0, None, 0, None) != 0:
                return []
            need = wintypes.UINT(0)
            count = wintypes.UINT(0)
            reason = wintypes.DWORD(0)
            rm.RmGetList(session, ctypes.byref(need), ctypes.byref(count),
                         None, ctypes.byref(reason))
            if need.value == 0:
                return []
            infos = (RM_PROCESS_INFO * need.value)()
            count.value = need.value
            if rm.RmGetList(session, ctypes.byref(need), ctypes.byref(count),
                            infos, ctypes.byref(reason)) != 0:
                return []
            names = set()
            for i in range(count.value):
                label = str(infos[i].strAppName or "").strip()
                if not label:
                    label = "PID %d" % infos[i].Process.dwProcessId
                names.add(label)
            return sorted(names)
        finally:
            rm.RmEndSession(session)
    except Exception:
        return []


# --------------------------------------------------------------------------
# Own leftovers (PyInstaller _MEI* folders from earlier runs)
# --------------------------------------------------------------------------
MEI_PREFIX = "_MEI"
MEI_MIN_AGE = 60.0


def clean_own_leftovers(min_age=MEI_MIN_AGE):
    """Remove temp folders left behind by earlier runs. Returns (folders, bytes).

    A rename is attempted first: a live extraction keeps its DLLs mapped, so
    the rename fails and the folder is left alone.
    """
    if not IS_WIN:
        return 0, 0
    tmp = tempfile.gettempdir()
    current = os.path.realpath(getattr(sys, "_MEIPASS", "") or "")
    try:
        names = os.listdir(tmp)
    except OSError:
        return 0, 0
    folders = freed = 0
    for name in names:
        if not name.startswith(MEI_PREFIX):
            continue
        path = os.path.join(tmp, name)
        if not os.path.isdir(path) or os.path.realpath(path) == current:
            continue
        try:
            if time.time() - os.path.getmtime(path) < min_age:
                continue
        except OSError:
            continue
        dead = path + ".kyro-old"
        try:
            os.rename(path, dead)
        except OSError:
            continue
        for dirpath, _dirs, files in os.walk(dead):
            for fn in files:
                fp = os.path.join(dirpath, fn)
                try:
                    freed += os.path.getsize(fp)
                except OSError:
                    pass
                try:
                    os.remove(fp)
                except OSError:
                    pass
        shutil.rmtree(dead, ignore_errors=True)
        folders += 1
    return folders, freed


# --------------------------------------------------------------------------
# Recycle bin (Windows)
# --------------------------------------------------------------------------
def recycle_size():
    if not IS_WIN:
        return 0, 0
    try:
        import ctypes

        class RBINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_ulong),
                        ("i64Size", ctypes.c_longlong),
                        ("i64NumItems", ctypes.c_longlong)]
        info = RBINFO()
        info.cbSize = ctypes.sizeof(info)
        if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) == 0:
            return int(info.i64NumItems), int(info.i64Size)
    except Exception:
        pass
    return 0, 0


def empty_recycle():
    if not IS_WIN:
        return 0, 0, 0
    items, size = recycle_size()
    try:
        import ctypes
        # SHERB_NOCONFIRMATION | NOPROGRESSUI | NOSOUND
        ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x1 | 0x2 | 0x4)
        return items, size, 0
    except Exception:
        return 0, 0, 1


# --------------------------------------------------------------------------
# Categories
# --------------------------------------------------------------------------
class Category:
    def __init__(self, key, label, desc, roots, kind="files", default=True, admin=False):
        self.key = key
        self.label = label
        self.desc = desc
        self.roots = roots
        self.kind = kind          # "files" or "recyclebin"
        self.default = default
        self.admin = admin        # typically needs admin / things may be locked

    def scan(self):
        """Return (count, bytes). Read-only."""
        if self.kind == "recyclebin":
            return recycle_size()
        return root_sizes(self.roots)

    def clean(self, skipped=None):
        """Delete within the known roots only. Return (removed, freed, errors).

        Paths that could not be removed are appended to `skipped`.
        """
        if self.kind == "recyclebin":
            items, size, err = empty_recycle()
            return items, size, err
        removed = freed = errors = 0
        safe_roots = [os.path.realpath(r) for r in self.roots if r and os.path.isdir(r)]
        for f in iter_files(self.roots):
            rp = os.path.realpath(f)
            if not _within(rp, safe_roots):   # never step outside the cache roots
                errors += 1
                continue
            try:
                sz = os.path.getsize(rp)
            except OSError:
                sz = 0
            try:
                os.remove(rp)
                removed += 1
                freed += sz
            except PermissionError:
                try:
                    os.chmod(rp, 0o666)
                    os.remove(rp)
                    removed += 1
                    freed += sz
                except OSError:
                    errors += 1          # locked or protected
                    if skipped is not None:
                        skipped.append(rp)
            except OSError:
                errors += 1
                if skipped is not None:
                    skipped.append(rp)
        return removed, freed, errors


def default_categories():
    cats = []
    tmp = tempfile.gettempdir()
    temp_roots = [tmp, _expand(r"%TEMP%"), _expand(r"%TMP%")]
    if IS_WIN:
        temp_roots.append(_expand(r"%SystemRoot%\Temp"))
    temp_roots = list(dict.fromkeys(d for d in temp_roots if d and os.path.isdir(d)))
    cats.append(Category("temp", "Temporary files",
                         "Windows and app temp files that are safe to clear.",
                         temp_roots))

    if not IS_WIN:
        return cats

    cats.append(Category("browser", "Browser cache",
                         "Cached web files for Chrome, Edge, Brave, Firefox, Opera and "
                         "Vivaldi - NOT history, logins or passwords. Close browsers first.",
                         _glob_dirs([
                             r"%LOCALAPPDATA%\Google\Chrome\User Data\*\Cache",
                             r"%LOCALAPPDATA%\Google\Chrome\User Data\*\Code Cache",
                             r"%LOCALAPPDATA%\Google\Chrome\User Data\*\GPUCache",
                             r"%LOCALAPPDATA%\Microsoft\Edge\User Data\*\Cache",
                             r"%LOCALAPPDATA%\Microsoft\Edge\User Data\*\Code Cache",
                             r"%LOCALAPPDATA%\Microsoft\Edge\User Data\*\GPUCache",
                             r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\User Data\*\Cache",
                             r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\User Data\*\Code Cache",
                             r"%LOCALAPPDATA%\Mozilla\Firefox\Profiles\*\cache2",
                             r"%LOCALAPPDATA%\Opera Software\Opera Stable\Cache",
                             r"%APPDATA%\Opera Software\Opera Stable\Cache",
                             r"%LOCALAPPDATA%\Vivaldi\User Data\*\Cache",
                             r"%LOCALAPPDATA%\Vivaldi\User Data\*\Code Cache",
                         ])))

    cats.append(Category("inetcache", "Windows web cache",
                         "The system/Internet Explorer web cache (INetCache).",
                         _glob_dirs([r"%LOCALAPPDATA%\Microsoft\Windows\INetCache"])))

    cats.append(Category("thumbs", "Thumbnail & icon cache",
                         "Explorer's thumbnail and icon databases; Windows rebuilds them.",
                         _glob_dirs([r"%LOCALAPPDATA%\Microsoft\Windows\Explorer"])))

    cats.append(Category("shaders", "GPU shader cache",
                         "DirectX / NVIDIA / AMD / Intel shader caches; games rebuild them.",
                         _glob_dirs([
                             r"%LOCALAPPDATA%\D3DSCache",
                             r"%LOCALAPPDATA%\NVIDIA\DXCache",
                             r"%LOCALAPPDATA%\NVIDIA\GLCache",
                             r"%LOCALAPPDATA%\AMD\DxCache",
                             r"%LOCALAPPDATA%\AMD\DxcCache",
                             r"%LOCALAPPDATA%\Intel\ShaderCache",
                         ])))

    cats.append(Category("apps", "App caches",
                         "Cache folders for Discord, Slack, Teams and the Epic launcher.",
                         _glob_dirs([
                             r"%APPDATA%\discord\Cache",
                             r"%APPDATA%\discord\Code Cache",
                             r"%APPDATA%\discord\GPUCache",
                             r"%APPDATA%\Slack\Cache",
                             r"%APPDATA%\Slack\Code Cache",
                             r"%APPDATA%\Slack\GPUCache",
                             r"%APPDATA%\Microsoft\Teams\Cache",
                             r"%APPDATA%\Microsoft\Teams\Code Cache",
                             r"%APPDATA%\Microsoft\Teams\GPUCache",
                             r"%LOCALAPPDATA%\EpicGamesLauncher\Saved\webcache",
                             r"%LOCALAPPDATA%\EpicGamesLauncher\Saved\webcache_4147",
                         ])))

    cats.append(Category("dumps", "Crash & error dumps",
                         "Leftover crash dumps and Windows Error Reporting files.",
                         _glob_dirs([
                             r"%LOCALAPPDATA%\CrashDumps",
                             r"%LOCALAPPDATA%\Microsoft\Windows\WER",
                             r"%ProgramData%\Microsoft\Windows\WER",
                             r"%SystemRoot%\Minidump",
                         ])))

    cats.append(Category("update", "Windows Update cache",
                         "Downloaded update files. Windows re-downloads them if needed. "
                         "Usually needs admin and the Update service may lock files.",
                         _glob_dirs([r"%SystemRoot%\SoftwareDistribution\Download"]),
                         default=False, admin=True))

    cats.append(Category("prefetch", "Prefetch data",
                         "App launch-prediction data; Windows rebuilds it. Needs admin.",
                         _glob_dirs([r"%SystemRoot%\Prefetch"]),
                         default=False, admin=True))

    cats.append(Category("recycle", "Recycle Bin",
                         "Permanently empties the Recycle Bin.", [],
                         kind="recyclebin", default=False))
    return cats


# --------------------------------------------------------------------------
# Disk analysis (read-only, time-boxed)
# --------------------------------------------------------------------------
# Hardlinked system stores would report inflated totals; skip them.
SKIP_DIRS = {"$recycle.bin", "system volume information", "$winreagent",
             "winsxs", "servicing"}
MIN_BIG_FILE = 1024 * 1024


def _child_dirs(path):
    out = []
    try:
        names = os.listdir(path)
    except OSError:
        return out
    for name in names:
        if name.lower() in SKIP_DIRS:
            continue
        p = os.path.join(path, name)
        if os.path.isdir(p) and (not IS_WIN or _plain_dir(p)):
            out.append(p)
    return out


def top_dirs(path, limit=15, workers=6, timeout=60):
    """Immediate subfolders of `path`, largest first. Sized in parallel."""
    kids = _child_dirs(path)
    if not kids:
        return []
    with ThreadPoolExecutor(max_workers=min(workers, len(kids))) as ex:
        sizes = list(ex.map(lambda p: dir_size(p, timeout)[1], kids))
    return sorted(zip(sizes, kids), reverse=True)[:limit]


def _bfs_top_folders(root, folders, deadline):
    """Drill down three levels, always into the largest folders first.

    Returns (top [(bytes, path)], truncated).
    """
    results = []
    frontier = [root]
    truncated = False
    keep = max(folders * 2, 6)
    for depth in (1, 2, 3):
        if time.monotonic() >= deadline:
            truncated = True
            break
        kids = []
        for parent in frontier:
            kids.extend(_child_dirs(parent))
        if not kids:
            break
        remaining = max(1.0, deadline - time.monotonic())
        with ThreadPoolExecutor(max_workers=min(6, len(kids))) as ex:
            sizes = list(ex.map(lambda p: dir_size(p, remaining)[1], kids))
        measured = sorted(zip(sizes, kids), reverse=True)
        if depth == 3:
            results.extend(measured)
            break
        frontier = []
        for size, path in measured[:keep]:
            if _child_dirs(path):
                frontier.append(path)
            else:
                results.append((size, path))  # leaf folder, record as-is
        if not frontier:
            break
    return sorted(results, reverse=True)[:folders], truncated


def big_files(root, seconds=25.0, limit=8, folders=6):
    """Top files and folders under root, capped by `seconds`.

    Folders come from the robocopy drill-down; the largest-files ranking
    still needs a walk since robocopy cannot rank single files.
    Returns (top_files, top_folders, files_seen, truncated).
    """
    start = time.monotonic()
    budget = max(1.0, float(seconds))
    deadline = start + budget
    root = os.path.abspath(root)

    bfs_deadline = start + min(10.0, max(1.0, budget * 0.4))
    dirs_top, bfs_truncated = _bfs_top_folders(root, folders, bfs_deadline)

    top = []
    totals = {}
    scanned = 0
    truncated = bfs_truncated
    for dirpath, dirs, files in os.walk(root, onerror=lambda e: None):
        if time.monotonic() > deadline:
            truncated = True
            break
        if IS_WIN:
            dirs[:] = [d for d in dirs
                       if d.lower() not in SKIP_DIRS
                       and _plain_dir(os.path.join(dirpath, d))]
        else:
            dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS]
        rel = os.path.relpath(dirpath, root)
        parts = [] if rel == "." else rel.split(os.sep)
        key = os.path.join(root, *parts[:3]) if len(parts) >= 3 else dirpath
        for fn in files:
            fp = os.path.join(dirpath, fn)
            try:
                size = os.path.getsize(fp)
            except OSError:
                continue
            scanned += 1
            totals[key] = totals.get(key, 0) + size
            if size < MIN_BIG_FILE:
                continue
            if len(top) < limit:
                heapq.heappush(top, (size, fp))
            elif size > top[0][0]:
                heapq.heapreplace(top, (size, fp))
    files_top = sorted(top, reverse=True)
    if not dirs_top:
        # drill-down found nothing readable; fall back to walk totals
        dirs_top = sorted(((b, p) for p, b in totals.items()),
                          reverse=True)[:folders]
    return files_top, dirs_top, scanned, truncated


# --------------------------------------------------------------------------
# Drive optimization (Windows defrag /O)
# --------------------------------------------------------------------------
def fixed_drive(path):
    """True only for a local fixed disk - never USB, network or UNC."""
    if not IS_WIN:
        return False
    try:
        drive = os.path.splitdrive(os.path.abspath(path))[0]
    except Exception:
        return False
    if len(drive) != 2 or drive[1] != ":":
        return False
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
        k32.GetDriveTypeW.restype = ctypes.c_uint
        return k32.GetDriveTypeW(drive + "\\") == 3
    except Exception:
        return False


def optimize_command(path):
    """defrag.exe argv for a fixed drive, or None when it is not one."""
    if not IS_WIN or not fixed_drive(path):
        return None
    drive = os.path.splitdrive(os.path.abspath(path))[0].upper()
    exe = "defrag.exe"
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    for cand in (os.path.join(root, "System32", "defrag.exe"),
                 os.path.join(root, "Sysnative", "defrag.exe")):
        if os.path.exists(cand):
            exe = cand
            break
    return [exe, drive, "/O", "/H", "/U", "/V"]
