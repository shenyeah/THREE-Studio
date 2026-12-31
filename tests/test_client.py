"""Client behavior against a scripted transport (no amp needed)."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from thr2.client import THR, THRError
from thr2.sysex import Frame, words


class ScriptedMidi:
    kind = "USB"

    def __init__(self):
        self.replies: list[bytes] = []

    def write(self, data: bytes) -> None:
        pass

    def receive(self, timeout=None):
        return self.replies.pop(0) if self.replies else None


def answer(ok: bool = True) -> bytes:
    return Frame(0x24, 0x02, 0, 0, 0, words(0x01, 4, 0 if ok else 0xFFFFFFFF)).encode()


class ConnectionTest(unittest.TestCase):
    def test_failed_handshake_releases_port(self):
        midi = Mock(kind="USB")
        with patch("thr2.client.open_transport", return_value=midi), \
             patch("thr2.client.release_bluetooth"), \
             patch.object(THR, "connect", side_effect=THRError("table timeout")):
            with self.assertRaises(THRError):
                THR.open()
        midi.close.assert_called_once_with()

    def test_bundled_map_is_scoped_and_native_cache_wins(self):
        with TemporaryDirectory() as tmp, patch("thr2.client.CACHE_DIR", Path(tmp)):
            thr = THR(midi=ScriptedMidi(), identity={"family": 0x24, "model": 1}, firmware=0x01500062)
            with patch.object(thr, "command") as command:
                names = thr.load_symbols()
            command.assert_not_called()
            self.assertEqual(len(names), 373)
            self.assertEqual(names[268], "Amp")
            self.assertEqual(names[316], "GuitarProc")

            cache = Path(tmp) / "symbols-01500062.json"
            cache.write_text('["native"]')
            self.assertEqual(thr.load_symbols(), ["native"])
            cache.unlink()

            thr.identity["model"] = 2
            with patch.object(thr, "command", side_effect=THRError("download timeout")) as command:
                with self.assertRaisesRegex(THRError, "Couldn't download the symbol table"):
                    thr.load_symbols()
            command.assert_called_once_with(0, 0x03, timeout=10)

            thr.identity["model"] = 1
            thr.firmware = 0x01440061
            with patch.object(thr, "command", side_effect=THRError("download timeout")) as command:
                with self.assertRaisesRegex(THRError, "Couldn't download the symbol table"):
                    thr.load_symbols()
            command.assert_called_once_with(0, 0x03, timeout=10)

    def test_missing_bundled_map_is_a_clear_error(self):
        with TemporaryDirectory() as tmp, \
             patch("thr2.client.CACHE_DIR", Path(tmp)), \
             patch("thr2.client.BUNDLED_SYMBOL_DIR", Path(tmp) / "missing"):
            thr = THR(midi=ScriptedMidi(), identity={"family": 0x24, "model": 1}, firmware=0x01500062)
            with patch.object(thr, "command") as command:
                with self.assertRaisesRegex(THRError, "Bundled THR10II Wireless symbol map"):
                    thr.load_symbols()
            command.assert_not_called()


class MissedAnswerTest(unittest.TestCase):
    def test_counts_unanswered_commands_until_an_answer_arrives(self):
        midi = ScriptedMidi()
        thr = THR(midi=midi)
        for expected in (1, 2):
            with self.assertRaises(THRError):
                thr.command(0, 0x01, timeout=0.01)
            self.assertEqual(thr.missed, expected)
        midi.replies.append(answer())
        self.assertTrue(thr.command(0, 0x01, timeout=0.01).ok)
        self.assertEqual(thr.missed, 0)

    def test_quiet_timeout_does_not_count_as_missed(self):
        thr = THR(midi=ScriptedMidi())
        with self.assertRaises(THRError):
            thr.command(0, 0x01, timeout=0.01, quiet=True)
        self.assertEqual(thr.missed, 0)

    def test_dump_forwards_timeout_and_quiet(self):
        thr = THR(midi=ScriptedMidi())
        with patch.object(thr, "command", side_effect=THRError("timed out")) as command:
            with self.assertRaises(THRError):
                thr.dump(timeout=1.0, quiet=True)
        command.assert_called_once_with(
            1, 0x0C, words(0xFFFFFFFF), standalone=True, timeout=1.0, quiet=True
        )


if __name__ == "__main__":
    unittest.main()
