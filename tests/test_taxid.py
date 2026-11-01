"""1.6: W-9 tax IDs are only ever stored encrypted, open only with the tax ID password."""
from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from timecard import taxid
from timecard.models import Company, Employee
from timecard.storage import TimecardBook


class TaxIdTests(unittest.TestCase):
    def test_numbers_are_checked_and_formatted(self) -> None:
        self.assertEqual(taxid.clean("123 45 6789", "SSN"), "123-45-6789")
        self.assertEqual(taxid.clean("12-3456789", "EIN"), "12-3456789")
        for bad in ("12345678", "000-12-3456", "666-12-3456", "912-34-5678", "123-00-4567", "123-45-0000"):
            with self.assertRaises(ValueError, msg=bad):
                taxid.clean(bad, "SSN")

    def test_stored_encrypted_and_never_in_the_file(self) -> None:
        b = TimecardBook.new(Company(company_name="Shop", year=2026))
        sam = Employee("E1", "Sam", "Mechanic", tax_class="Individual / sole proprietor", tin_type="SSN",
                       phone="555-0100", emergency_contact="Pat Mechanic")
        b.upsert_employee(sam)
        key = taxid.set_password(b.company, list(b.employees.values()), "correct horse")
        e = b.employees["E1"]
        e.tin_enc, e.tin_last4 = taxid.encrypt(key, "123-45-6789"), "6789"
        self.assertEqual(taxid.masked(e), "•••-••-6789")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "b.xlsx"
            b.save(p)
            with zipfile.ZipFile(p) as z:
                raw = b"".join(z.read(n) for n in z.namelist())
            for text in (b"123-45-6789", b"123456789", b"correct horse"):
                self.assertNotIn(text, raw)
            again = TimecardBook.load(p)
        a = again.employees["E1"]
        self.assertEqual((a.tin_last4, a.phone, a.emergency_contact), ("6789", "555-0100", "Pat Mechanic"))
        with self.assertRaises(taxid.TaxIdPasswordError):
            taxid.unlock(again.company, "wrong password")
        k2 = taxid.unlock(again.company, "correct horse")
        self.assertEqual(taxid.decrypt(k2, a.tin_enc), "123-45-6789")
        # a new password re-encrypts; the old one no longer opens it
        k3 = taxid.set_password(again.company, list(again.employees.values()), "battery staple", old_key=k2)
        self.assertEqual(taxid.decrypt(k3, again.employees["E1"].tin_enc), "123-45-6789")
        with self.assertRaises(taxid.TaxIdPasswordError):
            taxid.unlock(again.company, "correct horse")
        # forgotten: reset clears the numbers
        taxid.set_password(again.company, list(again.employees.values()), "new password 1", reset=True)
        self.assertEqual(again.employees["E1"].tin_enc, "")
