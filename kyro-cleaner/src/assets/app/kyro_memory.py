"""Windows memory helpers, ctypes only.

EmptyWorkingSet trims working sets, NtSetSystemInformation purges the
standby list and SetSystemFileCacheSize flushes the file cache. The last
two need admin.
"""
import ctypes
import os
import sys
from ctypes import wintypes

IS_WIN = sys.platform.startswith("win")

# NtSetSystemInformation information class / command
SYSTEM_MEMORY_LIST_INFORMATION = 80
MEMORY_PURGE_STANDBY_LIST = 4

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_SET_QUOTA = 0x0100
TOKEN_ADJUST_PRIVILEGES = 0x0020
TOKEN_QUERY = 0x0008
SE_PRIVILEGE_ENABLED = 0x0002


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]


class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [("PrivilegeCount", wintypes.DWORD),
                ("Privileges", LUID_AND_ATTRIBUTES * 1)]


def _kernel32():
    return ctypes.WinDLL("kernel32", use_last_error=True)


def _psapi():
    return ctypes.WinDLL("psapi", use_last_error=True)


def _advapi32():
    return ctypes.WinDLL("advapi32", use_last_error=True)


def _ntdll():
    return ctypes.WinDLL("ntdll", use_last_error=True)


def memory_stats():
    """(total_bytes, available_bytes), or None when the call fails."""
    if not IS_WIN:
        return None
    try:
        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if not _kernel32().GlobalMemoryStatusEx(ctypes.byref(st)):
            return None
        return int(st.ullTotalPhys), int(st.ullAvailPhys)
    except Exception:
        return None


def _enable_privilege(name):
    """Enable one token privilege. True when the call succeeded."""
    try:
        adv = _advapi32()
        k32 = _kernel32()
        token = wintypes.HANDLE()
        if not adv.OpenProcessToken(k32.GetCurrentProcess(),
                                    TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
                                    ctypes.byref(token)):
            return False
        try:
            luid = LUID()
            if not adv.LookupPrivilegeValueW(None, name, ctypes.byref(luid)):
                return False
            tp = TOKEN_PRIVILEGES()
            tp.PrivilegeCount = 1
            tp.Privileges[0].Luid = luid
            tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
            if not adv.AdjustTokenPrivileges(token, False, ctypes.byref(tp), 0,
                                             None, None):
                return False
            return ctypes.get_last_error() == 0
        finally:
            k32.CloseHandle(token)
    except Exception:
        return False


def _pids():
    """All process IDs, capped by the enumeration buffer size."""
    try:
        k32 = _kernel32()
        arr = (wintypes.DWORD * 4096)()
        used = wintypes.DWORD()
        if not _psapi().EnumProcesses(ctypes.byref(arr),
                                      ctypes.sizeof(arr),
                                      ctypes.byref(used)):
            return []
        count = used.value // ctypes.sizeof(wintypes.DWORD)
        return [int(arr[i]) for i in range(count) if arr[i]]
    except Exception:
        return []


def trim_working_sets():
    """EmptyWorkingSet every process we can open. Returns (trimmed, skipped)."""
    if not IS_WIN:
        return 0, 0
    k32 = _kernel32()
    ps = _psapi()
    trimmed = skipped = 0
    for pid in _pids():
        handle = k32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SET_QUOTA, False, pid)
        if not handle:
            skipped += 1
            continue
        try:
            if ps.EmptyWorkingSet(handle):
                trimmed += 1
            else:
                skipped += 1
        finally:
            k32.CloseHandle(handle)
    return trimmed, skipped


def purge_standby_list():
    """Purge the standby list. Needs admin + SeProfileSingleProcessPrivilege."""
    if not IS_WIN:
        return False
    if not _enable_privilege("SeProfileSingleProcessPrivilege"):
        return False
    try:
        cmd = ctypes.c_int(MEMORY_PURGE_STANDBY_LIST)
        status = _ntdll().NtSetSystemInformation(
            SYSTEM_MEMORY_LIST_INFORMATION, ctypes.byref(cmd),
            ctypes.sizeof(cmd))
        return int(status) == 0
    except Exception:
        return False


def flush_file_cache():
    """Flush the system file cache. Needs admin + SeIncreaseQuotaPrivilege."""
    if not IS_WIN:
        return False
    if not _enable_privilege("SeIncreaseQuotaPrivilege"):
        return False
    try:
        k32 = _kernel32()
        k32.SetSystemFileCacheSize.argtypes = [
            ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
        k32.SetSystemFileCacheSize.restype = wintypes.BOOL
        # (SIZE_T)-1 for both bounds flushes the cache to the default limit.
        return bool(k32.SetSystemFileCacheSize(
            ctypes.c_size_t(-1), ctypes.c_size_t(-1), 0))
    except Exception:
        return False


def clean():
    """Run the full pass and return the result dict.

    "freed" is the signed available-RAM change between two valid samples
    (None when either read failed) - a measurement, not a claim that the
    pass caused all of it.
    """
    before = memory_stats()
    result = {
        "before_total": before[0] if before else 0,
        "before_avail": before[1] if before else 0,
        "trimmed": 0,
        "skipped": 0,
        "standby": False,
        "file_cache": False,
        "after_total": before[0] if before else 0,
        "after_avail": before[1] if before else 0,
        "freed": None,
        "measurable": False,
        "any_success": False,
    }
    try:
        result["trimmed"], result["skipped"] = trim_working_sets()
        result["standby"] = purge_standby_list()
        result["file_cache"] = flush_file_cache()
    except Exception:
        pass
    result["any_success"] = bool(result["trimmed"] or result["standby"]
                                  or result["file_cache"])
    after = memory_stats()
    if after:
        result["after_total"] = after[0]
        result["after_avail"] = after[1]
    if before and after and before[0] and after[0]:
        result["measurable"] = True
        result["freed"] = after[1] - before[1]
    return result


def human(n):
    n = float(max(0, n))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%.1f %s" if unit != "B" else "%d B") % (n, unit)
        n /= 1024.0
    return "%.1f TB" % n
