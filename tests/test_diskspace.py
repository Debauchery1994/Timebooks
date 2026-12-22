"""1.10: warn before the drive fills up, and a full drive never leaves a half-written workbook."""
from __future__ import annotations

import errno
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from timecard import backup, diskspace as ds
from timecard.models import Company
from timecard.storage import TimecardBook, WorkbookError

MB = ds.MB


class LevelTests(unittest.TestCase):
    def test_levels(self) -> None:
        small = 160 * 1024
        self.assertEqual(ds.level(500 * MB, small), ds.OK)
        self.assertEqual(ds.level(49 * MB, small), ds.LOW)              # under the 50 MB floor
        self.assertEqual(ds.level(int(1.8 * MB), small), ds.LOW)       # the shop's drive on 12/6: 11 saves left
        self.assertEqual(ds.level(700 * 1024, small), ds.CRITICAL)     # under 5 saves (12/7: 0.7 MB free)
        big = 5 * MB
        self.assertEqual(ds.level(90 * MB, big), ds.LOW)                # 20 saves' worth beats the floor

    def test_words(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            wb = Path(d) / "Shop 2026.xlsx"
            wb.write_bytes(b"x" * 160 * 1024)
            s = ds.check(wb, portable=True, free=int(1.8 * MB))
            self.assertEqual(s.level, ds.LOW)
            text = ds.warning(s, portable=True)
            self.assertIn("almost full (1.8 MB free)", text)
            self.assertIn("Move TimeBooks Portable to a larger drive soon.", text)
            self.assertEqual(ds.before_save(s), "")
            s = ds.check(wb, portable=False, free=600 * 1024)
            self.assertEqual((s.level, s.saves_left), (ds.CRITICAL, 3))
            self.assertIn(f"The folder {wb.parent}", ds.warning(s, portable=False))
            self.assertIn("about 3 more saves", ds.before_save(s))
            self.assertEqual(ds.warning(ds.check(wb, portable=True, free=10 ** 10), portable=True), "")
            self.assertEqual(ds.check(Path(d) / "new" / "x.xlsx", portable=False).level in
                             (ds.OK, ds.LOW, ds.CRITICAL), True)   # a folder not made yet: its parent's drive

    @unittest.skipUnless(ds.os.name == "nt", "Windows drive letters")
    def test_portable_names_the_drive(self) -> None:
        self.assertEqual(ds.place(r"D:\TimeBooks Portable\Data\Workbooks\Shop.xlsx", True), "the drive D:")

    def test_old_copies_keep_the_newest(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            wb = Path(d) / "Shop.xlsx"
            wb.write_bytes(b"x")
            folder = backup.backup_folder(d, wb)
            folder.mkdir(parents=True)
            for day in range(1, 7):
                (folder / f"Shop 2026-12-0{day} 120000.xlsx").write_bytes(b"y" * 10)
            old = ds.old_copies(wb)
            self.assertEqual([p.name[5:15] for p in old], ["2026-12-01", "2026-12-02", "2026-12-03"])
            self.assertEqual(ds.size_of(old), 30)
            self.assertEqual(ds.remove(old), 3)
            self.assertEqual(len(backup.list_backups(d, wb)), 3)


class FullDriveSaveTests(unittest.TestCase):
    def test_a_full_drive_leaves_the_old_workbook_intact(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "Shop.xlsx"
            book = TimecardBook.new(Company(year=2026, company_name="Acme"))
            book.save(path)
            before = path.read_bytes()
            book.company.company_name = "Acme Changed"
            book.dirty = True

            def full(self, filename):   # openpyxl writing the temporary file runs out of room
                Path(filename).write_bytes(b"half")
                raise OSError(errno.ENOSPC, "No space left on device")

            with mock.patch("openpyxl.Workbook.save", full):
                with self.assertRaises(WorkbookError):
                    book.save()
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual([p.name for p in Path(d).iterdir()], ["Shop.xlsx"])   # the temporary file is gone
            self.assertTrue(book.dirty)
            self.assertEqual(TimecardBook.load(path).company.company_name, "Acme")


class BackupsAreNotOldCopiesTests(unittest.TestCase):
    def test_nothing_to_clear_when_the_backup_folder_is_the_workbooks_own(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            wb, usb = Path(d) / "Shop.xlsx", Path(d) / "usb"
            wb.write_bytes(b"x")
            usb.mkdir()
            folder = backup.backup_folder(d, wb)
            folder.mkdir(parents=True)
            for day in range(1, 7):
                (folder / f"Shop 2026-12-0{day} 120000.xlsx").write_bytes(b"y")
            self.assertEqual(ds.old_copies(wb, backup_dir=d), [])
            self.assertEqual(ds.old_copies(wb, backup_dir=str(Path(d) / "usb" / "..")), [])   # another way to write it
            self.assertEqual(len(ds.old_copies(wb, backup_dir=usb)), 3)
            self.assertEqual(len(ds.old_copies(wb, backup_dir="")), 3)


if __name__ == "__main__":
    unittest.main()
