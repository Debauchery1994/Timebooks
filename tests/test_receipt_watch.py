"""1.7: the receipt pop-up's printer watcher (which print jobs count as a new receipt)."""
from __future__ import annotations

import threading
import unittest
from unittest import mock

from timecard import receipt_watch as rw


class JobTrackerTests(unittest.TestCase):
    def test_polling_jobs_already_queued_at_start_dont_count(self):
        t = rw.JobTracker()
        t.start([(4, "Old invoice")])
        self.assertEqual(t.new_in_queue([(4, "Old invoice"), (5, "Invoice")]), [(5, "Invoice")])
        self.assertEqual(t.new_in_queue([(4, "Old invoice"), (5, "Invoice")]), [])

    def test_polling_a_queue_that_cant_be_read_changes_nothing(self):
        t = rw.JobTracker()
        t.start([(1, "Waiting (printer off)")])
        self.assertEqual(t.new_in_queue(None), [])           # the read failed: not "the queue is empty"
        self.assertEqual(t.new_in_queue([(1, "Waiting (printer off)"), (2, "B")]), [(2, "B")])

    def test_polling_a_job_number_used_again_later_counts_again(self):
        t = rw.JobTracker()
        t.start([])
        t.new_in_queue([(2, "A")])
        t.new_in_queue([])                                   # printed and gone
        self.assertEqual(t.new_in_queue([(2, "C")]), [(2, "C")])

    def test_a_queue_that_cant_be_read_at_the_start_is_learned_later_not_offered(self):
        t = rw.JobTracker()
        t.start(None)
        self.assertEqual(t.new_in_queue([(1, "From before watching")]), [])
        self.assertEqual(t.new_in_queue([(1, "From before watching"), (2, "New")]), [(2, "New")])

    def test_switching_from_notices_to_polling_offers_only_what_wasnt_offered(self):
        t = rw.JobTracker()
        t.start([(1, "From before")])
        self.assertEqual(t.new_in_notice([(2, "Offered")]), [(2, "Offered")])
        # notices stop; the first look at the queue finds a job added in between
        self.assertEqual(t.new_in_queue([(1, "From before"), (2, "Offered"), (3, "In between")]),
                         [(3, "In between")])

    def test_notices_count_each_job_once(self):
        t = rw.JobTracker()
        t.start([(3, "Queued before")])
        self.assertEqual(t.new_in_notice([(3, "Queued before"), (4, "A")]), [(4, "A")])
        self.assertEqual(t.new_in_notice([(4, "A"), (5, "B")]), [(5, "B")])   # 4 repeated (e.g. a refresh)
        self.assertEqual(t.new_in_notice([]), [])

    def test_notices_remember_a_bounded_number_of_jobs(self):
        t = rw.JobTracker()
        t.start([])
        t.new_in_notice([(i, "") for i in range(rw.REMEMBER + 10)])
        self.assertEqual(len(t.seen), rw.REMEMBER)
        self.assertEqual(t.new_in_notice([(rw.REMEMBER + 9, "")]), [])   # the newest are the ones kept


class _FakePrinter:
    """Stands in for the spooler. Without notices the watcher reads the queue every POLL_SECONDS; with them it
    gets the jobs each notice names."""

    def __init__(self, queues, notices=None):
        self.queues, self.notices = list(queues), notices
        self.done = threading.Event()
        self.closed = False

    def queue(self):
        q = self.queues.pop(0) if len(self.queues) > 1 else self.queues[0]
        if len(self.queues) == 1 and self.notices is None:
            self.done.set()
        return q

    def start_notices(self):
        return self.notices is not None

    def stop_notices(self):
        self.notices = None

    def wait_notice(self, seconds):
        if not self.notices:
            self.done.set()
            return []
        return self.notices.pop(0)

    def close(self):
        self.closed = True


class PrinterWatchTests(unittest.TestCase):
    def _watch(self, fake):
        got, errors = [], []
        with mock.patch.object(rw, "_Printer", return_value=fake), mock.patch.object(rw, "POLL_SECONDS", 0.01):
            w = rw.PrinterWatch("Receipts", got.append, errors.append)
            w.start()
            self.assertTrue(fake.done.wait(5))
            w.stop()
            w._thread.join(5)
        self.assertTrue(fake.closed)   # the printer is always let go
        return got, errors

    def test_polling_reports_new_jobs(self):
        got, errors = self._watch(_FakePrinter([[(1, "Queued before")], None, [(1, "Queued before"),
                                                (2, "Invoice 5001")], [(2, "Invoice 5001")]]))
        self.assertEqual((got, errors), ([rw.PrintJob("Receipts", 2, "Invoice 5001")], []))

    def test_notices_report_each_named_job_once(self):
        got, _e = self._watch(_FakePrinter([[(1, "Queued before")]],
                                           notices=[[(2, "A"), (3, "B")], [], [(3, "B")], [(4, "C")]]))
        self.assertEqual([j.job_id for j in got], [2, 3, 4])

    def test_notices_that_stop_working_fall_back_to_polling(self):
        fake = _FakePrinter([[], [(9, "After")], [(9, "After")]], notices=[None])
        got, _e = self._watch(fake)
        self.assertEqual(got, [rw.PrintJob("Receipts", 9, "After")])

    def test_a_printer_that_cant_be_opened_is_reported_not_raised(self):
        errors = []
        with mock.patch.object(rw, "_Printer", side_effect=OSError("Can't open the printer \"Gone\".")):
            w = rw.PrinterWatch("Gone", lambda j: None, errors.append)
            w.start()
            w._thread.join(5)
        self.assertEqual(errors, ["Can't open the printer \"Gone\"."])
        self.assertFalse(w.running)

    def test_watching_that_dies_says_so(self):
        fake = _FakePrinter([[]], notices=[[(2, "A")]])
        fake.wait_notice = mock.Mock(side_effect=RuntimeError("boom"))
        errors = []
        with mock.patch.object(rw, "_Printer", return_value=fake):
            w = rw.PrinterWatch("Receipts", lambda j: None, errors.append)
            w.start()
            w._thread.join(5)
        self.assertEqual(len(errors), 1)
        self.assertTrue(fake.closed)


if __name__ == "__main__":
    unittest.main()
