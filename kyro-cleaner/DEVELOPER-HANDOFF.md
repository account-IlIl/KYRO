# KYRO — developer handoff

A standalone Windows PC cleaner (`KYRO Cleaner.exe`) plus a small React download
site. One tool, one job: scan a fixed set of temp/cache locations, show the
size of each, delete only the categories the user ticks.

No license, no activation, no account, no update check, no network calls,
no input hooks.

---

## 1. Repo layout

```
kyro-cleaner/
├─ src/
│  ├─ App.tsx, main.tsx, index.css, vite-env.d.ts   # the React download site
│  └─ assets/app/            # THE DESKTOP APP (Python) — the real product
│     ├─ kyro.py            # entry point: dependency check -> UI
│     ├─ kyro_ui.py         # CustomTkinter shell: tabs, cleaner, memory, disk tools, log
│     ├─ kyro_cleaner.py    # cleaner backend, large-file scan, defrag helpers
│     ├─ kyro_memory.py     # memory trimmer: working sets, standby, file cache
│     ├─ kyro_settings.py   # JSON config, startup registry, drive list
│     ├─ kyro_tray.py       # notification-area icon (ctypes, no pystray)
│     ├─ make_assets.py     # bakes the runtime PNGs (build machine, Pillow)
│     ├─ kyro.spec          # PyInstaller one-file build
│     ├─ kyro.iss           # Inno Setup installer script
│     ├─ build_exe.bat       # portable exe build
│     ├─ build_installer.bat # portable exe + installer build
│     ├─ run.bat / run.sh    # source launch
│     ├─ README.txt          # end-user instructions
│     ├─ bg.jpg             # source photo for bg_head.png
│     ├─ bg_head.png        # header art (photo, shade and grid baked)
│     ├─ logo_260.png, splash_bg.png, logo_66.png, logo_96.png,
│     │                        bg_orbital_wide/tall/sq.png
│     └─ kyro.ico           # window/exe/tray icon
├─ index.html, package.json, package-lock.json, tsconfig.json, vite.config.ts
└─ DEVELOPER-HANDOFF.md
```

Old license-issuer tooling and build artifacts live outside this repo; the
project folder contains only the cleaner and its site.

---

## 2. The desktop app

### Dependencies
```
pip install customtkinter
```
Python 3.10+ (tested on 3.12.3). Pillow is a build-machine dependency only:
`make_assets.py` uses it to bake the PNGs, and the exe excludes it. PyInstaller
only for building the exe.

### Run from source
```
cd src/assets/app
python kyro.py
```
KYRO launches unelevated. The **RUN AS ADMIN** button on the CLEANER action
bar calls
`kyro.relaunch_elevated()` (ShellExecuteW `runas`), which starts a second
process and quits the first. Admin-only categories and startup are gated
behind that elevation.
`run.bat` does the pip install and launch. `run.sh` is the same for
macOS/Linux, but the category list is Windows-specific; other systems only get
the temporary-files category.

### Cleaner design rules (`kyro_cleaner.py`)
- Only fixed, well-known temp/cache roots. There is no "enter a path" box.
- Every delete is checked to be inside one of the resolved roots before it
  runs (`_within`). Files in use are skipped, never forced.
- `scan()` is read-only and returns `(count, bytes)`. `clean()` returns
  `(removed, freed, errors)`.
- `recyclebin` is the only special kind; it calls `SHEmptyRecycleBinW`.
- Categories: temp, browser cache, Windows web cache (INetCache), thumbnail
  & icon cache, GPU shader cache, app caches (Discord/Slack/Teams/Epic), crash
  dumps, Windows Update cache (admin), Prefetch (admin), Recycle Bin.
- Admin categories are marked in the UI; standard users just see 0 for them
  when the read is denied.

### UI shell (`kyro_ui.py`)
- Obsidian redesign (see `revamp/KYRO-Obsidian-Design-Handoff.md` locally):
  tokens live in `kyro_theme.py` — background `#09090B`, sidebar `#101012`,
  surface `#151518`, border `#29292E`, text `#FAFAFA`/`#A1A1AA`/`#85858E`,
  accent `#F4F4F5`, success `#86C9A2`, warning `#E8C17A`, error `#F28B8B`.
  Inter is used when the font family is available, otherwise Segoe UI;
  Consolas for numbers/logs.
- Compact 56 px header (32 px emblem, "KYRO / System utility", READY +
  ADMIN/STANDARD status), 200 px sidebar (WORKSPACE nav with generated
  outline icons, SUPPORT button to `https://ox0n.cloud/`, admin status,
  Open source and Made by Synth lines) and a 30 px status footer
  ("System ready" / "Local processing"). 1140×910, minimum 960×680.
  Type sizes are driven by `UI_SCALE` (1.15) through `_f(size, bold, mono)`;
  bump the constant to resize every font at once, then check the fixed
  heights that hold text. `_dark_titlebar()` sets the DWM caption to
  `#101012` with light text.
- Five pages: Cleaner, Memory, Disk, Log, Settings, plus the `Splash`
  intro — a transparent borderless window (colorkeyed magenta, applied to
  the canvas HWND as a layered window) floating the baked `splash_bg.png`
  emblem over the desktop, then a 2 s eased progress bar and the version
  stamp. The splash falls back to canvas-drawn text if the image is missing.
- Orbital backdrop: a passive canvas behind the page hosts in the content
  area shows a baked brushed-graphite texture (`bg_orbital_wide/tall/sq.png`
  generated by `make_assets.py`, cover-cropped per aspect, debounced
  150 ms on resize, solid `#09090B` fallback). Page/body/scroll containers
  are colorkeyed near-black (`#010203`, layered window) after first map so
  the texture shows in gutters and card gaps; cards stay opaque. Wheel
  events over transparent areas are forwarded to the active scroller.
  Header, sidebar, footer, dialogs and splash are unchanged.
- `Welcome` is the one-time first-run modal. Two checkboxes, both on by
  default: START WITH WINDOWS registers the logon task on CONTINUE;
  CLOSE TO TRAY sets `close_to_tray`. `cfg["first_run"]` flips to false
  after CONTINUE, so the panel does not return. Existing configs without the
  key get the intro once after upgrading.
- Close behavior: `_on_close` hides to the notification area when
  `close_to_tray` is on and `kyro_tray` started, otherwise it quits. The icon
  is a ctypes `Shell_NotifyIconW` window on its own thread with a blocking
  message loop (no polling, no CPU while idle); it offers Open KYRO and Exit
  KYRO, and callbacks hop back to the Tk loop through `_post`. `_quit` stops
  the icon first, then destroys the root. If the icon cannot be created the
  welcome panel disables the tray row and X quits normally.
- Long-run guards: the LOG widget trims to `LOG_LINES` (400) while
  `history` stays capped at 200 in JSON. `_drain` polls the worker queue at
  40 ms while busy and backs off to 600 ms when idle. Both stop when
  `_closed` is set. `_quit` cancels those handles before destroying the
  root, terminates a running `defrag.exe`, and `_post` drops late worker
  results so nothing touches dead widgets.
- `kyro_cleaner.iter_files` prunes reparse points (junctions/symlinks) on
  Windows via `_plain_dir`, so a loop inside a cache tree cannot hang a
  scan or a delete.
- `App._post()` queues worker-thread results onto the Tk main loop; `_drain()`
  runs every 40 ms while work is pending.
- Nothing scans until SCAN is pressed. The only automatic work at launch is
  the logon-task refresh, the drive-size read and
  `clean_own_leftovers()` for temp folders from earlier runs.
- Drive sizes are read off the UI thread via `settings.drive_usage()`, one
  thread per drive, so a slow or sleeping disk cannot stall the window. Only
  fixed local drives are listed; removable and network volumes are skipped
  because querying them can block for seconds.
- SCAN runs all categories on a daemon thread, fills the per-category size
  labels and the reclaimable total, then enables CLEAN.
- CLEAN checks for running browsers first (force-quit dialog when ticked),
  then confirms with a list and estimated size, runs on a worker thread,
  reports freed bytes, names any apps holding skipped files in a dialog
  (Restart Manager), then rescans.
- Cleaner page: two stat cards (reclaimable space with last-run metadata,
  files detected), a grayscale space-breakdown bar (Temporary / Browser /
  Apps / Other from scan results, zero-safe), category list with
  Select all / Clear in its heading, and a fixed action bar with live
  selected-count/bytes text. Clean stays disabled until a scan has run and
  at least one eligible category is ticked.
- Memory page: circular Canvas gauge (percentage center, text equivalent
  in the stats column) over Total / In use / Available, operations card,
  fixed Refresh / Free memory action bar.
- Disk page (relocated from Settings): drive selector + Refresh, usage
  text with a utilization bar, SCAN DISK, OPTIMIZE, and the
  largest-files/folders lists.
- Log page: date-grouped timeline (newest 120 rows, others stay in Raw)
  with a Timeline / Raw log toggle; the raw textbox remains the source of
  truth. Clear log and Open settings folder are preserved.
- Settings page: startup switch, CLOSE TO TRAY switch, CHECK FOR UPDATES
  switch + CHECK NOW, and an About card (version, MIT, repo link).
- SCAN DISK measures the cleaner roots on the selected drive, then calls
  `kyro_cleaner.big_files()` on a daemon thread. That walk is time-boxed at
  `BIG_SCAN_SECONDS` (25 s), prunes reparse points and skips hardlinked or
  system stores (`WinSxS`, `servicing`, `System Volume Information`,
  `$Recycle.Bin`, `$WinREAgent`). It returns the top 8 files and the top 6
  folders aggregated three levels below the drive root. Rows are
  `CTkButton`s with the target path stashed on the widget; clicking opens
  Explorer with the file selected (`explorer /select,`) or the folder.
- OPTIMIZE runs `defrag.exe <drive> /O /H /U /V` after a confirmation.
  `optimize_command()` resolves the full `%SystemRoot%\System32\defrag.exe`
  path (PATH-free, so a stripped user PATH cannot break it) and refuses
  anything that is not a local fixed drive
  (`GetDriveTypeW` must return `DRIVE_FIXED`), so USB and network paths are
  rejected. Output is streamed line by line onto the result label via
  `_post`, the button flips to STOP and terminates the child, and completion
  re-reads drive usage. If defrag reports insufficient privileges (it exits
  0 even when it refuses), the UI offers RUN AS ADMIN instead of claiming
  success. The job shares `_busy` with scans, so both cannot run at once.

### Memory (`kyro_memory.py`)
- ctypes wrappers around documented Windows APIs; stdlib only.
- `memory_stats()` wraps `GlobalMemoryStatusEx` and returns
  `(total_bytes, available_bytes)`, or `(0, 0)` on failure.
- `trim_working_sets()` enumerates processes with `EnumProcesses`, opens each
  with `PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SET_QUOTA`, and calls
  `EmptyWorkingSet`. Protected processes are counted as skipped, not errors.
- `purge_standby_list()` enables `SeProfileSingleProcessPrivilege`, then
  calls `NtSetSystemInformation(SystemMemoryListInformation,
  MemoryPurgeStandbyList)`. Returns False without admin.
- `flush_file_cache()` enables `SeIncreaseQuotaPrivilege`, then calls
  `SetSystemFileCacheSize(SIZE_T(-1), SIZE_T(-1), 0)`. Returns False without
  admin.
- `clean()` measures before/after, runs the three steps, and returns a result
  dict (`trimmed`, `skipped`, `standby`, `file_cache`, `freed`, plus
  totals). A failed step reports `False` and the UI says
  "skipped (needs admin)".
- The MEMORY page refreshes stats immediately on tab entry and every 2.5 s
  while it is the active tab; `_switch_tab` cancels the timer when leaving.
  FREE MEMORY runs `clean()` on a daemon thread, then updates the cards,
  status line and log through `_post`.
- `kyro_memory` is a PyInstaller hidden import in `kyro.spec`.

### Settings (`kyro_settings.py`)
- JSON at `%APPDATA%\kyro\cleaner.json`, written atomically via `.tmp` +
  `os.replace`. `_clean()` coerces/limits every field on load and save.
- `start_with_windows` registers a Task Scheduler task named `KYRO` from
  XML (`/SC ONLOGON` equivalent) with a 20 s logon delay, `RunLevel`
  `HighestAvailable`, `InteractiveToken`, battery start/stop disabled and
  `ExecutionTimeLimit` `PT0S`. The elevated exe therefore starts at sign-in
  without a UAC prompt and is not killed after 72 hours or on battery. The
  action is rebuilt from `_exec_parts()` on every elevated launch, so moving
  the exe refreshes the path. If XML registration fails, `_create_task()`
  retries with the older `/TR ... /SC ONLOGON /RL HIGHEST` shape; if
  `schtasks` still fails (policy, standard user), `set_startup(True)` falls
  back to the `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` value
  `KYRO`, which does prompt at sign-in. `migrate_startup()` is called once
  per launch on a worker thread when the setting is on, removes a leftover
  Run value, and reports `task` / `run` / `""` for the SETTINGS note.
- `first_run` gates the welcome panel; `close_to_tray` gates X-to-tray. Both
  are boolean-coerced in `_clean()`, default true. `config_exists()` checks
  the new and legacy JSON paths before `load()` so a brand-new install knows
  to pre-tick START WITH WINDOWS.
- `drive_roots()` uses `os.listdrives()` (Python 3.12) with a
  `GetLogicalDrives` ctypes fallback and keeps fixed disks only.
  `drive_usage(path)` sizes one drive; `drives()` combines the two but blocks,
  so the UI runs it per drive on threads.
- History is capped at 200 lines. `set_startup()` returns `(ok, error)`.

### Build the exe
```
cd src/assets/app
build_exe.bat
```
The bat installs `customtkinter`, `pyinstaller` and `pillow`, runs
`make_assets.py` to rebake the PNGs, then builds `kyro.spec`.
Output: `dist\KYRO Cleaner.exe`, ~13 MB.

- The spec bundles `bg_head.png`, `logo_260.png`, `splash_bg.png`,
  `bg_orbital_wide.png`, `bg_orbital_tall.png`, `bg_orbital_sq.png`,
  `logo_66.png`, `logo_96.png`, `logo_32.png` and `kyro.ico` (plus nav
  icons via glob), plus the customtkinter data files. Hidden imports:
  `kyro_ui`, `kyro_cleaner`, `kyro_memory`, `kyro_settings`,
  `kyro_tray`, `kyro_updater`, `kyro_theme`.
- Excluded: `PIL`, `pystray`, `numpy`, `yaml`, `setuptools`, `pkg_resources`,
  `pip`, `unittest`, `doctest`, `pydoc`, `sqlite3`, `xml`,
  `xmlrpc`, `test` (`email`/`http` stay: `urllib.request` needs them). Dropping Pillow and pystray is what took the build from
  ~20 MB to ~11.6 MB; the tray is ctypes and the images are PNGs Tk loads
  itself.
- `optimize=2` strips docstrings and asserts. The spec also filters the
  collected tcl/tk data, dropping `tix8.4.3`, `nmake`, the legacy `tcl8`
  tree, demos, messages, `.lib` stubs and `*Config.sh`.
- `uac_admin=False` keeps the exe launchable by a standard user; elevation
  happens only through the RUN AS ADMIN button. `kyro_version.txt` stamps
  CompanyName, ProductName, FileVersion and LegalCopyright into the exe
  metadata, and `upx=False` avoids the compression heuristic AV engines score.
- Reference sizes on the dev box: 20.4 MB (Pillow + pystray) → 11.6 MB.

### Installer (`kyro.iss`, Inno Setup 6)
```
cd src/assets/app
build_installer.bat
```
Builds the portable exe first, then compiles `kyro.iss` with ISCC (the bat
locates it in `%LOCALAPPDATA%\Programs` or `Program Files`).

- Portable: `dist\KYRO Cleaner.exe` — single file, run it anywhere, nothing
  to install. This is the same exe `build_exe.bat` produces.
- Installer: `dist\installer\KYRO-Setup.exe` (~14 MB, unversioned name so
  the updater can find it). Per-user by
  default (`PrivilegesRequired=lowest`, installs to
  `%LOCALAPPDATA%\Programs\KYRO Cleaner`, no UAC); the wizard offers an
  all-users install to Program Files when elevated
  (`PrivilegesRequiredOverridesAllowed=dialog`). Registers in Apps
  (name, version, publisher Synth), Start Menu shortcuts (app +
  uninstaller), optional desktop shortcut task, and closes a running KYRO
  before overwriting it on upgrade.
- Uninstall removes the files and shortcuts and, through
  `CurUninstallStepChanged`, deletes the `KYRO` logon task and any leftover
  HKCU Run values. `%APPDATA%\kyro\cleaner.json` (settings + history) is
  deliberately kept.
- Keep the version in `kyro.iss` (`MyAppVersion`) in step with
  `kyro_version.txt` and `VERSION` in `kyro_ui.py`.
- Verified on the dev box: silent install into a temp dir, launch of the
  installed exe, then silent uninstall — files, shortcuts and the registry
  entry all removed cleanly.

### Updates (`kyro_updater.py`)
- Ported from AZUL's updater: launch-time (2.5 s after start) and manual
  CHECK NOW checks against `account-IlIl/KYRO` latest release on GitHub,
  ETag-revalidated and cached in `%APPDATA%\kyro\update_state.json`
  (12 h freshness window, per-version skip). `KYRO_NO_UPDATE_CHECK=1`
  disables the launch check. Failures only log — never block startup.
- Settings has a CHECK FOR UPDATES switch (`check_for_updates`, default on).
  Consent dialog offers Download & Install (installed builds: silent
  elevated Inno upgrade), Portable EXE instead (frozen builds: detached
  PowerShell helper replaces the exe after exit and relaunches), Skip this
  version, or Later. Source runs get the installer download instead.
- Downloads are verified against the release's `SHA256SUMS.txt` and the
  update aborts on any mismatch or missing checksum. Asset names are fixed
  (`KYRO-Setup.exe`, `KYRO-Cleaner.exe`); `build_installer.bat` stages both
  plus `SHA256SUMS.txt` in `dist\installer\` for upload.

Nuitka alternate (optional):
```
python -m nuitka --standalone --onefile --enable-plugin=tk-inter --lto=no ^
  --include-data-files=bg_head.png=bg_head.png ^
  --include-data-files=logo_260.png=logo_260.png ^
  --include-data-files=splash_bg.png=splash_bg.png ^
  --include-data-files=logo_66.png=logo_66.png ^
  --include-data-files=logo_96.png=logo_96.png ^
  --include-data-files=kyro.ico=kyro.ico ^
  --windows-icon-from-ico=kyro.ico --assume-yes-for-downloads ^
  --output-dir=nuitka_build --output-filename="KYRO Cleaner.exe" kyro.py
```

---

## 3. The website (optional)

Vite + React + Tailwind download page (`src/App.tsx`). The download button
packs the Python sources, `kyro.spec`, `make_assets.py`, build/run scripts,
README and the images into `kyro-cleaner.zip`. Node is
required:
```
npm install
npm run build        # outputs to dist/ (web dist, not the exe dist)
npm run dev          # local preview
```
Shipping the exe does not require the website.

---

## 4. Safety / verification notes

- Scanning the dev box completed in ~4 s with 10 categories and ~3.1 GB
  reclaimable (21,980 files); the disk scan for C: reported the same
  cleaner-root total; settings round-trip and LOG rendering passed.
- Source smoke test: `python -m py_compile kyro.py kyro_ui.py
  kyro_memory.py kyro_cleaner.py kyro_settings.py kyro_tray.py`, then
  construct `App`, switch all four tabs, scan, disk-scan, run a memory pass,
  save settings, read startup state.
- Window build on the dev box dropped from 6.5 s to 1.2 s once the drive
  sizing moved off the UI thread; the frozen exe shows its window about 4.5 s
  after launch including onefile extraction.
- `clean_own_leftovers()` removed 7 orphaned `_MEI*` folders (178 MB) left by
  force-killed test runs. A rename is tried first, so a folder still backing a
  live process is skipped.
- Category clean/scan sandbox check after the size work: 5 files removed,
  held file skipped, `file_holders()` returned `['Python']`. Tray start/stop
  verified clean with no callback errors.
- `clean_own_leftovers()` removed 7 orphaned `_MEI*` folders (178 MB) left by
  force-killed test runs. A rename is tried first, so a folder still backing a
  live process is skipped.
- Memory pass on the dev box (medium integrity): 78 processes trimmed, 60
  skipped, standby purge and file-cache flush refused without admin and
  reported as skipped. Elevated verification is still pending.
- The cleaner never touches documents, Desktop, Downloads, Program Files,
  Windows system files, or the registry.
- Deletion is permanent. The confirmation dialog is the only gate.
- Antivirus: no input hooks, so the old autoclicker false-positive problem is
  gone. Code-sign the exe for release to avoid SmartScreen prompts.

---

## 5. Shipping

Releases ship `KYRO Cleaner.exe` plus `README.txt`; the source archive ships
this whole tree. There is no license server, no paid tier and no issuer
material - the project is MIT and self-contained.
