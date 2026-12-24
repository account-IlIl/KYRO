import { useState } from 'react';
import JSZip from 'jszip';
import bgUrl from './assets/app/bg.jpg?url';
import icoUrl from './assets/app/kyro.ico?url';
import logoUrl from './assets/app/logo.png?url';
import headUrl from './assets/app/bg_head.png?url';
import haloUrl from './assets/app/logo_260.png?url';
import logo66Url from './assets/app/logo_66.png?url';
import logo96Url from './assets/app/logo_96.png?url';
import script from './assets/app/kyro.py?raw';
import ui from './assets/app/kyro_ui.py?raw';
import cleaner from './assets/app/kyro_cleaner.py?raw';
import memoryPy from './assets/app/kyro_memory.py?raw';
import settingsPy from './assets/app/kyro_settings.py?raw';
import themePy from './assets/app/kyro_theme.py?raw';
import trayPy from './assets/app/kyro_tray.py?raw';
import updaterPy from './assets/app/kyro_updater.py?raw';
import logo32Url from './assets/app/logo_32.png?url';
import splashUrl from './assets/app/splash_bg.png?url';
import backdropWideUrl from './assets/app/bg_backdrop_wide.png?url';
import backdropTallUrl from './assets/app/bg_backdrop_tall.png?url';
import backdropSqUrl from './assets/app/bg_backdrop_sq.png?url';
import iconCleanerUrl from './assets/app/icon_cleaner.png?url';
import iconCleanerOnUrl from './assets/app/icon_cleaner_on.png?url';
import iconDiskUrl from './assets/app/icon_disk.png?url';
import iconDiskOnUrl from './assets/app/icon_disk_on.png?url';
import iconLogUrl from './assets/app/icon_log.png?url';
import iconLogOnUrl from './assets/app/icon_log_on.png?url';
import iconMemoryUrl from './assets/app/icon_memory.png?url';
import iconMemoryOnUrl from './assets/app/icon_memory_on.png?url';
import iconSettingsUrl from './assets/app/icon_settings.png?url';
import iconSettingsOnUrl from './assets/app/icon_settings_on.png?url';
import makeAssets from './assets/app/make_assets.py?raw';
import runBat from './assets/app/run.bat?raw';
import runSh from './assets/app/run.sh?raw';
import buildBat from './assets/app/build_exe.bat?raw';
import buildInstallerBat from './assets/app/build_installer.bat?raw';
import iss from './assets/app/kyro.iss?raw';
import spec from './assets/app/kyro.spec?raw';
import readme from './assets/app/README.txt?raw';
import reqs from './assets/app/requirements.txt?raw';

const crlf = (s: string) => s.replace(/\r?\n/g, '\r\n');

function save(blob: Blob, name: string) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

/** Miniature, non-interactive replica of the cleaner window */
function Preview() {
  const cats = [
    ['Temporary files', '1.7 GB'],
    ['Browser cache', '1.1 GB'],
    ['Thumbnail & icon cache', '35.3 MB'],
    ['GPU shader cache', '28.5 MB'],
    ['App caches', '180.6 MB'],
  ];
  return (
    <div
      className="relative mx-auto w-[330px] overflow-hidden border border-neutral-700 bg-black font-mono shadow-[0_0_60px_rgba(255,255,255,0.08)]"
      style={{ height: 620 }}
    >
      <div
        className="absolute inset-0 bg-cover bg-center opacity-20"
        style={{ backgroundImage: `url(${bgUrl})` }}
      />
      <div className="relative flex h-full flex-col">
        <div className="flex items-start justify-between border-b border-neutral-800 px-4 pb-3 pt-3">
          <div>
            <div className="text-lg font-bold text-white">KYRO</div>
            <div className="mt-0.5 text-[8px] text-neutral-400">system cleaner — temp, cache and disk control</div>
            <div className="mt-1 text-[7px] tracking-[0.2em] text-neutral-600">ACTIVE VIEW / CLEANER</div>
          </div>
          <div className="border border-neutral-700 bg-[#0f0f12] px-2 py-1.5 text-[7px]">
            <div className="font-bold text-white">READY</div>
            <div className="mt-0.5 text-neutral-500">STANDARD USER · 03:57</div>
          </div>
        </div>
        <div className="flex gap-1 border-b border-neutral-800 bg-[#16161a] px-3 py-1.5 text-[7px] font-bold">
          <span className="border-b-2 border-white px-3 pb-1 text-white">CLEANER</span>
          <span className="px-3 pb-1 text-neutral-500">MEMORY</span>
          <span className="px-3 pb-1 text-neutral-500">SETTINGS</span>
          <span className="px-3 pb-1 text-neutral-500">LOG</span>
        </div>
        <div className="flex flex-1 flex-col px-4 py-3">
          <div className="text-sm font-bold text-white">CLEANER</div>
          <div className="mt-0.5 text-[8px] text-neutral-500">Measure temp and cache locations, then delete only what you tick.</div>
          <div className="mt-2 grid grid-cols-3 gap-1.5">
            {[
              ['RECLAIMABLE', '3.1 GB'],
              ['FILES IN SCOPE', '21,980'],
              ['LAST RUN', 'never'],
            ].map(([k, v]) => (
              <div key={k} className="border border-neutral-800 bg-[#0f0f12] px-2 py-1.5">
                <div className="text-[6px] tracking-wide text-neutral-500">{k}</div>
                <div className="mt-0.5 text-[10px] font-bold text-white">{v}</div>
              </div>
            ))}
          </div>
          <div className="mt-2 flex-1 border border-neutral-800 bg-[#0f0f12] px-2 py-1.5">
            {cats.map(([name, size]) => (
              <div key={name} className="flex items-center justify-between border-b border-neutral-900 py-1.5 text-[8px] last:border-0">
                <span className="flex items-center gap-1.5 text-neutral-300">
                  <span className="h-2 w-2 border border-neutral-500 bg-white" />
                  {name}
                </span>
                <span className="font-bold text-white">{size}</span>
              </div>
            ))}
          </div>
          <div className="mt-2 text-[7px] text-neutral-500">scan complete — 3.1 GB reclaimable — tick what to remove</div>
          <div className="mt-1.5 flex gap-1.5">
            <div className="border border-neutral-700 px-2 py-1.5 text-[7px]">ALL</div>
            <div className="border border-neutral-700 px-2 py-1.5 text-[7px]">NONE</div>
            <div className="flex-1" />
            <div className="border border-neutral-700 px-3 py-1.5 text-[7px] font-bold">SCAN</div>
            <div className="bg-white px-3 py-1.5 text-[7px] font-bold text-black">CLEAN SELECTED</div>
          </div>
        </div>
        <div className="flex items-center justify-center border-t border-neutral-800 px-3 py-1.5 text-[6px]">
          <a href="https://ox0n.cloud/" className="border border-neutral-700 px-2 py-1.5 text-[7px] font-bold text-neutral-300">
            SUPPORT
          </a>
        </div>
      </div>
    </div>
  );
}

export default function App() {
  const [busy, setBusy] = useState(false);

  const downloadZip = async () => {
    setBusy(true);
    try {
      const zip = new JSZip();
      const dir = zip.folder('kyro')!;
      dir.file('kyro.py', script);
      dir.file('kyro_ui.py', ui);
      dir.file('kyro_cleaner.py', cleaner);
      dir.file('kyro_memory.py', memoryPy);
      dir.file('kyro_settings.py', settingsPy);
      dir.file('kyro_theme.py', themePy);
      dir.file('kyro_tray.py', trayPy);
      dir.file('kyro_updater.py', updaterPy);
      dir.file('make_assets.py', makeAssets);
      dir.file('run.bat', crlf(runBat));
      dir.file('build_exe.bat', crlf(buildBat));
      dir.file('build_installer.bat', crlf(buildInstallerBat));
      dir.file('kyro.iss', crlf(iss));
      dir.file('kyro.spec', crlf(spec));
      dir.file('run.sh', runSh, { unixPermissions: '755' });
      dir.file('README.txt', crlf(readme));
      dir.file('requirements.txt', crlf(reqs));
      dir.file('bg.jpg', await (await fetch(bgUrl)).blob());
      dir.file('bg_head.png', await (await fetch(headUrl)).blob());
      dir.file('logo_260.png', await (await fetch(haloUrl)).blob());
      dir.file('logo_66.png', await (await fetch(logo66Url)).blob());
      dir.file('logo_96.png', await (await fetch(logo96Url)).blob());
      dir.file('logo_32.png', await (await fetch(logo32Url)).blob());
      dir.file('splash_bg.png', await (await fetch(splashUrl)).blob());
      dir.file('bg_backdrop_wide.png', await (await fetch(backdropWideUrl)).blob());
      dir.file('bg_backdrop_tall.png', await (await fetch(backdropTallUrl)).blob());
      dir.file('bg_backdrop_sq.png', await (await fetch(backdropSqUrl)).blob());
      dir.file('icon_cleaner.png', await (await fetch(iconCleanerUrl)).blob());
      dir.file('icon_cleaner_on.png', await (await fetch(iconCleanerOnUrl)).blob());
      dir.file('icon_disk.png', await (await fetch(iconDiskUrl)).blob());
      dir.file('icon_disk_on.png', await (await fetch(iconDiskOnUrl)).blob());
      dir.file('icon_log.png', await (await fetch(iconLogUrl)).blob());
      dir.file('icon_log_on.png', await (await fetch(iconLogOnUrl)).blob());
      dir.file('icon_memory.png', await (await fetch(iconMemoryUrl)).blob());
      dir.file('icon_memory_on.png', await (await fetch(iconMemoryOnUrl)).blob());
      dir.file('icon_settings.png', await (await fetch(iconSettingsUrl)).blob());
      dir.file('icon_settings_on.png', await (await fetch(iconSettingsOnUrl)).blob());
      dir.file('kyro.ico', await (await fetch(icoUrl)).blob());
      dir.file('logo.png', await (await fetch(logoUrl)).blob());
      const blob = await zip.generateAsync({ type: 'blob', platform: 'UNIX' });
      save(blob, 'kyro-cleaner.zip');
    } finally {
      setBusy(false);
    }
  };

  const steps = [
    ['Install Python 3', 'Grab it from python.org and tick “Add Python to PATH”.'],
    ['Unzip & run', 'Double-click run.bat. It installs the one dependency and opens the app.'],
    ['Press SCAN', 'Every category is measured. Scanning is read-only.'],
    ['Tick & clean', 'Tick what you want gone, press CLEAN SELECTED, confirm, and it deletes those caches.'],
    ['Tune SETTINGS', 'Start with Windows, pick a drive, scan its biggest files and folders, and run the Windows optimize pass.'],
    ['Free memory', 'Open MEMORY for a live RAM readout, then press FREE MEMORY to trim working sets and (with admin) purge standby and flush the file cache.'],
  ];

  return (
    <div className="relative min-h-screen overflow-hidden bg-black font-mono text-white">
      <div
        className="pointer-events-none absolute inset-0 bg-cover bg-center opacity-[0.06]"
        style={{ backgroundImage: `url(${bgUrl})` }}
      />
      <div className="relative mx-auto grid max-w-5xl items-center gap-12 px-6 py-14 md:grid-cols-2">
        <div>
          <p className="mb-3 text-xs tracking-[0.3em] text-neutral-500">DESKTOP APP · WINDOWS</p>
          <h1 className="text-6xl font-bold leading-none tracking-tight">
            KYRO
          </h1>
          <p className="mt-5 max-w-md text-sm leading-relaxed text-neutral-400">
            A standalone PC cleaner. It measures a fixed set of temp and cache
            locations, shows what each one is holding, and deletes only the
            categories you tick. Your documents, settings, Program Files and the
            registry are never touched.
          </p>

          <div className="mt-7 flex flex-wrap gap-3">
            <button
              onClick={downloadZip}
              disabled={busy}
              className="bg-white px-6 py-3 text-sm font-bold text-black transition hover:bg-neutral-300 disabled:opacity-60"
            >
              {busy ? 'PACKING…' : '⬇ DOWNLOAD (.zip)'}
            </button>
          </div>

          <ol className="mt-10 space-y-4">
            {steps.map(([t, d], i) => (
              <li key={t} className="flex gap-4">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center border border-neutral-600 text-xs text-neutral-300">{i + 1}</span>
                <div>
                  <div className="text-sm font-bold">{t}</div>
                  <div className="text-xs text-neutral-500">{d}</div>
                </div>
              </li>
            ))}
          </ol>

          <ul className="mt-8 grid grid-cols-2 gap-x-6 gap-y-1 text-xs text-neutral-400">
            <li>▪ temp files</li>
            <li>▪ browser caches</li>
            <li>▪ Windows web cache</li>
            <li>▪ thumbnail & icon cache</li>
            <li>▪ GPU shader caches</li>
            <li>▪ Discord / Slack / Teams</li>
            <li>▪ crash dumps</li>
            <li>▪ Windows Update cache</li>
            <li>▪ prefetch data</li>
            <li>▪ Recycle Bin</li>
            <li>▪ read-only scan first</li>
            <li>▪ start with Windows</li>
            <li>▪ close to tray</li>
            <li>▪ disk select + scan</li>
            <li>▪ largest files + folders</li>
            <li>▪ disk optimize (defrag /O)</li>
            <li>▪ memory trim + standby purge</li>
            <li>▪ live RAM readout</li>
            <li>▪ local cleanup log</li>
            <li>▪ MIT licensed, free</li>
            <li>▪ no account, no network</li>
            <li>▪ fixed delete roots</li>
            <li>▪ files in use are skipped</li>
            <li>▪ one standalone .exe</li>
          </ul>

          <p className="mt-8 text-[11px] leading-relaxed text-neutral-600">
            Want a single .exe? Run build_exe.bat from the zip. Deletion is
            permanent — review the ticks before you clean.
          </p>
        </div>

        <div>
          <Preview />
          <p className="mt-3 text-center text-[10px] text-neutral-600">preview · the KYRO window</p>
        </div>
      </div>
    </div>
  );
}
