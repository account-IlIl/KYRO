<p align="center">
  <img src="kyro-cleaner/src/assets/app/logo.png" alt="KYRO logo â€” silver K emblem" width="256">
</p>

# KYRO â€” local Windows temp, cache, memory and disk cleaner

KYRO measures a fixed set of temp and cache locations, shows what each one
is holding, and deletes only the categories you tick. It also trims memory,
finds the largest files and folders on a drive, and runs the Windows disk
optimize pass. No account, no license check, no ads â€” and no network calls
except the optional update check.

> **Honest scope:** KYRO only ever touches a fixed list of well-known
> temp/cache roots â€” never your documents, Desktop, Downloads, Program
> Files, system files, or the registry. Deletion is permanent (there is no
> undo), so SCAN first and review the ticks before you clean.

## Screenshots

| Cleaner | Memory |
|:---:|:---:|
| ![KYRO cleaner tab with cache categories](kyro-cleaner/docs/screenshot.png) | ![KYRO memory tab with RAM readout](kyro-cleaner/docs/memory.png) |

## How it works

```
  fixed cache roots (hard-coded list)              this machine
  â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€              â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
  Temp Â· browser caches Â· INetCache â”€â”
  thumbnails Â· GPU shaders Â· app     â”€â”¤   â”Œâ”€ SCAN (read-only) â”€ sizes per category â”€â”
  caches Â· dumps Â· Update cache Â·    â”€â”¼â”€â–º â”‚                                           â”œâ”€â–º tick + confirm â”€â–º delete
  Prefetch Â· Recycle Bin             â”€â”˜   â””â”€ every delete checked INSIDE its roots â”€â”€â”˜    (files in use are
                                                                                            skipped and named)
  Memory tab: EmptyWorkingSet trim + standby purge + file-cache flush (admin steps fail soft)
  Disk tools: largest files/folders walk (25 s cap) + defrag /O on fixed drives only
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
[latest GitHub Release](https://github.com/account-IlIl/KYRO/releases) â€”
no Python needed. The installer is per-user by default (no UAC) and
registers KYRO in Settings â†’ Apps with Start Menu shortcuts; the wizard can
elevate to an all-users Program Files install. The portable exe is a single
file: run it from wherever you dropped it.

The build is not code-signed, so SmartScreen may warn on first launch:
*More info â†’ Run anyway*. Your settings and history live in
`%APPDATA%\kyro\cleaner.json` regardless of install method, and uninstalling
leaves that folder intact.

No install? Everything also works from source:

```powershell
cd kyro-cleaner/src/assets/app
python kyro.py            # or double-click run.bat
```

KYRO launches as a normal user with no UAC prompt. **RUN AS ADMIN** on the
CLEANER tab relaunches it elevated and unlocks the admin-only categories
(Windows Update cache, Prefetch, standby purge, file-cache flush, disk
optimize, start-with-Windows).

## Features

| Area | What it does |
|---|---|
| **CLEANER** | SCAN measures every category read-only. Tick categories, press CLEAN SELECTED, confirm the list and estimated size, and KYRO deletes â€” then rescans. Categories: temp files; browser cache (Chrome, Edge, Brave, Firefox, Opera, Vivaldi â€” cache files only, not history/logins/passwords); Windows web cache (INetCache); thumbnail & icon cache; GPU shader cache (DirectX/NVIDIA/AMD/Intel); app caches (Discord, Slack, Teams, Epic); crash & error dumps; Windows Update cache (admin); Prefetch (admin); Recycle Bin. |
| **MEMORY** | Live RAM readout (total / in use / free) refreshed every 2.5 s while the tab is open. FREE MEMORY trims every process working set (`EmptyWorkingSet`) and, with admin, purges the standby list and flushes the system file cache. Steps needing admin are reported as skipped; protected processes are skipped, not errors. |
| **SETTINGS** | START WITH WINDOWS registers an elevated Task Scheduler logon task (~20 s after sign-in, no UAC prompt, battery-safe, no time limit; HKCU Run fallback if the scheduler is unavailable). CLOSE TO TRAY keeps KYRO in the notification area. CHECK FOR UPDATES (below). DISK picks a drive: SCAN DISK sizes the cleaner roots there and lists the largest files and folders (click a row to open it in Explorer); OPTIMIZE runs the Windows defrag `/O` pass for the drive's media type (admin, fixed drives only, STOP cancels). |
| **LOG** | Timestamped cleanup, disk-scan, optimization and update entries. CLEAR LOG empties the list; OPEN SETTINGS FOLDER shows the JSON file. |

### Updates

With **CHECK FOR UPDATES** on (default), KYRO checks GitHub Releases on
launch â€” ETag-revalidated, so an unchanged release costs one cheap
conditional request â€” and offers newer versions with a consent dialog.
Downloads are verified against the release `SHA256SUMS.txt` before anything
is installed: installed builds upgrade silently in place via the setup
installer, portable builds are replaced and relaunched. You can skip a
version or turn checks off in Settings; `KYRO_NO_UPDATE_CHECK=1` disables
the launch check entirely. Update failures only ever log â€” they never block
startup.

## Privacy

- Cleaning and scanning are entirely local. Nothing is uploaded.
- The only network call anywhere is the optional update check/download to
  GitHub Releases (plus the Discord link in the footer, which only opens
  when clicked).
- Settings and history stay in `%APPDATA%\kyro\cleaner.json`; update state
  in `update_state.json` next to it.
- No input hooks, no background services, no scheduled tasks beyond the
  optional start-with-Windows entry described above.

## Safety

- Every delete is checked against the fixed cache roots before it runs â€”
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

Four tabs â€” **CLEANER**, **MEMORY**, **SETTINGS**, **LOG** â€” in a dark
CTheme-style shell (Segoe UI prose, Consolas numbers, baked header art).
A first-run welcome dialog sets the two background defaults (start with
Windows, close to tray); both can be changed later in SETTINGS. Closing the
window hides KYRO to the **system tray** by default â€” right-click the tray
icon to open KYRO or exit for real. Nothing scans until you press SCAN.

## Development

```powershell
cd kyro-cleaner/src/assets/app
pip install -r requirements.txt   # customtkinter; Python 3.10+
python -m py_compile kyro.py kyro_ui.py kyro_cleaner.py kyro_memory.py kyro_settings.py kyro_tray.py kyro_updater.py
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
    kyro_ui.py                      CustomTkinter shell: tabs, cleaner, memory, disk tools, log
    kyro_cleaner.py                 cleaner backend, large-file scan, defrag helpers
    kyro_memory.py                  memory trimmer: working sets, standby, file cache
    kyro_settings.py                JSON config, startup registry, drive list
    kyro_updater.py                 GitHub Releases self-update
    kyro_tray.py                    notification-area icon (ctypes)
    kyro.spec                       PyInstaller one-file build (portable exe)
    kyro.iss                        Inno Setup installer script
    build_exe.bat                   portable exe build
    build_installer.bat             portable exe + installer build
    make_assets.py                  bakes runtime PNGs + icon (dev only, Pillow)
  src/App.tsx                       download site
  docs/                             screenshots
  DEVELOPER-HANDOFF.md              developer notes
```

MIT licensed. Free and open source â€” no account, no license server, no paid tier.
