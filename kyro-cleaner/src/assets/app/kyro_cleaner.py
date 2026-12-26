"""Cache cleaning, disk analysis and defrag helpers."""
import fnmatch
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
from collections import namedtuple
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


def _walk_size(path, deadline=None):
    count = total = 0
    for i, f in enumerate(iter_files([path])):
        if deadline is not None and i % 128 == 0 and time.monotonic() > deadline:
            return count, total, False
        try:
            total += os.path.getsize(f)
            count += 1
        except OSError:
            pass
    if deadline is not None and time.monotonic() > deadline:
        return count, total, False
    return count, total, True


def dir_size(path, timeout=120, deadline=None):
    """(files, bytes, complete). Robocopy on Windows, walk fallback."""
    if not path or not os.path.isdir(path):
        return 0, 0, True
    end = time.monotonic() + max(0.0, float(timeout))
    if deadline is not None:
        end = min(end, deadline)
    if IS_WIN:
        count, total = _robocopy_size(path, max(0.1, end - time.monotonic()))
        if total >= 0:
            return count, total, True
    return _walk_size(path, deadline=end)


def root_sizes(roots, timeout=120, deadline=None):
    """(files, bytes, complete) summed over roots, measured in parallel."""
    roots = [r for r in roots if r and os.path.isdir(r)]
    if not roots:
        return 0, 0, True
    if len(roots) == 1:
        return dir_size(roots[0], timeout, deadline)
    # subprocess-bound sizing: threads still get real overlap here
    with ThreadPoolExecutor(max_workers=min(6, len(roots))) as ex:
        sized = list(ex.map(lambda p: dir_size(p, timeout, deadline), roots))
    return (sum(c for c, _b, _o in sized), sum(b for _c, b, _o in sized),
            all(ok for _c, _b, ok in sized))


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
# Own leftovers: only folders stamped by a KYRO run are ever touched.
# A _MEI name alone proves nothing - other apps extract there too.
# --------------------------------------------------------------------------
MARKER_NAME = ".kyro-owned"
MEI_PREFIX = "_MEI"
MEI_MIN_AGE = 60.0
MAX_CANDIDATES = 500000


def _pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if IS_WIN:
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
            if not h:
                return False
            try:
                return k32.WaitForSingleObject(h, 0) == 0x102  # WAIT_TIMEOUT
            finally:
                k32.CloseHandle(h)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
    except Exception:
        return False
    return True


def _current_extraction():
    base = getattr(sys, "_MEIPASS", "") or ""
    return os.path.realpath(base) if base else ""


def mark_own_extraction():
    """Stamp the running extraction folder. Returns marker path or None."""
    base = getattr(sys, "_MEIPASS", "") or ""
    if not base or not os.path.isdir(base):
        return None
    try:
        p = os.path.join(base, MARKER_NAME)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(str(os.getpid()))
        return p
    except OSError:
        return None


def _marker_pid(folder):
    try:
        with open(os.path.join(folder, MARKER_NAME), encoding="utf-8") as fh:
            return int(fh.read().strip())
    except Exception:
        return None


def temp_exclusions():
    """Realpaths ordinary temp cleanup must never touch."""
    out = []
    cur = _current_extraction()
    if cur:
        out.append(cur)
    tmp = tempfile.gettempdir()
    try:
        names = os.listdir(tmp)
    except OSError:
        names = []
    for name in names:
        p = os.path.join(tmp, name)
        if not os.path.isdir(p):
            continue
        if name.startswith("kyro-update-"):
            out.append(os.path.realpath(p))
        elif name.startswith(MEI_PREFIX):
            pid = _marker_pid(p)
            if pid is not None and _pid_alive(pid):
                out.append(os.path.realpath(p))
    return out


def _is_excluded_dir(path, exclusions=()):
    rp = os.path.realpath(path)
    if rp in exclusions:
        return True
    name = os.path.basename(rp)
    if name.startswith("kyro-update-"):
        return True
    if name.startswith(MEI_PREFIX):
        pid = _marker_pid(rp)
        if pid is not None and _pid_alive(pid):
            return True
    return False


def _verified_leftover(path):
    pid = _marker_pid(path)
    if pid is None or _pid_alive(pid):
        return False
    return os.path.realpath(path) != _current_extraction()


def find_own_leftovers(min_age=MEI_MIN_AGE, tmp=None):
    """[(path, bytes, mtime)] for stamped folders from dead runs only."""
    tmp = tmp or tempfile.gettempdir()
    try:
        names = os.listdir(tmp)
    except OSError:
        return []
    out = []
    for name in names:
        if not name.startswith(MEI_PREFIX):
            continue
        path = os.path.join(tmp, name)
        if not os.path.isdir(path) or not _verified_leftover(path):
            continue
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if time.time() - mtime < min_age:
            continue
        total = 0
        for f in iter_files([path]):
            try:
                total += os.path.getsize(f)
            except OSError:
                pass
        out.append((path, total, mtime))
    return sorted(out)


def remove_verified_leftovers(paths):
    """Delete only folders that still verify. Returns folders removed."""
    removed = 0
    for path in paths:
        if not os.path.isdir(path) or not _verified_leftover(path):
            continue
        dead = path + ".kyro-old"
        try:
            os.rename(path, dead)
        except OSError:
            continue
        shutil.rmtree(dead, ignore_errors=True)
        if not os.path.exists(dead):
            removed += 1
    return removed


def clean_own_leftovers(min_age=MEI_MIN_AGE):
    """Compat wrapper: remove verified leftovers only. (folders, bytes)"""
    folders = freed = 0
    for path, size, _mtime in find_own_leftovers(min_age):
        if remove_verified_leftovers([path]):
            folders += 1
            freed += size
    return folders, freed


# --------------------------------------------------------------------------
# Recycle bin (Windows)
# --------------------------------------------------------------------------
def _recycle_query(drive=None):
    """(items, bytes, ok) for all drives or one drive root like 'C:'."""
    if not IS_WIN:
        return 0, 0, False
    try:
        import ctypes

        class RBINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_ulong),
                        ("i64Size", ctypes.c_longlong),
                        ("i64NumItems", ctypes.c_longlong)]
        info = RBINFO()
        info.cbSize = ctypes.sizeof(info)
        root = None
        if drive:
            root = ctypes.create_wchar_p(
                drive if drive.endswith("\\") else drive + "\\")
        if ctypes.windll.shell32.SHQueryRecycleBinW(root, ctypes.byref(info)) == 0:
            return int(info.i64NumItems), int(info.i64Size), True
    except Exception:
        pass
    return 0, 0, False


def recycle_size():
    items, size, ok = _recycle_query()
    return (items, size) if ok else (0, 0)


def _sh_empty_recycle(drive=None):
    import ctypes
    root = None
    if drive:
        root = drive if drive.endswith("\\") else drive + "\\"
    # SHERB_NOCONFIRMATION | NOPROGRESSUI | NOSOUND
    return int(ctypes.windll.shell32.SHEmptyRecycleBinW(root, None, 0x1 | 0x2 | 0x4))


def empty_recycle():
    """(removed_items, removed_bytes, errors, state).

    State is one of unavailable/empty/emptied/partial/failed. A failed
    call is never credited; counts are re-queried after the attempt.
    """
    before_i, before_b, ok = _recycle_query()
    if not ok:
        return 0, 0, 1, "unavailable"
    if before_i == 0:
        return 0, 0, 0, "empty"
    try:
        rc = _sh_empty_recycle()
    except Exception:
        return 0, 0, before_i, "failed"
    after_i, _after_b, ok2 = _recycle_query()
    if not ok2:
        return 0, 0, before_i, "failed"
    removed_i = max(0, before_i - after_i)
    after_b = _after_b
    removed_b = max(0, before_b - after_b)
    if rc == 0 and after_i == 0:
        return removed_i, removed_b, 0, "emptied"
    if removed_i == 0:
        return 0, 0, before_i, "failed"
    return removed_i, removed_b, after_i, "partial"


def recycle_drives():
    """[(drive, items, bytes)] for drives that actually hold deleted files."""
    drives = []
    if IS_WIN:
        try:
            import ctypes
            mask = ctypes.windll.kernel32.GetLogicalDrives()
            drives = ["%s:" % chr(65 + i) for i in range(26) if mask & (1 << i)]
        except Exception:
            drives = []
    if not drives:
        drives = [os.path.splitdrive(os.path.abspath(os.sep))[0] or "C:"]
    out = []
    for d in drives:
        items, size, ok = _recycle_query(d)
        if ok and items:
            out.append((d, items, size))
    return out


# --------------------------------------------------------------------------
# Categories. Scan builds an index of exact candidates; cleaning only
# ever touches items from that index after revalidation.
# --------------------------------------------------------------------------
Candidate = namedtuple("Candidate", "key root path size mtime_ns dev ino")
IndexResult = namedtuple("IndexResult", "candidates status errors skipped")
NAMED_PATTERNS = ("thumbcache_*.db", "iconcache_*.db", "iconcache.db",
                  "thumbcache.db")
_READONLY_ATTR = 0x1


def validate_root(root):
    """Real path of an approved root, or None when too broad or unresolved."""
    if not root or not os.path.isdir(root):
        return None
    rp = os.path.realpath(root)
    if IS_WIN:
        drive = os.path.splitdrive(rp)[0]
        if rp.startswith("\\\\") or len(drive) != 2:
            return None  # UNC / network root
        if rp == drive + "\\":
            return None  # a whole drive is not a cache root
        if not _plain_dir(rp):
            return None  # junction root
    broad = {os.path.realpath(os.path.expanduser("~")),
             os.path.realpath(_expand(r"%SystemRoot%"))}
    if rp in broad:
        return None
    return rp


def _is_readonly(st):
    if not (st.st_mode & stat.S_IWRITE):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & _READONLY_ATTR)


def _is_reparse(st):
    return bool(getattr(st, "st_file_attributes", 0) & _REPARSE)


def _matches_named(name, patterns):
    low = name.lower()
    return any(fnmatch.fnmatchcase(low, p.lower()) for p in patterns)


def eligible_named_files(root, patterns=NAMED_PATTERNS):
    """Direct-child database files only: no subfolders, links or read-only."""
    rp = os.path.realpath(root)
    out = []
    try:
        entries = list(os.scandir(rp))
    except OSError:
        return out
    for e in entries:
        try:
            if not e.is_file(follow_symlinks=False) or e.is_symlink():
                continue
            st = e.stat(follow_symlinks=False)
        except OSError:
            continue
        if _is_reparse(st) or _is_readonly(st):
            continue
        if _matches_named(e.name, patterns):
            out.append(os.path.join(rp, e.name))
    return sorted(out)


def _candidate(key, root, path, st):
    return Candidate(key, root, path, st.st_size, st.st_mtime_ns,
                     st.st_dev, st.st_ino)


def _scan_stopped(cancel, deadline):
    return ((cancel is not None and cancel.is_set())
            or (deadline is not None and time.monotonic() > deadline))


def cleanable_status(status):
    """A partial index is an exact reviewed subset, so it may still clean.
    Only a failed scan (nothing readable) has nothing reviewed to act on."""
    return status in ("complete", "partial")


class Category:
    def __init__(self, key, label, desc, roots, kind="files", default=True,
                 admin=False, patterns=None):
        self.key = key
        self.label = label
        self.desc = desc
        self.roots = roots
        self.kind = kind          # "files", "named" or "recyclebin"
        self.default = default
        self.admin = admin        # typically needs admin / things may be locked
        self.patterns = tuple(patterns) if patterns else NAMED_PATTERNS

    def scan_roots(self, roots):
        """(count, bytes) estimate over the given roots (Disk page)."""
        if self.kind == "recyclebin":
            return recycle_size()
        if self.kind == "named":
            count = total = 0
            for r in roots:
                vr = validate_root(r)
                if not vr:
                    continue
                for f in eligible_named_files(vr, self.patterns):
                    try:
                        total += os.path.getsize(f)
                        count += 1
                    except OSError:
                        pass
            return count, total
        count, total, _complete = root_sizes(roots)
        return count, total

    def scan(self):
        """Return (count, bytes) from a fresh index. Read-only."""
        if self.kind == "recyclebin":
            return recycle_size()
        res = self.scan_index()
        return len(res.candidates), sum(c.size for c in res.candidates)

    def scan_index(self, cancel=None, deadline=None, max_items=MAX_CANDIDATES):
        """Build the candidate index. Status: complete/partial/failed."""
        if self.kind == "recyclebin":
            _i, _s, ok = _recycle_query()
            return IndexResult([], "complete" if ok else "failed",
                               0 if ok else 1, [])
        roots, bad = [], []
        for r in self.roots:
            vr = validate_root(r)
            if vr:
                roots.append(vr)
            else:
                bad.append(r)
        if not roots:
            return IndexResult([], "failed", len(bad), bad)
        errors = len(bad)
        cands = []
        if self.kind == "named":
            for root in roots:
                for f in eligible_named_files(root, self.patterns):
                    try:
                        st = os.lstat(f)
                    except OSError:
                        errors += 1
                        continue
                    cands.append(_candidate(self.key, root, f, st))
            status = "complete"
            if len(cands) > max_items:
                cands = cands[:max_items]
                status = "partial"
            return IndexResult(cands, status, errors, bad)

        exclusions = temp_exclusions()
        stopped = False
        walked_roots = 0

        for root in roots:
            if stopped:
                break
            state = {"seen": False, "root_failed": False}

            def _onerr(_e, _state=state, _root=root):
                nonlocal errors
                errors += 1
                fn = getattr(_e, "filename", None)
                if fn and os.path.realpath(str(fn)) == _root:
                    _state["root_failed"] = True

            for dirpath, dirs, files in os.walk(root, onerror=_onerr):
                state["seen"] = True
                if _scan_stopped(cancel, deadline):
                    stopped = True
                    break
                if _is_excluded_dir(dirpath, exclusions):
                    dirs[:] = []
                    continue
                keep = []
                for d in dirs:
                    dp = os.path.join(dirpath, d)
                    if _is_excluded_dir(dp, exclusions):
                        continue
                    if IS_WIN and not _plain_dir(dp):
                        continue
                    keep.append(d)
                dirs[:] = keep
                for fn in files:
                    if _scan_stopped(cancel, deadline):
                        stopped = True
                        break
                    if len(cands) >= max_items:
                        stopped = True
                        break
                    fp = os.path.join(dirpath, fn)
                    try:
                        st = os.lstat(fp)
                    except FileNotFoundError:
                        continue  # rotated away mid-scan; not an error
                    except OSError:
                        errors += 1
                        continue
                    if stat.S_ISLNK(st.st_mode) or _is_reparse(st):
                        continue
                    if not stat.S_ISREG(st.st_mode):
                        continue
                    cands.append(_candidate(self.key, root,
                                            os.path.realpath(fp), st))
            if state["seen"]:
                walked_roots += 1
        # Skipped nested locations are counted in errors but do not poison
        # the scan: partial means cut short in time, failed means no root
        # could be walked at all. Both partial indexes stay cleanable.
        if stopped:
            status = "partial"
        elif walked_roots == 0:
            status = "failed"
        else:
            status = "complete"
        return IndexResult(cands, status, errors, bad)

    def clean_candidates(self, cands, skipped_out=None):
        """Delete only indexed items, revalidated one by one.

        Returns {"removed", "freed" (logical sizes), "errors", "skipped"}
        where skipped is [(path, reason)]. Reasons: missing, changed,
        protected, link, locked, outside, ineligible, excluded.
        """
        removed = freed = 0
        skipped = []
        exclusions = temp_exclusions()
        validated = {}

        def skip(cand, reason):
            skipped.append((cand.path, reason))

        for cand in cands:
            if cand.root not in validated:
                validated[cand.root] = validate_root(cand.root)
            root = validated[cand.root]
            rp = os.path.realpath(cand.path)
            if root is None or cand.root != root or not _within(rp, [root]):
                skip(cand, "outside")
                continue
            if _within(rp, exclusions) or _is_excluded_dir(os.path.dirname(rp),
                                                            exclusions):
                skip(cand, "excluded")
                continue
            if self.kind == "named":
                if (os.path.dirname(rp) != root
                        or not _matches_named(os.path.basename(rp), self.patterns)):
                    skip(cand, "ineligible")
                    continue
            if os.path.islink(cand.path):
                skip(cand, "link")
                continue
            try:
                st = os.lstat(rp)
            except FileNotFoundError:
                skip(cand, "missing")
                continue
            except OSError:
                skip(cand, "locked")
                continue
            if stat.S_ISLNK(st.st_mode) or _is_reparse(st):
                skip(cand, "link")
                continue
            if _is_readonly(st):
                skip(cand, "protected")
                continue
            # identity is the file itself (index + size); a touched mtime
            # alone does not make it a different file
            if (st.st_size != cand.size
                    or (cand.ino and st.st_ino != cand.ino)
                    or (cand.dev and st.st_dev != cand.dev)):
                skip(cand, "changed")
                continue
            try:
                os.remove(rp)
            except OSError:
                skip(cand, "locked")
                continue
            removed += 1
            freed += cand.size
        if skipped_out is not None:
            skipped_out.extend(p for p, _r in skipped)
        return {"removed": removed, "freed": freed,
                "errors": len(skipped), "skipped": skipped}

    def clean(self, skipped=None):
        """Delete a fresh index. Return (removed, freed, errors)."""
        if self.kind == "recyclebin":
            items, size, err, _state = empty_recycle()
            return items, size, err
        res = self.scan_index()
        out = self.clean_candidates(res.candidates, skipped)
        return out["removed"], out["freed"], out["errors"]


def skip_running_browsers(cats, running):
    """(kept, skipped_labels): drop the browser bundle while a browser runs."""
    if not running:
        return list(cats), []
    kept, skipped = [], []
    for c in cats:
        if c.key == "browser":
            skipped.append(c.label)
        else:
            kept.append(c)
    return kept, skipped


def default_categories():
    cats = []
    tmp = tempfile.gettempdir()
    temp_roots = [tmp, _expand(r"%TEMP%"), _expand(r"%TMP%")]
    if IS_WIN:
        temp_roots.append(_expand(r"%SystemRoot%\Temp"))
    temp_roots = list(dict.fromkeys(d for d in temp_roots if d and os.path.isdir(d)))
    cats.append(Category("temp", "Temporary files",
                         "Windows and app temp files that are safe to clear",
                         temp_roots))

    if not IS_WIN:
        return cats

    cats.append(Category("browser", "Browser cache",
                         "Cached web files for Chrome, Edge, Brave, Firefox, Opera and "
                         "Vivaldi - NOT history, logins or passwords. Close browsers first",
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
                         "The system/Internet Explorer web cache (INetCache)",
                         _glob_dirs([r"%LOCALAPPDATA%\Microsoft\Windows\INetCache"])))

    cats.append(Category("thumbs", "Thumbnail & icon cache",
                         "Explorer's thumbnail and icon databases; Windows rebuilds them",
                         _glob_dirs([r"%LOCALAPPDATA%\Microsoft\Windows\Explorer"]),
                         kind="named"))

    cats.append(Category("shaders", "GPU shader cache",
                         "DirectX / NVIDIA / AMD / Intel shader caches; games rebuild them",
                         _glob_dirs([
                             r"%LOCALAPPDATA%\D3DSCache",
                             r"%LOCALAPPDATA%\NVIDIA\DXCache",
                             r"%LOCALAPPDATA%\NVIDIA\GLCache",
                             r"%LOCALAPPDATA%\AMD\DxCache",
                             r"%LOCALAPPDATA%\AMD\DxcCache",
                             r"%LOCALAPPDATA%\Intel\ShaderCache",
                         ])))

    cats.append(Category("apps", "App caches",
                         "Cache folders for Discord, Slack, Teams and the Epic launcher",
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
                         "Leftover crash dumps and Windows Error Reporting files",
                         _glob_dirs([
                             r"%LOCALAPPDATA%\CrashDumps",
                             r"%LOCALAPPDATA%\Microsoft\Windows\WER",
                             r"%ProgramData%\Microsoft\Windows\WER",
                             r"%SystemRoot%\Minidump",
                         ])))

    cats.append(Category("update", "Windows Update cache",
                         "Downloaded update files. Windows re-downloads them if needed. "
                         "Usually needs admin and the Update service may lock files",
                         _glob_dirs([r"%SystemRoot%\SoftwareDistribution\Download"]),
                         default=False, admin=True))

    cats.append(Category("prefetch", "Prefetch data",
                         "App launch-prediction data; Windows rebuilds it. Needs admin",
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
def _drive_type(drive):
    """GetDriveTypeW result for a drive root like 'C:' (0 when it fails)."""
    if not IS_WIN:
        return 0
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
        k32.GetDriveTypeW.restype = ctypes.c_uint
        return int(k32.GetDriveTypeW(drive + "\\"))
    except Exception:
        return 0


def _drive_bus_type(drive):
    """STORAGE_BUS_TYPE (7 = USB) via IOCTL_STORAGE_QUERY_PROPERTY, or None."""
    if not IS_WIN:
        return None
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.CreateFileW(drive + "\\", 0, 3, None, 3, 0, None)
        if not h or h == -1:  # NULL / INVALID_HANDLE_VALUE
            return None
        try:
            query = ctypes.create_string_buffer(8)  # property 0, query type 0
            buf = ctypes.create_string_buffer(512)
            returned = ctypes.c_ulong(0)
            ok = k32.DeviceIoControl(h, 0x2D1400, query, 8, buf, 512,
                                     ctypes.byref(returned), None)
            if not ok:
                return None
            # BusType sits at offset 16 in STORAGE_DEVICE_DESCRIPTOR
            return int(ctypes.cast(buf, ctypes.POINTER(ctypes.c_int32))[4])
        finally:
            k32.CloseHandle(h)
    except Exception:
        return None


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
    if _drive_type(drive) != 3:
        return False
    # USB HDD enclosures also report DRIVE_FIXED; the bus check excludes them
    return _drive_bus_type(drive) != 7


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
