"""Client behavior against a scripted transport (no amp needed)."""

import json
import io
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from thr2 import cli
from thr2.client import (
    BOOL_PARAMS, ENUM_PARAMS, GLOBAL_BOOL_PARAMS, GLOBAL_UNIT, THR, THRError,
    TYPE_BOOL, TYPE_ENUM, TYPE_FLOAT, param_type,
)
from thr2.sysex import Frame, float_word, unpack_words, words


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


SYMBOLS = [
    "Amp", "Drive", "GuitarProc", "SpkSimType", "GateEnable", "FX2", "SyncSelect",
    "Tuner", "Enable", "FX1Enable", "FX2MixType", "StereoSquareChorus",
    "GuitarProcEnable", "UsbInSel", "TunerEnable", "AudioEQEnable",
    "OutputLimiterEnable", "DEQEnable", "DEQGTEnable", "ExtendedStereoEnable",
    "HPEnable", "GuitarMute", "GuitarDIEnable", "UsbOutSel",
    "GuitarEQEnable", "UsbEchoBackEnable",
    "GuitarVolume", "AudioVolume", "USBOutLevel",
]

GLOBAL_BOOL_NAMES = {
    "GuitarProcEnable", "UsbInSel", "TunerEnable", "AudioEQEnable",
    "OutputLimiterEnable", "DEQEnable", "DEQGTEnable", "ExtendedStereoEnable",
    "HPEnable", "GuitarMute", "GuitarDIEnable", "UsbOutSel",
    "GuitarEQEnable", "UsbEchoBackEnable",
}


class TypedParamWriteTest(unittest.TestCase):
    def test_known_bool_and_enum_params_are_classified(self):
        self.assertEqual(len(ENUM_PARAMS), 8)
        self.assertEqual(len(BOOL_PARAMS), 7)
        self.assertEqual(GLOBAL_BOOL_PARAMS, GLOBAL_BOOL_NAMES)
        self.assertEqual(param_type("GuitarProc", "SpkSimType"), TYPE_ENUM)
        self.assertEqual(param_type("GuitarProc", "FX4MixType"), TYPE_ENUM)
        self.assertEqual(param_type("FX2", "SyncSelect"), TYPE_ENUM)
        self.assertEqual(param_type("Tuner", "Enable"), TYPE_ENUM)
        self.assertEqual(param_type("GuitarProc", "GateEnable"), TYPE_BOOL)
        self.assertEqual(param_type("GuitarProc", "AmpEnable"), TYPE_BOOL)
        self.assertEqual(param_type("Amp", "Drive"), TYPE_FLOAT)

    def test_global_bool_params_are_classified_for_both_unit_forms(self):
        for name in GLOBAL_BOOL_NAMES:
            with self.subTest(name=name):
                self.assertEqual(param_type("global", name), TYPE_BOOL)
                self.assertEqual(param_type(GLOBAL_UNIT, name), TYPE_BOOL)
        for name in ("GuitarVolume", "AudioVolume", "USBOutLevel", "TunerReference"):
            with self.subTest(name=name):
                self.assertEqual(param_type("global", name), TYPE_FLOAT)
                self.assertEqual(param_type(GLOBAL_UNIT, name), TYPE_FLOAT)
        # Current-tone mappings do not turn into global bools via a different unit.
        for name in GLOBAL_BOOL_NAMES:
            self.assertEqual(param_type("GuitarProc", name), TYPE_FLOAT)

    def test_set_param_sends_matching_type_word(self):
        thr = THR(midi=ScriptedMidi(), symbols=SYMBOLS)
        with patch.object(thr, "command", return_value=Mock(ok=True)) as command:
            thr.set_param("GuitarProc", "SpkSimType", 13.0)
            body = command.call_args.args[2]
            self.assertEqual(unpack_words(body), [2, 3, 2, 13])
            thr.set_param("GuitarProc", "GateEnable", 1.0)
            self.assertEqual(unpack_words(command.call_args.args[2]), [2, 4, 3, 1])
            thr.set_param("GuitarProc", "GateEnable", 0.0)
            self.assertEqual(unpack_words(command.call_args.args[2]), [2, 4, 3, 0])
            thr.set_param("Amp", "Drive", 0.5)
            self.assertEqual(unpack_words(command.call_args.args[2]), [0, 1, 4, float_word(0.5)])
            thr.set_param("Tuner", "Enable", 1.0)
            self.assertEqual(unpack_words(command.call_args.args[2]), [7, 8, 2, 1])
            thr.set_param("FX2", "SyncSelect", 1.0)
            self.assertEqual(unpack_words(command.call_args.args[2]), [5, 6, 2, 1])
        self.assertEqual(command.call_count, 6)
        self.assertTrue(all(c.args[:2] == (0, 0x0A) for c in command.call_args_list))

    def test_batch_encodes_bool_and_enum_types(self):
        thr = THR(midi=ScriptedMidi(), symbols=SYMBOLS)
        sent = []
        steps = [
            ("param", "GuitarProc", "SpkSimType", 13.0),
            ("param", "GuitarProc", "FX2MixType", 1.0),
            ("param", "GuitarProc", "GateEnable", 1.0),
            ("param", "GuitarProc", "SpkSimType", 3.0),
            ("param", "Amp", "Drive", 0.5),
            ("type", "FX2", "StereoSquareChorus"),
        ]
        with patch.object(thr, "_send", side_effect=lambda ab, payload: sent.append((ab, payload))), \
             patch.object(thr, "_await_answer", return_value=Mock(ok=True)):
            notes = thr.batch(steps, window=6)
        self.assertEqual(notes, [])
        bodies = [unpack_words(payload) for ab, payload in sent[1::2]]
        self.assertEqual(bodies[:5], [
            [2, 3, 2, 13], [2, 10, 2, 1], [2, 4, 3, 1], [2, 3, 2, 3],
            [0, 1, 4, float_word(0.5)],
        ])
        self.assertEqual(sent[-2], (0, words(0x08, 8)))  # type step header
        self.assertEqual(sent[-1], (0, words(5, 11)))    # FX2 -> StereoSquareChorus

    def test_set_param_encodes_global_bools_as_type_bool_ints(self):
        thr = THR(midi=ScriptedMidi(), symbols=SYMBOLS)
        with patch.object(thr, "command", return_value=Mock(ok=True)) as command:
            for name in sorted(GLOBAL_BOOL_NAMES):
                with self.subTest(name=name, unit="global"):
                    thr.set_param("global", name, 1.0)
                    self.assertEqual(
                        unpack_words(command.call_args.args[2]),
                        [GLOBAL_UNIT, SYMBOLS.index(name), TYPE_BOOL, 1],
                    )
                with self.subTest(name=name, unit=GLOBAL_UNIT):
                    thr.set_param(GLOBAL_UNIT, name, 0.0)
                    self.assertEqual(
                        unpack_words(command.call_args.args[2]),
                        [GLOBAL_UNIT, SYMBOLS.index(name), TYPE_BOOL, 0],
                    )
            thr.set_param("global", "ExtendedStereoEnable", True)
            self.assertEqual(
                unpack_words(command.call_args.args[2]),
                [GLOBAL_UNIT, SYMBOLS.index("ExtendedStereoEnable"), TYPE_BOOL, 1],
            )
            thr.set_param(GLOBAL_UNIT, "UsbEchoBackEnable", False)
            self.assertEqual(
                unpack_words(command.call_args.args[2]),
                [GLOBAL_UNIT, SYMBOLS.index("UsbEchoBackEnable"), TYPE_BOOL, 0],
            )
            thr.set_param("global", "GuitarVolume", 0.5)
            self.assertEqual(
                unpack_words(command.call_args.args[2]),
                [GLOBAL_UNIT, SYMBOLS.index("GuitarVolume"), TYPE_FLOAT, float_word(0.5)],
            )
            thr.set_param(GLOBAL_UNIT, "USBOutLevel", 12.0)
            self.assertEqual(
                unpack_words(command.call_args.args[2]),
                [GLOBAL_UNIT, SYMBOLS.index("USBOutLevel"), TYPE_FLOAT, float_word(12.0)],
            )
        self.assertTrue(all(c.args[:2] == (0, 0x0A) for c in command.call_args_list))

    def test_batch_mixes_global_bools_floats_and_tone_params(self):
        thr = THR(midi=ScriptedMidi(), symbols=SYMBOLS)
        sent = []
        steps = [
            ("param", "global", "ExtendedStereoEnable", 1.0),
            ("param", "global", "GuitarVolume", 0.5),
            ("param", "GuitarProc", "GateEnable", 0.0),
            ("param", "GuitarProc", "SpkSimType", 3.0),
            ("param", GLOBAL_UNIT, "GuitarProcEnable", 0.0),
            ("param", "global", "USBOutLevel", 12.0),
        ]
        with patch.object(thr, "_send", side_effect=lambda ab, payload: sent.append((ab, payload))), \
             patch.object(thr, "_await_answer", return_value=Mock(ok=True)):
            notes = thr.batch(steps, window=6)
        self.assertEqual(notes, [])
        bodies = [unpack_words(payload) for ab, payload in sent[1::2]]
        self.assertEqual(bodies, [
            [GLOBAL_UNIT, SYMBOLS.index("ExtendedStereoEnable"), TYPE_BOOL, 1],
            [GLOBAL_UNIT, SYMBOLS.index("GuitarVolume"), TYPE_FLOAT, float_word(0.5)],
            [2, SYMBOLS.index("GateEnable"), TYPE_BOOL, 0],
            [2, SYMBOLS.index("SpkSimType"), TYPE_ENUM, 3],
            [GLOBAL_UNIT, SYMBOLS.index("GuitarProcEnable"), TYPE_BOOL, 0],
            [GLOBAL_UNIT, SYMBOLS.index("USBOutLevel"), TYPE_FLOAT, float_word(12.0)],
        ])

    def test_cli_cab_sends_enum_type(self):
        thr = THR(midi=ScriptedMidi(), symbols=SYMBOLS)
        with patch.object(thr, "command", return_value=Mock(ok=True)) as command, \
             redirect_stdout(io.StringIO()):
            cli.cmd_cab(thr, SimpleNamespace(cab="3"))
            self.assertEqual(unpack_words(command.call_args.args[2]), [2, 3, 2, 3])
        self.assertEqual(command.call_args.args[:2], (0, 0x0A))


if __name__ == "__main__":
    unittest.main()
