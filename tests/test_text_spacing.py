import unittest
from video_studio.branding import render_text_card_pil


class TestTextSpacing(unittest.TestCase):
    def test_cairo_bold_word_and_line_spacing(self):
        txt_single = "بيع وشراء الكلاب: حلال أم حرام؟"
        im0 = render_text_card_pil(
            txt_single,
            font_name="Cairo Bold",
            font_size=48,
            video_w=1080,
            video_h=1920,
            word_spacing=0.0,
        )
        im10 = render_text_card_pil(
            txt_single,
            font_name="Cairo Bold",
            font_size=48,
            video_w=1080,
            video_h=1920,
            word_spacing=10.0,
        )
        self.assertIsNotNone(im0)
        self.assertIsNotNone(im10)
        self.assertGreater(im10.width, im0.width)

        txt_multi = "بيع وشراء الكلاب:\nحلال أم حرام؟"
        im_l1 = render_text_card_pil(
            txt_multi,
            font_name="Cairo Bold",
            font_size=48,
            video_w=1080,
            video_h=1920,
            line_spacing=1.0,
        )
        im_l2 = render_text_card_pil(
            txt_multi,
            font_name="Cairo Bold",
            font_size=48,
            video_w=1080,
            video_h=1920,
            line_spacing=2.0,
        )
        self.assertIsNotNone(im_l1)
        self.assertIsNotNone(im_l2)
        self.assertGreater(im_l2.height, im_l1.height)

    def test_nbsp_normalized_for_word_spacing(self):
        # Text pasted from web/Word with NBSP (\u00a0) should still respect word_spacing
        txt_nbsp = "بيع\u00a0وشراء\u00a0الكلاب:\u00a0حلال"
        im0 = render_text_card_pil(txt_nbsp, font_name="Cairo Bold", font_size=48, video_w=1080, video_h=1920, word_spacing=0.0)
        im15 = render_text_card_pil(txt_nbsp, font_name="Cairo Bold", font_size=48, video_w=1080, video_h=1920, word_spacing=15.0)
        self.assertGreater(im15.width, im0.width)


if __name__ == "__main__":
    unittest.main()
