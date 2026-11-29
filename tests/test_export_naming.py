import queue
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import convert
from ui_modules.master_export import MasterExportMixin
from video_studio.timeline_engine import NLEProjectState


class _DummyVar:
    def __init__(self, value=""):
        self._val = value

    def get(self):
        return self._val

    def set(self, value):
        self._val = value


class _DummyWidget:
    def __init__(self, text=""):
        self._text = text

    def configure(self, **kwargs):
        if "text" in kwargs:
            self._text = kwargs["text"]

    def winfo_exists(self):
        return True

    def get(self, *_args):
        return self._text

    def delete(self, *_args):
        self._text = ""

    def insert(self, _idx, val):
        self._text = val


class _DummyThread:
    def __init__(self, target=None, args=(), daemon=True):
        self._target = target
        self._args = args
        self.captured_args = args

    def start(self):
        self._target(*self._args)

    def is_alive(self):
        return False


class _DummyExportApp(MasterExportMixin):
    def __init__(self, input_path: Path, output_dir: Path, clips):
        self.input_path = input_path
        self.output_dir = output_dir
        self.worker = None
        self.messages = queue.Queue()
        self.language_var = _DummyVar("العربية")
        self.export_scope_var = _DummyVar("separate")
        self.export_custom_name_var = _DummyVar("")
        self.entry_export_custom_name = _DummyWidget("")
        self.lbl_export_name_preview = _DummyWidget("")
        self.master_export_summary_var = _DummyVar("")
        self.btn_master_export = _DummyWidget("")
        self.progress = _DummyWidget("")
        self.progress_var = _DummyVar("")
        self.status_var = _DummyVar("")
        self.trim_start_var = _DummyVar("00:00")
        self.trim_end_var = _DummyVar("00:10")
        self.trim_aspect_var = _DummyVar("original")
        self.trim_color_var = _DummyVar(False)
        self.trim_remove_silence_var = _DummyVar(False)
        self.trim_burn_subs_var = _DummyVar(False)
        self.trim_logo_var = _DummyVar(False)
        self.trim_title_var = _DummyVar(False)
        self.export_opt_framing_var = _DummyVar(True)
        self.export_opt_timeline_var = _DummyVar(True)
        self.export_opt_overlays_var = _DummyVar(False)
        self.export_opt_audio_fx_var = _DummyVar(False)
        self.export_opt_transcript_files_var = _DummyVar(False)
        self.export_format_key = ".mp4"
        self.export_encoder_key = "auto"
        self.export_size_key = "Match Source"
        self.video_branding_config = {}
        self.media_duration = 100.0
        self.player_canvas_selected = None
        self.nle_project = NLEProjectState()
        self.nle_project.reset_for_media(input_path, 100.0)
        self.nle_project.clips = clips
        self.nle_project.recompute_timeline()

    def text(self, key, **kwargs):
        return key

    def selected_enhancement(self):
        return "none"

    def _clear_log(self):
        pass

    def _begin_operation(self, *_args, **_kwargs):
        pass

    def _append_log(self, *_args, **_kwargs):
        pass

    def _set_busy(self, *_args, **_kwargs):
        pass

    def _operation_canceled(self):
        return False

    def _format_time(self, sec):
        return f"00:{int(sec):02d}"


class ExportNamingTests(unittest.TestCase):
    def test_get_clip_custom_name_distinguishes_default_and_custom(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = Path(tmp) / "Lesson_22_Recording_Long_Name_Here.mp4"
            out_dir = Path(tmp) / "output"
            app = _DummyExportApp(inp, out_dir, [])

            self.assertEqual(app._get_clip_custom_name({"name": inp.stem[:28]}), "")
            self.assertEqual(app._get_clip_custom_name({"name": f"{inp.stem[:28]} #2"}), "")
            self.assertEqual(app._get_clip_custom_name({"name": "Clip 1"}), "")
            self.assertEqual(app._get_clip_custom_name({"name": "🔗 مقطع مدمج (2 أجزاء)"}), "")
            self.assertEqual(app._get_clip_custom_name({"name": "🔇 صمت"}), "")
            self.assertEqual(app._get_clip_custom_name({"name": f"{inp.stem[:28]} (Copy)"}), "")
            self.assertEqual(
                app._get_clip_custom_name(
                    {"name": f"{inp.stem[:28]} (بدون سكتات) (بدون سكتات) (بدون سكتات) (بدون سكتات) #10"}
                ),
                "",
            )
            self.assertEqual(
                app._get_clip_custom_name({"name": f"{inp.stem[:28]} (No Silences) #3"}),
                "",
            )

            self.assertEqual(app._get_clip_custom_name({"name": "المقدمة", "custom_name": True}), "المقدمة")
            self.assertEqual(app._get_clip_custom_name({"name": "Clip 1", "custom_name": True}), "Clip 1")
            self.assertEqual(app._get_clip_custom_name({"name": "شرح بدون علم"}), "شرح بدون علم")

    def test_batch_separate_export_10_custom_clips_no_extra_suffix_or_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = Path(tmp) / "source_video.mp4"
            inp.write_bytes(b"fake")
            out_dir = Path(tmp) / "output"
            clips = [
                {
                    "id": f"c{i}",
                    "name": f"مقطع_{i}",
                    "custom_name": True,
                    "src_start": float(i * 5),
                    "src_end": float(i * 5 + 4),
                    "tl_start": float(i * 5),
                    "speed": 1.0,
                }
                for i in range(1, 11)
            ]
            # Make clip #10 a compound merged clip with custom name too
            clips[9]["sub_clips"] = [
                {"id": "s1", "src_start": 45.0, "src_end": 47.0, "tl_start": 0.0, "speed": 1.0},
                {"id": "s2", "src_start": 48.0, "src_end": 50.0, "tl_start": 2.0, "speed": 1.0},
            ]

            app = _DummyExportApp(inp, out_dir, clips)
            app.export_custom_name_var.set("PrefixShouldNotBeAdded")
            app.entry_export_custom_name.insert("1.0", "PrefixShouldNotBeAdded")

            exported_names = []

            def fake_export(**kwargs):
                exported_names.append(Path(kwargs["output_path"]).name)
                return str(kwargs["output_path"])

            with patch.object(convert, "has_video_stream", return_value=True), \
                 patch.object(convert, "ffmpeg_executable", return_value=Path("ffmpeg")), \
                 patch.object(convert, "export_styled_video", side_effect=fake_export), \
                 patch("ui_modules.master_export.threading.Thread", _DummyThread):
                app.start_master_export()

            self.assertEqual(exported_names, [f"مقطع_{i}.mp4" for i in range(1, 11)])

    def test_single_custom_clip_in_all_and_selected_scope_no_extra(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = Path(tmp) / "source_video.mp4"
            inp.write_bytes(b"fake")
            out_dir = Path(tmp) / "output"
            clips = [
                {
                    "id": "c1",
                    "name": "الدرس الأول",
                    "custom_name": True,
                    "src_start": 0.0,
                    "src_end": 10.0,
                    "tl_start": 0.0,
                    "speed": 1.0,
                }
            ]
            for scope in ("all", "selected", "separate"):
                app = _DummyExportApp(inp, out_dir, [dict(clips[0])])
                app.export_scope_var.set(scope)
                app.player_canvas_selected = ("clip", 0)
                app._update_export_name_preview()
                self.assertIn("الدرس الأول.mp4", app.lbl_export_name_preview._text)

                exported_names = []

                def fake_export(**kwargs):
                    exported_names.append(Path(kwargs["output_path"]).name)
                    return str(kwargs["output_path"])

                with patch.object(convert, "has_video_stream", return_value=True), \
                     patch.object(convert, "ffmpeg_executable", return_value=Path("ffmpeg")), \
                     patch.object(convert, "export_styled_video", side_effect=fake_export), \
                     patch("ui_modules.master_export.threading.Thread", _DummyThread):
                    app.start_master_export()

                self.assertEqual(exported_names, ["الدرس الأول.mp4"], f"Failed for scope={scope}")

    def test_timeline_engine_preserves_custom_name_across_other_splits(self):
        nle = NLEProjectState()
        nle.reset_for_media(Path("video.mp4"), 30.0)
        nle.split_clip_at(10.0)
        nle.clips[0]["name"] = "مقدمة مخصصة"
        nle.clips[0]["custom_name"] = True

        # Splitting clip 1 must NOT overwrite clip 0's custom name with "#1"
        nle.split_clip_at(20.0)
        self.assertEqual(nle.clips[0]["name"], "مقدمة مخصصة")
        self.assertTrue(nle.clips[0].get("custom_name"))

    def test_auto_naming_from_clip_text_overlays_sequential(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = Path(tmp) / "source_video.mp4"
            inp.write_bytes(b"fake")
            out_dir = Path(tmp) / "output"
            clips = [
                {"id": "c1", "name": "Clip 1", "src_start": 0.0, "src_end": 10.0, "tl_start": 0.0, "tl_end": 10.0, "speed": 1.0},
                {"id": "c2", "name": "Clip 2", "src_start": 10.0, "src_end": 20.0, "tl_start": 10.0, "tl_end": 20.0, "speed": 1.0},
            ]
            app = _DummyExportApp(inp, out_dir, clips)
            app.nle_project.text_items = [
                {"id": "t1", "text": "الكلب كله نجس أم لعابه فقط؟ إليك الخلاصة الفقهية", "start_sec": 0.0, "end_sec": 10.0, "enabled": True},
                {"id": "t2", "text": "حكم تربية الكلاب في المنزل", "start_sec": 10.0, "end_sec": 20.0, "enabled": True},
            ]
            app._update_export_name_preview()
            self.assertIn("01 - الكلب كله نجس أم لعابه فقط؟ إليك الخلاصة الفقهية.mp4", app.lbl_export_name_preview._text)

            exported_names = []

            def fake_export(**kwargs):
                exported_names.append(Path(kwargs["output_path"]).name)
                return str(kwargs["output_path"])

            with patch.object(convert, "has_video_stream", return_value=True), \
                 patch.object(convert, "ffmpeg_executable", return_value=Path("ffmpeg")), \
                 patch.object(convert, "export_styled_video", side_effect=fake_export), \
                 patch("ui_modules.master_export.threading.Thread", _DummyThread):
                app.start_master_export()

            self.assertEqual(
                exported_names,
                [
                    "01 - الكلب كله نجس أم لعابه فقط؟ إليك الخلاصة الفقهية.mp4",
                    "02 - حكم تربية الكلاب في المنزل.mp4",
                ],
            )


if __name__ == "__main__":
    unittest.main()
