"""1.10: updates you can undo (previous_version.py): keep the replaced program, go back to it, never touch data."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from timecard import diskspace, paths, previous_version as pv

ROOM = 10 * 1024 ** 3


def make_program(folder: Path, version: str) -> None:
    (folder / "_internal").mkdir(parents=True, exist_ok=True)
    (folder / pv.APP_EXE).write_text(f"app {version}")
    (folder / "_internal" / "base.dll").write_text(f"lib {version}")


class KeepAndGoBackTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.app = self.root / "Programs" / "TimeBooks"
        make_program(self.app, "1.9.0")

    def test_installed_copy_is_kept_beside_the_install_folder(self) -> None:
        dest = pv.keep_previous(self.app, False, "1.9.0", free=ROOM)
        self.assertEqual(dest, self.root / "Programs" / "TimeBooks Previous version")
        self.assertEqual((dest / pv.APP_EXE).read_text(), "app 1.9.0")
        self.assertEqual(pv.available(self.app, False), "1.9.0")

    def test_portable_copy_is_kept_inside_and_data_is_never_copied(self) -> None:
        portable = self.root / "TimeBooks Portable"
        make_program(portable, "1.9.0")
        (portable / paths.PORTABLE_MARKER).write_text("x")
        (portable / "Data" / "Workbooks").mkdir(parents=True)
        (portable / "Data" / "Workbooks" / "Shop.xlsx").write_text("books")
        dest = pv.keep_previous(portable, True, "1.9.0", free=ROOM)
        self.assertEqual(dest, portable / "Previous version")
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["TimeBooks.exe", "_internal", "version.txt"])

    def test_half_a_copy_is_never_offered(self) -> None:
        pv.keep_previous(self.app, False, "1.8.1", free=ROOM)
        for broken in ("copytree", "copy2"):   # the drive fills up on _internal, or on the exe
            with mock.patch.object(pv.shutil, broken, side_effect=OSError(28, "No space left on device")):
                with self.assertRaises(OSError):
                    pv.keep_previous(self.app, False, "1.9.0", free=ROOM)
            self.assertIsNone(pv.available(self.app, False))
            self.assertFalse(pv.previous_dir(self.app, False).exists())
        self.assertEqual((self.app / pv.APP_EXE).read_text(), "app 1.9.0")

    def test_only_one_previous_version(self) -> None:
        pv.keep_previous(self.app, False, "1.9.0", free=ROOM)
        make_program(self.app, "1.10.0")
        pv.keep_previous(self.app, False, "1.10.0", free=ROOM)
        self.assertEqual(pv.available(self.app, False), "1.10.0")
        self.assertEqual((pv.previous_dir(self.app, False) / pv.APP_EXE).read_text(), "app 1.10.0")

    def test_skipped_when_the_drive_is_short_of_room(self) -> None:
        self.assertIsNone(pv.keep_previous(self.app, False, "1.9.0", free=diskspace.LOW_FLOOR))
        self.assertIsNone(pv.available(self.app, False))

    def test_go_back_puts_it_back_and_removes_the_kept_copy(self) -> None:
        pv.keep_previous(self.app, False, "1.9.0", free=ROOM)
        make_program(self.app, "1.10.0")
        (self.app / "Uninstall.exe").write_text("setup")   # anything else in the folder stays
        pv.restore(self.app, False)
        self.assertEqual((self.app / pv.APP_EXE).read_text(), "app 1.9.0")
        self.assertEqual((self.app / "_internal" / "base.dll").read_text(), "lib 1.9.0")
        self.assertTrue((self.app / "Uninstall.exe").exists())
        self.assertFalse(pv.previous_dir(self.app, False).exists())
        self.assertEqual(sorted(p.name for p in self.app.iterdir()), ["TimeBooks.exe", "Uninstall.exe", "_internal"])

    def test_a_failed_go_back_leaves_the_program_as_it_was(self) -> None:
        pv.keep_previous(self.app, False, "1.9.0", free=ROOM)
        make_program(self.app, "1.10.0")
        real = shutil.move
        calls = []

        def flaky(src, dst):
            calls.append(src)
            if len(calls) == 2:   # the exe moved in, then _internal can't be (a file in use)
                raise OSError("in use")
            return real(src, dst)

        with mock.patch.object(pv.shutil, "move", flaky):
            with self.assertRaises(OSError):
                pv.restore(self.app, False)
        self.assertEqual((self.app / pv.APP_EXE).read_text(), "app 1.10.0")
        self.assertEqual((self.app / "_internal" / "base.dll").read_text(), "lib 1.10.0")
        self.assertEqual(pv.available(self.app, False), "1.9.0")   # still there to try again

    def test_no_previous_version(self) -> None:
        with self.assertRaises(OSError):
            pv.restore(self.app, False)
        self.assertIn("no previous version", pv.check_target(self.app))
        self.assertIn("isn't a TimeBooks", pv.check_target(self.root))

    def test_helper_copy_and_refusals(self) -> None:
        temp = self.root / "Temp"
        temp.mkdir()
        (temp / f"{pv.HELPER_PREFIX}old").mkdir()
        exe = pv.stage_helper(self.app, temp)
        self.assertEqual(exe.read_text(), "app 1.9.0")
        self.assertEqual(len(list(temp.glob(f"{pv.HELPER_PREFIX}*"))), 1)   # the old one cleared
        with mock.patch.object(pv, "say"):
            self.assertEqual(pv.go_back_main([]), 2)
            self.assertEqual(pv.go_back_main([str(self.root)]), 2)
        pv.keep_previous(self.app, False, "1.9.0", free=ROOM)
        make_program(self.app, "1.10.0")
        with mock.patch("subprocess.Popen"):   # it starts TimeBooks again when done
            self.assertEqual(pv.go_back_main([str(self.app), "--wait-pid", "0"]), 0)
        self.assertEqual((self.app / pv.APP_EXE).read_text(), "app 1.9.0")



class BeforeUpdateCopyTests(unittest.TestCase):
    def test_one_copy_named_for_the_update_never_pruned(self) -> None:
        from timecard import backup
        with tempfile.TemporaryDirectory() as d:
            wb = Path(d) / "Shop 2026.xlsx"
            wb.write_bytes(b"v1")
            dest = Path(d) / "Backups"
            dest.mkdir()
            first = backup.before_update(wb, dest, "1.10.0")
            self.assertEqual(first.name, "Shop 2026 before update to 1.10.0.xlsx")
            wb.write_bytes(b"v2")
            second = backup.before_update(wb, dest, "1.11.0")
            self.assertFalse(first.exists())
            self.assertEqual(backup.before_update_copy(wb, dest), second)
            backup.backup_workbook(wb, dest, keep=1)
            backup.backup_workbook(wb, dest, keep=1)
            self.assertTrue(second.exists())                      # the dated copies' pruning leaves it
            self.assertNotIn(second, backup.list_backups(dest, wb))


class BeforeUpdateRestoreTests(unittest.TestCase):
    """Review 12/22: Go Back named a copy that Restore from Backup didn't list."""

    def test_restore_lists_it_under_the_workbooks_name(self) -> None:
        import os
        from datetime import datetime
        from timecard import backup
        with tempfile.TemporaryDirectory() as d:
            wb, dest = Path(d) / "Acme Inc. Timecards 2026.xlsx", Path(d) / "Backups"   # a dot in the name too
            wb.write_bytes(b"v1")
            dest.mkdir()
            dated = backup.backup_workbook(wb, dest, now=datetime(2026, 1, 2, 9, 30))
            copy = backup.before_update(wb, dest, "1.10.0")
            self.assertEqual(backup.all_backups(dest), [copy, dated])   # newest first
            self.assertEqual({backup.backup_stem(p) for p in (copy, dated)}, {"Acme Inc. Timecards 2026"})
            self.assertEqual(backup.backup_time(dated), "2026-01-02 093000")
            self.assertRegex(backup.backup_time(copy), r"^\d{4}-\d{2}-\d{2} \d{6}$")
            beside = backup.before_update(wb, d, "1.10.0")              # Setup's, beside the workbook, and older
            os.utime(beside, (1, 1))
            self.assertEqual(backup.before_update_copy(wb, dest, d), copy)

    def test_the_old_copy_stays_when_the_new_one_cant_be_written(self) -> None:
        from timecard import backup
        with tempfile.TemporaryDirectory() as d:
            wb = Path(d) / "Shop 2026.xlsx"
            wb.write_bytes(b"v1")
            first = backup.before_update(wb, d, "1.10.0")
            with mock.patch.object(backup, "_write_atomic", side_effect=OSError("full")), self.assertRaises(OSError):
                backup.before_update(wb, d, "1.11.0")
            self.assertTrue(first.exists())


class HelperTests(unittest.TestCase):
    def test_helpers_start_as_their_own_program(self) -> None:
        self.assertEqual(pv.own_env()["PYINSTALLER_RESET_ENVIRONMENT"], "1")

    def test_nothing_changes_while_timebooks_is_still_open(self) -> None:
        with mock.patch.object(pv, "check_target", return_value=None), mock.patch.object(pv, "say") as said, \
                mock.patch.object(pv, "wait_for_exit", return_value=False), mock.patch.object(pv, "restore") as put:
            self.assertEqual(pv.go_back_main(["x", "--wait-pid", "5"]), 1)
        put.assert_not_called()
        said.assert_called_once()


if __name__ == "__main__":
    unittest.main()
