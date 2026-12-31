import sys
import unittest
from unittest.mock import patch

from thr2.device import DeviceNotFound

if sys.platform == "darwin":
    import rtmidi
    from thr2.coremidi import CoreMidi, select_port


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
