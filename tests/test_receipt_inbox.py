"""1.8: the TimeBooks printer: its inbox (receipt_inbox.py) and the Windows-free parts of receipt_printer.py."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from timecard import receipt_inbox as ri, receipt_printer as rp


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.inbox = ri.Inbox(self.folder)

    def tearDown(self):
        self.tmp.cleanup()

    def _print(self, data: bytes = b"%PDF-1.7 receipt") -> None:
        (self.folder / ri.INCOMING).write_bytes(data)

    def test_nothing_printed_nothing_taken(self):
        self.assertIsNone(self.inbox.take_incoming())

    def test_taken_only_once_it_has_stopped_growing(self):
        self._print(b"%PDF-1.7 half")
        self.assertIsNone(self.inbox.take_incoming())       # first look: size not known to be steady yet
        self._print(b"%PDF-1.7 half and the rest")
        self.assertIsNone(self.inbox.take_incoming())       # still growing
        taken = self.inbox.take_incoming()
        self.assertIsNotNone(taken)
        self.assertTrue(taken.name.startswith("waiting "))
        self.assertEqual(taken.read_bytes(), b"%PDF-1.7 half and the rest")
        self.assertFalse((self.folder / ri.INCOMING).exists())   # the next receipt can't overwrite it

    def test_an_empty_file_is_still_being_written(self):
        self._print(b"")
        self.assertIsNone(self.inbox.take_incoming())
        self.assertIsNone(self.inbox.take_incoming())

    def test_two_receipts_in_a_row_are_both_kept_oldest_first(self):
        for data in (b"%PDF first", b"%PDF second!"):
            self._print(data)
            self.inbox.take_incoming()
            self.assertIsNotNone(self.inbox.take_incoming())
        waiting = self.inbox.files(ri.WAITING)
        self.assertEqual([p.read_bytes() for p in waiting], [b"%PDF first", b"%PDF second!"])

    def test_the_state_is_in_the_name_and_the_stamp_is_kept(self):
        self._print()
        self.inbox.take_incoming()
        waiting = self.inbox.take_incoming()
        printed = ri.Inbox.mark(waiting, ri.PRINTED)
        self.assertEqual(printed.name.split(" ", 1)[1], waiting.name.split(" ", 1)[1])
        self.assertEqual(self.inbox.files(ri.WAITING), [])
        self.assertEqual(self.inbox.files(ri.PRINTED), [printed])   # left over: asked about next time, not printed
        kept = ri.Inbox.mark(printed, ri.KEPT)
        self.assertEqual(self.inbox.files(ri.PRINTED), [])
        self.assertTrue(kept.exists())

    def test_other_files_in_the_folder_are_left_alone(self):
        (self.folder / "setup-result.txt").write_text("OK")
        (self.folder / "waiting notes.txt").write_text("x")
        self.assertEqual(self.inbox.files(ri.WAITING), [])

    def test_remove_a_file_already_gone_is_fine(self):
        self.assertTrue(ri.Inbox.remove(self.folder / "printed gone.pdf"))

    def test_a_missing_folder_has_no_files(self):
        self.assertEqual(ri.Inbox(self.folder / "nope").files(ri.PRINTED), [])


class PrinterSetupTests(unittest.TestCase):
    def test_state_from_the_printers_port(self):
        incoming = Path(r"D:\TimeBooks Portable\Data\Invoices") / ri.INCOMING
        self.assertEqual(rp.setup_state(None, incoming), "unknown")
        self.assertEqual(rp.setup_state("", incoming), "missing")
        self.assertEqual(rp.setup_state(str(incoming), incoming), "ok")
        self.assertEqual(rp.setup_state(r"E:\TimeBooks Portable\Data\Invoices\incoming.pdf", incoming),
                         "moved")

    @unittest.skipUnless(os.name == "nt", "Windows paths")
    def test_state_ignores_case_on_windows(self):
        incoming = Path(r"D:\TimeBooks Portable\Data\Invoices\incoming.pdf")
        self.assertEqual(rp.setup_state(r"d:\timebooks portable\data\invoices\INCOMING.PDF", incoming), "ok")

    def test_script_names_the_printer_port_and_result(self):
        incoming = Path(r"D:\Shop's PC\Data\Invoices") / ri.INCOMING
        script = rp.setup_script(incoming, incoming.with_name("setup-result.txt"))
        self.assertIn("'Receipts (TimeBooks)'", script)
        self.assertIn("'Microsoft Print To PDF'", script)
        self.assertIn(r"'D:\Shop''s PC\Data\Invoices\incoming.pdf'", script)   # quotes doubled for PowerShell
        self.assertIn("Add-PrinterPort", script)
        self.assertIn("Remove-Printer", script)        # an old one (other drive letter) goes first
        self.assertIn(r"-like '*\incoming.pdf'", script)   # only our own old port is removed

    def test_every_kind_of_single_quote_is_doubled(self):
        # 1.8.1 review: PowerShell also ends a '...' string at a curly quote
        self.assertEqual(rp._ps("O\u2019Neil's \u2018x\u2019 \u201a\u201b"),
                         "'O\u2019\u2019Neil''s \u2018\u2018x\u2019\u2019 \u201a\u201a\u201b\u201b'")

    @unittest.skipUnless(sys.platform == "win32", "Windows PowerShell")
    def test_powershell_parses_the_script_for_a_curly_quote_folder(self):
        import base64
        import subprocess
        incoming = Path("C:/Users/O\u2019Neil's PC/AppData/Roaming/TimeBooks/Invoices") / ri.INCOMING
        script = rp.setup_script(incoming, incoming.with_name("setup-result.txt"))
        b64 = base64.b64encode(script.encode("utf-16-le")).decode()
        check = ("$s = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('" + b64 + "')); $e = $null; "
                 "[void][Management.Automation.Language.Parser]::ParseInput($s, [ref]$null, [ref]$e); $e.Count")
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", check],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip(), "0", out.stdout + out.stderr)   # parsed only, never run

    def test_pages_are_printed_actual_size_or_shrunk_to_fit(self):
        # letter at 600 dpi: 5100 x 6600 dots; printable area a little smaller
        w, h = rp.fit(612, 792, 600, 600, 4800, 6360)
        self.assertLessEqual(w, 4800)
        self.assertLessEqual(h, 6360)
        self.assertAlmostEqual(w / h, 612 / 792, places=2)
        self.assertEqual(rp.fit(306, 396, 600, 600, 4800, 6360), (2550, 3300))   # small page: never enlarged


@unittest.skipUnless(sys.platform == "win32", "Windows printing")
class PrintPdfTests(unittest.TestCase):
    """The ctypes part, once against the real thing: Microsoft Print to PDF, printing to a file."""

    def test_print_to_a_file_printer(self):
        from timecard import receipt_watch
        if "Microsoft Print to PDF" not in receipt_watch.printers():
            self.skipTest("no Microsoft Print to PDF on this PC")
        from reportlab.pdfgen import canvas
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "invoice.pdf", Path(tmp) / "out.pdf"
            c = canvas.Canvas(str(src), pagesize=(612, 792))
            c.drawString(72, 720, "Invoice I005999")
            c.showPage()
            c.drawString(72, 720, "Page two")
            c.save()
            self.assertEqual(rp.print_pdf(src, "Microsoft Print to PDF", output=str(out)), 2)

    def test_a_printer_that_isnt_there(self):
        with tempfile.TemporaryDirectory() as tmp:
            from reportlab.pdfgen import canvas
            src = Path(tmp) / "invoice.pdf"
            c = canvas.Canvas(str(src))
            c.drawString(72, 720, "x")
            c.save()
            with self.assertRaises(rp.PrintError):
                rp.print_pdf(src, "No Such Printer 12345")

    def test_not_a_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "half.pdf"
            bad.write_bytes(b"%PDF-1.7 cut off")
            with self.assertRaises(rp.PrintError):
                rp.print_pdf(bad, "Microsoft Print to PDF")

    def test_port_of_a_printer_that_isnt_there_is_missing_not_unknown(self):
        from timecard import receipt_watch
        self.assertEqual(receipt_watch.printer_port("No Such Printer 12345"), "")


if __name__ == "__main__":
    unittest.main()
