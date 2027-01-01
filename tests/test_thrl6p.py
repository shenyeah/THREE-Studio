"""Preset mapping tests with a fake amp that records the commands it receives."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from thr2 import cli, library, thrl6p
from thr2.patch import Patch, Unit

SAMPLE = {
    "data": {
        "device": 2359298,
        "device_version": 20971617,
        "meta": {"name": "Test Crunch", "tnid": 0},
        "tone": {
            "THRGroupAmp": {"@asset": "THR10C_DC30", "Bass": 0.6, "Drive": 0.55, "Master": 0.4,
                            "Mid": 0.5, "Treble": 0.7},
            "THRGroupCab": {"@asset": "speakerSimulator", "SpkSimType": 8},
            "THRGroupFX1Compressor": {"@asset": "RedComp", "@enabled": False, "Level": 0.8, "Sustain": 0.3},
            "THRGroupFX2Effect": {"@asset": "L6Flanger", "@enabled": True, "@wetDry": 0.25,
                                  "Depth": 0.4, "Freq": 0.2},
            "THRGroupFX3EffectEcho": {"@asset": "TapeEcho", "@enabled": False, "@wetDry": 0.2, "Time": 0.35},
            "THRGroupFX4EffectReverb": {"@asset": "StandardSpring", "@enabled": True, "@wetDry": 0.3,
                                        "Time": 0.5, "Tone": 0.6},
            "THRGroupGate": {"@asset": "noiseGate", "@enabled": True, "Decay": 0.2, "Thresh": -48.0},
            "global": {"THRPresetParamTempo": 110},
        },
    },
    "meta": {"original": 0, "pbn": 0, "premium": 0},
    "schema": "L6Preset",
    "version": 5,
}


def make_patch():
    """A complete patch with all four effect groups and baseline-like values."""
    proc = Unit("GuitarProc", "Y2GuitarFlow", {
        "FX1EnableState": True, "FX2EnableState": False, "FX3EnableState": True, "FX4EnableState": False,
        "FX2MixState": 0.25, "FX3MixState": 0.5, "FX4MixState": 0.75,
        "GateEnableState": True, "ThreshState": -38.0, "DecayState": 0.6, "SpkSimTypeState": 10,
    })
    proc.units = {
        "Amp": Unit("Amp", "THR10C_DC30", {
            "BassState": 0.5, "MidState": 0.5, "TrebleState": 0.5,
            "DriveState": 0.45098039507865906, "MasterState": 0.5,
        }),
        "FX1": Unit("FX1", "RedComp", {"SustainState": 0.3, "LevelState": 0.83}),
        "FX2": Unit("FX2", "StereoSquareChorus", {
            "FreqState": 0.04, "DepthState": 0.2, "PreState": 0.5,
            "FeedbackState": 0.13, "SyncSelectState": 0,
        }),
        "FX3": Unit("FX3", "TapeEcho", {
            "TimeState": 0.391, "FeedbackState": 0.63, "BassState": 0.5,
            "TrebleState": 0.0, "SyncSelectState": 0,
        }),
        "FX4": Unit("FX4", "StandardSpring", {"TimeState": 0.25, "ToneState": 0.5}),
    }
    return Patch(meta={"name": "x", "tempo": 913}, units={"GuitarProc": proc})


class FakeCliTHR:
    firmware = 0x01500062

    def __init__(self, patch):
        self.patch = patch
        self.batch_calls = []

    def dump(self):
        return self.patch

    def batch(self, steps, window=6, progress=None):
        self.batch_calls.append(list(steps))
        if progress:
            progress(len(steps), len(steps))
        return []


class FakeTHR:
    def __init__(self):
        self.calls = []

    def set_unit_type(self, unit, symbol):
        self.calls.append(("type", unit, symbol))
        return True

    def set_param(self, unit, param, value):
        self.calls.append(("param", unit, param, value))
        return True


class PlanTest(unittest.TestCase):
    def test_amp_model_then_amp_knobs_first(self):
        steps = thrl6p.plan(SAMPLE)
        self.assertEqual(steps[0], ("type", "Amp", "THR10C_DC30"))
        self.assertEqual({s[2] for s in steps[1:6]}, {"Drive", "Master", "Bass", "Mid", "Treble"})
        for unit in ("FX1", "FX2", "FX3", "FX4"):
            switch = next(i for i, s in enumerate(steps) if s[:2] == ("type", unit))
            params = [i for i, s in enumerate(steps) if s[0] == "param" and s[1] == unit]
            self.assertTrue(all(i > switch for i in params), unit)

    def test_maps_every_group(self):
        thr = FakeTHR()
        self.assertEqual(thrl6p.apply(thr, SAMPLE), [])
        calls = set(thr.calls)
        for expected in [
            ("type", "Amp", "THR10C_DC30"),
            ("type", "FX2", "L6Flanger"),
            ("param", "Amp", "Drive", 0.55),
            ("param", "GuitarProc", "SpkSimType", 8.0),
            ("param", "GuitarProc", "FX1Enable", 0.0),
            ("param", "GuitarProc", "FX2Enable", 1.0),
            ("param", "GuitarProc", "FX2Mix", 0.25),
            ("param", "FX4", "Tone", 0.6),
            ("param", "GuitarProc", "Thresh", -48.0),
            ("param", "GuitarProc", "GateEnable", 1.0),
        ]:
            self.assertIn(expected, calls)

    def test_hold_keeps_master_right_after_model_switch(self):
        steps = thrl6p.plan(SAMPLE, hold={("Amp", "Master"): 0.2})
        self.assertNotIn(("param", "Amp", "Master", 0.4), steps)
        self.assertIn(("param", "Amp", "Master", 0.2), steps[1:6])
        self.assertIn(("param", "Amp", "Drive", 0.55), steps)

    def test_skips_settings_the_model_does_not_use(self):
        preset = json.loads(json.dumps(SAMPLE))
        preset["data"]["tone"]["THRGroupFX4EffectReverb"]["Decay"] = 0.9
        steps = thrl6p.plan(preset)
        self.assertNotIn("Decay", [s[2] for s in steps if s[1] == "FX4"])

    def test_skips_unchanged_settings(self):
        proc = Unit("GuitarProc", "Y2GuitarFlow", {
            "FX1EnableState": False, "FX2EnableState": True, "FX3EnableState": False, "FX4EnableState": True,
            "FX2MixState": 0.25, "FX3MixState": 0.2, "FX4MixState": 0.3, "GateEnableState": True,
            "ThreshState": -48.0, "DecayState": 0.2, "SpkSimTypeState": 8,
        })
        proc.units = {
            "FX1": Unit("FX1", "RedComp", {"LevelState": 0.8, "SustainState": 0.3}),
            "Amp": Unit("Amp", "THR10C_DC30", {"BassState": 0.6, "DriveState": 0.55, "MasterState": 0.4,
                                               "MidState": 0.5, "TrebleState": 0.7}),
            "FX2": Unit("FX2", "L6Flanger", {"DepthState": 0.4, "FreqState": 0.2}),
            "FX3": Unit("FX3", "TapeEcho", {"TimeState": 0.35}),
            "FX4": Unit("FX4", "StandardSpring", {"TimeState": 0.5, "ToneState": 0.6}),
        }
        current = Patch(meta={}, units={"GuitarProc": proc})
        self.assertEqual(thrl6p.plan(SAMPLE, current=current), [])
        proc.units["Amp"].params["MasterState"] = 0.9
        self.assertEqual(thrl6p.plan(SAMPLE, current=current), [("param", "Amp", "Master", 0.4)])
        self.assertEqual(thrl6p.plan(SAMPLE, hold={("Amp", "Master"): 0.9}, current=current), [])

    def test_rejects_non_presets(self):
        with self.assertRaises(thrl6p.PresetError):
            thrl6p.validate({"data": {}})


class RenameTest(unittest.TestCase):
    def test_rename_dump(self):
        from thr2.patch import META, STRUCT_OPEN, TOKEN_META, parse_patch, rename_dump
        import struct
        name = b"USER MEMORY 1\x00"
        dump = (STRUCT_OPEN + META + TOKEN_META + b"\x00\x00\x00\x00\x04\x00" + struct.pack("<I", len(name)) + name
                + b"\x01\x00\x00\x00\x02\x00" + struct.pack("<I", 0))
        renamed = rename_dump(dump, "Everlong")
        patch = parse_patch(renamed, lambda k: f"s{k}")
        self.assertEqual(patch.meta["name"], "Everlong")
        self.assertEqual(patch.meta["tnid"], 0)
        self.assertEqual(rename_dump(renamed, "USER MEMORY 1"), dump)


class RoundTripTest(unittest.TestCase):
    def test_patch_to_preset_and_back(self):
        proc = Unit("GuitarProc", "Y2GuitarFlow", {
            "FX1EnableState": False, "FX2EnableState": True, "FX3EnableState": False, "FX4EnableState": True,
            "FX2MixState": 0.4, "FX3MixState": 0.2, "FX4MixState": 0.3, "GateEnableState": True,
            "ThreshState": -33.0, "DecayState": 0.2, "SpkSimTypeState": 2,
        })
        proc.units = {
            "FX1": Unit("FX1", "RedComp", {"SustainState": 0.3, "LevelState": 0.83}),
            "Amp": Unit("Amp", "THR10X_Brown2", {"DriveState": 0.73, "MasterState": 0.61}),
            "FX2": Unit("FX2", "StereoSquareChorus", {"FreqState": 0.1, "SyncSelectState": 0}),
            "FX3": Unit("FX3", "TapeEcho", {"TimeState": 0.39}),
            "FX4": Unit("FX4", "ReallyLargeHall", {"DecayState": 0.15}),
        }
        preset = thrl6p.from_patch(Patch(meta={"name": "x"}, units={"GuitarProc": proc}), "Round trip",
                                   firmware=0x01400061)
        with tempfile.TemporaryDirectory() as tmp:
            path = thrl6p.write(preset, Path(tmp) / "round trip")
            self.assertEqual(path.suffix, ".thrl6p")
            loaded = thrl6p.read(path)
        self.assertEqual(loaded, json.loads(json.dumps(preset)))
        tone = loaded["data"]["tone"]
        self.assertEqual(tone["THRGroupAmp"], {"@asset": "THR10X_Brown2", "Drive": 0.73, "Master": 0.61})
        self.assertEqual(tone["THRGroupFX2Effect"]["@wetDry"], 0.4)
        self.assertNotIn("SyncSelect", tone["THRGroupFX2Effect"])
        thr = FakeTHR()
        thrl6p.apply(thr, loaded)
        self.assertIn(("param", "GuitarProc", "Thresh", -33.0), thr.calls)


class DeviceValidationTest(unittest.TestCase):
    def test_rejects_presets_for_other_thr_devices(self):
        for device, hint in ((0x240003, ".thral6p"), (0x240004, ".thrtml6p"), (123, "0x00007b")):
            preset = json.loads(json.dumps(SAMPLE))
            preset["data"]["device"] = device
            with self.subTest(device=device), self.assertRaises(thrl6p.PresetError) as ctx:
                thrl6p.validate(preset)
            self.assertIn(hint, str(ctx.exception))
        preset = json.loads(json.dumps(SAMPLE))
        preset["data"].pop("device")
        thrl6p.validate(preset)

    def test_accepts_thr_ii_electric_device(self):
        preset = json.loads(json.dumps(SAMPLE))
        self.assertEqual(thrl6p.validate(preset)["data"]["device"], 0x240002)


class OfficialSchemaRoundTripTest(unittest.TestCase):
    def test_from_patch_matches_official_schema_and_roundtrips_for_all_fx_models(self):
        cases = [
            {"FX1": "RedComp", "FX2": "StereoSquareChorus", "FX3": "TapeEcho", "FX4": "StandardSpring"},
            {"FX1": "RedComp", "FX2": "L6Flanger", "FX3": "L6DigitalDelay", "FX4": "LargePlate1"},
            {"FX1": "RedComp", "FX2": "Phaser", "FX3": "TapeEcho", "FX4": "ReallyLargeHall"},
            {"FX1": "RedComp", "FX2": "BiasTremolo", "FX3": "L6DigitalDelay", "FX4": "SmallRoom1"},
        ]
        for models in cases:
            with self.subTest(models=models):
                patch = make_patch()
                proc = patch.find("GuitarProc")
                for unit_name, model in models.items():
                    params = {f"{name}State": 0.3 for name in thrl6p.MODEL_PARAMS[model]}
                    if unit_name in ("FX2", "FX3"):
                        params["SyncSelectState"] = 0
                    proc.units[unit_name] = Unit(unit_name, model, params)
                preset = thrl6p.from_patch(patch, "Full", firmware=0x01500062)
                tone = preset["data"]["tone"]
                self.assertEqual(preset["schema"], "L6Preset")
                self.assertEqual(preset["version"], 5)
                self.assertEqual(preset["data"]["device"], 0x240002)
                self.assertEqual(preset["data"]["device_version"], 0x01500062)
                self.assertEqual(set(preset), {"data", "meta", "schema", "version"})
                self.assertEqual(set(preset["data"]), {"device", "device_version", "meta", "tone"})
                self.assertEqual(set(preset["data"]["meta"]), {"name", "tnid"})
                self.assertEqual(preset["meta"], {"original": 0, "pbn": 0, "premium": 0})
                self.assertEqual(set(tone), {
                    "THRGroupAmp", "THRGroupCab", "THRGroupFX1Compressor", "THRGroupFX2Effect",
                    "THRGroupFX3EffectEcho", "THRGroupFX4EffectReverb", "THRGroupGate", "global",
                })
                for group, unit_name in thrl6p.FX_GROUPS.items():
                    expected = {"@asset", "@enabled"} | ({"@wetDry"} if unit_name != "FX1" else set())
                    expected |= set(thrl6p.MODEL_PARAMS[models[unit_name]])
                    self.assertEqual(set(tone[group]), expected)
                    self.assertNotIn("SyncSelect", tone[group])
                    self.assertEqual(tone[group]["@asset"], models[unit_name])
                self.assertEqual(tone["THRGroupAmp"], {
                    "@asset": "THR10C_DC30", "Bass": 0.5, "Mid": 0.5, "Treble": 0.5,
                    "Drive": 0.45098039507865906, "Master": 0.5,
                })
                self.assertEqual(tone["THRGroupCab"], {"@asset": "speakerSimulator", "SpkSimType": 10})
                self.assertEqual(tone["THRGroupGate"], {
                    "@asset": "noiseGate", "@enabled": True, "Decay": 0.6, "Thresh": -38.0,
                })
                self.assertEqual(tone["global"], {"THRPresetParamTempo": 913})
                with tempfile.TemporaryDirectory() as tmp:
                    loaded = thrl6p.read(thrl6p.write(preset, Path(tmp) / "full.thrl6p"))
                self.assertEqual(loaded, json.loads(json.dumps(preset)))
                predicted = thrl6p.to_patch(loaded, patch)
                self.assertEqual(thrl6p.from_patch(predicted, "Full", firmware=0x01500062), loaded)


class LocalLibraryOfflineTest(unittest.TestCase):
    def test_user_folder_lists_only_supported_thrl6p(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            good = json.loads(json.dumps(SAMPLE))
            (folder / "Good.thrl6p").write_text(json.dumps(good), encoding="utf-8")
            (folder / "Broken.thrl6p").write_text("{not json", encoding="utf-8")
            other = json.loads(json.dumps(SAMPLE))
            other["data"]["device"] = 0x240003
            (folder / "Acoustic.thral6p").write_text(json.dumps(other), encoding="utf-8")
            (folder / "WrongDevice.thrl6p").write_text(json.dumps(other), encoding="utf-8")
            with patch.object(library, "USER_DIR", folder):
                entries = library.user()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].name, "Test Crunch")
        self.assertEqual(entries[0].amp, "THR10C_DC30")
        self.assertEqual(entries[0].source, "Yours")


class CliOfflineTest(unittest.TestCase):
    def test_cli_save_and_load_without_device(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(library, "CACHE", Path(tmp) / "community"):
            out = Path(tmp) / "export.thrl6p"
            fake = FakeCliTHR(make_patch())
            with redirect_stdout(io.StringIO()):
                cli.cmd_save(fake, SimpleNamespace(file=str(out), name="CLI Export"))
            saved = thrl6p.read(out)
            self.assertEqual(saved["data"]["meta"]["name"], "CLI Export")
            self.assertEqual(saved["data"]["device"], 0x240002)
            self.assertEqual(saved["data"]["device_version"], 0x01500062)
            self.assertEqual(saved["data"]["tone"]["THRGroupAmp"]["@asset"], "THR10C_DC30")
            self.assertEqual(saved["data"]["tone"]["THRGroupGate"]["Thresh"], -38.0)
            fake = FakeCliTHR(make_patch())
            with redirect_stdout(io.StringIO()):
                cli.cmd_load(fake, SimpleNamespace(preset=str(out), keep_master=False,
                                                   keep_gain=False, verbose=False))
            self.assertEqual(len(fake.batch_calls), 1)
            self.assertEqual(fake.batch_calls[0], [])
            backup = thrl6p.read(Path(tmp) / "last-tone-before-load.thrl6p")
            self.assertEqual(backup["data"]["meta"]["name"], "Before CLI Export")

    def test_cli_load_only_sends_changed_steps(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(library, "CACHE", Path(tmp) / "community"):
            out = Path(tmp) / "export.thrl6p"
            with redirect_stdout(io.StringIO()):
                cli.cmd_save(FakeCliTHR(make_patch()), SimpleNamespace(file=str(out), name="CLI Export"))
            current = make_patch()
            current.find("Amp").params["MasterState"] = 0.9
            fake = FakeCliTHR(current)
            with redirect_stdout(io.StringIO()):
                cli.cmd_load(fake, SimpleNamespace(preset=str(out), keep_master=False,
                                                   keep_gain=False, verbose=False))
            self.assertEqual(fake.batch_calls, [[("param", "Amp", "Master", 0.5)]])

    def test_cli_reports_unsupported_preset_without_traceback(self):
        bad = json.loads(json.dumps(SAMPLE))
        bad["data"]["device"] = 0x240003
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "acoustic.thral6p"
            path.write_text(json.dumps(bad), encoding="utf-8")

            class FakeSession:
                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

            err = io.StringIO()
            with patch.object(cli.THR, "open", return_value=FakeSession()), redirect_stderr(err):
                rc = cli.main(["load", str(path)])
        self.assertEqual(rc, 1)
        self.assertIn("thr2:", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())


if __name__ == "__main__":
    unittest.main()
