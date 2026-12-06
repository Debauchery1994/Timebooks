"""The TimeBooks printer (1.8): staff print a receipt to it, TimeBooks reads it and prints it on the real one.

A print job only tells TimeBooks its number and name, never what's on the page, so to fill "Save this sale?" by
itself TimeBooks has to *be* the printer the receipt goes to. "Receipts (TimeBooks)" is Windows' own Microsoft Print
to PDF driver on a port that is a fixed file (the inbox's incoming.pdf), so it saves without asking where.
receipt_inbox.py picks the file up; `print_pdf` sends it on to the receipt printer.

  * setting it up adds a printer and a port to Windows, which needs an administrator's OK (UAC). It's offered once
    per PC, and only ever done when the owner says yes; nothing else in TimeBooks changes Windows
  * set up again when the inbox has moved (a portable drive with a new letter): the old printer and its port are
    removed first, so there's only ever one
  * receipts sent on to the receipt printer are printed as "TimeBooks receipt", so the receipt pop-up's own printer
    watch can tell them from receipts printed straight to it
  * pages are printed as pictures at up to 300 dpi, shrunk to fit the printable area when they're bigger, never
    enlarged
"""
from __future__ import annotations

import base64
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
SETUP_SECONDS = 180   # how long to wait for the setup script once Windows has started it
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


_PS_QUOTES = "'‘’‚‛"   # PowerShell ends a '...' string at a curly quote too


def _ps(text: str | Path) -> str:
    """Text as a PowerShell '...' string: every kind of single quote doubled, so a folder named O’Neil can't end
    the string early (and nothing in a path can run as the administrator)."""
    return "'" + "".join(c * 2 if c in _PS_QUOTES else c for c in str(text)) + "'"


def setup_script(incoming: Path, result: Path) -> str:
    """PowerShell that (re)creates the TimeBooks printer saving to `incoming`, and writes "OK" or what went wrong to
    `result` (the script runs as the administrator, maybe another account, so it can't simply print to us)."""
    return f"""$ErrorActionPreference = 'Stop'
$name = {_ps(PRINTER_NAME)}; $driver = {_ps(PDF_DRIVER)}
$port = {_ps(incoming)}; $result = {_ps(result)}
try {{
    if (-not (Get-PrinterDriver -Name $driver -ErrorAction SilentlyContinue)) {{
        throw "This PC doesn't have Microsoft Print to PDF. Turn it on in Windows Features, then try again."
    }}
    New-Item -ItemType Directory -Force -Path (Split-Path $port) | Out-Null
    $old = Get-Printer -Name $name -ErrorAction SilentlyContinue
    if ($old) {{
        Remove-Printer -Name $name
        if ($old.PortName -ne $port -and $old.PortName -like '*\\{INCOMING}') {{
            Remove-PrinterPort -Name $old.PortName -ErrorAction SilentlyContinue
        }}
    }}
    if (-not (Get-PrinterPort -Name $port -ErrorAction SilentlyContinue)) {{ Add-PrinterPort -Name $port }}
    Add-Printer -Name $name -DriverName $driver -PortName $port
    Set-Content -LiteralPath $result -Value 'OK' -Encoding UTF8
    exit 0
}} catch {{
    Set-Content -LiteralPath $result -Value $_.Exception.Message -Encoding UTF8
    exit 1
}}
"""


def run_as_admin(script: str, hwnd: int | None = None, timeout: float = SETUP_SECONDS) -> int | None:
    """Run PowerShell `script` with an administrator's OK (Windows asks). Its exit code; None when the OK was
    refused. Raises OSError when it couldn't be started or didn't finish in time. Blocks: call it off Tk's thread."""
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

    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    params = f"-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -EncodedCommand {encoded}"
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x40 | 0x100   # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC
    info.hwnd = hwnd
    info.lpVerb, info.lpFile, info.lpParameters = "runas", "powershell.exe", params
    info.nShow = 0   # SW_HIDE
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
        if gdi.StartDocW(dc, ctypes.byref(doc)) <= 0:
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
        return pages
    finally:
        if started:
            gdi.AbortDoc(dc)
        if not gdi.DeleteDC(dc):
            log.warning("Could not release the printer \"%s\"", printer)
        pdf.close()
