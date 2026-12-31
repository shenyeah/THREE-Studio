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

    def test_compat_map_is_scoped_and_real_cache_wins(self):
        with TemporaryDirectory() as tmp, patch("thr2.client.CACHE_DIR", Path(tmp)):
            thr = THR(midi=ScriptedMidi(), identity={"model": 1}, firmware=0x01500062)
            names = [f"sym{i}" for i in range(373)]
            names[268], names[316] = "Amp", "GuitarProc"
            (Path(tmp) / "thr10ii-w-01500062-compat.json").write_text(json.dumps(names))
            self.assertEqual(thr.load_symbols(), names)
            thr.identity["model"] = 2
            with self.assertRaises(THRError):
                thr.load_symbols()
            thr.identity["model"] = 1
            (Path(tmp) / "symbols-01500062.json").write_text('["native"]')
            self.assertEqual(thr.load_symbols(), ["native"])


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


if __name__ == "__main__":
    unittest.main()
