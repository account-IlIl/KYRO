Nice little PC cleaner without the bs bloat you get from other cleaners...

<img width="1140" height="880" alt="screenshot" src="https://github.com/user-attachments/assets/27a82ff2-91cb-4563-a593-c7868e1268fc" />

  CLEANER
  * SCAN measures every category. Scanning is read-only.
  * Tick the categories to remove, then press CLEAN SELECTED.
  * A confirmation lists exactly what will be deleted and the estimated
    size before anything is removed.
  * Files in use are skipped, not forced.
  * Launches as a normal user - no UAC prompt. RUN AS ADMIN on the
    CLEANER action bar relaunches it elevated; the admin-only categories
    (Windows Update cache, Prefetch) unlock then.

  MEMORY
  * Live RAM readout: total, in use and free, refreshed every 2.5 seconds
    while the tab is open.
  * FREE MEMORY trims every process working set, purges the standby list
    and flushes the system file cache.
  * Standby purge and file-cache flush need admin. Without it those two
    steps are skipped and the result says so; press RUN AS ADMIN on the
    CLEANER action bar to unlock them. Protected processes cannot be
    opened and are skipped.

  SETTINGS
  * START WITH WINDOWS (admin mode) registers a Task Scheduler ONLOGON
    task that runs KYRO with highest privileges about 20 seconds after
    sign-in. No UAC prompt. Runs on battery too, with no time limit, so it
    can stay open. If Task Scheduler is unavailable, KYRO falls back to an
    HKCU Run entry (Windows then shows a UAC prompt at sign-in). On by
    default at first launch in admin mode.
  * CLOSE TO TRAY keeps KYRO in the notification area when the window is
    closed. Exit from the tray menu to stop the app. On by default at first
    launch.
  * DISK picks a drive.
      SCAN DISK  sizes the cleaner roots on that drive, then lists the
                 largest files and folders. Click a row to open it in
                 Explorer. The large-file walk is capped at 25 seconds.
      OPTIMIZE   runs the Windows defrag pass for the drive's media type
                 (defrag on a hard disk, retrim on an SSD). Internal fixed
                 drives only, admin required. STOP cancels it.
  * Settings and history are stored in:
      %APPDATA%\kyro\cleaner.json

  LOG
  * Timestamped cleanup, disk-scan and optimization entries.
  * CLEAR LOG empties the list. OPEN SETTINGS FOLDER shows the JSON file.

Categories
  Temp files             Windows and app temp files.
  Browser cache          Chrome, Edge, Brave, Firefox, Opera and Vivaldi
                         cached web files - NOT history, logins or
                         passwords. Close browsers first.
  Windows web cache      The system INetCache.
  Thumbnail & icon cache Explorer databases; Windows rebuilds them.
  GPU shader cache       DirectX / NVIDIA / AMD / Intel shader caches;
                         games rebuild them.
  App caches             Discord, Slack, Teams and the Epic launcher.
  Crash & error dumps    CrashDumps and Windows Error Reporting files.
  Windows Update cache   Downloaded update files. Needs admin.
  Prefetch data          Launch-prediction data. Needs admin.
  Recycle Bin            Permanently empties the bin.


Safety
  * Every delete is checked against a fixed list of known cache roots
    before it runs. There is no "enter a path" box.
  * Deleting is permanent; there is no undo. Keep your own backups.
  * The cleaner never touches documents, Desktop, Downloads, Program
    Files, Windows system files, or the registry.
    
## Disclaimer - Antivirus false positives

KYRO PC Cleaner is an unsigned PyInstaller one-file build. It launches as a
normal user and elevates only when you press RUN AS ADMIN. That combination -
unsigned binary, self-extracting bootloader, zero download reputation - trips
heuristic engines even when the code is clean.
The engines are not finding a payload; they are scoring the shape of the file.
You can verify the source yourself.
