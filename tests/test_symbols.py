"""Integrity checks for the bundled THR10II Wireless symbol table (no amp needed)."""

import json
import unittest

from thr2 import client
from thr2.client import AMP_NAMES

try:
    from thr2.gui.window import EFFECT_PARAMS, EFFECT_TYPES
except ImportError:
    EFFECT_PARAMS = EFFECT_TYPES = None


class BundledSymbolsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = client.BUNDLED_SYMBOL_DIR / client.COMPAT_SYMBOL_FILE
        cls.names = json.loads(cls.path.read_text())

    def test_table_integrity_and_anchors(self):
        self.assertEqual(len(self.names), 373)
        self.assertEqual(len(set(self.names)), 373)
        self.assertTrue(all(isinstance(name, str) and name for name in self.names))
        self.assertEqual(self.names[0], "7BandSpkEq")
        self.assertEqual(self.names[113], "THR10C_Mini")
        self.assertEqual(self.names[189], "RedComp")
        self.assertEqual(self.names[268], "Amp")
        self.assertEqual(self.names[316], "GuitarProc")
        self.assertEqual(self.names[372], "SHIFT")

    def test_code_symbol_references_are_present(self):
        table = set(self.names)
        self.assertEqual(set(AMP_NAMES) - table, set())
        effect_models = {
            "RedComp", "StereoSquareChorus", "L6Flanger", "Phaser", "BiasTremolo",
            "TapeEcho", "L6DigitalDelay", "StandardSpring", "LargePlate1",
            "ReallyLargeHall", "SmallRoom1",
        }
        self.assertEqual(effect_models - table, set())
        if EFFECT_PARAMS is not None:
            self.assertEqual(set(EFFECT_PARAMS) - table, set())
            self.assertEqual({symbol for types in EFFECT_TYPES.values() for symbol, _ in types} - table, set())

    def test_notice_is_bundled(self):
        notice = client.BUNDLED_SYMBOL_DIR / "NOTICE.md"
        text = notice.read_text()
        self.assertIn("MIT License", text)
        self.assertIn("hnikolov/THRII_USB_Pedal", text)


if __name__ == "__main__":
    unittest.main()
