"""Regression tests for the cleanup reliability fixes.

Fixtures only, always in private temp dirs. Windows integrations are
faked through the module seams; nothing touches a real profile,
Recycle Bin, startup task, browser process or system cache.
"""
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import kyro_cleaner as cleaner
import kyro_memory as memory
import kyro_settings as settings
import kyro_updater as updater


def write_file(path, data=b"x" * 16, readonly=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if readonly:
        path.chmod(stat.S_IREAD)
    return path


class TempCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="kyro-test-")
        self.addCleanup(self._td.cleanup)
        self.root = Path(self._td.name)


class TestOwnLeftovers(TempCase):
    def _folder(self, name, marker_pid=None, data=b"junk"):
        folder = self.root / name
        folder.mkdir(parents=True)
        write_file(folder / "payload.bin", data)
        if marker_pid is not None:
            (folder / cleaner.MARKER_NAME).write_text(str(marker_pid))
        old = time.time() - 3600
        os.utime(folder, (old, old))
        return folder

    def test_unmarked_mei_folder_is_left_alone(self):
        folder = self._folder("_MEI124789")
        found = cleaner.find_own_leftovers(tmp=str(self.root))
        self.assertEqual(found, [])
        cleaner.remove_verified_leftovers([str(folder)])
        self.assertTrue((folder / "payload.bin").exists())

    def test_only_marked_dead_leftovers_are_offered(self):
        dead = self._folder("_MEI111", marker_pid=424242)
        alive = self._folder("_MEI222", marker_pid=os.getpid())
        with mock.patch.object(cleaner, "_pid_alive", lambda pid: pid == os.getpid()):
            found = cleaner.find_own_leftovers(tmp=str(self.root))
        paths = [p for p, _b, _t in found]
        self.assertIn(str(dead), paths)
        self.assertNotIn(str(alive), paths)
        self.assertTrue((alive / "payload.bin").exists())

    def test_current_extraction_never_offered(self):
        folder = self._folder("_MEI333", marker_pid=424242)
        with mock.patch.object(cleaner, "_pid_alive", lambda pid: False), \
                mock.patch.object(sys, "_MEIPASS", str(folder), create=True):
            found = cleaner.find_own_leftovers(tmp=str(self.root))
        self.assertEqual(found, [])

    def test_verified_removal_deletes_marked_dead(self):
        folder = self._folder("_MEI444", marker_pid=424242)
        with mock.patch.object(cleaner, "_pid_alive", lambda pid: False):
            found = cleaner.find_own_leftovers(tmp=str(self.root))
            self.assertEqual(len(found), 1)
            removed = cleaner.remove_verified_leftovers([found[0][0]])
        self.assertEqual(removed, 1)
        self.assertFalse(folder.exists())


class TestTempExclusions(TempCase):
    def test_index_skips_active_extraction_and_update_dirs(self):
        write_file(self.root / "keep.bin")
        write_file(self.root / "_MEI999" / "extracted.bin")
        write_file(self.root / "kyro-update-abc" / "staged.exe")
        cat = cleaner.Category("temp", "Temp", "t", [str(self.root)])
        with mock.patch.object(sys, "_MEIPASS", str(self.root / "_MEI999"),
                               create=True):
            res = cat.scan_index()
        paths = [os.path.basename(c.path) for c in res.candidates]
        self.assertEqual(paths, ["keep.bin"])
        self.assertEqual(res.status, "complete")


class TestNamedThumbs(TempCase):
    def setUp(self):
        super().setUp()
        self.explorer = self.root / "Explorer"
        write_file(self.explorer / "thumbcache_32.db", b"t" * 100)
        write_file(self.explorer / "iconcache_48.db", b"i" * 50)
        write_file(self.explorer / "notes.txt", b"n" * 70)
        write_file(self.explorer / "sub" / "thumbcache_32.db", b"s" * 60)
        self.ro = write_file(self.explorer / "thumbcache_16.db", b"r" * 40,
                             readonly=True)
        self.cat = cleaner.Category(
            "thumbs", "Thumbnail & icon cache", "t", [str(self.explorer)],
            kind="named")

    def test_scan_counts_only_eligible_direct_children(self):
        res = self.cat.scan_index()
        self.assertEqual(res.status, "complete")
        names = sorted(os.path.basename(c.path) for c in res.candidates)
        self.assertEqual(names, ["iconcache_48.db", "thumbcache_32.db"])
        count, total = self.cat.scan_roots([str(self.explorer)])
        self.assertEqual((count, total), (2, 150))

    def test_clean_leaves_unrelated_nested_and_readonly(self):
        res = self.cat.scan_index()
        out = self.cat.clean_candidates(res.candidates)
        self.assertEqual((out["removed"], out["freed"]), (2, 150))
        self.assertTrue((self.explorer / "notes.txt").exists())
        self.assertTrue((self.explorer / "sub" / "thumbcache_32.db").exists())
        self.assertTrue(self.ro.exists())
        self.assertEqual(self.ro.read_bytes(), b"r" * 40)
        self.assertFalse(self.ro.stat().st_mode & stat.S_IWRITE)


class TestScanBoundCleaning(TempCase):
    def setUp(self):
        super().setUp()
        self.f1 = write_file(self.root / "a.bin", b"a" * 4)
        self.cat = cleaner.Category("temp", "Temp", "t", [str(self.root)])

    def test_new_file_after_scan_is_never_touched(self):
        res = self.cat.scan_index()
        write_file(self.root / "b.bin", b"b" * 8)
        out = self.cat.clean_candidates(res.candidates)
        self.assertEqual((out["removed"], out["freed"]), (1, 4))
        self.assertTrue((self.root / "b.bin").exists())

    def test_modified_file_is_skipped(self):
        res = self.cat.scan_index()
        self.f1.write_bytes(b"changed-content")
        out = self.cat.clean_candidates(res.candidates)
        self.assertEqual(out["removed"], 0)
        self.assertEqual(out["skipped"][0][1], "changed")
        self.assertTrue(self.f1.exists())

    def test_replaced_file_is_skipped(self):
        res = self.cat.scan_index()
        self.f1.unlink()
        write_file(self.root / "a.bin", b"same-size!")
        out = self.cat.clean_candidates(res.candidates)
        self.assertEqual(out["removed"], 0)
        self.assertTrue(self.f1.exists())

    def test_missing_file_is_skipped_not_an_error(self):
        res = self.cat.scan_index()
        self.f1.unlink()
        out = self.cat.clean_candidates(res.candidates)
        self.assertEqual(out["removed"], 0)
        self.assertEqual(out["skipped"][0][1], "missing")

    def test_readonly_file_skipped_without_chmod(self):
        ro = write_file(self.root / "ro.bin", b"r" * 9, readonly=True)
        res = self.cat.scan_index()
        out = self.cat.clean_candidates(res.candidates)
        self.assertTrue(ro.exists())
        self.assertFalse(ro.stat().st_mode & stat.S_IWRITE)
        reasons = dict((os.path.basename(p), r) for p, r in out["skipped"])
        self.assertEqual(reasons.get("ro.bin"), "protected")

    def test_symlink_candidate_never_followed(self):
        target = write_file(self.root.parent / (self.root.name + "-target.bin"),
                            b"target-data")
        self.addCleanup(lambda: target.unlink(missing_ok=True))
        link = self.root / "link.bin"
        try:
            os.symlink(str(target), str(link))
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        res = self.cat.scan_index()
        self.assertNotIn("link.bin",
                         [os.path.basename(c.path) for c in res.candidates])
        out = self.cat.clean_candidates(res.candidates)
        self.assertEqual(target.read_bytes(), b"target-data")
        self.assertEqual(out["removed"], 1)  # only a.bin


class TestRootsAndStates(TempCase):
    def test_drive_root_rejected(self):
        anchor = os.path.splitdrive(str(self.root))[0] + os.sep
        cat = cleaner.Category("temp", "Temp", "t", [anchor])
        res = cat.scan_index()
        self.assertEqual(res.status, "failed")
        self.assertEqual(res.candidates, [])

    def test_cancelled_scan_is_partial(self):
        import threading
        write_file(self.root / "a.bin")
        cancel = threading.Event()
        cancel.set()
        cat = cleaner.Category("temp", "Temp", "t", [str(self.root)])
        res = cat.scan_index(cancel=cancel)
        self.assertEqual(res.status, "partial")
        self.assertEqual(res.candidates, [])

    def test_dir_size_past_deadline_reports_incomplete(self):
        write_file(self.root / "a.bin", b"x" * 100)
        with mock.patch.object(cleaner, "_robocopy_size", return_value=(-1, -1)):
            count, total, complete = cleaner.dir_size(
                str(self.root), deadline=time.monotonic() - 1)
        self.assertFalse(complete)


class TestRecycleBin(TempCase):
    def _run(self, before, after, rc):
        seq = iter([before, after])
        with mock.patch.object(cleaner, "_recycle_query",
                               lambda drive=None: next(seq)), \
                mock.patch.object(cleaner, "_sh_empty_recycle",
                                  return_value=rc) as sh:
            return cleaner.empty_recycle(), sh

    def test_failed_empty_never_credited(self):
        (removed, freed, errors, state), _sh = self._run(
            (3, 1500, True), (3, 1500, True), 1)
        self.assertEqual((removed, freed), (0, 0))
        self.assertEqual(state, "failed")
        self.assertGreaterEqual(errors, 1)

    def test_partial_empty_credits_only_delta(self):
        (removed, freed, errors, state), _sh = self._run(
            (3, 1500, True), (1, 500, True), 1)
        self.assertEqual((removed, freed), (2, 1000))
        self.assertEqual(state, "partial")

    def test_successful_empty(self):
        (removed, freed, errors, state), _sh = self._run(
            (3, 1500, True), (0, 0, True), 0)
        self.assertEqual((removed, freed, errors), (3, 1500, 0))
        self.assertEqual(state, "emptied")

    def test_already_empty_skips_the_call(self):
        (removed, freed, errors, state), sh = self._run(
            (0, 0, True), (0, 0, True), 0)
        self.assertEqual(state, "empty")
        sh.assert_not_called()

    def test_unavailable_query(self):
        with mock.patch.object(cleaner, "_recycle_query",
                               lambda drive=None: (0, 0, False)):
            removed, freed, errors, state = cleaner.empty_recycle()
        self.assertEqual(state, "unavailable")
        self.assertEqual((removed, freed), (0, 0))


class TestDriveAndBrowserHelpers(TempCase):
    def test_usb_bus_is_not_a_fixed_drive(self):
        with mock.patch.object(cleaner, "_drive_type", return_value=3), \
                mock.patch.object(cleaner, "_drive_bus_type", return_value=7):
            self.assertFalse(cleaner.fixed_drive("E:\\"))
        with mock.patch.object(cleaner, "_drive_type", return_value=3), \
                mock.patch.object(cleaner, "_drive_bus_type", return_value=0):
            self.assertTrue(cleaner.fixed_drive("C:\\"))

    def test_running_browser_skips_only_browser_category(self):
        cats = [cleaner.Category("browser", "Browser cache", "t", []),
                cleaner.Category("temp", "Temporary files", "t", [])]
        kept, skipped = cleaner.skip_running_browsers(
            cats, [(1, "chrome.exe", "Chrome")])
        self.assertEqual([c.key for c in kept], ["temp"])
        self.assertEqual(skipped, ["Browser cache"])
        kept, skipped = cleaner.skip_running_browsers(cats, [])
        self.assertEqual(len(kept), 2)
        self.assertEqual(skipped, [])


class TestStartupSettings(TempCase):
    def test_failed_disable_is_not_success(self):
        with mock.patch.object(settings, "_task_query", return_value="present"), \
                mock.patch.object(settings, "_run_state", return_value=""):
            ok, err = settings.set_startup(False)
        self.assertFalse(ok)
        self.assertTrue(err)

    def test_confirmed_absent_disable_is_success(self):
        with mock.patch.object(settings, "_task_query", return_value="absent"), \
                mock.patch.object(settings, "_run_state", return_value=""):
            ok, err = settings.set_startup(False)
        self.assertTrue(ok)

    def test_unverifiable_state_is_not_success(self):
        with mock.patch.object(settings, "startup_registered",
                               return_value=None):
            ok, err = settings.set_startup(False)
        self.assertFalse(ok)

    def test_task_xml_is_standard_privilege(self):
        xml = settings.task_xml("S-1-5-21-1")
        self.assertIn("LeastPrivilege", xml)
        self.assertNotIn("HighestAvailable", xml)

    def test_last_cleanup_roundtrip(self):
        app_dir = self.root / "cfg"
        with mock.patch.object(settings, "APP_DIR", str(app_dir)), \
                mock.patch.object(settings, "PATH", str(app_dir / "cleaner.json")):
            cfg = settings.load()
            self.assertIsNone(cfg["last_cleanup"])
            settings.record_last_cleanup(cfg, 12, 3456, when=1700000000)
            again = settings.load()
        last = again["last_cleanup"]
        self.assertEqual(last["files"], 12)
        self.assertEqual(last["bytes"], 3456)
        self.assertEqual(last["time"], 1700000000)


class TestMemorySamples(TempCase):
    def _clean(self, before, after, ops=(0, 2, False, False)):
        trimmed, skipped, standby, cache = ops
        with mock.patch.object(memory, "memory_stats",
                               side_effect=[before, after]), \
                mock.patch.object(memory, "trim_working_sets",
                                  return_value=(trimmed, skipped)), \
                mock.patch.object(memory, "purge_standby_list",
                                  return_value=standby), \
                mock.patch.object(memory, "flush_file_cache",
                                  return_value=cache):
            return memory.clean()

    def test_invalid_before_never_credits_avail(self):
        r = self._clean(None, (16000, 8000))
        self.assertIsNone(r["freed"])
        self.assertFalse(r["measurable"])

    def test_invalid_after_never_credits(self):
        r = self._clean((16000, 1000), None, ops=(5, 0, True, True))
        self.assertIsNone(r["freed"])

    def test_decrease_is_negative_not_a_gain(self):
        r = self._clean((16000, 5000), (16000, 4000), ops=(5, 0, True, True))
        self.assertEqual(r["freed"], -1000)
        self.assertTrue(r["measurable"])

    def test_no_successful_ops_reported(self):
        r = self._clean((16000, 1000), (16000, 9000))
        self.assertFalse(r["any_success"])
        self.assertEqual(r["freed"], 8000)  # measured delta, not a claim


class TestUpdaterPaths(TempCase):
    def test_portable_target_preserves_running_filename(self):
        t = updater.portable_targets(r"C:\Tools\KYRO-Cleaner.exe")
        self.assertEqual(list(t.values())[0].name, "KYRO-Cleaner.exe")
        t = updater.portable_targets(r"C:\Tools\my renamed copy.exe")
        self.assertEqual(list(t.values())[0].name, "my renamed copy.exe")

    def test_installed_mode_matches_running_path_only(self):
        with mock.patch.object(updater, "installed_exe_path",
                               return_value=Path(r"C:\Apps\KYRO Cleaner.exe")):
            self.assertTrue(updater.is_installed_for(r"C:\Apps\KYRO Cleaner.exe"))
            self.assertFalse(updater.is_installed_for(r"D:\portable\KYRO Cleaner.exe"))
            # renamed copy inside the install dir is not the installed exe
            self.assertFalse(updater.is_installed_for(r"C:\Apps\KYRO-Cleaner.exe"))

    def test_replace_script_backs_up_and_validates(self):
        dst_dir = self.root / "app"
        dst_dir.mkdir()
        src = write_file(self.root / "new.exe", b"new-version")
        dst = write_file(dst_dir / "KYRO Cleaner.exe", b"old-version")
        captured = {}

        class FakePopen:
            def __init__(self, args, **kw):
                captured["args"] = args

        with mock.patch.object(updater.subprocess, "Popen", FakePopen):
            script = updater.portable_replace(
                {str(src): str(dst)}, 99999999, str(dst))
        text = Path(script).read_text(encoding="utf-8")
        self.assertIn(".prev", text)
        self.assertIn("Get-FileHash", text)
        self.assertLess(text.index("Get-FileHash"),
                        text.index("Start-Process"))

    @unittest.skipUnless(os.name == "nt" and sys.platform.startswith("win"),
                         "Windows-only script check")
    def test_replace_script_runs_and_recovers(self):
        if not subprocess.run(["where", "powershell"], capture_output=True).returncode == 0:
            self.skipTest("powershell missing")
        dst_dir = self.root / "app"
        dst_dir.mkdir()
        src = write_file(self.root / "new.exe", b"new-version")
        dst = write_file(dst_dir / "KYRO Cleaner.exe", b"old-version")
        marker = self.root / "launched.txt"
        launcher = write_file(self.root / "relaunch.bat",
                              ("@echo off\r\necho ran > \"%s\"\r\n" % marker).encode())

        class FakePopen:
            def __init__(self, args, **kw):
                pass

        with mock.patch.object(updater.subprocess, "Popen", FakePopen):
            script = updater.portable_replace(
                {str(src): str(dst)}, 99999999, str(launcher))
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        self.assertEqual(dst.read_bytes(), b"new-version")
        self.assertEqual((dst_dir / "KYRO Cleaner.exe.prev").read_bytes(),
                         b"old-version")
        for _ in range(50):
            if marker.exists():
                break
            time.sleep(0.1)
        self.assertTrue(marker.exists())


class TestScanStates(TempCase):
    def test_cleanable_statuses(self):
        self.assertTrue(cleaner.cleanable_status("complete"))
        self.assertTrue(cleaner.cleanable_status("partial"))
        self.assertFalse(cleaner.cleanable_status("failed"))

    def test_missing_root_does_not_poison_valid_root(self):
        write_file(self.root / "a.bin")
        cat = cleaner.Category("temp", "Temp", "t",
                               [str(self.root), str(self.root / "missing")])
        res = cat.scan_index()
        self.assertEqual(res.status, "complete")
        self.assertEqual(len(res.candidates), 1)
        self.assertGreaterEqual(res.errors, 1)

    def test_vanished_file_during_walk_is_not_an_error(self):
        write_file(self.root / "gone.bin")
        write_file(self.root / "keep.bin")
        real_lstat = os.lstat

        def fake_lstat(path, **kw):
            if os.path.basename(str(path)) == "gone.bin":
                raise FileNotFoundError(str(path))
            return real_lstat(path, **kw)

        cat = cleaner.Category("temp", "Temp", "t", [str(self.root)])
        with mock.patch.object(os, "lstat", fake_lstat):
            res = cat.scan_index()
        self.assertEqual(res.status, "complete")
        self.assertEqual(res.errors, 0)
        self.assertEqual([os.path.basename(c.path) for c in res.candidates],
                         ["keep.bin"])

    def test_nested_unreadable_dir_still_complete(self):
        write_file(self.root / "keep.bin")

        def fake_walk(root, onerror=None):
            if onerror is not None:
                err = PermissionError("denied")
                err.filename = os.path.join(root, "sub")
                onerror(err)
            yield (root, [], ["keep.bin"])

        cat = cleaner.Category("temp", "Temp", "t", [str(self.root)])
        with mock.patch.object(os, "walk", fake_walk):
            res = cat.scan_index()
        self.assertEqual(res.status, "complete")
        self.assertEqual(res.errors, 1)
        self.assertEqual(len(res.candidates), 1)

    def test_root_listing_failure_is_failed(self):
        def fake_walk(root, onerror=None):
            if onerror is not None:
                err = PermissionError("denied")
                err.filename = root
                onerror(err)
            return iter([])

        cat = cleaner.Category("temp", "Temp", "t", [str(self.root)])
        with mock.patch.object(os, "walk", fake_walk):
            res = cat.scan_index()
        self.assertEqual(res.status, "failed")
        self.assertEqual(res.candidates, [])

    def test_mtime_only_change_still_removes(self):
        f1 = write_file(self.root / "a.bin", b"a" * 4)
        cat = cleaner.Category("temp", "Temp", "t", [str(self.root)])
        res = cat.scan_index()
        st = f1.stat()
        os.utime(f1, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000_000))
        out = cat.clean_candidates(res.candidates)
        self.assertEqual(out["removed"], 1)
        self.assertFalse(f1.exists())


if __name__ == "__main__":
    unittest.main()
