import unittest
import tkinter as tk
from unittest.mock import MagicMock
from ui_modules.bidi_text import BidiCanvasText
from ui_dialogs.nle_timeline_widget import DaVinciTimelinePanel
from video_studio.timeline_engine import NLEProjectState


class ThemeStylingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
            cls.root.withdraw()
            cls.tk_available = True
        except Exception:
            cls.tk_available = False

    @classmethod
    def tearDownClass(cls):
        if cls.tk_available and cls.root:
            try:
                cls.root.destroy()
            except Exception:
                pass

    def setUp(self):
        if not self.tk_available:
            self.skipTest("Tkinter display not available")

    def test_bidi_text_theme_switching(self):
        txt = BidiCanvasText(self.root, is_dark=True)
        self.assertEqual(txt.bg, "#252b36")
        self.assertEqual(txt.fg, "#f0f6fc")

        txt.set_theme(is_dark=False)
        self.assertEqual(txt.bg, "#ffffff")
        self.assertEqual(txt.fg, "#1f2328")

        txt.set_theme(is_dark=True)
        self.assertEqual(txt.bg, "#252b36")
        self.assertEqual(txt.fg, "#f0f6fc")
        txt.destroy()

    def test_davinci_timeline_theme_switching(self):
        nle = NLEProjectState()
        nle.reset_for_media(None, 60.0)

        panel = DaVinciTimelinePanel(
            self.root,
            nle,
            is_ar_fn=lambda: True,
            on_scrub=lambda s, fin: None,
            on_select=lambda ref: None,
            on_modified=lambda: None,
            on_add_element=lambda k, t: None,
        )
        # Apply dark mode
        panel.apply_theme(is_dark=True)
        self.assertTrue(panel.is_dark)
        self.assertEqual(panel.bar.cget("bg"), "#161920")
        self.assertEqual(panel.canvas.cget("bg"), "#11141a")

        # Apply light mode
        panel.apply_theme(is_dark=False)
        self.assertFalse(panel.is_dark)
        self.assertEqual(panel.bar.cget("bg"), "#e8ecf2")
        self.assertEqual(panel.canvas.cget("bg"), "#f6f8fa")

        # Re-apply dark mode
        panel.apply_theme(is_dark=True)
        self.assertTrue(panel.is_dark)
        self.assertEqual(panel.bar.cget("bg"), "#161920")
        self.assertEqual(panel.canvas.cget("bg"), "#11141a")
        panel.destroy()


if __name__ == "__main__":
    unittest.main()
