"""Amp model 0x03 events update the category/character pickers immediately (no amp needed)."""

import unittest
from types import SimpleNamespace

from thr2.client import AMP_NAMES

try:
    from thr2.gui.knob import StepSetting
    from thr2.gui.window import CATEGORIES, CHARACTERS, THRWindow
except ImportError:
    THRWindow = None


class FakeWorker:
    def __init__(self):
        self.set_calls = []
        self.submit_calls = []

    def set_param(self, *args):
        self.set_calls.append(args)

    def submit(self, *args):
        self.submit_calls.append(args)


class FakeAmpWindow:
    def __init__(self):
        self.prefs = {}
        self.bindings = {}
        self.worker = FakeWorker()
        self.steps = StepSetting(1)
        self.state = None
        self._syncing = False

    def bind(self, key, update):
        self.bindings.setdefault(key, []).append(update)

    def _amp_changed(self, *args):
        return THRWindow._amp_changed(self, *args)

    def _cab_changed(self, *args):
        pass

    def _keep_changed(self, *args):
        pass

    def _set_cab(self, _value):
        pass

    def _set_amp_type(self, value):
        return THRWindow._set_amp_type(self, value)


def deliver(window, unit, param, value):
    THRWindow._on_event(window, SimpleNamespace(unit=unit, param=param, value=value))


@unittest.skipIf(THRWindow is None, "PyGObject not installed")
class AmpPickerTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeAmpWindow()
        THRWindow._build_amp(self.window)

    def test_build_amp_binds_type_event(self):
        self.assertEqual(len(self.window.bindings[("Amp", "type")]), 1)

    def test_type_event_updates_category_and_character_immediately(self):
        deliver(self.window, "Amp", "type", "THR30_Blondie")
        self.assertEqual(CATEGORIES[self.window.category.get_selected()], "Lead")
        self.assertEqual(self.window.character.get_active_name(), "Boutique")
        self.assertEqual(self.window.worker.submit_calls, [])
        self.assertEqual(self.window.worker.set_calls, [])

        for symbol in ("THR30_FLead", "THR10C_Mini", "THR10C_BJunior2",
                       "THR10X_South", "THR10_Bass_Mesa"):
            deliver(self.window, "Amp", "type", symbol)
            category, character = AMP_NAMES[symbol].split(" / ")
            self.assertEqual(CATEGORIES[self.window.category.get_selected()], category)
            self.assertEqual(self.window.character.get_active_name(), character)
        self.assertEqual(self.window.worker.submit_calls, [])
        self.assertFalse(self.window._syncing)

    def test_same_category_character_change_updates_without_writeback(self):
        deliver(self.window, "Amp", "type", "THR30_Blondie")
        deliver(self.window, "Amp", "type", "THR10_Lead")
        self.assertEqual(CATEGORIES[self.window.category.get_selected()], "Lead")
        self.assertEqual(self.window.character.get_active_name(), "Classic")
        self.assertEqual(self.window.worker.submit_calls, [])

    def test_unknown_or_non_string_type_is_ignored(self):
        deliver(self.window, "Amp", "type", "THR10C_Mini")
        before = (self.window.category.get_selected(), self.window.character.get_active_name())
        for bad in ("THR99_NoSuch", "", None, 123):
            deliver(self.window, "Amp", "type", bad)
            self.assertEqual(
                (self.window.category.get_selected(), self.window.character.get_active_name()),
                before,
            )
        self.assertEqual(self.window.worker.submit_calls, [])
        self.assertFalse(self.window._syncing)

    def test_all_known_amp_symbols_are_mapped(self):
        for symbol, label in AMP_NAMES.items():
            self.window._set_amp_type(symbol)
            category, character = label.split(" / ")
            self.assertIn(category, CATEGORIES)
            self.assertIn(character, CHARACTERS)
            self.assertEqual(CATEGORIES[self.window.category.get_selected()], category)
            self.assertEqual(self.window.character.get_active_name(), character)
        self.assertEqual(self.window.worker.submit_calls, [])

    def test_user_picker_change_still_submits_unit_type(self):
        deliver(self.window, "Amp", "type", "THR10C_Mini")
        self.window.category.set_selected(CATEGORIES.index("Special"))
        self.assertEqual(self.window.worker.submit_calls,
                         [("unit_type", "Amp", "THR10X_South", True)])
        self.assertEqual(self.window.worker.set_calls, [])


if __name__ == "__main__":
    unittest.main()
