import { useState } from 'react';
import JSZip from 'jszip';
import bgUrl from './assets/app/bg.jpg?url';
import icoUrl from './assets/app/kyro.ico?url';
import logoUrl from './assets/app/logo.png?url';
import script from './assets/app/kyro.py?raw';
import ui from './assets/app/kyro_ui.py?raw';
import cleaner from './assets/app/kyro_cleaner.py?raw';
import memoryPy from './assets/app/kyro_memory.py?raw';
import settingsPy from './assets/app/kyro_settings.py?raw';
import runBat from './assets/app/run.bat?raw';
import runSh from './assets/app/run.sh?raw';
import buildBat from './assets/app/build_exe.bat?raw';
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
