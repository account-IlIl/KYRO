"""Self-update from GitHub Releases (account-IlIl/KYRO).

Flow: check latest release (cached, per-version skip respected) ->
user consent -> download asset -> verify SHA-256 against the release's
SHA256SUMS.txt -> apply:
  * installed builds: launch KYRO-Setup.exe elevated + silent (in-place
    upgrade; the AppData kyro data folder is never touched);
  * portable builds: a detached PowerShell helper waits for this process
    to exit, replaces the exe, and relaunches.

All network/IO failures degrade to (None, latest, error) - update checks
must never break startup.
"""
import hashlib
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

REPO = "account-IlIl/KYRO"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
UNINSTALL_KEY = (r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
                 r"\{7C3A9E21-4B6D-4F2A-9E85-1D0C5B7A3F42}_is1")
USER_AGENT = "KYRO-Updater/1.0"
SETUP_ASSET = "KYRO-Setup.exe"
PORTABLE_ASSET = "KYRO-Cleaner.exe"
PORTABLE_EXE = "KYRO Cleaner.exe"


@dataclass
class UpdateInfo:
    tag: str
    version: str            # normalised, e.g. "1.2.0"
    version_tuple: tuple
    name: str = ""
    html_url: str = ""
    published_at: str = ""
    assets: dict = field(default_factory=dict)  # name -> {"url":..., "size":...}


def parse_version(value):
    if not value:
        return None
    v = str(value).strip().lstrip("vV")
    v = v.split("-", 1)[0].split("+", 1)[0]
    parts = []
    for chunk in v.split("."):
        if not chunk.isdigit():
            return None
        parts.append(int(chunk))
    return tuple(parts) if parts else None


def is_newer(latest, current):
    if not latest or not current:
        return False
    n = max(len(latest), len(current))
    return latest + (0,) * (n - len(latest)) > current + (0,) * (n - len(current))


def _ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _state_path(data_dir):
    return Path(data_dir) / "update_state.json"


def _load_state(data_dir):
    try:
        return json.loads(_state_path(data_dir).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_state(data_dir, state):
    try:
        p = _state_path(data_dir)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(state, indent=2), encoding="utf-8")
    except OSError:
        pass


def skip_version(data_dir, version):
    state = _load_state(data_dir)
    state["skipped_version"] = version
    _save_state(data_dir, state)


def _info_from_release(rel):
    tag = rel.get("tag_name") or ""
    vt = parse_version(tag)
    if vt is None:
        return None
    assets = {}
    for a in rel.get("assets", []) or []:
        if a.get("name") and a.get("browser_download_url"):
            assets[a["name"]] = {"url": a["browser_download_url"],
                                 "size": int(a.get("size") or 0)}
    return UpdateInfo(
        tag=tag, version=tag.lstrip("vV"), version_tuple=vt,
        name=rel.get("name") or tag, html_url=rel.get("html_url") or "",
        published_at=rel.get("published_at") or "", assets=assets)


def _info_to_dict(info):
    return {"tag": info.tag, "version": info.version, "name": info.name,
            "html_url": info.html_url, "published_at": info.published_at,
            "assets": info.assets}


def _info_from_dict(d):
    vt = parse_version(d.get("version") or d.get("tag"))
    if vt is None:
        return None
    return UpdateInfo(tag=d.get("tag", ""), version=d.get("version", ""),
                      version_tuple=vt, name=d.get("name", ""),
                      html_url=d.get("html_url", ""),
                      published_at=d.get("published_at", ""),
                      assets=d.get("assets") or {})


def asset_for(info, kind):
    """(name, asset) for kind 'setup' or 'portable', or None.

    Exact names win; versioned setup names (KYRO-Setup-1.2.0.exe) and the
    spaced portable name (KYRO Cleaner.exe) also match.
    """
    if kind == "setup":
        exact, prefixes = SETUP_ASSET, ("KYRO-Setup",)
    else:
        exact, prefixes = PORTABLE_ASSET, ("KYRO-Cleaner", "KYRO Cleaner")
    if exact in info.assets:
        return exact, info.assets[exact]
    for name, asset in info.assets.items():
        if name.startswith(prefixes):
            return name, asset
    return None


def _fetch_latest_json(etag=None):
    """GET latest release. Returns (release_dict_or_None, etag).
    None dict means 304 Not Modified (conditional request, not rate-counted)."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    if etag:
        headers["If-None-Match"] = etag
    req = urllib.request.Request(LATEST_URL, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20, context=_ssl_context()) as r:
            return json.loads(r.read().decode("utf-8", "ignore")), r.headers.get("ETag") or etag
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return None, etag
        raise


def check_for_update(current_version, data_dir, *, force=False,
                     min_interval_hours=0.5, _fetch=None):
    """Returns (update_info_or_None, latest_version_or_None, error_or_None).

    Results are cached in <data_dir>/update_state.json. Within
    `min_interval_hours` of the last check the cache is used directly;
    otherwise a conditional (ETag) request revalidates cheaply.
    """
    cur = parse_version(current_version)
    state = _load_state(data_dir)
    skipped = state.get("skipped_version")
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    last_checked = state.get("last_checked_at")
    fresh = False
    if last_checked:
        try:
            t = datetime.fromisoformat(last_checked.replace("Z", "+00:00"))
            fresh = (now - t).total_seconds() < min_interval_hours * 3600
        except ValueError:
            fresh = False

    def _from_cached():
        cached = _info_from_dict(state.get("latest_info") or {})
        latest = state.get("latest_version")
        if cached and is_newer(cached.version_tuple, cur) and cached.version != skipped:
            return cached, latest, None
        return None, latest, None

    if fresh and not force:
        return _from_cached()

    etag = state.get("etag")
    try:
        result = (_fetch or _fetch_latest_json)(etag)
    except Exception as e:
        return None, state.get("latest_version"), str(e)
    if isinstance(result, dict):  # injected fakes may return just the release
        rel, new_etag = result, etag
    else:
        rel, new_etag = result
    if rel is None:  # 304 Not Modified
        state["last_checked_at"] = stamp
        _save_state(data_dir, state)
        return _from_cached()

    info = _info_from_release(rel or {})
    state["last_checked_at"] = stamp
    if new_etag:
        state["etag"] = new_etag
    if info is None:
        _save_state(data_dir, state)
        return None, state.get("latest_version"), "unparseable release response"
    state["latest_version"] = info.version
    state["latest_info"] = _info_to_dict(info)
    _save_state(data_dir, state)
    if is_newer(info.version_tuple, cur) and info.version != skipped:
        return info, info.version, None
    return None, info.version, None


def fetch_sums(info):
    """Parse the release SHA256SUMS.txt asset -> {filename: sha256hex}."""
    asset = info.assets.get("SHA256SUMS.txt")
    if not asset:
        return {}
    req = urllib.request.Request(asset["url"], headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30, context=_ssl_context()) as r:
        text = r.read().decode("utf-8", "ignore")
    return parse_sums(text)


def parse_sums(text):
    out = {}
    for line in (text or "").splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and len(parts[0]) == 64:
            name = parts[1].lstrip("*").split("/")[-1]
            out[name] = parts[0].lower()
    return out


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


def download_asset(url, dest, *, progress_cb=None, cancel=None, timeout=120):
    """Download to dest (streaming). Returns the file's SHA-256 hex."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    h = hashlib.sha256()
    done = 0
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as r:
        try:
            total = int(r.headers.get_content_length() or 0)
        except Exception:
            total = 0
        with open(dest, "wb") as f:
            while True:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("download cancelled")
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress_cb:
                    progress_cb(done, total)
    return h.hexdigest()


def _read_uninstall_values():
    """Inno uninstall registry values for KYRO, or {} when not registered."""
    if not sys.platform.startswith("win"):
        return {}
    try:
        import winreg
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for sub in (UNINSTALL_KEY, r"Software\WOW6432Node\\" + UNINSTALL_KEY):
                try:
                    with winreg.OpenKey(hive, sub) as key:
                        vals = {}
                        for name in ("DisplayIcon", "InstallLocation",
                                     "UninstallString"):
                            try:
                                vals[name] = winreg.QueryValueEx(key, name)[0]
                            except OSError:
                                pass
                        if key:
                            return vals
                except OSError:
                    continue
    except Exception:
        pass
    return {}


def installed_exe_path():
    """Path of the exe the Inno registration points at, or None."""
    vals = _read_uninstall_values()
    if not vals:
        return None
    icon = str(vals.get("DisplayIcon") or "").split(",")[0].strip().strip('"')
    if icon:
        return Path(icon)
    loc = str(vals.get("InstallLocation") or "").strip().strip('"')
    if loc:
        return Path(loc) / PORTABLE_EXE
    return None


def _same_path(a, b):
    try:
        return os.path.normcase(os.path.realpath(str(a))) == \
            os.path.normcase(os.path.realpath(str(b)))
    except Exception:
        return str(a).casefold() == str(b).casefold()


def is_installed(current_exe=None):
    """With an exe path: True only when that exact exe is the installed one.
    Without: True when any KYRO uninstall registration exists."""
    if not sys.platform.startswith("win"):
        return False
    if current_exe is not None:
        installed = installed_exe_path()
        return installed is not None and _same_path(installed, current_exe)
    return bool(_read_uninstall_values())


def is_installed_for(current_exe=None):
    """Installed-mode check bound to the running executable."""
    return is_installed(current_exe or sys.executable)


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def portable_targets(current_exe=None):
    """{running filename: absolute target} next to the running exe.

    The exact running name is preserved (release builds ship the
    hyphenated name; renamed copies keep their name too).
    """
    exe = Path(current_exe or sys.executable).resolve()
    return {exe.name: exe}


def launch_setup_installer(setup_path):
    """Launch the Inno setup elevated + silent (in-place upgrade)."""
    args = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"
    if sys.platform.startswith("win"):
        import ctypes
        rc = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", str(setup_path), args, str(Path(setup_path).parent), 1)
        return int(rc) > 32
    subprocess.Popen([str(setup_path)])
    return True


def _ps_str(value):
    return "'" + str(value).replace("'", "''") + "'"


def portable_replace(new_files, current_pid, launch_target):
    """Replace the running exe after this process exits, then relaunch.

    new_files: {downloaded_temp_path: final_target_path}. The helper backs
    up the current exe to <target>.prev, copies the new one in, verifies
    size + SHA-256, restores the backup on any mismatch, and only then
    relaunches. Returns the script path.
    """
    pairs = [(str(Path(src)), str(Path(dst))) for src, dst in new_files.items()]
    lines = [
        "$ErrorActionPreference = 'SilentlyContinue'",
        f"while (Get-Process -Id {int(current_pid)} -ErrorAction SilentlyContinue) {{ Start-Sleep -Milliseconds 400 }}",
    ]
    for src, dst in pairs:
        lines.append("Copy-Item -LiteralPath %s -Destination %s -Force"
                     % (_ps_str(dst), _ps_str(dst + ".prev")))
        lines.append("Copy-Item -LiteralPath %s -Destination %s -Force"
                     % (_ps_str(src), _ps_str(dst)))
        lines.append(
            "$ok = (Test-Path -LiteralPath %s) -and "
            "((Get-Item -LiteralPath %s).Length -eq (Get-Item -LiteralPath %s).Length) -and "
            "((Get-FileHash -LiteralPath %s).Hash -eq (Get-FileHash -LiteralPath %s).Hash)"
            % (_ps_str(dst), _ps_str(dst), _ps_str(src), _ps_str(dst), _ps_str(src)))
        lines.append(
            "if (-not $ok) { Copy-Item -LiteralPath %s -Destination %s -Force; exit 1 }"
            % (_ps_str(dst + ".prev"), _ps_str(dst)))
    lines.append("Start-Process -FilePath %s" % _ps_str(launch_target))
    for src, _dst in pairs:
        lines.append(f"Remove-Item -LiteralPath '{src}' -Force")
    lines.append("Remove-Item -LiteralPath $PSCommandPath -Force")
    script = Path(tempfile.mkdtemp(prefix="kyro-update-")) / "kyro-update.ps1"
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if sys.platform.startswith("win"):
        creationflags = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED | NEW_GROUP | CREATE_NO_WINDOW
        subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-WindowStyle", "Hidden", "-File", str(script)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=creationflags,
            close_fds=True)
    else:
        subprocess.Popen(["pwsh", "-File", str(script)] if shutil.which("pwsh") else ["true"])
    return script
