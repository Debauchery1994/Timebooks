"""1.8: the TimeBooks printer: its inbox (receipt_inbox.py) and the Windows-free parts of receipt_printer.py."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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


class PrinterSetupWithoutPowerShellTests(unittest.TestCase):
    """1.10: the TimeBooks printer is set up by an elevated copy of TimeBooks through winspool, never PowerShell."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name) / "Shop's PC" / "Invoices"
        self.folder.mkdir(parents=True)
        self.incoming = self.folder / ri.INCOMING
        self.result = self.folder / rp.RESULT_NAME

    def tearDown(self):
        self._tmp.cleanup()

    def test_only_incoming_pdf_in_a_folder_that_exists(self):
        self.assertIsNone(rp.check_setup_paths(self.incoming, self.result))
        self.assertIn("incoming.pdf", rp.check_setup_paths(self.folder / "other.pdf", self.result))
        self.assertIn("beside", rp.check_setup_paths(self.incoming, Path(self._tmp.name) / rp.RESULT_NAME))
        self.assertIn("beside", rp.check_setup_paths(self.incoming, self.folder / "x.txt"))
        gone = Path(self._tmp.name) / "gone" / ri.INCOMING
        self.assertIn("isn't there", rp.check_setup_paths(gone, gone.with_name(rp.RESULT_NAME)))
        self.assertIn("incoming.pdf", rp.check_setup_paths(Path("Invoices") / ri.INCOMING,
                                                           Path("Invoices") / rp.RESULT_NAME))   # not absolute
        for bad in ('a"b', "a,b", "a|b", "a\nb"):
            odd = Path(self._tmp.name) / bad / ri.INCOMING
            self.assertIn("character", rp.check_setup_paths(odd, odd.with_name(rp.RESULT_NAME)))

    def test_the_command_line_is_timebooks_itself_never_powershell(self):
        program, params, _folder = rp.setup_command(self.incoming, self.result)
        self.assertNotIn("powershell", (program + params).lower())
        self.assertIn(rp.SETUP_FLAG, params)
        self.assertIn(f'"{self.incoming}"', params)   # quoted: the folder name has a space
        self.assertTrue(params.endswith(f'"{self.result}"'))
        with mock.patch.object(rp.sys, "frozen", True, create=True), \
                mock.patch.object(rp.sys, "executable", r"D:\TimeBooks Portable\TimeBooks.exe"):
            program, params, folder = rp.setup_command(self.incoming, self.result)
        self.assertEqual((program, folder), (r"D:\TimeBooks Portable\TimeBooks.exe", None))
        self.assertTrue(params.startswith(rp.SETUP_FLAG))
        _p, params, folder = rp.setup_command(self.incoming, self.result)   # from source: -m timecard, from the repo
        self.assertTrue(params.startswith("-m timecard " + rp.SETUP_FLAG))
        self.assertTrue((Path(folder) / "timecard" / "receipt_printer.py").is_file())

    def test_spooler_structures(self):
        import ctypes
        _c, defaults, info2 = rp._spooler_types()
        if ctypes.sizeof(ctypes.c_void_p) == 8:   # the sizes Windows' own headers give on 64-bit
            self.assertEqual(ctypes.sizeof(info2), 136)
            self.assertEqual(ctypes.sizeof(defaults), 24)
        info = rp.printer_info(self.incoming)
        self.assertEqual((info.pPrinterName, info.pPortName, info.pDriverName, info.pPrintProcessor, info.pDatatype),
                         (rp.PRINTER_NAME, str(self.incoming), rp.PDF_DRIVER, "winprint", "RAW"))

    def test_setup_main_answers_in_the_result_file(self):
        with mock.patch.object(rp, "available", return_value=False):   # never touches a real printer
            self.assertEqual(rp.setup_main([str(self.incoming)]), rp.SETUP_REFUSED)
            self.assertFalse(self.result.exists())
            self.assertEqual(rp.setup_main([str(self.folder / "x.pdf"), str(self.result)]), rp.SETUP_REFUSED)
            self.assertIn("incoming.pdf", self.result.read_text(encoding="utf-8"))
            self.assertEqual(rp.setup_main([str(self.incoming), str(self.result)]), rp.SETUP_FAILED)
            self.assertIn("needs Windows", self.result.read_text(encoding="utf-8"))
        elsewhere = Path(self._tmp.name) / "x.txt"
        self.assertEqual(rp.setup_main([str(self.incoming), str(elsewhere)]), rp.SETUP_REFUSED)
        self.assertFalse(elsewhere.exists())   # never writes anywhere but a setup-result.txt



class ReceiptLogTests(unittest.TestCase):
    """1.10 item 14: each step is logged with the file's name in quotes, so "waiting" doesn't read as a status."""

    def test_captured_and_renamed_lines_quote_the_name(self):
        with tempfile.TemporaryDirectory() as d:
            inbox = ri.Inbox(d)
            inbox.incoming.write_bytes(b"%PDF-1.7 receipt")
            self.assertIsNone(inbox.take_incoming())          # first look: it may still be growing
            with self.assertLogs("timecard.receipt_inbox", "INFO") as logs:
                path = inbox.take_incoming()
                ri.Inbox.mark(path, ri.PRINTED)
            self.assertRegex(logs.output[0], r'Receipt captured "waiting \d{8}-\d{6}-\d+\.pdf" \(16 bytes\)')
            self.assertRegex(logs.output[1], r'"waiting .*\.pdf" is now "printed .*\.pdf"')

    def test_still_being_written_is_said_once(self):
        with tempfile.TemporaryDirectory() as d:
            inbox = ri.Inbox(d)
            inbox.incoming.write_bytes(b"x")
            clock = [1000.0]
            with mock.patch.object(ri.time, "monotonic", lambda: clock[0]):
                inbox.take_incoming()
                with self.assertLogs("timecard.receipt_inbox", "WARNING") as logs:
                    for n in range(2, 5):
                        clock[0] += ri.STILL_WRITING_SECONDS
                        inbox.incoming.write_bytes(b"x" * n)   # still growing
                        inbox.take_incoming()
            self.assertEqual(len(logs.output), 1)
            self.assertIn('"incoming.pdf" still being written after 30 seconds', logs.output[0])

if __name__ == "__main__":
    unittest.main()
