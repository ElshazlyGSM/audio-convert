"""
Video Branding, Text+ Cards & Timed RGBA Overlay Generator
Handles Logo watermarks, Title/Headline Banners, Text+ cards with rotation & opacity,
and time-bound FFmpeg overlay filter generation.
Developer: ahmed elshazly | Elshazly.gsm@gmail.com
"""

import os
import sys
from pathlib import Path
from typing import Optional, Tuple
from PIL import Image, ImageDraw, ImageFont
from .arabic_support import prepare_arabic_for_rendering
from .icons_library import apply_opacity_and_rotation

LOGO_POSITIONS = {
    "top_right": {
        "label_en": "Top Right",
        "label_ar": "أعلى اليمين",
        "expr": "W-w-{margin}:{margin}",
    },
    "top_left": {
        "label_en": "Top Left",
        "label_ar": "أعلى اليسار",
        "expr": "{margin}:{margin}",
    },
    "bottom_right": {
        "label_en": "Bottom Right",
        "label_ar": "أسفل اليمين",
        "expr": "W-w-{margin}:H-h-{margin}",
    },
    "bottom_left": {
        "label_en": "Bottom Left",
        "label_ar": "أسفل اليسار",
        "expr": "{margin}:H-h-{margin}",
    },
    "center": {
        "label_en": "Center",
        "label_ar": "في المنتصف",
        "expr": "(W-w)/2:(H-h)/2",
    },
}

BANNER_POSITIONS = {
    "top": {
        "label_en": "Top Banner (Reels Style)",
        "label_ar": "شريط علوي (شكل الريلز والشورتس)",
    },
    "bottom": {
        "label_en": "Bottom Banner",
        "label_ar": "شريط سفلي",
    },
}

BANNER_BG_COLORS = {
    "transparent": {"label_en": "None (Transparent)", "label_ar": "بدون خلفية (شفاف)", "rgba": (0, 0, 0, 0), "hex": ""},
    "black": {"label_en": "Dark Black", "label_ar": "أسود داكن", "rgba": (20, 20, 20, 235), "hex": "#141414"},
    "white": {"label_en": "Crisp White", "label_ar": "أبيض ناصع", "rgba": (255, 255, 255, 240), "hex": "#FFFFFF"},
    "navy": {"label_en": "Deep Navy", "label_ar": "كحلي داكن", "rgba": (10, 25, 47, 235), "hex": "#0A192F"},
    "red": {"label_en": "Crimson Red", "label_ar": "أحمر عنابي", "rgba": (139, 0, 0, 235), "hex": "#8B0000"},
    "gold": {"label_en": "Royal Gold", "label_ar": "ذهبي ملكي", "rgba": (218, 165, 32, 235), "hex": "#DAA520"},
    "emerald": {"label_en": "Emerald Green", "label_ar": "أخضر زمردي", "rgba": (14, 95, 60, 235), "hex": "#0E5F3C"},
    "gray": {"label_en": "Slate Gray", "label_ar": "رمادي معتم", "rgba": (45, 55, 72, 235), "hex": "#2D3748"},
}

BANNER_TEXT_COLORS = {
    "espresso": {"label_en": "Dark Brown", "label_ar": "بني داكن", "rgba": (55, 34, 18, 255), "hex": "#372212"},
    "black": {"label_en": "Pitch Black", "label_ar": "أسود نقي", "rgba": (15, 15, 15, 255), "hex": "#0F0F0F"},
    "charcoal": {"label_en": "Charcoal Gray", "label_ar": "رمادي فحمي", "rgba": (45, 45, 45, 255), "hex": "#2D2D2D"},
    "white": {"label_en": "Pure White", "label_ar": "أبيض ناصع", "rgba": (255, 255, 255, 255), "hex": "#FFFFFF"},
    "yellow": {"label_en": "Golden Yellow", "label_ar": "أصفر ذهبي", "rgba": (255, 215, 0, 255), "hex": "#FFD700"},
    "gold_warm": {"label_en": "Warm Gold", "label_ar": "ذهبي دافئ", "rgba": (230, 180, 50, 255), "hex": "#E6B432"},
    "lime": {"label_en": "Lime Green", "label_ar": "أخضر ليموني", "rgba": (57, 255, 20, 255), "hex": "#39FF14"},
    "cyan": {"label_en": "Cyan Blue", "label_ar": "أزرق سماوي", "rgba": (0, 220, 255, 255), "hex": "#00DCFF"},
    "orange": {"label_en": "Vibrant Orange", "label_ar": "برتقالي", "rgba": (255, 120, 0, 255), "hex": "#FF7800"},
    "red": {"label_en": "Bright Red", "label_ar": "أحمر ساطع", "rgba": (255, 65, 65, 255), "hex": "#FF4141"},
}

AVAILABLE_FONTS = [
    ("Cairo", "Cairo-Medium.ttf"),
    ("Cairo Bold", "Cairo-ExtraBold.ttf"),
    ("Alexandria", "Alexandria-Medium.ttf"),
    ("Alexandria Bold", "Alexandria-Bold.ttf"),
    ("IBM Plex Sans Arabic", "IBMPlexSansArabic-Bold.ttf"),
    ("Almarai", "Almarai-Bold.ttf"),
    ("Almarai ExtraBold", "Almarai-ExtraBold.ttf"),
    ("Readex Pro", "ReadexPro-Bold.ttf"),
    ("Tajawal", "Tajawal-Bold.ttf"),
    ("Lalezar", "Lalezar-Regular.ttf"),
    ("Noto Kufi Arabic", "NotoKufiArabic-Bold.ttf"),
    ("Amiri", "Amiri-Bold.ttf"),
    ("Noto Naskh Arabic", "NotoNaskhArabic-Bold.ttf"),
    ("Aref Ruqaa", "ArefRuqaa-Bold.ttf"),
    ("Segoe UI", "segoeuib.ttf"),
    ("Tahoma", "tahomabd.ttf"),
    ("Simplified Arabic", "simpbdo.ttf"),
    ("Traditional Arabic", "tradbdo.ttf"),
    ("Sakkal Majalla", "majallab.ttf"),
    ("Andalus", "andlso.ttf"),
    ("Al-Dhabi", "aldhabi.ttf"),
    ("Arabic Typesetting", "arabtype.ttf"),
    ("Arial", "arialbd.ttf"),
    ("Calibri", "calibrib.ttf"),
    ("Impact", "impact.ttf"),
    ("Trebuchet MS", "trebucbd.ttf"),
    ("Georgia", "georgiab.ttf"),
    ("Times New Roman", "timesbd.ttf"),
]

AVAILABLE_FONT_NAMES = [f[0] for f in AVAILABLE_FONTS]


def _get_font(font_name="Cairo", size=36):
    """
    Attempts to load a bold TrueType font from Windows font directory or LocalAppData, falling back cleanly.
    """
    if isinstance(font_name, (list, tuple)) and font_name:
        fn_clean = str(font_name[0]).strip()
    else:
        fn_clean = str(font_name or "Cairo").strip()

    # Sanitize tuple string e.g. "('Segoe UI', 'segoeuib.ttf')"
    if fn_clean.startswith("(") and "," in fn_clean:
        fn_clean = fn_clean.split(",")[0].strip("() '\"")

    font_dirs = [
        Path(__file__).resolve().parent.parent / "fonts",
        Path(os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Fonts")),
        Path("C:/Windows/Fonts"),
    ]
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        font_dirs.insert(0, Path(sys._MEIPASS) / "fonts")

    font_map = {k.lower(): v for k, v in AVAILABLE_FONTS}
    mapped_file = font_map.get(fn_clean.lower())

    # Pass 1: Search specifically for the requested font across all directories
    specific_files = []
    if mapped_file:
        specific_files.append(mapped_file)
    safe_name = fn_clean.lower().replace(" ", "")
    specific_files.extend([
        f"{fn_clean}-Medium.ttf",
        f"{fn_clean}-Bold.ttf",
        f"{fn_clean}-ExtraBold.ttf",
        f"{fn_clean}-SemiBold.ttf",
        f"{fn_clean}-Regular.ttf",
        f"{safe_name}b.ttf",
        f"{safe_name}.ttf",
        f"{fn_clean.lower()}.ttf",
        f"{fn_clean}.ttf",
    ])

    for sc in specific_files:
        for fd in font_dirs:
            p = fd / sc
            if p.exists():
                try:
                    return ImageFont.truetype(str(p), size=size)
                except Exception:
                    pass

    # Pass 2: Fallbacks
    fallback_candidates = [
        "Cairo-Medium.ttf",
        "Cairo-Bold.ttf",
        "Cairo-ExtraBold.ttf",
        "Amiri-Bold.ttf",
        "segoeuib.ttf",
        "segoeui.ttf",
        "tahomabd.ttf",
        "arialbd.ttf",
    ]
    for fc in fallback_candidates:
        for fd in font_dirs:
            p = fd / fc
            if p.exists():
                try:
                    return ImageFont.truetype(str(p), size=size)
                except Exception:
                    pass

    try:
        return ImageFont.load_default()
    except Exception:
        return None


def generate_title_banner_image(
    text,
    output_path,
    banner_style="top",
    bg_color_key="black",
    text_color_key="white",
    font_name="Segoe UI",
    video_w=1080,
    video_h=1920,
):
    """
    Generates a crystal clear banner image with anti-aliasing, rounded corners and title text.
    Returns: Path to generated PNG.
    """
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    text = (text or "").strip()
    if not text:
        return None
    # Normalize non-breaking / thin / special Unicode spaces (e.g. pasted from web/docs) to ASCII space
    for _sp_ch in ("\u00a0", "\u2002", "\u2003", "\u2004", "\u2005", "\u2006", "\u2007", "\u2008", "\u2009", "\u200a", "\u202f", "\u205f", "\u3000"):
        if _sp_ch in text:
            text = text.replace(_sp_ch, " ")

    banner_w = int(video_w * 0.92)
    banner_h = max(70, min(240, int(video_h * 0.075)))

    bg_info = BANNER_BG_COLORS.get(bg_color_key, BANNER_BG_COLORS["black"])
    fg_info = BANNER_TEXT_COLORS.get(text_color_key, BANNER_TEXT_COLORS["white"])
    bg_rgba = bg_info["rgba"]
    fg_rgba = fg_info["rgba"]

    border_rgba = (255, 215, 0, 200) if bg_color_key in ("black", "navy", "emerald") else (0, 0, 0, 100)

    font_size = max(24, min(64, int(banner_h * 0.44)))
    font = _get_font(font_name, font_size)
    display_text = prepare_arabic_for_rendering(text)

    img = Image.new("RGBA", (banner_w, banner_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    radius = min(20, banner_h // 4)
    draw.rounded_rectangle(
        [2, 2, banner_w - 3, banner_h - 3],
        radius=radius,
        fill=bg_rgba,
        outline=border_rgba,
        width=2,
    )

    try:
        bbox = draw.textbbox((0, 0), display_text, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
    except Exception:
        tw = len(display_text) * (font_size // 2)
        th = font_size

    tx = max(10, (banner_w - tw) // 2)
    ty = max(5, (banner_h - th) // 2 - 2)

    shadow_col = (0, 0, 0, 180) if bg_color_key != "black" else (0, 0, 0, 255)
    draw.text((tx + 2, ty + 2), display_text, fill=shadow_col, font=font)
    draw.text((tx, ty), display_text, fill=fg_rgba, font=font)

    img.save(str(output_path), "PNG")
    return output_path


def _parse_color(color_val, default=(255, 255, 255, 255), is_bg=False):
    """
    Parses color values cleanly from:
    - Preset name (e.g. 'espresso', 'black', 'white', 'transparent')
    - Hex code string (e.g. '#372212', '#ffffff')
    - RGBA or RGB tuple/list (e.g. (255, 255, 255, 255))
    """
    if not color_val:
        return (0, 0, 0, 0) if is_bg else default
    if isinstance(color_val, (tuple, list)) and len(color_val) in (3, 4):
        if len(color_val) == 3:
            return (int(color_val[0]), int(color_val[1]), int(color_val[2]), 255)
        return (int(color_val[0]), int(color_val[1]), int(color_val[2]), int(color_val[3]))
    cv_str = str(color_val).strip()
    if cv_str.lower() in ("transparent", "none", ""):
        return (0, 0, 0, 0)
    if is_bg and cv_str in BANNER_BG_COLORS:
        return BANNER_BG_COLORS[cv_str]["rgba"]
    if cv_str in BANNER_TEXT_COLORS:
        return BANNER_TEXT_COLORS[cv_str]["rgba"]
    if cv_str in BANNER_BG_COLORS:
        return BANNER_BG_COLORS[cv_str]["rgba"]
    if cv_str.startswith("#"):
        h = cv_str.lstrip("#")
        if len(h) == 3:
            try:
                return (int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16), 235 if is_bg else 255)
            except ValueError:
                pass
        elif len(h) == 6:
            try:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 235 if is_bg else 255)
            except ValueError:
                pass
        elif len(h) == 8:
            try:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16))
            except ValueError:
                pass
    return default


def render_text_card_pil(
    text: str,
    bg_color_key: str = "transparent",
    text_color_key: str = "white",
    font_size: int = 38,
    font_name: str = "Cairo",
    video_w: int = 1080,
    video_h: int = 1920,
    opacity: float = 1.0,
    rotation: float = 0.0,
    line_spacing: float = 1.0,
    word_spacing: float = 0.0,
    align: str = "center",
    stroke_width: int = 0,
    stroke_color: str = "#000000",
    shadow_offset: int = 0,
    shadow_color: str = "#000000",
    **_kwargs,
) -> Optional[Image.Image]:
    """
    Renders a Text+ card as a PIL RGBA Image (used for both live Viewer preview and PNG export).
    Features 2x supersampled vector rendering with Lanczos downsampling for crystal-clear Arabic typography,
    complete multi-line word-spacing and line-spacing controls, full-palette colors, alignment, and custom stroke/shadow.
    """
    text = (text or "").strip()
    if not text:
        return None
    # Normalize non-breaking / thin / special Unicode spaces (e.g. pasted from web/docs) to ASCII space
    for _sp_ch in ("\u00a0", "\u2002", "\u2003", "\u2004", "\u2005", "\u2006", "\u2007", "\u2008", "\u2009", "\u200a", "\u202f", "\u205f", "\u3000"):
        if _sp_ch in text:
            text = text.replace(_sp_ch, " ")

    fg_rgba = _parse_color(text_color_key, default=(255, 255, 255, 255))
    bg_rgba = _parse_color(bg_color_key, default=(0, 0, 0, 0), is_bg=True)
    stroke_rgba = _parse_color(stroke_color, default=(0, 0, 0, 220))
    shadow_rgba = _parse_color(shadow_color, default=(0, 0, 0, 150))
    is_transparent = (bg_rgba[3] == 0 or str(bg_color_key).lower() in ("transparent", "none", ""))

    # Calculate target font size proportional to video width
    scale_factor = max(0.08, min(4.0, float(video_w) / 1080.0))
    target_fs = max(4, min(300, int(round(float(font_size) * scale_factor))))

    # 2x supersampling for razor-sharp vector rendering & smooth anti-aliased curves
    SUPERSAMPLE = 2
    render_fs = target_fs * SUPERSAMPLE
    font = _get_font(font_name, render_fs)

    # Support multi-line text cleanly
    lines_raw = [ln.strip() for ln in text.splitlines() if ln.strip()] or [text]
    dummy_draw = ImageDraw.Draw(Image.new("RGBA", (10, 10)))

    extra_sp = int(round(float(word_spacing) * SUPERSAMPLE * scale_factor))
    base_sp_w = dummy_draw.textlength(" ", font=font)
    sp_w = max(2, int(round(base_sp_w)) + extra_sp)

    line_data = []
    for ln in lines_raw:
        sl = prepare_arabic_for_rendering(ln)
        if extra_sp != 0 and " " in sl:
            words = sl.split(" ")
            w_boxes = [dummy_draw.textbbox((0, 0), w, font=font) for w in words]
            w_widths = [int(round(dummy_draw.textlength(w, font=font))) for w in words]
            lw = sum(w_widths) + max(0, len(words) - 1) * sp_w
            lh = max(b[3] - b[1] for b in w_boxes)
            y_off = min(b[1] for b in w_boxes)
            line_data.append(("words", words, w_widths, w_boxes, lw, lh, y_off))
        else:
            bb = dummy_draw.textbbox((0, 0), sl, font=font)
            lw = bb[2] - bb[0]
            lh = bb[3] - bb[1]
            y_off = bb[1]
            line_data.append(("full", sl, lw, lh, y_off))

    max_lw = max(ld[-3] if ld[0] == "words" else ld[2] for ld in line_data)
    line_gap = max(2 * SUPERSAMPLE, int(render_fs * 0.25 * float(line_spacing)))
    total_th = sum(ld[-2] if ld[0] == "words" else ld[3] for ld in line_data) + line_gap * max(0, len(line_data) - 1)

    pad_x = (max(2, int(26 * scale_factor)) if not is_transparent else max(2, int(12 * scale_factor))) * SUPERSAMPLE
    pad_y = (max(2, int(16 * scale_factor)) if not is_transparent else max(2, int(8 * scale_factor))) * SUPERSAMPLE

    hi_w = max(32 * SUPERSAMPLE, max_lw + pad_x * 2)
    hi_h = max(22 * SUPERSAMPLE, total_th + pad_y * 2)

    img_hi = Image.new("RGBA", (hi_w, hi_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img_hi)

    if not is_transparent:
        border_rgba = (255, 215, 0, 210) if bg_color_key in ("black", "navy", "emerald") else None
        bw = max(1, int(round(2 * scale_factor))) * SUPERSAMPLE
        draw.rounded_rectangle(
            [bw, bw, hi_w - bw - 1, hi_h - bw - 1],
            radius=min(18 * SUPERSAMPLE, hi_h // 4),
            fill=bg_rgba,
            outline=border_rgba,
            width=bw,
        )

    lum = 0.299 * fg_rgba[0] + 0.587 * fg_rgba[1] + 0.114 * fg_rgba[2]
    is_dark_text = (lum < 110)
    sw_hi = int(round(float(stroke_width) * SUPERSAMPLE))
    sh_off_hi = int(round(float(shadow_offset) * SUPERSAMPLE))

    cur_y = pad_y
    for ld in line_data:
        if ld[0] == "words":
            _, words, w_widths, w_boxes, lw, lh, y_off = ld
            if align == "center":
                start_x = (hi_w - lw) // 2
            elif align == "right":
                start_x = hi_w - pad_x - lw
            else:
                start_x = pad_x

            # 1. Shadow pass
            if sh_off_hi > 0:
                cx = start_x + sh_off_hi
                for w, ww, wb in zip(words, w_widths, w_boxes):
                    draw.text((cx, cur_y - wb[1] + sh_off_hi), w, fill=shadow_rgba, font=font)
                    cx += ww + sp_w

            # 2. Text fill & stroke pass
            cx = start_x
            for w, ww, wb in zip(words, w_widths, w_boxes):
                ty = cur_y - wb[1]
                if sw_hi > 0:
                    draw.text((cx, ty), w, fill=fg_rgba, font=font, stroke_width=sw_hi, stroke_fill=stroke_rgba)
                elif is_transparent and not is_dark_text:
                    draw.text((cx, ty), w, fill=fg_rgba, font=font, stroke_width=max(1, SUPERSAMPLE // 2), stroke_fill=(0, 0, 0, 140))
                else:
                    draw.text((cx, ty), w, fill=fg_rgba, font=font)
                cx += ww + sp_w
            cur_y += lh + line_gap

        else:
            _, sl, lw, lh, y_off = ld
            if align == "center":
                tx = (hi_w - lw) // 2
            elif align == "right":
                tx = hi_w - pad_x - lw
            else:
                tx = pad_x
            ty = cur_y - y_off

            # 1. Shadow pass
            if sh_off_hi > 0:
                draw.text((tx + sh_off_hi, ty + sh_off_hi), sl, fill=shadow_rgba, font=font)

            # 2. Text fill & stroke pass
            if sw_hi > 0:
                draw.text((tx, ty), sl, fill=fg_rgba, font=font, stroke_width=sw_hi, stroke_fill=stroke_rgba)
            elif is_transparent and not is_dark_text:
                draw.text((tx, ty), sl, fill=fg_rgba, font=font, stroke_width=max(1, SUPERSAMPLE // 2), stroke_fill=(0, 0, 0, 140))
            else:
                draw.text((tx, ty), sl, fill=fg_rgba, font=font)
            cur_y += lh + line_gap

    card_w = max(16, hi_w // SUPERSAMPLE)
    card_h = max(12, hi_h // SUPERSAMPLE)
    img = img_hi.resize((card_w, card_h), Image.Resampling.LANCZOS)

    return apply_opacity_and_rotation(img, opacity=opacity, rotation_deg=rotation)


def generate_text_overlay_image(
    text,
    output_path,
    bg_color_key="transparent",
    text_color_key="white",
    font_size=38,
    font_name="Cairo",
    video_w=1080,
    video_h=1920,
    opacity=1.0,
    rotation=0.0,
    line_spacing=1.0,
    word_spacing=0.0,
    align="center",
    stroke_width=0,
    stroke_color="#000000",
    shadow_offset=0,
    shadow_color="#000000",
    **kwargs,
):
    """
    Generates a crystal clear, anti-aliased image card for a text overlay.
    Returns: (output_path, card_w, card_h)
    """
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img = render_text_card_pil(
        text=text,
        bg_color_key=bg_color_key,
        text_color_key=text_color_key,
        font_size=font_size,
        font_name=font_name,
        video_w=video_w,
        video_h=video_h,
        opacity=opacity,
        rotation=rotation,
        line_spacing=line_spacing,
        word_spacing=word_spacing,
        align=align,
        stroke_width=stroke_width,
        stroke_color=stroke_color,
        shadow_offset=shadow_offset,
        shadow_color=shadow_color,
        **kwargs,
    )
    if img is None:
        return None, 0, 0
    img.save(str(output_path), "PNG")
    return output_path, img.width, img.height


def build_timed_rgba_overlay_filter(
    image_path: Path,
    x_pct: float,
    y_pct: float,
    video_w: int,
    video_h: int,
    img_w: Optional[int] = None,
    img_h: Optional[int] = None,
    anchor: str = "center",
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    full_duration: bool = True,
    anim_in: str = "none",
    anim_out: str = "none",
    anim_dur: float = 0.5,
    anim_dur_in: Optional[float] = None,
    anim_dur_out: Optional[float] = None,
    stream_id: str = "ov_0",
    input_label: str = "v_in",
    output_label: str = "v_out",
) -> str:
    """
    Constructs a collision-free FFmpeg filter segment for any pre-rendered RGBA PNG overlay
    (Text+, Icon, Custom Image, or Logo) with optional timeline [start_sec, end_sec] gating
    and dynamic In/Out animations (Tilted Slide, Bounce, Pop, Spin, Gravity Drop, Fades).
    """
    image_path = Path(image_path).resolve()
    if not image_path.exists():
        return f"[{input_label}]null[{output_label}]"

    img_esc = str(image_path).replace("\\", "/").replace(":", r"\:")

    if anchor == "center" and img_w and img_h:
        x_base = f"{round(video_w * float(x_pct) - (img_w / 2.0))}"
        y_base = f"{round(video_h * float(y_pct) - (img_h / 2.0))}"
        x_px = int(round(video_w * float(x_pct) - (img_w / 2.0)))
        y_px = int(round(video_h * float(y_pct) - (img_h / 2.0)))
    else:
        x_base = f"{round(video_w * float(x_pct))}"
        y_base = f"{round(video_h * float(y_pct))}"
        x_px = int(round(video_w * float(x_pct)))
        y_px = int(round(video_h * float(y_pct)))

    anim_in_key = str(anim_in or "none").lower()
    anim_out_key = str(anim_out or "none").lower()
    dur = max(0.1, min(3.0, float(anim_dur or 0.5)))

    has_anim = (not full_duration) and (anim_in_key != "none" or anim_out_key != "none") and (start_sec is not None and end_sec is not None)

    if not has_anim:
        if img_w and img_h:
            x_px = max(-img_w + 16, min(video_w - 16, x_px))
            y_px = max(-img_h + 16, min(video_h - 16, y_px))
        else:
            x_px = max(0, min(video_w - 20, x_px))
            y_px = max(0, min(video_h - 20, y_px))

        enable_part = ""
        if not full_duration and start_sec is not None and end_sec is not None:
            s_val = max(0.0, float(start_sec))
            e_val = max(s_val + 0.05, float(end_sec))
            enable_part = f":enable='between(t,{s_val:.3f},{e_val:.3f})'"

        return (
            f"movie='{img_esc}':loop=0,setpts=N/(30*TB),format=rgba[{stream_id}];"
            f"[{input_label}][{stream_id}]overlay=x={x_px}:y={y_px}{enable_part}:format=auto:shortest=1[{output_label}]"
        )

    # Dynamic Animation Generation
    s = max(0.0, float(start_sec))
    e = max(s + 0.1, float(end_sec))
    d_in_v = float(anim_dur_in if anim_dur_in is not None else dur)
    d_out_v = float(anim_dur_out if anim_dur_out is not None else dur)
    dur_in = min(max(0.08, d_in_v), (e - s) * 0.49)
    dur_out = min(max(0.08, d_out_v), (e - s) * 0.49)
    s_out = e - dur_out

    movie_filters = ["format=rgba"]
    fade_in_str = f"fade=t=in:st={s:.3f}:d={dur_in:.3f}:alpha=1"
    fade_out_str = f"fade=t=out:st={s_out:.3f}:d={dur_out:.3f}:alpha=1"

    rot_exprs = []
    if anim_in_key == "tilt_slide_up":
        rot_exprs.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),(-12*PI/180)*(1-(t-{s:.3f})/{dur_in:.3f}),0)")
    elif anim_in_key == "tilt_slide_down":
        rot_exprs.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),(12*PI/180)*(1-(t-{s:.3f})/{dur_in:.3f}),0)")
    elif anim_in_key == "spin_in":
        rot_exprs.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),(-2*PI)*(1-(t-{s:.3f})/{dur_in:.3f}),0)")

    if anim_out_key == "tilt_slide_down":
        rot_exprs.append(f"if(between(t,{s_out:.3f},{e:.3f}),(12*PI/180)*((t-{s_out:.3f})/{dur_out:.3f}),0)")
    elif anim_out_key == "spin_out":
        rot_exprs.append(f"if(between(t,{s_out:.3f},{e:.3f}),(2*PI)*((t-{s_out:.3f})/{dur_out:.3f}),0)")

    if anim_in_key != "none":
        if anim_in_key == "flash":
            movie_filters.append(f"fade=t=in:st={s:.3f}:d={dur_in*0.25:.3f}:alpha=1")
        elif anim_in_key in ("fade", "tilt_slide_up", "tilt_slide_down", "slide_up", "slide_down",
                             "slide_left", "slide_right", "float_in", "bounce", "pop",
                             "zoom_in", "zoom_out", "dramatic_zoom", "spin_in", "drop_in", "glitch"):
            movie_filters.append(fade_in_str)

    if anim_out_key != "none":
        if anim_out_key == "flash":
            movie_filters.append(f"fade=t=out:st={s_out + dur_out*0.7:.3f}:d={dur_out*0.3:.3f}:alpha=1")
        elif anim_out_key in ("fade", "slide_down", "slide_up", "slide_left", "slide_right",
                              "tilt_slide_down", "shrink", "zoom_out", "spin_out", "drop_out"):
            movie_filters.append(fade_out_str)

    if rot_exprs:
        rot_sum = "+".join(rot_exprs)
        movie_filters.append(f"rotate='{rot_sum}':c=none")

    # Spatial Translation Offsets
    p_in = f"((t-{s:.3f})/{dur_in:.3f})"
    ease_in = f"(1-(1-{p_in})*(1-{p_in})*(1-{p_in}))"
    q_out = f"((t-{s_out:.3f})/{dur_out:.3f})"

    dx_parts = []
    dy_parts = []

    if anim_in_key == "tilt_slide_up":
        dy_parts.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),(1-{ease_in})*(0.22*H),0)")
        dx_parts.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),-(1-{ease_in})*(0.04*W),0)")
    elif anim_in_key == "tilt_slide_down":
        dy_parts.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),-(1-{ease_in})*(0.22*H),0)")
        dx_parts.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),-(1-{ease_in})*(0.04*W),0)")
    elif anim_in_key in ("slide_up", "slide_bottom"):
        dy_parts.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),(1-{ease_in})*(0.22*H),0)")
    elif anim_in_key in ("slide_down", "slide_top"):
        dy_parts.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),-(1-{ease_in})*(0.22*H),0)")
    elif anim_in_key in ("slide_left",):
        dx_parts.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),(1-{ease_in})*(0.30*W),0)")
    elif anim_in_key in ("slide_right",):
        dx_parts.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),-(1-{ease_in})*(0.30*W),0)")
    elif anim_in_key in ("float_in",):
        dy_parts.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),(1-{ease_in})*(0.08*H),0)")
    elif anim_in_key in ("bounce",):
        dy_parts.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),(1-{p_in})*sin({p_in}*7.85)*(-0.15*H)+(1-{p_in})*(1-{p_in})*(0.20*H),0)")
    elif anim_in_key in ("pop",):
        dy_parts.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),(1-{p_in})*(1-{p_in})*(0.12*H),0)")
    elif anim_in_key in ("drop_in",):
        dy_parts.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),-(1-{p_in})*(1-{p_in})*(0.45*H),0)")
    elif anim_in_key in ("glitch",):
        dx_parts.append(f"if(between(t,{s:.3f},{s+dur_in:.3f}),(1-{p_in})*18*sin({p_in}*60),0)")

    if anim_out_key in ("slide_down", "slide_bottom"):
        dy_parts.append(f"if(between(t,{s_out:.3f},{e:.3f}),({q_out}*{q_out})*(0.35*H),0)")
    elif anim_out_key in ("slide_up", "slide_top"):
        dy_parts.append(f"if(between(t,{s_out:.3f},{e:.3f}),-({q_out}*{q_out})*(0.35*H),0)")
    elif anim_out_key in ("slide_left",):
        dx_parts.append(f"if(between(t,{s_out:.3f},{e:.3f}),-({q_out}*{q_out})*(0.40*W),0)")
    elif anim_out_key in ("slide_right",):
        dx_parts.append(f"if(between(t,{s_out:.3f},{e:.3f}),({q_out}*{q_out})*(0.40*W),0)")
    elif anim_out_key in ("tilt_slide_down",):
        dy_parts.append(f"if(between(t,{s_out:.3f},{e:.3f}),({q_out}*{q_out})*(0.35*H),0)")
        dx_parts.append(f"if(between(t,{s_out:.3f},{e:.3f}),({q_out}*{q_out})*(0.04*W),0)")
    elif anim_out_key in ("drop_out",):
        dy_parts.append(f"if(between(t,{s_out:.3f},{e:.3f}),({q_out}*{q_out}*{q_out})*(0.50*H),0)")

    x_expr = x_base
    if dx_parts:
        x_expr += "+" + "+".join(dx_parts)

    y_expr = y_base
    if dy_parts:
        y_expr += "+" + "+".join(dy_parts)

    movie_str = ",".join(movie_filters)
    enable_part = f":enable='between(t,{s:.3f},{e:.3f})'"

    return (
        f"movie='{img_esc}':loop=0,setpts=N/(30*TB),{movie_str}[{stream_id}];"
        f"[{input_label}][{stream_id}]overlay=x='{x_expr}':y='{y_expr}':eval=frame{enable_part}:format=auto:shortest=1[{output_label}]"
    )


def build_logo_overlay_filter(
    logo_path,
    position="top_right",
    scale_ratio=0.15,
    opacity=1.0,
    margin=30,
    video_w=1080,
    video_h=1920,
    input_label="v_in",
    output_label="v_logo",
):
    """
    Constructs FFmpeg filter segment for Logo Watermark overlay.
    """
    logo_path = Path(logo_path).resolve()
    if not logo_path.exists():
        return f"[{input_label}]null[{output_label}]"

    logo_esc = str(logo_path).replace("\\", "/").replace(":", r"\:")
    target_w = max(48, min(400, int(video_w * scale_ratio)))
    pos_info = LOGO_POSITIONS.get(position, LOGO_POSITIONS["top_right"])
    xy_expr = pos_info["expr"].format(margin=margin)
    op_val = max(0.1, min(1.0, float(opacity)))
    sid = f"logo_{output_label}"

    return (
        f"movie='{logo_esc}',scale={target_w}:-1,format=rgba,"
        f"colorchannelmixer=aa={op_val}[{sid}];"
        f"[{input_label}][{sid}]overlay={xy_expr}:format=auto[{output_label}]"
    )


def build_title_banner_filter(
    banner_image_path,
    position="top",
    margin_y=None,
    video_w=1080,
    video_h=1920,
    input_label="v_in",
    output_label="v_banner",
):
    banner_path = Path(banner_image_path).resolve()
    if not banner_path.exists():
        return f"[{input_label}]null[{output_label}]"

    banner_esc = str(banner_path).replace("\\", "/").replace(":", r"\:")
    if margin_y is None:
        margin_y = max(40, int(video_h * 0.055)) if position == "top" else max(40, int(video_h * 0.075))
    y_expr = f"H-h-{margin_y}" if position == "bottom" else f"{margin_y}"
    sid = f"bnr_{output_label}"

    return (
        f"movie='{banner_esc}',format=rgba[{sid}];"
        f"[{input_label}][{sid}]overlay=(W-w)/2:{y_expr}:format=auto[{output_label}]"
    )


def build_free_logo_overlay_filter(
    logo_path,
    x_pct=0.85,
    y_pct=0.05,
    scale_ratio=0.15,
    opacity=1.0,
    video_w=1080,
    video_h=1920,
    input_label="v_in",
    output_label="v_logo",
    start_sec=None,
    end_sec=None,
    full_duration=True,
):
    logo_path = Path(logo_path).resolve()
    if not logo_path.exists():
        return f"[{input_label}]null[{output_label}]"

    logo_esc = str(logo_path).replace("\\", "/").replace(":", r"\:")
    target_w = max(32, min(int(video_w * 0.95), int(video_w * float(scale_ratio))))
    op_val = max(0.1, min(1.0, float(opacity)))

    x_px = max(0, min(video_w - target_w, int(video_w * float(x_pct))))
    y_px = max(0, min(video_h - 20, int(video_h * float(y_pct))))
    sid = f"flg_{output_label}"

    enable_part = ""
    if not full_duration and start_sec is not None and end_sec is not None:
        s_val = max(0.0, float(start_sec))
        e_val = max(s_val + 0.05, float(end_sec))
        enable_part = f":enable='between(t,{s_val:.3f},{e_val:.3f})'"

    return (
        f"movie='{logo_esc}',scale={target_w}:-1,format=rgba,"
        f"colorchannelmixer=aa={op_val}[{sid}];"
        f"[{input_label}][{sid}]overlay=x={x_px}:y={y_px}{enable_part}:format=auto[{output_label}]"
    )


def build_free_text_overlay_filter(
    image_path,
    x_pct=0.5,
    y_pct=0.1,
    video_w=1080,
    video_h=1920,
    card_w=None,
    card_h=None,
    input_label="v_in",
    output_label="v_text",
    start_sec=None,
    end_sec=None,
    full_duration=True,
):
    return build_timed_rgba_overlay_filter(
        image_path=Path(image_path),
        x_pct=x_pct,
        y_pct=y_pct,
        video_w=video_w,
        video_h=video_h,
        img_w=card_w,
        img_h=card_h,
        anchor="center",
        start_sec=start_sec,
        end_sec=end_sec,
        full_duration=full_duration,
        stream_id=f"txt_{output_label}",
        input_label=input_label,
        output_label=output_label,
    )
