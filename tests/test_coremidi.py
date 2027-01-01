import sys
import unittest
from unittest.mock import patch

from thr2.device import DeviceNotFound, open_transport

if sys.platform == "darwin":
    import rtmidi
    from thr2 import coremidi
    from thr2.coremidi import CoreMidi, select_port


class FakePort:
    """In-memory stand-in for rtmidi.MidiIn/MidiOut (no CoreMIDI ports are opened)."""

    def __init__(self, ports):
        self._ports = list(ports)
        self.opened = None
        self.ignored = None
        self.sent = []

    def get_ports(self):
        return list(self._ports)

    def ignore_types(self, **kwargs):
        self.ignored = kwargs

    def open_port(self, index):
        self.opened = index

    def is_port_open(self):
        return self.opened is not None

    def close_port(self):
        self.opened = None

    def send_message(self, data):
        self.sent.append(data)

    def get_message(self):
        return None


@unittest.skipUnless(sys.platform == "darwin", "macOS CoreMIDI")
class CoreMidiTests(unittest.TestCase):
    def test_select(self):
        name = "Yamaha THR10II Wireless"
        self.assertEqual(select_port(["Piano", name], [name]), name)
        for ports in ([], ["Piano"], ["THR10"], [name, name], [name, "THR30II"]):
            with self.assertRaises(DeviceNotFound):
                select_port(ports, ports)

    def test_virtual_sysex(self):
        # Only address the temporary virtual port, even with a real amp attached.
        import uuid
        name = "Unit test " + uuid.uuid4().hex
        receiver, sender = rtmidi.MidiIn(), rtmidi.MidiOut()
        self.addCleanup(receiver.close_port)
        self.addCleanup(sender.close_port)
        receiver.ignore_types(sysex=False)
        receiver.open_virtual_port(name)
        sender.open_virtual_port(name)
        with patch("thr2.coremidi.select_port", return_value=name):
            midi = CoreMidi()
        self.addCleanup(midi.close)
        self.assertTrue(midi.alive())
        receiver.set_callback(lambda event, _: sender.send_message(event[0]))
        frame = b"\xf0\x7d" + bytes(range(128)) * 16 + b"\xf7"
        midi.write(frame)
        self.assertEqual(midi.receive(timeout=2), frame)
        self.assertIsNone(midi.receive(timeout=0))
        sender.close_port()
        midi._next_check = 0
        with self.assertRaisesRegex(OSError, "disconnected"):
            midi.receive(timeout=0)


USB = "THR10II WIRELESS"
BLE = "LE_THRII ËìùÁâô"


@unittest.skipUnless(sys.platform == "darwin", "macOS CoreMIDI")
class SelectPortTests(unittest.TestCase):
    def test_default_auto_and_usb_prefer_usb_over_ble_and_other_ports(self):
        ports = ["Piano", BLE, USB, "LE_OTHER", "Unit test virtual"]
        for via in ("usb", "auto", None):
            with self.subTest(via=via):
                self.assertEqual(select_port(ports, list(ports), via=via), USB)
        self.assertEqual(select_port(ports, list(ports)), USB)

    def test_bluetooth_selects_le_thrii_with_any_suffix(self):
        for ble in ("LE_THRII", "LE_THRII ËìùÁâô", "LE_THRII (BLE-MIDI)", "le_thrii suffix"):
            ports = [USB, ble, "LE_OTHER", "Unit test virtual"]
            for via in ("bluetooth", "ble"):
                with self.subTest(ble=ble, via=via):
                    self.assertEqual(select_port(ports, list(ports), via=via), ble)

    def test_bluetooth_missing_does_not_fall_back_to_usb(self):
        ports = [USB, "LE_OTHER", "Unit test virtual"]
        with self.assertRaises(DeviceNotFound) as ctx:
            select_port(ports, list(ports), via="bluetooth")
        message = str(ctx.exception)
        self.assertIn("LE_THRII", message)
        self.assertIn("Bluetooth", message)

    def test_bluetooth_requires_matching_input_and_output(self):
        with self.assertRaisesRegex(DeviceNotFound, "LE_THRII"):
            select_port([USB, BLE], [USB], via="bluetooth")
        with self.assertRaisesRegex(DeviceNotFound, "LE_THRII"):
            select_port([USB], [USB, BLE], via="bluetooth")

    def test_bluetooth_rejects_ambiguous_candidates(self):
        ports = [USB, "LE_THRII A", "LE_THRII B"]
        with self.assertRaisesRegex(DeviceNotFound, "Multiple LE_THRII"):
            select_port(ports, list(ports), via="bluetooth")
        with self.assertRaisesRegex(DeviceNotFound, "Multiple LE_THRII"):
            select_port([BLE], [BLE, BLE], via="bluetooth")

    def test_unknown_transport_is_rejected(self):
        with self.assertRaises(ValueError):
            select_port([USB], [USB], via="serial")


@unittest.skipUnless(sys.platform == "darwin", "macOS CoreMIDI")
class CoreMidiFakePortTests(unittest.TestCase):
    def open_midi(self, via, inputs, outputs):
        with patch.object(coremidi.rtmidi, "MidiIn", side_effect=lambda: FakePort(inputs)), \
             patch.object(coremidi.rtmidi, "MidiOut", side_effect=lambda: FakePort(outputs)):
            return CoreMidi(via=via)

    def test_kind_and_path_distinguish_usb_and_ble(self):
        ports = [USB, BLE]
        for via, kind, path in (("usb", "USB", USB), ("auto", "USB", USB), (None, "USB", USB),
                                ("bluetooth", "BLE", BLE), ("ble", "BLE", BLE)):
            with self.subTest(via=via):
                midi = self.open_midi(via, ports, list(ports))
                self.addCleanup(midi.close)
                self.assertEqual(midi.kind, kind)
                self.assertEqual(midi.path, path)

    def test_bluetooth_missing_raises_and_does_not_open_usb(self):
        with self.assertRaisesRegex(DeviceNotFound, "LE_THRII"):
            self.open_midi("bluetooth", [USB], [USB])

    def test_frame_logs_use_transport_specific_label(self):
        ports = [USB, BLE]
        ble = self.open_midi("bluetooth", ports, list(ports))
        self.addCleanup(ble.close)
        with patch.object(coremidi.log, "frame") as frame:
            ble.write(b"\xf0\x7d\xf7")
            frame.assert_called_once_with("TX", b"\xf0\x7d\xf7", "ble")
        usb = self.open_midi("usb", ports, list(ports))
        self.addCleanup(usb.close)
        with patch.object(coremidi.log, "frame") as frame:
            usb.write(b"\xf0\x7d\xf7")
            frame.assert_called_once_with("TX", b"\xf0\x7d\xf7", "usb")


@unittest.skipUnless(sys.platform == "darwin", "macOS CoreMIDI")
class DeviceTransportTests(unittest.TestCase):
    def test_darwin_bluetooth_uses_coremidi_ble(self):
        sentinel = object()
        with patch("thr2.coremidi.CoreMidi", return_value=sentinel) as core:
            self.assertIs(open_transport(via="bluetooth"), sentinel)
        core.assert_called_once_with(via="bluetooth")

    def test_darwin_auto_usb_and_none_stay_on_usb(self):
        for via in ("auto", "usb", None):
            sentinel = object()
            with self.subTest(via=via), patch("thr2.coremidi.CoreMidi", return_value=sentinel) as core:
                self.assertIs(open_transport(via=via), sentinel)
            core.assert_called_once_with(via="usb")

    def test_darwin_bluetooth_missing_port_propagates_friendly_error(self):
        with patch("thr2.coremidi.CoreMidi",
                   side_effect=DeviceNotFound("No LE_THRII Bluetooth MIDI port found on macOS.")):
            with self.assertRaisesRegex(DeviceNotFound, "LE_THRII"):
                open_transport(via="bluetooth")
