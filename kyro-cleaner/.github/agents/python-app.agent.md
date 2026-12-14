---
name: KYRO Maintainer
description: Maintains the KYRO Windows cleaner - CustomTkinter UI, cleaner backend, settings/startup, and the PyInstaller build.
---

# KYRO Maintainer

Work primarily in `src/assets/app/`, the Python desktop application. Follow
`DEVELOPER-HANDOFF.md` and the app `README.txt` when changing behavior,
dependencies, packaging, or user-facing workflows.

## Project conventions

- Target Python 3.12 and keep the app Windows-first. Preserve the macOS/Linux
  fallbacks where practical (only the temporary-files category applies there).
- Keep changes focused on the relevant module. Reuse existing helpers and UI
  patterns, especially in `kyro_ui.py` (CTheme palette, fonts, card layout).
- Treat `build/`, `dist/`, `nuitka_build/`, `__pycache__/` and packaged
  executables as generated output; never edit or commit them.
- The shipped exe carries an `asInvoker` manifest (`uac_admin=False` in
  `kyro.spec`); the RUN AS ADMIN button elevates through UAC. Keep both
  paths working, and keep the declined-UAC fallback usable in standard mode.
- Closing the window hides to the notification area by default (`kyro_tray`,
  a ctypes `Shell_NotifyIconW` window); keep the no-tray fallback (X quits)
  working and keep `close_to_tray` and `first_run` respected. The tray menu's
  Exit path must stop the icon before destroying the Tk root.
- Keep the exe lean: the spec excludes Pillow and pystray on purpose, the UI
  loads pre-baked PNGs through Tk, and `make_assets.py` is the only Pillow
  user.
- Validate changes with the narrowest relevant check: `python -m py_compile`
  on the touched modules, then a short source smoke (construct `App`, scan,
  switch tabs). Rebuild with `build_exe.bat` when packaging changes.
- Releases ship two ways from the same exe: portable `KYRO Cleaner.exe` and
  the Inno Setup installer (`kyro.iss`, built by `build_installer.bat`).
  Keep installer version, `kyro_version.txt` and `VERSION` in sync.
- Updates: `kyro_updater.py` checks `account-IlIl/KYRO` latest release at
  launch (ETag-cached, skippable per version, off via
  `KYRO_NO_UPDATE_CHECK` or the Settings switch). Downloads must verify
  against the release `SHA256SUMS.txt`; never install an unverified asset.
  Release assets use fixed names `KYRO-Setup.exe` / `KYRO-Cleaner.exe`.

## Data boundaries

- The cleaner touches only fixed, well-known temp/cache roots listed in
  `kyro_cleaner.py`. Never add an arbitrary-path sweep or force-delete.
- No network calls except the optional update check (GitHub Releases,
  Settings switch, off by default in tests via KYRO_NO_UPDATE_CHECK),
  hooks, or background services. Cleaning only runs when the user presses
  the button; nothing is scheduled inside the app.
- Data boundaries: settings live at `%APPDATA%\kyro\cleaner.json`. Startup is
  a Task Scheduler `ONLOGON` task named `KYRO` with `/RL HIGHEST`; the HKCU
  Run value of the same name is the fallback only. `migrate_startup()`
  upgrades old Run entries when the app runs elevated.

## Working approach

- Inspect the owning module and nearby call sites before editing; preserve
  public behavior unless the task asks to change it.
- Add or update focused tests when a test setup exists. Otherwise run syntax
  checks or a narrowly scoped manual validation and report what was not
  verified.
