"""Event-driven effect model picker and parameter knob updates (no amp needed)."""

import unittest
from types import SimpleNamespace

from thr2.patch import Patch, Unit

try:
    from thr2.gui.knob import StepSetting
    from thr2.gui.window import EFFECT_PARAMS, EffectSlot, THRWindow
except ImportError:
    EFFECT_PARAMS = None


EXPECTED_EFFECT_PARAMS = {
    "RedComp": ("Sustain", "Level"),
    "StereoSquareChorus": ("Depth", "Feedback", "Freq", "Pre"),
    "L6Flanger": ("Depth", "Freq"),
    "Phaser": ("Feedback", "Speed"),
    "BiasTremolo": ("Depth", "Speed"),
    "TapeEcho": ("Time", "Bass", "Treble", "Feedback"),
    "L6DigitalDelay": ("Time", "Bass", "Treble", "Feedback"),
    "StandardSpring": ("Time", "Tone"),
    "LargePlate1": ("Decay", "PreDelay", "Tone"),
    "ReallyLargeHall": ("Decay", "PreDelay", "Tone"),
    "SmallRoom1": ("Decay", "PreDelay", "Tone"),
}


class FakeWorker:
    def __init__(self):
        self.set_calls = []
        self.submit_calls = []

    def set_param(self, *args):
        self.set_calls.append(args)

    def submit(self, *args):
        self.submit_calls.append(args)


class FakeWindow:
    def __init__(self):
        self.bindings = {}
        self.worker = FakeWorker()
        self.steps = StepSetting(1)
        self.state = None
        self._syncing = False

    def bind(self, key, update):
        self.bindings.setdefault(key, []).append(update)


def patch_for(fx_type, params, mix=0.5, enable=True):
    proc = Unit("GuitarProc", "Y2GuitarFlow", {
        "FX2EnableState": enable,
        "FX2MixState": mix,
    })
    proc.units["FX2"] = Unit("FX2", fx_type, {"SyncSelectState": 0, **{
        f"{name}State": value for name, value in params.items()
    }})
    return Patch(meta={}, units={"GuitarProc": proc})


def deliver(window, unit, param, value):
    THRWindow._on_event(window, SimpleNamespace(unit=unit, param=param, value=value))


@unittest.skipIf(EFFECT_PARAMS is None, "PyGObject not installed")
class EffectSlotTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()
        self.slot = EffectSlot(self.window, "FX2", "Effect", "hint")

    def test_effect_params_match_reference_definitions(self):
        self.assertEqual(EFFECT_PARAMS, EXPECTED_EFFECT_PARAMS)

    def test_apply_builds_model_params_and_type_binding(self):
        self.slot.apply(patch_for("StereoSquareChorus", {
            "Depth": 0.31, "Feedback": 0.22, "Freq": 0.13, "Pre": 0.54,
        }))
        self.assertEqual(self.slot.current_type, "StereoSquareChorus")
        self.assertEqual([knob.param for knob in self.slot.param_knobs],
                         ["Depth", "Feedback", "Freq", "Pre"])
        for knob, expected in zip(self.slot.param_knobs, (31.0, 22.0, 13.0, 54.0)):
            self.assertAlmostEqual(knob.value, expected, places=4)
        self.assertEqual(self.slot.dropdown.get_selected(), 0)
        self.assertEqual(len(self.window.bindings[("FX2", "type")]), 1)
        for param in ("Depth", "Feedback", "Freq", "Pre"):
            self.assertEqual(len(self.window.bindings[("FX2", param)]), 1)
        self.assertEqual(self.window.worker.set_calls, [])
        self.assertEqual(self.window.worker.submit_calls, [])

    def test_type_event_updates_picker_and_rebuilds_params_immediately(self):
        self.slot.apply(patch_for("StereoSquareChorus", {
            "Depth": 0.31, "Feedback": 0.22, "Freq": 0.13, "Pre": 0.54,
        }))
        old_knobs = list(self.slot.param_knobs)
        old_depth = old_knobs[0].value

        deliver(self.window, "FX2", "type", "L6Flanger")

        self.assertEqual(self.slot.current_type, "L6Flanger")
        self.assertEqual(self.slot.dropdown.get_selected(), 1)
        self.assertEqual([knob.param for knob in self.slot.param_knobs], ["Depth", "Freq"])
        self.assertEqual(len(self.slot.param_knobs), 2)
        self.assertFalse(self.slot._syncing)
        self.assertEqual(self.window.worker.set_calls, [])
        self.assertEqual(self.window.worker.submit_calls, [])
        for param in ("Feedback", "Pre"):
            self.assertNotIn(("FX2", param), self.window.bindings)
        for param in ("Depth", "Freq"):
            self.assertEqual(len(self.window.bindings[("FX2", param)]), 1)

        # Old-model events must not update the new controls or removed old knobs.
        before = [knob.value for knob in self.slot.param_knobs]
        deliver(self.window, "FX2", "Pre", 0.9)
        deliver(self.window, "FX2", "Feedback", 0.8)
        self.assertEqual([knob.value for knob in self.slot.param_knobs], before)
        # A shared param name updates only the new knob, not the detached old one.
        deliver(self.window, "FX2", "Depth", 0.75)
        self.assertAlmostEqual(self.slot.param_knobs[0].value, 75.0, places=4)
        self.assertAlmostEqual(old_depth, 31.0, places=4)

    def test_cache_and_dump_apply_calibrate_without_duplicate_knobs(self):
        self.slot.apply(patch_for("L6Flanger", {"Depth": 0.2, "Freq": 0.3}))
        deliver(self.window, "FX2", "type", "Phaser")
        self.assertEqual(self.slot.current_type, "Phaser")
        self.assertEqual(self.slot.dropdown.get_selected(), 2)
        self.assertEqual([knob.param for knob in self.slot.param_knobs], ["Feedback", "Speed"])

        deliver(self.window, "FX2", "Feedback", 0.1)
        deliver(self.window, "FX2", "Speed", 0.6)
        self.assertAlmostEqual(self.slot.param_knobs[0].value, 10.0, places=4)
        self.assertAlmostEqual(self.slot.param_knobs[1].value, 60.0, places=4)

        # Switching back uses the cached values for the model.
        deliver(self.window, "FX2", "type", "L6Flanger")
        self.assertEqual([knob.param for knob in self.slot.param_knobs], ["Depth", "Freq"])
        self.assertAlmostEqual(self.slot.param_knobs[0].value, 20.0, places=4)
        self.assertAlmostEqual(self.slot.param_knobs[1].value, 30.0, places=4)

        # The later dump apply calibrates values in place, without rebuilding duplicates.
        self.slot.apply(patch_for("L6Flanger", {"Depth": 0.8, "Freq": 0.9}))
        self.assertEqual([knob.param for knob in self.slot.param_knobs], ["Depth", "Freq"])
        self.assertEqual(len(self.slot.param_knobs), 2)
        self.assertAlmostEqual(self.slot.param_knobs[0].value, 80.0, places=4)
        self.assertAlmostEqual(self.slot.param_knobs[1].value, 90.0, places=4)
        self.assertEqual(len(self.window.bindings[("FX2", "Depth")]), 1)
        self.assertEqual(len(self.window.bindings[("FX2", "Freq")]), 1)

        self.slot.apply(patch_for("L6Flanger", {"Depth": 0.4, "Freq": 0.5}))
        self.assertAlmostEqual(self.slot.param_knobs[0].value, 40.0, places=4)
        self.assertAlmostEqual(self.slot.param_knobs[1].value, 50.0, places=4)
        self.assertEqual(self.window.worker.set_calls, [])
        self.assertEqual(self.window.worker.submit_calls, [])

    def test_user_dropdown_change_still_submits_unit_type(self):
        self.slot.apply(patch_for("StereoSquareChorus", {
            "Depth": 0.31, "Feedback": 0.22, "Freq": 0.13, "Pre": 0.54,
        }))
        self.slot.dropdown.set_selected(1)
        self.assertEqual(self.window.worker.submit_calls, [("unit_type", "FX2", "L6Flanger", False)])
        self.assertEqual(self.window.worker.set_calls, [])


if __name__ == "__main__":
    unittest.main()
