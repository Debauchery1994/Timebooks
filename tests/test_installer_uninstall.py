"""Tests for the installer's shortcuts and uninstall: no PowerShell for shortcuts, no self-deleting batch file."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "packaging"))
import installer  # noqa: E402


class UninstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.install_dir = self.root / "Programs" / "TimeBooks"
        (self.install_dir / "_internal").mkdir(parents=True)
        (self.install_dir / "TimeBooks.exe").write_text("app")
        (self.install_dir / "Uninstall.exe").write_text("uninstaller")
        (self.install_dir / "_internal" / "lib.dll").write_text("lib")
        self.temp = self.root / "Temp"
        self.temp.mkdir()
        self.start_menu = self.root / "Start" / "TimeBooks.lnk"
        self.desktop = self.root / "Desktop" / "TimeBooks.lnk"
        for link in (self.start_menu, self.desktop):
            link.parent.mkdir()
            link.write_text("lnk")
        for p in (mock.patch.object(installer, "INSTALL_DIR", self.install_dir),
                  mock.patch.object(installer, "START_MENU", self.start_menu),
                  mock.patch.object(installer, "DESKTOP", self.desktop),
                  mock.patch.object(installer.winreg, "DeleteKey"),
                  mock.patch.object(tempfile, "tempdir", str(self.temp))):
            p.start()
            self.addCleanup(p.stop)

    def test_removes_folder_shortcuts_and_entry_when_run_from_elsewhere(self) -> None:
        with mock.patch.object(installer.subprocess, "Popen") as popen:
            installer.uninstall()
        self.assertFalse(self.install_dir.exists())
        self.assertFalse(self.start_menu.exists())
        self.assertFalse(self.desktop.exists())
        installer.winreg.DeleteKey.assert_called_once_with(installer.winreg.HKEY_CURRENT_USER, installer.REG_KEY)
        popen.assert_not_called()

    def test_running_from_install_folder_hands_off_to_a_temp_copy(self) -> None:
        old_helper = self.temp / f"{installer.UNINSTALL_HELPER_PREFIX}old"
        old_helper.mkdir()
        (old_helper / "Uninstall.exe").write_text("left from last time")
        with mock.patch.object(installer, "_running_from", return_value=True), \
                mock.patch.object(installer.sys, "executable", str(self.install_dir / "Uninstall.exe")), \
                mock.patch.object(installer.subprocess, "Popen") as popen:
            installer.uninstall()
        self.assertTrue(self.install_dir.exists(), "the running uninstaller's folder is left for the temp copy")
        self.assertFalse(old_helper.exists())
        args, kwargs = popen.call_args
        helper = Path(args[0][0])
        self.assertEqual(helper.parent.parent, self.temp)
        self.assertTrue(helper.parent.name.startswith(installer.UNINSTALL_HELPER_PREFIX))
        self.assertEqual(helper.read_text(), "uninstaller")
        self.assertEqual(args[0][1:], [installer.FINISH_UNINSTALL, "--wait-pid", str(os.getpid())])
        self.assertEqual(kwargs["cwd"], str(helper.parent))
        self.assertEqual(kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"], "1")
        self.assertFalse(list(self.temp.glob("*.cmd")), "no batch file")

    def test_finish_removes_install_folder(self) -> None:
        with mock.patch.object(installer, "wait_for_exit", return_value=True) as wait:
            self.assertTrue(installer.finish_uninstall(1234))
        wait.assert_called_once_with(1234, timeout_s=60)
        self.assertFalse(self.install_dir.exists())

    def test_finish_with_folder_already_gone(self) -> None:
        with mock.patch.object(installer, "INSTALL_DIR", self.root / "nothing here"):
            self.assertTrue(installer.finish_uninstall(None))

    def test_finish_retries_while_a_file_is_locked(self) -> None:
        real_rmtree = installer.shutil.rmtree
        calls = []

        def flaky(path, *a, **k):
            calls.append(path)
            if len(calls) < 3:
                raise PermissionError("in use")
            real_rmtree(path, *a, **k)

        with mock.patch.object(installer.shutil, "rmtree", side_effect=flaky):
            self.assertTrue(installer.finish_uninstall(None, delay_s=0))
        self.assertEqual(len(calls), 3)
        self.assertFalse(self.install_dir.exists())

    def test_finish_gives_up_and_says_so(self) -> None:
        with mock.patch.object(installer.shutil, "rmtree", side_effect=PermissionError("in use")):
            self.assertFalse(installer.finish_uninstall(None, retries=2, delay_s=0))

    def test_finish_only_ever_removes_the_install_folder(self) -> None:
        other = self.root / "Documents"
        other.mkdir()
        with mock.patch.object(installer.sys, "argv",
                               ["Uninstall.exe", installer.FINISH_UNINSTALL, str(other), "--wait-pid", "x"]), \
                mock.patch.object(installer, "wait_for_exit") as wait:
            installer.main()
        wait.assert_not_called()
        self.assertTrue(other.exists())
        self.assertFalse(self.install_dir.exists())

    def test_main_passes_wait_pid(self) -> None:
        with mock.patch.object(installer.sys, "argv", ["Uninstall.exe", installer.FINISH_UNINSTALL, "--wait-pid", "42"]), \
                mock.patch.object(installer, "finish_uninstall") as finish:
            installer.main()
        finish.assert_called_once_with(42)


class NoPowerShellTests(unittest.TestCase):
    def test_installer_never_starts_powershell(self) -> None:
        source = Path(installer.__file__).read_text(encoding="utf-8").lower()
        for program in ('"powershell"', '"cmd"', "powershell.exe", "cmd.exe", ".cmd'", '.cmd"', ".bat"):
            self.assertNotIn(program, source)


@unittest.skipUnless(sys.platform == "win32", "Windows shortcuts")
class ShortcutTests(unittest.TestCase):
    def test_shortcut_points_at_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "O’Neil's App" / "TimeBooks.exe"   # curly and plain quotes in the path
            target.parent.mkdir()
            target.write_bytes(b"MZ")
            link = Path(tmp) / "Start Menu" / "TimeBooks.lnk"
            installer.make_shortcut(link, target)
            self.assertTrue(link.exists())
            self.assertEqual(link.read_bytes()[:4], b"L\x00\x00\x00")
            # Read it back through Windows itself (only the test uses PowerShell).
            env = {**os.environ, "TB_LINK": str(link)}
            out = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
                 "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:TB_LINK);"
                 "$s.TargetPath; $s.WorkingDirectory; $s.Description"],
                capture_output=True, encoding="utf-8", env=env, check=True).stdout.splitlines()
            self.assertEqual([Path(out[0]), Path(out[1]), out[2]], [target, target.parent, installer.APP_NAME])

    def test_shortcut_overwrites_an_old_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "TimeBooks.lnk"
            link.write_text("old")
            installer.make_shortcut(link, Path(tmp) / "TimeBooks.exe")
            self.assertEqual(link.read_bytes()[:4], b"L\x00\x00\x00")

    def test_works_on_a_thread_that_already_has_com(self) -> None:
        import threading
        errors = []

        def work() -> None:
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    installer.make_shortcut(Path(tmp) / "a.lnk", Path(tmp) / "a.exe")
                    installer.make_shortcut(Path(tmp) / "b.lnk", Path(tmp) / "b.exe")
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        t = threading.Thread(target=work)
        t.start()
        t.join()
        self.assertEqual(errors, [])



class OpenWhileUninstallingTests(unittest.TestCase):
    """1.10: uninstalling while TimeBooks is open left the program folder and still said it was removed."""

    setUp = UninstallTests.setUp   # the same pretend install folder, shortcuts and %TEMP%

    def test_finds_only_a_timebooks_running_from_the_install_folder(self) -> None:
        exe = str(self.install_dir / "TimeBooks.exe")
        other = str(self.root / "USB" / "TimeBooks Portable" / "TimeBooks.exe")
        self.assertEqual(installer.running_from(self.install_dir, [(10, exe), (11, other)]), [10])
        self.assertEqual(installer.running_from(self.install_dir, [(11, other)]), [])

    def test_says_when_the_folder_is_left(self) -> None:
        with mock.patch.object(installer.shutil, "rmtree"):   # a file in use: nothing could be removed
            self.assertEqual(installer.uninstall(), "left")
        self.assertTrue(self.install_dir.exists())
        self.assertIn(str(self.install_dir), installer.LEFT_MESSAGE.format(app="TimeBooks", folder=self.install_dir))

    def test_reports_removed_and_handed_off(self) -> None:
        with mock.patch.object(installer.subprocess, "Popen"):
            self.assertEqual(installer.uninstall(), "removed")
        (self.install_dir / "_internal").mkdir(parents=True)
        with mock.patch.object(installer, "_running_from", return_value=True), \
                mock.patch.object(installer.sys, "executable", str(self.install_dir / "Uninstall.exe")), \
                mock.patch.object(installer.shutil, "copy2"), \
                mock.patch.object(installer.subprocess, "Popen"):
            self.assertEqual(installer.uninstall(), "handed_off")

    def test_the_previous_version_goes_too(self) -> None:
        kept = self.install_dir.parent / "TimeBooks Previous version"
        kept.mkdir()
        (kept / "TimeBooks.exe").write_text("old")
        with mock.patch.object(installer.subprocess, "Popen"):
            installer.uninstall()
        self.assertFalse(kept.exists())


class BrokenCopyTests(unittest.TestCase):
    """1.10: Setup notices a copy whose TimeBooks.exe is gone and can report it."""

    setUp = UninstallTests.setUp

    def test_finds_a_broken_installed_or_portable_copy(self) -> None:
        self.assertEqual(installer.broken_copies(drives=[]), [])
        (self.install_dir / "TimeBooks.exe").unlink()
        usb = self.root / "USB"
        portable = usb / installer.paths.PORTABLE_FOLDER
        (portable / "_internal").mkdir(parents=True)
        (portable / installer.paths.PORTABLE_MARKER).write_text("x")
        self.assertEqual(installer.broken_copies(drives=[str(usb)]), [(self.install_dir, False), (portable, True)])

    def test_report_from_setup(self) -> None:
        portable = self.root / "USB" / installer.paths.PORTABLE_FOLDER
        (portable / "_internal").mkdir(parents=True)
        (portable / installer.paths.PORTABLE_MARKER).write_text("x")
        settings = installer.paths.portable_data_dir(portable) / "Settings"
        settings.mkdir(parents=True)
        (settings / "update.log").write_text("2026-12-07 17:05:00 Updated to 1.9.0\n", encoding="utf-8")
        out, rid, text = installer.broken_report(portable, True)
        self.assertEqual(out.parent, installer.paths.portable_data_dir(portable) / "Reports")
        self.assertIn(rid, text)
        self.assertIn("TimeBooks.exe is missing", (out / "report.md").read_text(encoding="utf-8"))
        self.assertIn("Updated to 1.9.0", (out / "update-log.txt").read_text(encoding="utf-8"))

    def test_the_report_hides_names_from_the_workbook(self) -> None:
        import json
        from timecard.models import Company, Vendor
        from timecard.storage import TimecardBook
        portable = self.root / "USB" / "TimeBooks Portable"
        data = installer.paths.portable_data_dir(portable)
        (data / "Settings").mkdir(parents=True)
        b = TimecardBook.new(Company(year=2026, company_name="Acme Auto"))
        b.vendors["V1"] = Vendor("V1", "Ace Glass")
        b.save(data / "Acme Auto 2026.xlsx")
        (data / "Settings" / "settings.json").write_text(
            json.dumps({"last_workbook": str(data / "Acme Auto 2026.xlsx")}), encoding="utf-8")
        (data / "Settings" / "app.log").write_text(
            '2026-12-07 17:05:00,000 INFO Opened "Acme Auto 2026.xlsx"; check to Ace Glass\n', encoding="utf-8")
        out, _rid, _text = installer.broken_report(portable, True)
        log = (out / "timebooks-log.txt").read_text(encoding="utf-8")
        self.assertIn("2026-12-07 17:05:00,000 INFO Opened", log)
        self.assertNotIn("Acme", log)
        self.assertNotIn("Ace", log)


class OpenOrUnknownTests(unittest.TestCase):
    """Review 12/22: "Windows can't say" is not "closed", and an update never replaces a TimeBooks that's open."""

    setUp = UninstallTests.setUp

    def test_unknown_is_asked_about(self) -> None:
        box = mock.Mock()
        box.askokcancel.side_effect = [False, True]
        with mock.patch.object(installer, "process_images", return_value=None):
            self.assertIsNone(installer.running_from(self.install_dir))
            self.assertFalse(installer.ask_closed(self.install_dir, "removed", box))
            self.assertTrue(installer.ask_closed(self.install_dir, "removed", box))
            with mock.patch.object(sys, "argv", ["Uninstall.exe", "--uninstall", "--silent"]), \
                    self.assertRaises(SystemExit) as stop:
                installer.main()
        self.assertEqual(stop.exception.code, 1)
        self.assertTrue(self.install_dir.exists())

    def test_open_waits_for_retry(self) -> None:
        box = mock.Mock()
        box.askretrycancel.return_value = True
        exe = str(self.install_dir / "TimeBooks.exe")
        with mock.patch.object(installer, "process_images", side_effect=[[(5, exe)], []]):
            self.assertTrue(installer.ask_closed(self.install_dir, "changed", box))
        self.assertIn("changed yet", box.askretrycancel.call_args[0][1])

    def test_an_update_leaves_an_open_timebooks_alone(self) -> None:
        exe = self.install_dir / "TimeBooks.exe"
        with mock.patch.dict(os.environ, {"TIMEBOOKS_SETTINGS_DIR": ""}), \
                mock.patch.object(installer, "installed_settings_dir", return_value=self.root / "Settings"), \
                mock.patch.object(installer, "process_images", return_value=[(5, str(exe))]), \
                mock.patch.object(installer, "install") as inst, self.assertRaises(RuntimeError):
            installer.update(exe, retries=2, delay_s=0)
        inst.assert_not_called()
        self.assertEqual(exe.read_text(), "app")


if __name__ == "__main__":
    unittest.main()
