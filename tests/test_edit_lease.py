from threading import Event, Thread
import unittest
from src.dental_detection.edit_lease import EditLease, LeaseIdentity, LeaseConflict


class EditLeaseTests(unittest.TestCase):
    def setUp(self):
        self.time = 0.0
        self.leases = EditLease(lambda session, owner: owner == "owner", clock=lambda: self.time)
        self.a = LeaseIdentity("session-a", "owner", "tab-a")
        self.b = LeaseIdentity("session-b", "owner", "tab-b")

    def test_ul17_takeover_fences_previous_holder(self):
        first = self.leases.acquire(self.a)
        second = self.leases.takeover(self.b, confirmed=True)
        self.assertGreater(second.epoch, first.epoch)
        with self.assertRaises(LeaseConflict):
            self.leases.heartbeat(self.a, first.epoch)
        self.assertTrue(self.leases.heartbeat(self.b, second.epoch).writable)
        self.assertFalse(self.leases.release(self.b, second.epoch).writable)

    def test_ul18_expiry_requires_new_epoch(self):
        first = self.leases.acquire(self.a)
        self.time = 45.0
        with self.assertRaises(LeaseConflict):
            self.leases.heartbeat(self.a, first.epoch)
        renewed = self.leases.acquire(self.a)
        self.assertGreater(renewed.epoch, first.epoch)
        with self.assertRaises(LeaseConflict):
            with self.leases.fenced_write(self.a, first.epoch):
                self.fail("stale epoch accepted")

    def test_ul19_takeover_waits_for_write_guard(self):
        lease = self.leases.acquire(self.a)
        entered, completed = Event(), Event()
        errors = []
        def takeover():
            entered.set()
            try:
                self.leases.takeover(self.b, confirmed=True)
            except BaseException as exc:
                errors.append(exc)
            finally:
                completed.set()
        thread = Thread(target=takeover)
        with self.leases.fenced_write(self.a, lease.epoch):
            thread.start()
            self.assertTrue(entered.wait(2))
            self.assertFalse(completed.is_set())
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertTrue(self.leases.state(self.b).writable)
