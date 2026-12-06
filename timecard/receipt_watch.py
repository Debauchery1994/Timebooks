"""Receipt pop-up (1.7): notice when a customer receipt is printed, so the Sales tab can ask "Save this sale?".

TimeBooks watches one printer (the receipt printer, picked on the Sales tab; a per-PC setting, as printer names
belong to the PC). Windows tells us about each job added to it, by job number and document name
(FindFirstPrinterChangeNotification with job fields), so a job counts even when it has printed and left the queue
before we look. If Windows won't send those notices, or they stop working, we look at the queue every second
instead. Only the job number and document name are read, never what's printed, and nothing is installed: it's
Windows' own print spooler, reached with ctypes.

  * jobs already in the queue when watching starts don't count, and each job counts once
  * only the chosen printer is watched, so checks on another printer never bring up the pop-up
  * a queue that can't be read changes nothing (no job is counted twice or made up because of it)

The watcher runs on its own thread and only calls `on_job(PrintJob)` / `on_error(str)`; the UI hands those over to
Tk itself (see App.start_receipt_watch).
"""
from __future__ import annotations

import logging
import sys
import threading
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger(__name__)

POLL_SECONDS = 1.0
REMEMBER = 500   # job numbers remembered as already offered (notice mode); the spooler reuses them eventually


@dataclass(frozen=True)
class PrintJob:
    printer: str
    job_id: int
    document: str = ""       # the name the printing program gave it (Edge: usually the page's title)


class JobTracker:
    """Which jobs are new. `start(queue)` learns what's already queued; after that, either feed it each look at the
    whole queue (`new_in_queue`, polling) or the jobs Windows names in a notice (`new_in_notice`)."""

    def __init__(self) -> None:
        # insertion-ordered, trimmed to REMEMBER; None = not known yet (the queue couldn't be read at the start)
        self.seen: dict[int, None] | None = {}

    def start(self, queue: list[tuple[int, str]] | None) -> None:
        self.seen = None if queue is None else dict.fromkeys(j for j, _d in queue)

    def new_in_queue(self, queue: list[tuple[int, str]] | None) -> list[tuple[int, str]]:
        """Polling: what's queued now and hasn't been offered. Only what's still queued is remembered (job numbers
        are reused once a job is gone). A queue that couldn't be read (None) changes nothing, and the first one read
        after a start that couldn't read it is only learned: those jobs may be from before watching started.
        Switching from notices to polling keeps what the notices offered, so nothing is offered twice and a job
        added in between still counts."""
        if queue is None:
            return []
        if self.seen is None:
            self.seen = dict.fromkeys(j for j, _d in queue)
            return []
        fresh = [(j, d) for j, d in sorted(queue) if j not in self.seen]
        self.seen = dict.fromkeys(j for j, _d in queue)
        return fresh

    def new_in_notice(self, jobs: list[tuple[int, str]]) -> list[tuple[int, str]]:
        """Notices: the jobs named that haven't been offered yet (a notice can repeat a job, e.g. when its name is
        set after it was added, or on a full refresh)."""
        if self.seen is None:   # notices only name jobs added since watching started
            self.seen = {}
        fresh = []
        for j, d in jobs:
            if j not in self.seen:
                fresh.append((j, d))
                self.seen[j] = None
        while len(self.seen) > REMEMBER:
            del self.seen[next(iter(self.seen))]
        return fresh


# --------------------------------------------------------------------------- Windows print spooler (ctypes)
PRINTER_CHANGE_ADD_JOB = 0x00000100
JOB_NOTIFY_TYPE = 1
JOB_NOTIFY_FIELD_DOCUMENT = 0x0D
PRINTER_NOTIFY_OPTIONS_REFRESH = 0x01
PRINTER_NOTIFY_INFO_DISCARDED = 0x01
WAIT_OBJECT_0, WAIT_TIMEOUT = 0, 0x102


def _api():
    import ctypes
    from ctypes import wintypes as w

    class JOB_INFO_1W(ctypes.Structure):
        _fields_ = [("JobId", w.DWORD), ("pPrinterName", w.LPWSTR), ("pMachineName", w.LPWSTR),
                    ("pUserName", w.LPWSTR), ("pDocument", w.LPWSTR), ("pDatatype", w.LPWSTR), ("pStatus", w.LPWSTR),
                    ("Status", w.DWORD), ("Priority", w.DWORD), ("Position", w.DWORD), ("TotalPages", w.DWORD),
                    ("PagesPrinted", w.DWORD), ("Submitted", w.WORD * 8)]

    class PRINTER_INFO_4W(ctypes.Structure):
        _fields_ = [("pPrinterName", w.LPWSTR), ("pServerName", w.LPWSTR), ("Attributes", w.DWORD)]

    class PRINTER_INFO_5W(ctypes.Structure):
        _fields_ = [("pPrinterName", w.LPWSTR), ("pPortName", w.LPWSTR), ("Attributes", w.DWORD),
                    ("DeviceNotSelectedTimeout", w.DWORD), ("TransmissionRetryTimeout", w.DWORD)]

    class NOTIFY_OPTIONS_TYPE(ctypes.Structure):
        _fields_ = [("Type", w.WORD), ("Reserved0", w.WORD), ("Reserved1", w.DWORD), ("Reserved2", w.DWORD),
                    ("Count", w.DWORD), ("pFields", ctypes.POINTER(w.WORD))]

    class NOTIFY_OPTIONS(ctypes.Structure):
        _fields_ = [("Version", w.DWORD), ("Flags", w.DWORD), ("Count", w.DWORD),
                    ("pTypes", ctypes.POINTER(NOTIFY_OPTIONS_TYPE))]

    class NOTIFY_BUF(ctypes.Structure):
        _fields_ = [("cbBuf", w.DWORD), ("pBuf", ctypes.c_void_p)]

    class NOTIFY_DATA(ctypes.Union):
        _fields_ = [("adwData", w.DWORD * 2), ("Data", NOTIFY_BUF)]

    class NOTIFY_INFO_DATA(ctypes.Structure):
        _fields_ = [("Type", w.WORD), ("Field", w.WORD), ("Reserved", w.DWORD), ("Id", w.DWORD),
                    ("NotifyData", NOTIFY_DATA)]

    class NOTIFY_INFO(ctypes.Structure):
        _fields_ = [("Version", w.DWORD), ("Flags", w.DWORD), ("Count", w.DWORD), ("aData", NOTIFY_INFO_DATA * 1)]

    ws = ctypes.WinDLL("winspool.drv", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    sig = {
        "OpenPrinterW": ([w.LPWSTR, ctypes.POINTER(w.HANDLE), ctypes.c_void_p], w.BOOL),
        "ClosePrinter": ([w.HANDLE], w.BOOL),
        "EnumJobsW": ([w.HANDLE, w.DWORD, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD),
                       ctypes.POINTER(w.DWORD)], w.BOOL),
        "EnumPrintersW": ([w.DWORD, w.LPWSTR, w.DWORD, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD),
                           ctypes.POINTER(w.DWORD)], w.BOOL),
        "FindFirstPrinterChangeNotification": ([w.HANDLE, w.DWORD, w.DWORD, ctypes.c_void_p], ctypes.c_void_p),
        "FindNextPrinterChangeNotification": ([ctypes.c_void_p, ctypes.POINTER(w.DWORD), ctypes.c_void_p,
                                               ctypes.POINTER(ctypes.c_void_p)], w.BOOL),
        "FindClosePrinterChangeNotification": ([ctypes.c_void_p], w.BOOL),
        "FreePrinterNotifyInfo": ([ctypes.c_void_p], w.BOOL),
    }
    for name, (args, res) in sig.items():
        fn = getattr(ws, name)
        fn.argtypes, fn.restype = args, res
    k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, w.DWORD]
    k32.WaitForSingleObject.restype = w.DWORD
    types = dict(JOB_INFO_1W=JOB_INFO_1W, PRINTER_INFO_4W=PRINTER_INFO_4W, PRINTER_INFO_5W=PRINTER_INFO_5W,
                 NOTIFY_OPTIONS_TYPE=NOTIFY_OPTIONS_TYPE,
                 NOTIFY_OPTIONS=NOTIFY_OPTIONS, NOTIFY_INFO_DATA=NOTIFY_INFO_DATA, NOTIFY_INFO=NOTIFY_INFO)
    return ctypes, w, ws, k32, types


INVALID_HANDLE = 2 ** (8 * 8) - 1 if sys.maxsize > 2 ** 32 else 2 ** 32 - 1


def available() -> bool:
    return sys.platform == "win32"


def _enum(ctypes, w, fn, struct, *args) -> list | None:
    """Call a two-step Enum* function (ask the size, then fill); None when it fails."""
    need, count = w.DWORD(), w.DWORD()
    fn(*args, None, 0, ctypes.byref(need), ctypes.byref(count))
    if not need.value:
        return [] if ctypes.get_last_error() in (0, 122) or not count.value else None   # 122: buffer too small
    buf = ctypes.create_string_buffer(need.value)
    if not fn(*args, buf, need, ctypes.byref(need), ctypes.byref(count)):
        return None
    arr = ctypes.cast(buf, ctypes.POINTER(struct))
    return [arr[i] for i in range(count.value)]


def printers() -> list[str]:
    """The printers this PC can print to (its own and shared ones it's connected to), by name."""
    if not available():
        return []
    try:
        ctypes, w, ws, _k32, t = _api()
        found = _enum(ctypes, w, ws.EnumPrintersW, t["PRINTER_INFO_4W"], 0x2 | 0x4, None, 4)   # LOCAL | CONNECTIONS
        return sorted({p.pPrinterName for p in found or [] if p.pPrinterName}, key=str.lower)
    except Exception:  # noqa: BLE001 - no printers is the answer when Windows can't say
        log.exception("Could not list printers")
        return []


def printer_port(name: str) -> str | None:
    """The port a printer on this PC prints to (for a print-to-file printer, the file's path); "" when there's no
    such printer, None when Windows can't say."""
    if not available():
        return None
    try:
        ctypes, w, ws, _k32, t = _api()
        found = _enum(ctypes, w, ws.EnumPrintersW, t["PRINTER_INFO_5W"], 0x2, None, 5)   # LOCAL
    except Exception:  # noqa: BLE001 - unknown, not "missing"
        log.exception("Could not list printers")
        return None
    if found is None:
        return None
    return next((p.pPortName or "" for p in found if (p.pPrinterName or "").lower() == name.lower()), "")


class _Printer:
    """One open printer: its queue, and job notices from it."""

    def __init__(self, name: str):
        self.ctypes, self.w, self.ws, self.k32, self.t = _api()
        self.h = self.w.HANDLE()
        if not self.ws.OpenPrinterW(name, self.ctypes.byref(self.h), None):
            raise OSError(f"Can't open the printer \"{name}\" (Windows error {self.ctypes.get_last_error()}).")
        self.change = None
        # kept alive while notices are on: Windows reads them on every refresh
        self._fields = (self.w.WORD * 1)(JOB_NOTIFY_FIELD_DOCUMENT)
        self._type = self.t["NOTIFY_OPTIONS_TYPE"](JOB_NOTIFY_TYPE, 0, 0, 0, 1, self._fields)
        self._opts = self.t["NOTIFY_OPTIONS"](2, 0, 1, self.ctypes.pointer(self._type))

    def queue(self) -> list[tuple[int, str]] | None:
        """(job number, document name) for each job queued now; None when the queue can't be read."""
        jobs = _enum(self.ctypes, self.w, self.ws.EnumJobsW, self.t["JOB_INFO_1W"], self.h, 0, 999, 1)
        return None if jobs is None else [(j.JobId, j.pDocument or "") for j in jobs]

    def start_notices(self) -> bool:
        ch = self.ws.FindFirstPrinterChangeNotification(self.h, PRINTER_CHANGE_ADD_JOB, 0,
                                                        self.ctypes.byref(self._opts))
        if not ch or ch == INVALID_HANDLE:
            return False
        self.change = ch
        return True

    def _check(self, ok, what: str) -> None:
        """Clean-up calls can't do anything useful when they fail; say so in the log."""
        if not ok:
            log.warning("Receipt pop-up: %s failed (Windows error %s)", what, self.ctypes.get_last_error())

    def stop_notices(self) -> None:
        if self.change is not None:
            self._check(self.ws.FindClosePrinterChangeNotification(self.change), "closing job notices")
            self.change = None

    def wait_notice(self, seconds: float) -> list[tuple[int, str]] | None:
        """Wait for a notice: the jobs it names ([] for none, or a timeout). None = notices stopped working."""
        r = self.k32.WaitForSingleObject(self.change, int(seconds * 1000))
        if r == WAIT_TIMEOUT:
            return []
        if r != WAIT_OBJECT_0:
            return None
        jobs, discarded = self._next(refresh=False)
        if discarded:   # more happened than one notice could hold: ask for all of it
            jobs, _d = self._next(refresh=True)
        return jobs

    def _next(self, refresh: bool) -> tuple[list[tuple[int, str]] | None, bool]:
        ctypes = self.ctypes
        what, info = self.w.DWORD(), ctypes.c_void_p()
        opts = None
        if refresh:
            opts = self.t["NOTIFY_OPTIONS"](2, PRINTER_NOTIFY_OPTIONS_REFRESH, 1, ctypes.pointer(self._type))
        if not self.ws.FindNextPrinterChangeNotification(self.change, ctypes.byref(what),
                                                         ctypes.byref(opts) if opts else None, ctypes.byref(info)):
            return None, False
        if not info.value:
            return [], False
        try:
            head = ctypes.cast(info, ctypes.POINTER(self.t["NOTIFY_INFO"])).contents
            data = ctypes.cast(ctypes.addressof(head.aData), ctypes.POINTER(self.t["NOTIFY_INFO_DATA"]))
            jobs: dict[int, str] = {}
            for i in range(head.Count):
                d = data[i]
                if d.Type == JOB_NOTIFY_TYPE:
                    p = d.NotifyData.Data.pBuf if d.Field == JOB_NOTIFY_FIELD_DOCUMENT else None
                    jobs[d.Id] = ctypes.wstring_at(p) if p else jobs.get(d.Id, "")
            return sorted(jobs.items()), bool(head.Flags & PRINTER_NOTIFY_INFO_DISCARDED)
        finally:
            self._check(self.ws.FreePrinterNotifyInfo(info), "freeing a job notice")

    def close(self) -> None:
        self.stop_notices()
        if self.h:
            self._check(self.ws.ClosePrinter(self.h), "closing the printer")
            self.h = self.w.HANDLE()


class PrinterWatch:
    """Watches one printer on a background thread; calls on_job(PrintJob) for each job added after start(), and
    on_error(str) if watching can't start or stops by itself. Nothing is reported after stop()."""

    def __init__(self, printer: str, on_job: Callable[[PrintJob], None],
                 on_error: Callable[[str], None] | None = None):
        self.printer = printer
        self.on_job, self.on_error = on_job, on_error
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="receipt-watch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def _report(self, jobs: list[tuple[int, str]]) -> None:
        for job_id, doc in jobs:
            if self._stop.is_set():   # stopped (e.g. another printer picked) while waiting
                return
            self.on_job(PrintJob(self.printer, job_id, doc))

    def _fail(self, msg: str) -> None:
        log.warning("Receipt pop-up: %s", msg)
        if self.on_error and not self._stop.is_set():
            self.on_error(msg)

    def _run(self) -> None:
        try:
            p = _Printer(self.printer)
        except Exception as exc:  # noqa: BLE001 - tell the UI, don't die quietly on a thread nobody sees
            self._fail(str(exc))
            return
        try:
            tracker = JobTracker()
            tracker.start(p.queue())
            notices = p.start_notices()
            if not notices:
                log.info("Receipt pop-up: no job notices from Windows; checking the queue every second")
            while not self._stop.is_set():
                if notices:
                    named = p.wait_notice(POLL_SECONDS)
                    if named is None:   # the spooler restarted or the printer went away: fall back, don't spin
                        log.warning("Receipt pop-up: job notices stopped; checking the queue every second")
                        p.stop_notices()
                        notices = False
                        continue   # the next look compares the queue with what the notices already offered
                    fresh = tracker.new_in_notice(named)
                else:
                    self._stop.wait(POLL_SECONDS)
                    fresh = tracker.new_in_queue(p.queue())
                self._report(fresh)
        except Exception:  # noqa: BLE001
            log.exception("Receipt pop-up: watching stopped")
            self._fail("watching the printer stopped (see the log).")
        finally:
            p.close()
