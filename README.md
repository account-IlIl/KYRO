<p align="center">
  <img src="kyro-cleaner/src/assets/app/logo.png" alt="KYRO logo — silver K emblem" width="256">
</p>

# KYRO — local Windows temp, cache, memory and disk cleaner

KYRO measures a fixed set of temp and cache locations, shows what each one
is holding, and deletes only the categories you tick. It also trims memory,
finds the largest files and folders on a drive, and runs the Windows disk
optimize pass. No account, no license check, no ads — and no network calls
except the optional update check.

> **Honest scope:** KYRO only ever touches a fixed list of well-known
> temp/cache roots — never your documents, Desktop, Downloads, Program
> Files, system files, or the registry. Deletion is permanent (there is no
> undo), so SCAN first and review the ticks before you clean.

## Screenshots

| Cleaner | Memory |
|:---:|:---:|
| ![KYRO cleaner tab with cache categories](kyro-cleaner/docs/screenshot.png) | ![KYRO memory tab with RAM readout](kyro-cleaner/docs/memory.png) |

## How it works

```
  fixed cache roots (hard-coded list)       this machine
  ────────────────────────────────── ─────────────────────────────
  Temp · browser caches · INetCache  ─┐
  thumbnails · GPU shaders · app     ─┤     ┌─ SCAN (read-only) ─ sizes per category ─┐
  caches · dumps · Update cache      ─┼►    │                                         ├─► tick + confirm ─► delete
  Prefetch · Recycle Bin             ─┘     └─ delete checked INSIDE its roots ───────┘
                                            Memory: trim · purge standby · flush cache (admin steps fail soft)
                                            Disk: largest files/folders + defrag /O (fixed drives only)
```

Scanning is read-only. Before anything is deleted, every path is checked
to be inside its category's known roots, files in use are skipped rather
than forced, and if a ticked browser is still running KYRO asks before
force-quitting it and cleaning its cache. Skipped files held by an app are
reported by name (via the Windows Restart Manager) so you know what to
close and clean again.

## Quick start

### Installer / portable exe (Windows, recommended)

Download **`KYRO-Setup.exe`** (installer) or **`KYRO-Cleaner.exe`**
(portable, run anywhere) from the
[latest GitHub Release](https://github.com/account-IlIl/KYRO/releases) —
no Python needed. The installer is per-user by default (no UAC) and
registers KYRO in Settings → Apps with Start Menu shortcuts; the wizard can
elevate to an all-users Program Files install. The portable exe is a single
file: run it from wherever you dropped it.

The build is not code-signed, so SmartScreen may warn on first launch:
*More info → Run anyway*. Your settings and history live in
`%APPDATA%\kyro\cleaner.json` regardless of install method, and uninstalling
leaves that folder intact.

No install? Everything also works from source:

```powershell
cd kyro-cleaner/src/assets/app
python kyro.py            # or double-click run.bat
```

KYRO launches as a normal user with no UAC prompt. **RUN AS ADMIN** on the
Cleaner tab relaunches it elevated and unlocks the admin-only categories
(Windows Update cache, Prefetch, standby purge, file-cache flush, disk
optimize, start-with-Windows).

## Features

### Cleaner

- **SCAN** measures every category read-only, fills the per-category sizes,
  and enables **Clean selected** — which always confirms with the list of
  categories and the estimated size before anything is removed.
- 10 categories: temp files; browser cache (Chrome, Edge, Brave, Firefox,
  Opera, Vivaldi — cached web files only, *not* history, logins or
  passwords); Windows web cache (INetCache); thumbnail & icon cache; GPU
  shader cache (DirectX/NVIDIA/AMD/Intel); app caches (Discord, Slack,
  Teams, Epic); crash & error dumps; Windows Update cache (admin);
  Prefetch (admin); Recycle Bin.
- The action bar shows live selected totals ("7 categories selected ·
  about 1.2 GB selected") and Clean stays disabled until a scan has run
  and an eligible category is ticked. After cleaning you see the actual
  freed bytes, files removed, and anything skipped or in use.

### Memory

Live RAM readout (total / in use / free) with a circular usage gauge,
refreshed every 2.5 s while the tab is open. **Free memory** trims every
process working set (`EmptyWorkingSet`) and, with admin, purges the standby
list (`NtSetSystemInformation`) and flushes the system file cache
(`SetSystemFileCacheSize`). Steps needing admin are reported as skipped;
protected processes are skipped, not errors. Windows manages RAM on its
own — manual trimming can temporarily reduce performance, and more free
RAM does not always mean a faster PC.

### Disk

Pick a drive to see its capacity, usage bar, and free space. **Scan disk**
sizes the cleaner roots on that drive, then lists the largest files and
folders (25 s time-boxed walk; click a row to open it in Explorer).
**Optimize** runs the Windows defrag `/O` pass for the drive's media type
(defrag on a hard disk, retrim on an SSD) — internal fixed drives only,
admin required, Stop cancels it.

### Log

Timestamped cleanup, disk-scan, memory-pass, optimization and update
entries as a date-grouped timeline, with a **Raw log** view for the exact
diagnostic lines. **Clear log** empties the list; **Open settings folder**
shows the JSON file.

### Settings & updates

- **Start with Windows** (admin mode) registers an elevated Task Scheduler
  logon task — KYRO starts ~20 s after sign-in with highest privileges and
  no UAC prompt, runs on battery with no time limit. If the scheduler is
  unavailable it falls back to an HKCU Run entry (which does prompt).
- **Close to tray** keeps KYRO in the notification area on window close.
- **Check for updates** (on by default): a launch-time check against
  GitHub Releases, ETag-revalidated so unchanged releases cost one cheap
  conditional request. Downloads are verified against the release
  `SHA256SUMS.txt` before anything is installed — installed builds upgrade
  silently in place, portable builds are replaced and relaunched. Skip a
  version, turn checks off, or set `KYRO_NO_UPDATE_CHECK=1`. Update
  failures only ever log; they never block startup.

## Privacy

- Cleaning and scanning are entirely local. Nothing is uploaded.
- The only network call anywhere is the optional update check/download to
  GitHub Releases (plus the SUPPORT button, which only opens
  https://ox0n.cloud/ when clicked).
- Settings and history stay in `%APPDATA%\kyro\cleaner.json`; update state
  in `update_state.json` next to it.
- No input hooks, no background services, no scheduled tasks beyond the
  optional start-with-Windows entry described above.

## Safety

- Every delete is checked against the fixed cache roots before it runs —
  there is no "enter a path" box, so KYRO can't be pointed at your files.
- Deletion is permanent and the confirmation dialog is the only gate. Keep
  your own backups.
- Files in use are skipped, not forced. Browsers are only force-quit with
  your explicit say-so, and apps holding skipped files are named in a popup
  and in the LOG.
- Disk optimize refuses anything that isn't a local fixed drive, and admin
  steps fail soft with a clear "needs admin" message instead of half
  succeeding.

## GUI

Five pages — **Cleaner**, **Memory**, **Disk**, **Log**, **Settings** — in
the Obsidian shell: compact header, sidebar navigation with outline icons,
and a status footer. A first-run welcome dialog sets the two background
defaults (start with Windows, close to tray); both can be changed later in
Settings. Closing the window hides KYRO to the **system tray** by default
— right-click the tray icon to open KYRO or exit for real. Nothing scans
until you press Scan.

## Development

```powershell
cd kyro-cleaner/src/assets/app
pip install -r requirements.txt   # customtkinter; Python 3.10+
python -m py_compile kyro.py kyro_ui.py kyro_cleaner.py kyro_memory.py kyro_settings.py kyro_tray.py kyro_updater.py kyro_theme.py
build_exe.bat        # portable dist\KYRO Cleaner.exe (PyInstaller)
build_installer.bat  # portable exe + dist\installer\KYRO-Setup.exe (Inno Setup 6)
```

The app is CustomTkinter + stdlib ctypes (memory trim, tray, Recycle Bin,
Restart Manager). Pillow is only used on the build machine by
`make_assets.py` to bake the runtime PNGs and icon; it never ships in the
exe. See `kyro-cleaner/DEVELOPER-HANDOFF.md` for architecture, safety
rules and build notes.

## Layout

```
README.md  LICENSE                 <- repo root (this file)
kyro-cleaner/                       <- the app + download site
  src/assets/app/                   <- the desktop app (real product)
    kyro.py                         entry point: dependency check -> UI
    kyro_ui.py                      CustomTkinter shell: sidebar, five pages, dialogs
    kyro_theme.py                   Obsidian design tokens
    kyro_cleaner.py                 cleaner backend, large-file scan, defrag helpers
    kyro_memory.py                  memory trimmer: working sets, standby, file cache
    kyro_settings.py                JSON config, startup registry, drive list
    kyro_updater.py                 GitHub Releases self-update
    kyro_tray.py                    notification-area icon (ctypes)
    kyro.spec                       PyInstaller one-file build (portable exe)
    kyro.iss                        Inno Setup installer script
    build_exe.bat                   portable exe build
    build_installer.bat             portable exe + installer build
    make_assets.py                  bakes runtime PNGs + icons (dev only, Pillow)
  src/App.tsx                       download site
  docs/                             screenshots
  DEVELOPER-HANDOFF.md              developer notes
```

MIT licensed. Free and open source — no account, no license server, no paid tier.
