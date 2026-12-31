"""Worker refresh scheduling around preset write batches (no amp needed)."""

import unittest
from types import SimpleNamespace
from unittest import mock

from thr2.client import THRError
from thr2.patch import Patch

try:
    from thr2.gui import worker as worker_mod
    from thr2.gui.worker import (AmpWorker, EVENT_QUIET_SECONDS, RECALL_SETTLE_SECONDS,
                                 REFRESH_DUMP_TIMEOUT, WRITE_SETTLE_SECONDS)
except ImportError:
    worker_mod = None

PRESET = {
    "data": {
        "tone": {
            "THRGroupAmp": {
                "@asset": "THR10C_DC30",
                "Drive": 0.55, "Master": 0.4, "Bass": 0.6, "Mid": 0.5, "Treble": 0.7,
            },
        },
    },
}


class FakeTHR:
    def __init__(self):
        self.calls = []
        self.events = []

    def batch(self, steps, window=6, progress=None):
        self.calls.append(("batch", list(steps)))
        if progress:
            progress(len(steps), len(steps))
        return []

    def set_unit_type(self, unit, symbol):
        self.calls.append(("type", unit, symbol))
        return True

    def recall(self, index):
        self.calls.append(("recall", index))
        return True

    def poll_events(self, timeout=0.05):
        events, self.events = self.events, []
        return events


def event(opcode, unit=None, param=None, value=None):
    return SimpleNamespace(opcode=opcode, unit=unit, param=param, value=value)


@unittest.skipIf(worker_mod is None, "PyGObject not installed")
class RefreshSchedulingTest(unittest.TestCase):
    def setUp(self):
        self.on_event = mock.Mock()
        self.worker = AmpWorker(lambda *args: None, self.on_event, lambda *args: None, lambda *args: None)
        self.worker.thr = FakeTHR()
        self.worker.last_patch = Patch(meta={}, units={})

    def test_preset_load_waits_for_settle_before_refresh(self):
        started = 100.0
        with mock.patch.object(worker_mod, "GLib"), \
             mock.patch.object(worker_mod.time, "monotonic", return_value=started):
            self.worker._cmd_load_preset(PRESET, "Test", False, None)
        self.assertEqual(len(self.worker.thr.calls), 1)
        self.assertEqual(self.worker.thr.calls[0][0], "batch")
        self.assertTrue(self.worker._refresh_requested)
        self.assertEqual(self.worker._refresh_not_before, started + WRITE_SETTLE_SECONDS)

        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=started + WRITE_SETTLE_SECONDS - 0.01):
            self.worker._maybe_refresh()
        refresh.assert_not_called()
        self.assertTrue(self.worker._refresh_requested)

        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=started + WRITE_SETTLE_SECONDS):
            self.worker._maybe_refresh()
        refresh.assert_called_once_with()
        self.assertFalse(self.worker._refresh_requested)
        self.assertEqual(self.worker._refresh_not_before, 0.0)

    def test_plain_refresh_does_not_wait(self):
        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=50.0):
            self.worker._cmd_refresh()
            self.assertTrue(self.worker._refresh_requested)
            self.assertEqual(self.worker._refresh_not_before, 0.0)
            self.worker._maybe_refresh()
        refresh.assert_called_once_with()

    def test_user_refresh_overrides_pending_quiet_deadline(self):
        self.worker._schedule_refresh(EVENT_QUIET_SECONDS, event_driven=True)
        now = self.worker._refresh_not_before - 0.1
        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=now):
            self.worker._cmd_refresh()
            self.assertFalse(self.worker._refresh_event_driven)
            self.assertEqual(self.worker._refresh_not_before, 0.0)
            self.worker._maybe_refresh()
        refresh.assert_called_once_with()

    def test_unit_type_write_also_waits_for_settle(self):
        started = 200.0
        with mock.patch.object(worker_mod, "GLib"), \
             mock.patch.object(worker_mod.time, "monotonic", return_value=started):
            self.worker._cmd_unit_type("Amp", "THR10C_DC30", False)
        self.assertEqual(self.worker.thr.calls, [("type", "Amp", "THR10C_DC30")])
        self.assertEqual(self.worker._refresh_not_before, started + WRITE_SETTLE_SECONDS)


@unittest.skipIf(worker_mod is None, "PyGObject not installed")
class EventPumpTest(unittest.TestCase):
    def setUp(self):
        self.on_event = mock.Mock()
        self.worker = AmpWorker(lambda *args: None, self.on_event, lambda *args: None, lambda *args: None)
        self.worker.thr = FakeTHR()
        self.worker.last_patch = Patch(meta={}, units={})

    def test_type_change_event_delays_refresh(self):
        change = event(0x03, "FX2", "type", "Phaser")
        self.worker.thr.events = [change]
        started = 100.0
        with mock.patch.object(worker_mod, "GLib") as glib, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=started):
            self.worker._pump_events()
        glib.idle_add.assert_called_once_with(self.on_event, change)
        self.assertTrue(self.worker._refresh_requested)
        self.assertTrue(self.worker._refresh_event_driven)
        self.assertEqual(self.worker._refresh_not_before, started + EVENT_QUIET_SECONDS)

        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=started + EVENT_QUIET_SECONDS - 0.01):
            self.worker._maybe_refresh()
        refresh.assert_not_called()

        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=started + EVENT_QUIET_SECONDS):
            self.worker._maybe_refresh()
        refresh.assert_called_once_with()

    def test_consecutive_type_events_extend_deadline_to_last_event(self):
        events = [event(0x03, "FX2", "type", "Phaser"),
                  event(0x03, "FX2", "type", "BiasTremolo"),
                  event(0x03, "FX2", "type", "Phaser")]
        times = [100.0, 100.2, 100.4]
        for timestamp, item in zip(times, events):
            self.worker.thr.events = [item]
            with mock.patch.object(worker_mod, "GLib"), \
                 mock.patch.object(worker_mod.time, "monotonic", return_value=timestamp):
                self.worker._pump_events()
        self.assertEqual(self.worker._refresh_not_before, times[-1] + EVENT_QUIET_SECONDS)

        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=times[-1] + EVENT_QUIET_SECONDS - 0.1):
            self.worker._maybe_refresh()
        refresh.assert_not_called()

        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=times[-1] + EVENT_QUIET_SECONDS):
            self.worker._maybe_refresh()
        refresh.assert_called_once_with()

    def test_parameter_event_is_delivered_immediately_and_extends_quiet_window(self):
        self.worker.thr.events = [event(0x03, "FX2", "type", "Phaser")]
        with mock.patch.object(worker_mod, "GLib"), \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.0):
            self.worker._pump_events()

        knob = event(0x04, "Amp", "Drive", 0.6)
        self.worker.thr.events = [knob]
        with mock.patch.object(worker_mod, "GLib") as glib, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.1):
            self.worker._pump_events()
        glib.idle_add.assert_called_once_with(self.on_event, knob)
        self.assertEqual(self.worker._refresh_not_before, 100.1 + EVENT_QUIET_SECONDS)

        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.2):
            self.worker._maybe_refresh()
        refresh.assert_not_called()
        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.1 + EVENT_QUIET_SECONDS - 0.01):
            self.worker._maybe_refresh()
        refresh.assert_not_called()
        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.1 + EVENT_QUIET_SECONDS):
            self.worker._maybe_refresh()
        refresh.assert_called_once_with()

    def test_other_device_event_extends_pending_quiet_window(self):
        self.worker.thr.events = [event(0x03, "FX2", "type", "Phaser")]
        with mock.patch.object(worker_mod, "GLib"), \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.0):
            self.worker._pump_events()
        self.worker.thr.events = [event(0x06)]
        with mock.patch.object(worker_mod, "GLib"), \
             mock.patch.object(worker_mod.time, "monotonic", return_value=101.0):
            self.worker._pump_events()
        self.assertEqual(self.worker._refresh_not_before, 101.0 + EVENT_QUIET_SECONDS)

        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=101.6):
            self.worker._maybe_refresh()
        refresh.assert_not_called()
        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=101.0 + EVENT_QUIET_SECONDS):
            self.worker._maybe_refresh()
        refresh.assert_called_once_with()

    def test_parameter_event_alone_does_not_request_refresh(self):
        knob = event(0x04, "Amp", "Drive", 0.6)
        self.worker.thr.events = [knob]
        with mock.patch.object(worker_mod, "GLib") as glib, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.0):
            self.worker._pump_events()
        glib.idle_add.assert_called_once_with(self.on_event, knob)
        self.assertFalse(self.worker._refresh_requested)
        self.assertEqual(self.worker._refresh_not_before, 0.0)

    def test_recalled_event_uses_short_settle_not_quiet_window(self):
        recalled = event(0x02, "user_setting", "recalled", 1)
        self.worker.thr.events = [recalled]
        with mock.patch.object(worker_mod, "GLib"), \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.0):
            self.worker._pump_events()
        self.assertTrue(self.worker._refresh_requested)
        self.assertFalse(self.worker._refresh_event_driven)
        self.assertEqual(self.worker._refresh_not_before, 100.0 + RECALL_SETTLE_SECONDS)
        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.0 + RECALL_SETTLE_SECONDS - 0.01):
            self.worker._maybe_refresh()
        refresh.assert_not_called()
        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.0 + RECALL_SETTLE_SECONDS):
            self.worker._maybe_refresh()
        refresh.assert_called_once_with()


@unittest.skipIf(worker_mod is None, "PyGObject not installed")
class PriorityRefreshTest(unittest.TestCase):
    def setUp(self):
        self.on_event = mock.Mock()
        self.worker = AmpWorker(lambda *args: None, self.on_event, lambda *args: None, lambda *args: None)
        self.worker.thr = FakeTHR()
        self.worker.last_patch = Patch(meta={}, units={})

    def pump(self, timestamp, *items):
        self.worker.thr.events = list(items)
        with mock.patch.object(worker_mod, "GLib"), \
             mock.patch.object(worker_mod.time, "monotonic", return_value=timestamp):
            self.worker._pump_events()

    def test_recall_after_knob_events_clears_old_quiet_deadline(self):
        self.pump(100.0, event(0x03, "Amp", "type", "THR30_Blondie"))
        self.pump(100.2, event(0x04, "Amp", "Drive", 0.6))
        self.assertTrue(self.worker._refresh_event_driven)
        self.assertEqual(self.worker._refresh_not_before, 101.7)

        with mock.patch.object(worker_mod, "GLib"), \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.3):
            self.worker._cmd_recall(1)
        self.assertEqual(self.worker.thr.calls, [("recall", 1)])
        self.assertTrue(self.worker._refresh_requested)
        self.assertFalse(self.worker._refresh_event_driven)
        self.assertEqual(self.worker._refresh_not_before, 100.3 + RECALL_SETTLE_SECONDS)

        # Events emitted by the recall itself must not push the user refresh back to 1.5 s.
        self.pump(100.31, event(0x04, "global", "GuitProcInputGain", 1.0))
        self.assertEqual(self.worker._refresh_not_before, 100.3 + RECALL_SETTLE_SECONDS)

        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.35):
            self.worker._maybe_refresh()
        refresh.assert_not_called()
        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.3 + RECALL_SETTLE_SECONDS):
            self.worker._maybe_refresh()
        refresh.assert_called_once_with()

    def test_physical_recall_event_after_knobs_uses_short_settle(self):
        self.pump(100.0, event(0x03, "Amp", "type", "THR10C_Mini"))
        self.pump(100.5, event(0x04, "Amp", "Master", 0.5))
        self.assertEqual(self.worker._refresh_not_before, 102.0)

        self.pump(101.0, event(0x02, "user_setting", "recalled", 2))
        self.assertFalse(self.worker._refresh_event_driven)
        self.assertEqual(self.worker._refresh_not_before, 101.0 + RECALL_SETTLE_SECONDS)
        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=101.0 + RECALL_SETTLE_SECONDS):
            self.worker._maybe_refresh()
        refresh.assert_called_once_with()

    def test_consecutive_recall_events_use_last_short_settle(self):
        for timestamp, index in ((100.0, 0), (100.05, 1), (100.09, 2)):
            self.pump(timestamp, event(0x02, "user_setting", "recalled", index))
        self.assertEqual(self.worker._refresh_not_before, 100.09 + RECALL_SETTLE_SECONDS)
        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.18):
            self.worker._maybe_refresh()
        refresh.assert_not_called()
        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.09 + RECALL_SETTLE_SECONDS):
            self.worker._maybe_refresh()
        refresh.assert_called_once_with()

    def test_preset_load_overrides_old_quiet_deadline_with_write_settle(self):
        self.pump(100.0, event(0x03, "FX2", "type", "Phaser"))
        self.assertEqual(self.worker._refresh_not_before, 101.5)
        with mock.patch.object(worker_mod, "GLib"), \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.2):
            self.worker._cmd_load_preset(PRESET, "Test", False, None)
        self.assertFalse(self.worker._refresh_event_driven)
        self.assertEqual(self.worker._refresh_not_before, 100.2 + WRITE_SETTLE_SECONDS)
        self.pump(100.3, event(0x04, "Amp", "Drive", 0.6))
        self.assertEqual(self.worker._refresh_not_before, 100.2 + WRITE_SETTLE_SECONDS)

        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.2 + WRITE_SETTLE_SECONDS - 0.01):
            self.worker._maybe_refresh()
        refresh.assert_not_called()
        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.2 + WRITE_SETTLE_SECONDS):
            self.worker._maybe_refresh()
        refresh.assert_called_once_with()

    def test_type_burst_after_recall_still_uses_event_quiet_window(self):
        self.pump(100.0, event(0x02, "user_setting", "recalled", 1))
        with mock.patch.object(self.worker, "_refresh"):
            with mock.patch.object(worker_mod.time, "monotonic", return_value=100.0 + RECALL_SETTLE_SECONDS):
                self.worker._maybe_refresh()

        self.pump(102.0, event(0x03, "FX2", "type", "Phaser"))
        self.assertTrue(self.worker._refresh_event_driven)
        self.assertEqual(self.worker._refresh_not_before, 102.0 + EVENT_QUIET_SECONDS)
        self.pump(102.2, event(0x04, "FX2", "Freq", 0.4))
        self.assertEqual(self.worker._refresh_not_before, 102.2 + EVENT_QUIET_SECONDS)
        with mock.patch.object(self.worker, "_refresh") as refresh, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=102.2 + EVENT_QUIET_SECONDS - 0.01):
            self.worker._maybe_refresh()
        refresh.assert_not_called()


@unittest.skipIf(worker_mod is None, "PyGObject not installed")
class RefreshRetryTest(unittest.TestCase):
    def setUp(self):
        self.on_state = mock.Mock()
        self.on_event = mock.Mock()
        self.on_status = mock.Mock()
        self.on_error = mock.Mock()
        self.worker = AmpWorker(self.on_state, self.on_event, self.on_status, self.on_error)
        self.thr = mock.MagicMock()
        self.thr.identity = {"family": 0x24, "model": 1}
        self.thr.firmware_text = "1.50.0b"
        self.worker.thr = self.thr
        self.worker.last_patch = Patch(meta={}, units={})

    def test_short_dump_timeout_defers_silently(self):
        self.thr.dump.side_effect = THRError("Timed out waiting for the amp to answer.")
        with mock.patch.object(worker_mod, "GLib") as glib, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.0):
            self.worker._refresh()
        self.thr.dump.assert_called_once_with(timeout=REFRESH_DUMP_TIMEOUT, quiet=True)
        self.assertTrue(self.worker._refresh_requested)
        self.assertTrue(self.worker._refresh_event_driven)
        self.assertEqual(self.worker._refresh_not_before, 100.0 + EVENT_QUIET_SECONDS)
        glib.idle_add.assert_not_called()
        self.on_error.assert_not_called()

    def test_refresh_retries_after_quiet_window_and_delivers_state(self):
        self.thr.dump.side_effect = [
            THRError("Timed out waiting for the amp to answer."),
            Patch(meta={}, units={}),
        ]
        self.thr.get_global.return_value = 0.0
        self.thr.system.return_value = (3, 1)
        self.thr.patch_name.return_value = "USER MEMORY 1"
        with mock.patch.object(worker_mod, "GLib") as glib, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.0):
            self.worker._schedule_refresh()
            self.worker._maybe_refresh()
        self.assertTrue(self.worker._refresh_requested)
        self.assertEqual(self.worker._refresh_not_before, 100.0 + EVENT_QUIET_SECONDS)
        glib.idle_add.assert_not_called()
        self.on_error.assert_not_called()

        with mock.patch.object(worker_mod, "GLib") as glib, \
             mock.patch.object(worker_mod.time, "monotonic", return_value=100.0 + EVENT_QUIET_SECONDS):
            self.worker._maybe_refresh()
        self.assertFalse(self.worker._refresh_requested)
        self.assertEqual(self.worker._refresh_not_before, 0.0)
        self.assertEqual(self.thr.dump.call_count, 2)
        for call in self.thr.dump.call_args_list:
            self.assertEqual(call, mock.call(timeout=REFRESH_DUMP_TIMEOUT, quiet=True))
        self.assertEqual(glib.idle_add.call_count, 1)
        self.assertIs(glib.idle_add.call_args.args[0], self.on_state)
        self.on_error.assert_not_called()

    def test_strict_refresh_still_reports_timeout(self):
        self.thr.dump.side_effect = THRError("Timed out waiting for the amp to answer.")
        with mock.patch.object(worker_mod, "GLib") as glib:
            with self.assertRaises(THRError):
                self.worker._refresh(strict=True)
        self.thr.dump.assert_called_once_with()
        glib.idle_add.assert_not_called()


if __name__ == "__main__":
    unittest.main()
