"""
Overlay & Branding Templates Mixin for ClipCraft Studio
Allows users to save their timeline overlays (logos, text cards, images, icons, and audio)
as reusable presets/templates, and apply them to any newly loaded video in one click or automatically.

Developer: ahmed elshazly
Email: Elshazly.gsm@gmail.com
"""

import copy
import json
import time
from pathlib import Path
from tkinter import messagebox
from typing import Any, Dict, Optional, Tuple


class OverlayTemplatesMixin:
    """
    Mixin providing full template persistence and one-click application
    for multi-track timeline overlays (V4 Logo, V3 Text, V2 Media/Images, A2 Audio).
    """

    def _get_templates_file_path(self) -> Path:
        """Returns the path to the timeline_templates.json preset file."""
        try:
            import convert
            base_dir = getattr(convert, "APP_DIR", Path(__file__).resolve().parent.parent)
        except Exception:
            base_dir = Path(__file__).resolve().parent.parent
        presets_dir = base_dir / "presets"
        presets_dir.mkdir(parents=True, exist_ok=True)
        return presets_dir / "timeline_templates.json"

    def get_saved_overlay_templates(self) -> Dict[str, Any]:
        """Loads and returns all saved overlay templates as a dictionary {name: template_data}."""
        p = self._get_templates_file_path()
        templates: Dict[str, Any] = {}
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    templates = data
            except Exception:
                templates = {}

        # Fallback migration check from self.settings
        if not templates and hasattr(self, "settings") and isinstance(self.settings, dict):
            migrated = self.settings.get("overlay_templates")
            if isinstance(migrated, dict) and migrated:
                templates = dict(migrated)
                try:
                    p.write_text(json.dumps(templates, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception:
                    pass
        return templates

    def save_overlay_template(
        self,
        name: str,
        set_as_auto: bool = False,
        include_branding: bool = True,
        selected_refs=None,
    ) -> Tuple[bool, str]:
        """
        Saves timeline elements (logos on V4, texts on V3, media on V2, audio on A2)
        as a reusable template. If selected_refs is provided, only those selected overlay items are saved.
        """
        name = str(name or "").strip()
        is_ar = (getattr(self, "language_var", None) and self.language_var.get() == "العربية")
        if not name:
            return False, "يرجى كتابة اسم للقالب." if is_ar else "Please enter a template name."

        if not hasattr(self, "nle_project"):
            return False, "مشروع التايم لاين غير مهيأ." if is_ar else "Timeline project not initialized."

        if selected_refs:
            selected_set = set(selected_refs)
            logos = [
                copy.deepcopy(x)
                for idx, x in enumerate(getattr(self.nle_project, "logo_items", []))
                if ("V4", idx) in selected_set and x.get("enabled", True)
            ]
            texts = [
                copy.deepcopy(x)
                for idx, x in enumerate(getattr(self.nle_project, "text_items", []))
                if ("V3", idx) in selected_set and x.get("enabled", True)
            ]
            media = [
                copy.deepcopy(x)
                for idx, x in enumerate(getattr(self.nle_project, "media_items", []))
                if ("V2", idx) in selected_set and x.get("enabled", True)
            ]
            audio = [
                copy.deepcopy(x)
                for idx, x in enumerate(getattr(self.nle_project, "audio_items", []))
                if ("A2", idx) in selected_set and x.get("enabled", True)
            ]

            # If user selected items, but none were overlays (e.g. only video clips selected) or nothing matched, fallback to all overlays
            if not (logos or texts or media or audio):
                logos = [copy.deepcopy(x) for x in getattr(self.nle_project, "logo_items", []) if x.get("enabled", True)]
                texts = [copy.deepcopy(x) for x in getattr(self.nle_project, "text_items", []) if x.get("enabled", True)]
                media = [copy.deepcopy(x) for x in getattr(self.nle_project, "media_items", []) if x.get("enabled", True)]
                audio = [copy.deepcopy(x) for x in getattr(self.nle_project, "audio_items", []) if x.get("enabled", True)]
        else:
            logos = [copy.deepcopy(x) for x in getattr(self.nle_project, "logo_items", []) if x.get("enabled", True)]
            texts = [copy.deepcopy(x) for x in getattr(self.nle_project, "text_items", []) if x.get("enabled", True)]
            media = [copy.deepcopy(x) for x in getattr(self.nle_project, "media_items", []) if x.get("enabled", True)]
            audio = [copy.deepcopy(x) for x in getattr(self.nle_project, "audio_items", []) if x.get("enabled", True)]

        total_items = len(logos) + len(texts) + len(media) + len(audio)
        if total_items == 0:
            err = (
                "لا توجد عناصر (لوجو أو نصوص أو صور) لحفظها كقالب!\n\n"
                "حدد عناصر من التايم لاين أو أضف لوجو أو نص أو صورة أولاً ثم احفظ القالب."
                if is_ar else
                "No overlay items (logo, text, or image) found to save!\n\n"
                "Please select or add overlay items to the timeline first."
            )
            return False, err

        # Clean item keys for clean serializable storage
        for item_list in (logos, texts, media, audio):
            for it in item_list:
                it.pop("surface", None)
                it.pop("_cache", None)

        b_cfg = getattr(self, "video_branding_config", {}) if include_branding else {}
        aspect_ratio = b_cfg.get("aspect_ratio", "original") if include_branding else "original"
        fit_mode = b_cfg.get("fit_mode", "crop") if include_branding else "crop"

        template_entry = {
            "name": name,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "items_count": total_items,
            "logo_items": logos,
            "text_items": texts,
            "media_items": media,
            "audio_items": audio,
            "aspect_ratio": aspect_ratio,
            "fit_mode": fit_mode,
        }

        templates = self.get_saved_overlay_templates()
        templates[name] = template_entry

        p = self._get_templates_file_path()
        try:
            p.write_text(json.dumps(templates, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            return False, f"فشل حفظ القالب: {exc}" if is_ar else f"Failed to save template: {exc}"

        if set_as_auto:
            self.set_auto_apply_template(name)

        sel_tag = " المحددة" if selected_refs else ""
        succ_msg = (
            f"🎉 تم حفظ عناصر القالب{sel_tag} باسم [{name}] بنجاح!\n\n"
            f"يتضمن: {len(logos)} لوجو | {len(texts)} نصوص | {len(media)} صور/أيقونات."
            if is_ar else
            f"🎉 Template [{name}] saved successfully!\n\n"
            f"Includes: {len(logos)} Logo(s) | {len(texts)} Text(s) | {len(media)} Image(s)."
        )
        return True, succ_msg

    def apply_overlay_template(
        self,
        template_data_or_name: Any,
        replace_existing: bool = True,
        notify: bool = True,
        is_auto: bool = False,
    ) -> bool:
        """
        Applies a saved template's overlays onto the currently loaded video timeline.
        Automatically scales full_duration elements to match the current video's total duration!
        """
        is_ar = (getattr(self, "language_var", None) and self.language_var.get() == "العربية")

        if isinstance(template_data_or_name, str):
            templates = self.get_saved_overlay_templates()
            t_data = templates.get(template_data_or_name)
            if not t_data:
                if notify:
                    messagebox.showwarning(
                        self.text("app_title"),
                        f"القالب [{template_data_or_name}] غير موجود." if is_ar else f"Template [{template_data_or_name}] not found."
                    )
                return False
        elif isinstance(template_data_or_name, dict):
            t_data = template_data_or_name
        else:
            return False

        if not hasattr(self, "nle_project"):
            return False

        tot_dur = max(1.0, float(getattr(self, "media_duration", 0) or self._edited_total_duration() or 60.0))

        # Push undo so user can freely Ctrl+Z back
        self.nle_project.push_undo()

        if replace_existing:
            self.nle_project.logo_items.clear()
            self.nle_project.text_items.clear()
            self.nle_project.media_items.clear()
            if hasattr(self.nle_project, "audio_items"):
                self.nle_project.audio_items.clear()

        added_counts = {"logo": 0, "text": 0, "media": 0, "audio": 0}

        # 1. Logos (Track V4)
        for raw_logo in t_data.get("logo_items", []):
            logo = copy.deepcopy(raw_logo)
            logo["id"] = self.nle_project.next_id("v4")
            p_str = logo.get("path", "")
            if p_str and not Path(p_str).is_file():
                # If path changed or moved, still keep placeholder if possible
                pass
            is_full = bool(logo.get("full_duration", True)) or float(logo.get("end_sec", 0.0)) >= tot_dur or float(logo.get("end_sec", 0.0)) <= 0.0
            if is_full:
                logo["start_sec"] = 0.0
                logo["end_sec"] = round(tot_dur, 2)
                logo["full_duration"] = True
            else:
                logo["start_sec"] = min(tot_dur, float(logo.get("start_sec", 0.0)))
                logo["end_sec"] = min(tot_dur, float(logo.get("end_sec", tot_dur)))
                logo["full_duration"] = False
            self.nle_project.logo_items.append(logo)
            self.nle_project.track_enabled["V4"] = True
            if hasattr(self, "trim_logo_var"):
                self.trim_logo_var.set(True)
            if hasattr(self, "video_branding_config") and isinstance(self.video_branding_config, dict):
                self.video_branding_config["logo_enabled"] = True
                if p_str:
                    self.video_branding_config["logo_path"] = p_str
            added_counts["logo"] += 1

        # 2. Text Overlays (Track V3)
        for raw_text in t_data.get("text_items", []):
            text_it = copy.deepcopy(raw_text)
            text_it["id"] = self.nle_project.next_id("v3")
            is_full = bool(text_it.get("full_duration", True)) or float(text_it.get("end_sec", 0.0)) >= tot_dur or float(text_it.get("end_sec", 0.0)) <= 0.0
            if is_full:
                text_it["start_sec"] = 0.0
                text_it["end_sec"] = round(tot_dur, 2)
                text_it["full_duration"] = True
            else:
                text_it["start_sec"] = min(tot_dur, float(text_it.get("start_sec", 0.0)))
                text_it["end_sec"] = min(tot_dur, float(text_it.get("end_sec", tot_dur)))
                text_it["full_duration"] = False
            self.nle_project.text_items.append(text_it)
            self.nle_project.track_enabled["V3"] = True
            if hasattr(self, "trim_title_var"):
                self.trim_title_var.set(True)
            if hasattr(self, "video_branding_config") and isinstance(self.video_branding_config, dict):
                self.video_branding_config["title_enabled"] = True
            added_counts["text"] += 1

        # 3. Media Overlays (Track V2 - Icons & Images)
        for raw_media in t_data.get("media_items", []):
            media_it = copy.deepcopy(raw_media)
            media_it["id"] = self.nle_project.next_id("v2")
            is_full = bool(media_it.get("full_duration", False))
            if is_full:
                media_it["start_sec"] = 0.0
                media_it["end_sec"] = round(tot_dur, 2)
                media_it["full_duration"] = True
            else:
                media_it["start_sec"] = min(tot_dur, float(media_it.get("start_sec", 0.0)))
                media_it["end_sec"] = min(tot_dur, float(media_it.get("end_sec", tot_dur)))
            self.nle_project.media_items.append(media_it)
            self.nle_project.track_enabled["V2"] = True
            added_counts["media"] += 1

        # 4. Audio Items (Track A2)
        if hasattr(self.nle_project, "audio_items"):
            for raw_aud in t_data.get("audio_items", []):
                aud_it = copy.deepcopy(raw_aud)
                aud_it["id"] = self.nle_project.next_id("a2")
                self.nle_project.audio_items.append(aud_it)
                self.nle_project.track_enabled["A2"] = True
                added_counts["audio"] += 1

        # Auto-enable overlays export flag
        if hasattr(self, "export_opt_overlays_var"):
            self.export_opt_overlays_var.set(True)

        # Refresh project & UI
        self.nle_project.recompute_timeline()
        if hasattr(self, "_overlay_pil_cache"):
            self._overlay_pil_cache.clear()
        if hasattr(self, "davinci_timeline"):
            self.davinci_timeline.redraw()
        if hasattr(self, "_show_studio_canvas"):
            self._show_studio_canvas()
        if hasattr(self, "_refresh_master_export_summary"):
            self._refresh_master_export_summary()
        self._save_settings()

        tpl_name = t_data.get("name", "قالب العناصر" if is_ar else "Overlays Template")
        tot_added = sum(added_counts.values())

        # Notify via HUD toast on the timeline
        if hasattr(self, "davinci_timeline") and hasattr(self.davinci_timeline, "set_hud_toast"):
            action_tag = "تلقائياً" if is_auto else "بنجاح"
            toast = f"⭐ تم تطبيق قالب [{tpl_name}] {action_tag} ({tot_added} عناصر)" if is_ar else f"⭐ Template [{tpl_name}] applied ({tot_added} items)"
            self.davinci_timeline.set_hud_toast(toast)

        if notify and not is_auto:
            msg = (
                f"🎉 تم تطبيق قالب [{tpl_name}] بنجاح!\n\n"
                f"تمت إضافة: {added_counts['logo']} لوجو | {added_counts['text']} نصوص | {added_counts['media']} صور/أيقونات.\n"
                f"وتم ضبط مدتها تلقائياً لتناسب طول الفيديو الحالي ({tot_dur:.1f} ثانية)."
                if is_ar else
                f"🎉 Template [{tpl_name}] applied successfully!\n\n"
                f"Added: {added_counts['logo']} Logo(s) | {added_counts['text']} Text(s) | {added_counts['media']} Image(s).\n"
                f"Durations automatically scaled to match this video ({tot_dur:.1f}s)."
            )
            messagebox.showinfo(self.text("app_title"), msg)

        return True

    def delete_overlay_template(self, name: str) -> bool:
        """Deletes a saved template by name."""
        templates = self.get_saved_overlay_templates()
        if name in templates:
            del templates[name]
            p = self._get_templates_file_path()
            try:
                p.write_text(json.dumps(templates, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass

            if self.get_auto_apply_template() == name:
                self.set_auto_apply_template("")
            return True
        return False

    def get_auto_apply_template(self) -> str:
        """Returns the name of the template set to automatically apply on new video import, or ''."""
        if hasattr(self, "settings") and isinstance(self.settings, dict):
            return str(self.settings.get("auto_apply_timeline_template", "")).strip()
        return ""

    def set_auto_apply_template(self, name: str):
        """Sets or clears the auto-apply template for new videos."""
        if hasattr(self, "settings") and isinstance(self.settings, dict):
            self.settings["auto_apply_timeline_template"] = str(name or "").strip()
            self._save_settings()

    def _auto_apply_default_template_if_set(self):
        """Called automatically after loading a new video if a default template is set."""
        tpl_name = self.get_auto_apply_template()
        if not tpl_name:
            return
        templates = self.get_saved_overlay_templates()
        if tpl_name in templates:
            self.apply_overlay_template(tpl_name, replace_existing=True, notify=False, is_auto=True)

    def open_overlay_templates_dialog(self, selected_refs=None):
        """Opens the full Overlay & Branding Templates Management Dialog."""
        try:
            from ui_dialogs.overlay_templates_dialog import OverlayTemplatesDialog
            dlg = OverlayTemplatesDialog(self, selected_refs=selected_refs)
            dlg.focus_set()
        except Exception as exc:
            is_ar = (getattr(self, "language_var", None) and self.language_var.get() == "العربية")
            messagebox.showerror(
                self.text("app_title"),
                f"تعذر فتح نافذة القوالب: {exc}" if is_ar else f"Cannot open templates dialog: {exc}"
            )
