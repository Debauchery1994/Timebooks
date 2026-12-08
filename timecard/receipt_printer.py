"""The TimeBooks printer (1.8): staff print a receipt to it, TimeBooks reads it and prints it on the real one.

A print job only tells TimeBooks its number and name, never what's on the page, so to fill "Save this sale?" by
itself TimeBooks has to *be* the printer the receipt goes to. "Receipts (TimeBooks)" is Windows' own Microsoft Print
to PDF driver on a port that is a fixed file (the inbox's incoming.pdf), so it saves without asking where.
receipt_inbox.py picks the file up; `print_pdf` sends it on to the receipt printer.

  * setting it up adds a printer and a port to Windows, which needs an administrator's OK (UAC). It's offered once
    per PC, and only ever done when the owner says yes; nothing else in TimeBooks changes Windows. Since 1.10 it's
    done by an elevated copy of TimeBooks through Windows' printer functions, never PowerShell (see below)
  * set up again when the inbox has moved (a portable drive with a new letter): the old printer and its port are
    removed first, so there's only ever one
  * receipts sent on to the receipt printer are printed as "TimeBooks receipt", so the receipt pop-up's own printer
    watch can tell them from receipts printed straight to it
  * pages are printed as pictures at up to 300 dpi, shrunk to fit the printable area when they're bigger, never
    enlarged
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from .receipt_inbox import INCOMING

log = logging.getLogger(__name__)

PRINTER_NAME = "Receipts (TimeBooks)"
PDF_DRIVER = "Microsoft Print To PDF"
DOC_NAME = "TimeBooks receipt"   # the name receipts sent on to the receipt printer are printed under
MAX_DPI = 300
SETUP_SECONDS = 180   # how long to wait for the setup once Windows has started it
ERROR_CANCELLED = 1223   # the administrator's OK was refused


class PrintError(Exception):
    """A receipt couldn't be printed; the message says why, in plain words."""


def available() -> bool:
    return sys.platform == "win32"


def setup_state(port: str | None, incoming: Path) -> str:
    """"ok", "missing" (no TimeBooks printer on this PC), "moved" (it saves somewhere else, e.g. the drive letter
    changed) or "unknown" (Windows couldn't say), from the printer's port (receipt_watch.printer_port)."""
    if port is None:
        return "unknown"
    if not port:
        return "missing"
    return "ok" if os.path.normcase(os.path.normpath(port)) == os.path.normcase(os.path.normpath(incoming)) \
        else "moved"


# ---- setting it up (1.10: Windows' own printer functions, no PowerShell)
#
# TimeBooks starts a copy of itself with an administrator's OK and `--setup-printer <incoming.pdf> <result file>`
# (run_setup_elevated). That copy does nothing else: it checks the two paths (check_setup_paths), removes an old
# TimeBooks printer and its old incoming.pdf port, adds the port and the printer through winspool (add_printer), and
# writes "OK" or what went wrong to the result file (setup_main). An unsigned program starting hidden, elevated
# PowerShell is the pattern virus scanners weigh most: Windows Defender removed TimeBooks after a setup on 12/6.

SETUP_FLAG = "--setup-printer"
RESULT_NAME = "setup-result.txt"
LOCAL_PORT_MONITOR = ",XcvMonitor Local Port"
PRINT_PROCESSOR = "winprint"
PRINTER_ALL_ACCESS = 0x000F000C
SERVER_ACCESS_ADMINISTER = 0x00000001
ERROR_INSUFFICIENT_BUFFER = 122
ERROR_ALREADY_EXISTS = 183
ERROR_UNKNOWN_PRINTER_DRIVER = 1797
ERROR_INVALID_PRINTER_NAME = 1801
SETUP_OK, SETUP_FAILED, SETUP_REFUSED = 0, 1, 2   # the setup copy's exit codes
_BAD_CHARS = set('"\r\n\t\0,|')   # nothing in the paths may end or split an argument, or read as a monitor name


def check_setup_paths(incoming: str | Path, result: str | Path) -> str | None:
    """Why the elevated setup refuses these paths (None: they're fine). It only ever makes a port named
    incoming.pdf in a folder that already exists, and writes its answer beside it; anything else is refused, so the
    administrator's OK can't be turned to some other file."""
    inc, res = Path(incoming), Path(result)
    if any(c in _BAD_CHARS for c in str(inc) + str(res)):
        return "The receipts folder's name has a character Windows printer ports can't use."
    if not inc.is_absolute() or inc.name.lower() != INCOMING.lower():
        return f"The printer can only save to a file called {INCOMING}."
    if res.name.lower() != RESULT_NAME or os.path.normcase(str(res.parent)) != os.path.normcase(str(inc.parent)):
        return "The setup's answer can only go beside the receipts file."
    if not inc.parent.is_dir():
        return f"The receipts folder isn't there: {inc.parent}"
    return None


def self_command() -> tuple[str, list[str], str | None]:
    """How to start TimeBooks itself: (program, arguments before ours, folder to start in). The installed or
    portable app is its own exe; run from source it's this Python with -m timecard, started in the folder that holds
    the package."""
    if getattr(sys, "frozen", False):
        return sys.executable, [], None
    return sys.executable, ["-m", "timecard"], str(Path(__file__).resolve().parent.parent)


def setup_command(incoming: Path, result: Path) -> tuple[str, str, str | None]:
    """(program, its command line, folder) for the elevated setup, each argument quoted the way Windows reads it."""
    import subprocess
    program, before, folder = self_command()
    return program, subprocess.list2cmdline([*before, SETUP_FLAG, str(incoming), str(result)]), folder


def _spooler_types():
    """The winspool structures, in plain ctypes so they can be checked without Windows."""
    import ctypes

    LPWSTR, DWORD, PVOID = ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_void_p

    class PRINTER_DEFAULTSW(ctypes.Structure):
        _fields_ = [("pDatatype", LPWSTR), ("pDevMode", PVOID), ("DesiredAccess", DWORD)]

    class PRINTER_INFO_2W(ctypes.Structure):
        _fields_ = [("pServerName", LPWSTR), ("pPrinterName", LPWSTR), ("pShareName", LPWSTR),
                    ("pPortName", LPWSTR), ("pDriverName", LPWSTR), ("pComment", LPWSTR), ("pLocation", LPWSTR),
                    ("pDevMode", PVOID), ("pSepFile", LPWSTR), ("pPrintProcessor", LPWSTR), ("pDatatype", LPWSTR),
                    ("pParameters", LPWSTR), ("pSecurityDescriptor", PVOID), ("Attributes", DWORD),
                    ("Priority", DWORD), ("DefaultPriority", DWORD), ("StartTime", DWORD), ("UntilTime", DWORD),
                    ("Status", DWORD), ("cJobs", DWORD), ("AveragePPM", DWORD)]

    return ctypes, PRINTER_DEFAULTSW, PRINTER_INFO_2W


def printer_info(incoming: str | Path):
    """The PRINTER_INFO_2W that adds the TimeBooks printer: Windows' PDF driver on the incoming.pdf port."""
    _ctypes, _defaults, PRINTER_INFO_2W = _spooler_types()
    info = PRINTER_INFO_2W()
    info.pPrinterName, info.pPortName, info.pDriverName = PRINTER_NAME, str(incoming), PDF_DRIVER
    info.pPrintProcessor, info.pDatatype = PRINT_PROCESSOR, "RAW"
    info.pComment = "Receipts printed here are read by TimeBooks and printed on the receipt printer."
    return info


def _winspool():
    ctypes, PRINTER_DEFAULTSW, PRINTER_INFO_2W = _spooler_types()
    from ctypes import wintypes as w
    ws = ctypes.WinDLL("winspool.drv", use_last_error=True)
    sig = {
        "OpenPrinterW": ([w.LPWSTR, ctypes.POINTER(w.HANDLE), ctypes.POINTER(PRINTER_DEFAULTSW)], w.BOOL),
        "ClosePrinter": ([w.HANDLE], w.BOOL),
        "GetPrinterW": ([w.HANDLE, w.DWORD, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD)], w.BOOL),
        "DeletePrinter": ([w.HANDLE], w.BOOL),
        "AddPrinterW": ([w.LPWSTR, w.DWORD, ctypes.POINTER(PRINTER_INFO_2W)], w.HANDLE),
        "XcvDataW": ([w.HANDLE, w.LPCWSTR, ctypes.c_void_p, w.DWORD, ctypes.c_void_p, w.DWORD,
                      ctypes.POINTER(w.DWORD), ctypes.POINTER(w.DWORD)], w.BOOL),
    }
    for name, (args, res) in sig.items():
        fn = getattr(ws, name)
        fn.argtypes, fn.restype = args, res
    return ctypes, w, ws, PRINTER_DEFAULTSW, PRINTER_INFO_2W


class _Spooler:
    """The winspool calls the setup makes, each checked (CODING_STANDARDS 4.5)."""

    def __init__(self) -> None:
        self.ctypes, self.w, self.ws, self.Defaults, self.Info2 = _winspool()

    def err(self) -> int:
        return self.ctypes.get_last_error()

    def open(self, name: str, access: int, missing_ok: bool = False):
        """A handle on a printer (or the port monitor); None when it isn't there and `missing_ok`."""
        h = self.w.HANDLE()
        defaults = self.Defaults(None, None, access)
        if self.ws.OpenPrinterW(name, self.ctypes.byref(h), self.ctypes.byref(defaults)):
            return h
        err = self.err()
        if missing_ok and err == ERROR_INVALID_PRINTER_NAME:
            return None
        raise OSError(f"Windows couldn't open \"{name}\" (error {err}).")

    def close(self, h) -> None:
        if not self.ws.ClosePrinter(h):
            log.warning("Couldn't close a printer handle (error %s)", self.err())

    def port_of(self, h) -> str:
        need = self.w.DWORD()
        if self.ws.GetPrinterW(h, 2, None, 0, self.ctypes.byref(need)) or self.err() != ERROR_INSUFFICIENT_BUFFER:
            raise OSError(f"Windows couldn't read the old TimeBooks printer (error {self.err()}).")
        buf = self.ctypes.create_string_buffer(need.value)
        if not self.ws.GetPrinterW(h, 2, buf, need, self.ctypes.byref(need)):
            raise OSError(f"Windows couldn't read the old TimeBooks printer (error {self.err()}).")
        return self.ctypes.cast(buf, self.ctypes.POINTER(self.Info2)).contents.pPortName or ""

    def port(self, action: str, port: str) -> None:
        """AddPort / DeletePort on Windows' Local Port monitor (a port that's a file). Adding a port that's already
        there is fine."""
        hx = self.open(LOCAL_PORT_MONITOR, SERVER_ACCESS_ADMINISTER)
        try:
            data = self.ctypes.create_unicode_buffer(port)
            need, status = self.w.DWORD(), self.w.DWORD()
            if not self.ws.XcvDataW(hx, action, data, self.ctypes.sizeof(data), None, 0, self.ctypes.byref(need),
                                    self.ctypes.byref(status)):
                raise OSError(f"Windows couldn't {action} {port} (error {self.err()}).")
            if status.value and not (action == "AddPort" and status.value == ERROR_ALREADY_EXISTS):
                raise OSError(f"Windows couldn't {action} {port} (error {status.value}).")
        finally:
            self.close(hx)


def add_printer(incoming: Path) -> None:
    """(Re)create the TimeBooks printer saving to `incoming`. Needs an administrator; raises OSError saying what went
    wrong. Only the elevated setup copy calls this, after check_setup_paths."""
    sp = _Spooler()
    old = sp.open(PRINTER_NAME, PRINTER_ALL_ACCESS, missing_ok=True)
    old_port = ""
    if old is not None:
        try:
            old_port = sp.port_of(old)
            if not sp.ws.DeletePrinter(old):
                raise OSError(f"Windows couldn't remove the old TimeBooks printer (error {sp.err()}).")
        finally:
            sp.close(old)
    if (old_port and os.path.normcase(old_port) != os.path.normcase(str(incoming))
            and old_port.lower().endswith("\\" + INCOMING.lower())):
        try:   # only our own old port (another drive letter); if Windows won't remove it, it just stays
            sp.port("DeletePort", old_port)
        except OSError as exc:
            log.warning("Old TimeBooks printer port left: %s", exc)
    sp.port("AddPort", str(incoming))
    info = printer_info(incoming)
    h = sp.ws.AddPrinterW(None, 2, sp.ctypes.byref(info))
    if not h:
        err = sp.err()
        if err == ERROR_UNKNOWN_PRINTER_DRIVER:
            raise OSError("This PC doesn't have Microsoft Print to PDF. Turn it on in Windows Features, then try "
                          "again.")
        raise OSError(f"Windows didn't add the TimeBooks printer (error {err}).")
    sp.close(h)


def setup_main(args: list[str]) -> int:
    """`TimeBooks --setup-printer <incoming.pdf> <result file>`, run with an administrator's OK: set up the printer
    and write "OK" or what went wrong to the result file. SETUP_OK, SETUP_FAILED, or SETUP_REFUSED for paths
    check_setup_paths turns down (the answer is still written when the result file's own place is the right one)."""
    if len(args) != 2:
        return SETUP_REFUSED
    incoming, result = Path(args[0]), Path(args[1])
    why = check_setup_paths(incoming, result)
    code = SETUP_REFUSED if why else SETUP_OK
    if why is None:
        if not available():
            why, code = "Setting up the TimeBooks printer needs Windows.", SETUP_FAILED
        else:
            try:
                add_printer(incoming)
            except OSError as exc:
                why, code = (str(exc) or "Windows didn't add it."), SETUP_FAILED
    answer_ok = (result.is_absolute() and result.name.lower() == RESULT_NAME and result.parent.is_dir()
                 and not any(c in _BAD_CHARS for c in str(result)))
    if answer_ok:
        try:
            result.write_text("OK" if why is None else why, encoding="utf-8")
        except OSError:
            pass   # the window still has the exit code
    return code


def run_setup_elevated(incoming: Path, result: Path, hwnd: int | None = None,
                       timeout: float = SETUP_SECONDS) -> int | None:
    """Start TimeBooks itself with an administrator's OK to set up the printer (setup_main). Its exit code; None when
    the OK was refused. Raises OSError when it couldn't be started or didn't finish in time. Blocks: call it off
    Tk's thread."""
    program, params, folder = setup_command(incoming, result)
    return _run_elevated(program, params, folder, hwnd, timeout)


def _run_elevated(program: str, params: str, folder: str | None, hwnd: int | None, timeout: float) -> int | None:
    """ShellExecuteEx "runas" and wait: the exit code, None when the administrator's OK was refused."""
    import ctypes
    from ctypes import wintypes as w

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("fMask", w.ULONG), ("hwnd", w.HWND), ("lpVerb", w.LPCWSTR),
                    ("lpFile", w.LPCWSTR), ("lpParameters", w.LPCWSTR), ("lpDirectory", w.LPCWSTR),
                    ("nShow", ctypes.c_int), ("hInstApp", w.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", w.LPCWSTR), ("hkeyClass", w.HKEY), ("dwHotKey", w.DWORD), ("hIcon", w.HANDLE),
                    ("hProcess", w.HANDLE)]

    shell = ctypes.WinDLL("shell32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ole = ctypes.WinDLL("ole32")
    shell.ShellExecuteExW.argtypes, shell.ShellExecuteExW.restype = [ctypes.POINTER(SHELLEXECUTEINFOW)], w.BOOL
    k32.WaitForSingleObject.argtypes, k32.WaitForSingleObject.restype = [w.HANDLE, w.DWORD], w.DWORD
    k32.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
    k32.GetExitCodeProcess.restype = w.BOOL
    k32.CloseHandle.argtypes, k32.CloseHandle.restype = [w.HANDLE], w.BOOL
    ole.CoInitializeEx.argtypes, ole.CoInitializeEx.restype = [ctypes.c_void_p, w.DWORD], ctypes.c_long
    ole.CoUninitialize.argtypes, ole.CoUninitialize.restype = [], None

    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x40 | 0x100   # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC
    info.hwnd = hwnd
    info.lpVerb, info.lpFile, info.lpParameters, info.lpDirectory = "runas", program, params, folder
    info.nShow = 0   # SW_HIDE: the copy opens no window
    com = ole.CoInitializeEx(None, 0x2 | 0x4)   # apartment-threaded, no OLE1 DDE: ShellExecuteEx may need COM
    try:
        if not shell.ShellExecuteExW(ctypes.byref(info)):
            err = ctypes.get_last_error()
            if err == ERROR_CANCELLED:
                return None
            raise OSError(f"Windows couldn't start the setup (error {err}).")
    finally:
        if com >= 0:
            ole.CoUninitialize()
    if not info.hProcess:
        raise OSError("Windows started the setup but gave no way to wait for it.")
    try:
        r = k32.WaitForSingleObject(info.hProcess, int(timeout * 1000))
        if r != 0:
            raise OSError("The setup didn't finish in time." if r == 0x102
                          else f"Couldn't wait for the setup (Windows error {ctypes.get_last_error()}).")
        code = w.DWORD()
        if not k32.GetExitCodeProcess(info.hProcess, ctypes.byref(code)):
            raise OSError(f"Couldn't tell how the setup went (Windows error {ctypes.get_last_error()}).")
        return code.value
    finally:
        k32.CloseHandle(info.hProcess)


def _gdi():
    import ctypes
    from ctypes import wintypes as w

    class DOCINFOW(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_int), ("lpszDocName", w.LPCWSTR), ("lpszOutput", w.LPCWSTR),
                    ("lpszDatatype", w.LPCWSTR), ("fwType", w.DWORD)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG), ("biPlanes", w.WORD),
                    ("biBitCount", w.WORD), ("biCompression", w.DWORD), ("biSizeImage", w.DWORD),
                    ("biXPelsPerMeter", w.LONG), ("biYPelsPerMeter", w.LONG), ("biClrUsed", w.DWORD),
                    ("biClrImportant", w.DWORD)]

    gdi = ctypes.WinDLL("gdi32", use_last_error=True)
    hdc = ctypes.c_void_p
    sig = {
        "CreateDCW": ([w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p], hdc),
        "DeleteDC": ([hdc], w.BOOL),
        "StartDocW": ([hdc, ctypes.POINTER(DOCINFOW)], ctypes.c_int),
        "EndDoc": ([hdc], ctypes.c_int),
        "AbortDoc": ([hdc], ctypes.c_int),
        "StartPage": ([hdc], ctypes.c_int),
        "EndPage": ([hdc], ctypes.c_int),
        "GetDeviceCaps": ([hdc, ctypes.c_int], ctypes.c_int),
        "SetStretchBltMode": ([hdc, ctypes.c_int], ctypes.c_int),
        "SetBrushOrgEx": ([hdc, ctypes.c_int, ctypes.c_int, ctypes.c_void_p], w.BOOL),
        "StretchDIBits": ([hdc, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(BITMAPINFOHEADER), w.UINT,
                           w.DWORD], ctypes.c_int),
    }
    for name, (args, res) in sig.items():
        fn = getattr(gdi, name)
        fn.argtypes, fn.restype = args, res
    return ctypes, gdi, DOCINFOW, BITMAPINFOHEADER


HORZRES, VERTRES, LOGPIXELSX, LOGPIXELSY = 8, 10, 88, 90
HALFTONE, SRCCOPY = 4, 0x00CC0020


def fit(page_w_pt: float, page_h_pt: float, dpi_x: int, dpi_y: int, area_w: int, area_h: int) -> tuple[int, int]:
    """A page's printed size in printer dots: actual size, or shrunk (keeping its shape) to fit the printable area."""
    w, h = page_w_pt / 72 * dpi_x, page_h_pt / 72 * dpi_y
    k = min(1.0, area_w / w if w else 1.0, area_h / h if h else 1.0)
    return max(1, round(w * k)), max(1, round(h * k))


def print_pdf(path: str | os.PathLike, printer: str, output: str | None = None) -> int:
    """Print every page of a PDF on `printer` as "TimeBooks receipt"; the number of pages. `output` prints to that
    file instead (only for checking this code with a print-to-file printer). Raises PrintError."""
    if not available():
        raise PrintError("Printing receipts needs Windows.")
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise PrintError("Printing receipts needs the pypdfium2 package.") from exc
    try:
        pdf = pdfium.PdfDocument(str(path))
    except Exception as exc:  # noqa: BLE001 - a damaged or half-written PDF
        raise PrintError(f"{Path(path).name} isn't a PDF that can be printed.") from exc
    ctypes, gdi, DOCINFOW, BITMAPINFOHEADER = _gdi()
    dc = gdi.CreateDCW(None, printer, None, None)
    if not dc:
        pdf.close()
        raise PrintError(f"Can't reach the printer \"{printer}\". Is it on and connected?")
    started = False
    try:
        doc = DOCINFOW(ctypes.sizeof(DOCINFOW), DOC_NAME, output, None, 0)
        job = gdi.StartDocW(dc, ctypes.byref(doc))   # the print job's number
        if job <= 0:
            raise PrintError(f"The printer \"{printer}\" wouldn't start printing "
                             f"(Windows error {ctypes.get_last_error()}).")
        started = True
        dpi_x, dpi_y = gdi.GetDeviceCaps(dc, LOGPIXELSX), gdi.GetDeviceCaps(dc, LOGPIXELSY)
        area_w, area_h = gdi.GetDeviceCaps(dc, HORZRES), gdi.GetDeviceCaps(dc, VERTRES)
        if min(dpi_x, dpi_y, area_w, area_h) <= 0:
            raise PrintError(f"The printer \"{printer}\" didn't say its page size.")
        gdi.SetStretchBltMode(dc, HALFTONE)
        gdi.SetBrushOrgEx(dc, 0, 0, None)
        for page in pdf:
            pw, ph = page.get_size()
            dst_w, dst_h = fit(pw, ph, dpi_x, dpi_y, area_w, area_h)
            img = page.render(scale=min(max(dpi_x, dpi_y), MAX_DPI) / 72).to_pil().convert("RGB")
            if img.width % 4:   # each row of a 24-bit bitmap is a whole number of 4-byte words
                from PIL import Image
                padded = Image.new("RGB", (img.width + 4 - img.width % 4, img.height), "white")
                padded.paste(img, (0, 0))
                src_w, img = img.width, padded
            else:
                src_w = img.width
            bits = img.tobytes("raw", "BGR")
            head = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), img.width, -img.height, 1, 24, 0, 0, 0, 0, 0, 0)
            if gdi.StartPage(dc) <= 0:
                raise PrintError(f"The printer \"{printer}\" wouldn't start a page.")
            if gdi.StretchDIBits(dc, 0, 0, dst_w, dst_h, 0, 0, src_w, img.height, bits, ctypes.byref(head),
                                 0, SRCCOPY) <= 0:
                raise PrintError(f"Couldn't draw the receipt for \"{printer}\".")
            if gdi.EndPage(dc) <= 0:
                raise PrintError(f"The printer \"{printer}\" wouldn't finish a page.")
        pages = len(pdf)
        if gdi.EndDoc(dc) <= 0:
            raise PrintError(f"The printer \"{printer}\" wouldn't finish printing.")
        started = False
        log.info('Receipt "%s" sent to "%s" (print job %s, %s page%s)', Path(path).name, printer, job, pages,
                 "s" if pages != 1 else "")
        return pages
    finally:
        if started:
            gdi.AbortDoc(dc)
        if not gdi.DeleteDC(dc):
            log.warning("Could not release the printer \"%s\"", printer)
        pdf.close()
