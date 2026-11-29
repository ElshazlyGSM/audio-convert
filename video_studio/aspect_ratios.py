"""
Aspect Ratio, Canvas Dimensions & DaVinci-Style Transform Engine
Supports Reels/Shorts (9:16), Landscape (16:9), Square (1:1), Portrait (4:5), and Classic (4:3),
with full interactive Zoom, Position X (Left/Right), Position Y (Up/Down), and Horizontal Flip.
Developer: ahmed elshazly | Elshazly.gsm@gmail.com
"""

import math
from PIL import Image

ASPECT_RATIOS = {
    "original": {
        "label_en": "Keep Original",
        "label_ar": "نفس أبعاد ونسبة الفيديو الأصلي",
        "w": None,
        "h": None,
        "ratio": None,
    },
    "9:16": {
        "label_en": "9:16 (Reels / TikTok / Shorts - 1080x1920)",
        "label_ar": "9:16 (ريلز / تيك توك / شورتس - 1080×1920)",
        "w": 1080,
        "h": 1920,
        "ratio": 9 / 16,
    },
    "16:9": {
        "label_en": "16:9 (YouTube / Widescreen - 1920x1080)",
        "label_ar": "16:9 (يوتيوب وشاشات العرض - 1920×1080)",
        "w": 1920,
        "h": 1080,
        "ratio": 16 / 9,
    },
    "1:1": {
        "label_en": "1:1 (Instagram / Facebook Square - 1080x1080)",
        "label_ar": "1:1 (مربع إنستغرام وفيسبوك - 1080×1080)",
        "w": 1080,
        "h": 1080,
        "ratio": 1.0,
    },
    "4:5": {
        "label_en": "4:5 (Instagram Portrait Feed - 1080x1350)",
        "label_ar": "4:5 (عمودي إنستغرام بورتريت - 1080×1350)",
        "w": 1080,
        "h": 1350,
        "ratio": 4 / 5,
    },
    "4:3": {
        "label_en": "4:3 (Standard Classic - 1440x1080)",
        "label_ar": "4:3 (كلاسيكي تقليدي - 1440×1080)",
        "w": 1440,
        "h": 1080,
        "ratio": 4 / 3,
    },
}

FIT_MODES = {
    "crop": {
        "label_en": "Fill & Crop",
        "label_ar": "ملء وتعبئة الكادر (Fill / Crop)",
    },
    "blur": {
        "label_en": "Blur Background",
        "label_ar": "خلفية ضبابية (Blur)",
    },
    "pad": {
        "label_en": "Fit / Letterbox",
        "label_ar": "احتواء كامل (Fit / Letterbox)",
    },
}


def _even(val: int, minimum: int = 2) -> int:
    v = max(minimum, int(round(val)))
    return v - (v % 2) if v > minimum else minimum


def get_aspect_ratio_dimensions(target_ratio="original", in_w=1920, in_h=1080):
    """
    Returns (out_w, out_h) for target aspect ratio based on input dimensions.
    """
    try:
        in_w = int(in_w) if in_w else 1920
        in_h = int(in_h) if in_h else 1080
    except (ValueError, TypeError):
        in_w, in_h = 1920, 1080

    if target_ratio not in ASPECT_RATIOS or target_ratio == "original":
        return _even(in_w), _even(in_h)

    preset = ASPECT_RATIOS[target_ratio]
    pref_w = preset["w"]
    pref_h = preset["h"]

    # Adapt resolution if input is lower resolution (e.g. 720p or 480p)
    if in_h and in_h < 800 and pref_h > 1280:
        scale_down = max(0.5, in_h / 1080.0)
        out_w = _even(pref_w * scale_down)
        out_h = _even(pref_h * scale_down)
        return out_w, out_h

    return pref_w, pref_h


def compute_video_transform_geometry(
    in_w: float,
    in_h: float,
    canvas_w: float,
    canvas_h: float,
    fit_mode: str = "crop",
    zoom: float = 1.0,
    pan_x: float = 0.0,
    pan_y: float = 0.0,
    clamp_edges: bool = True,
    force_even: bool = False,
):
    """
    Computes exact transformed foreground video dimensions and top-left placement
    on (canvas_w, canvas_h).
    - zoom = 1.0 in 'crop' mode fills the entire canvas cleanly (like DaVinci Resolve).
    - pan_x, pan_y are normalized offsets relative to canvas_w, canvas_h
      (+pan_x shifts image right, -pan_x shifts image left; +pan_y shifts down, -pan_y shifts up).
    Returns: (scaled_w, scaled_h, vid_x, vid_y)
    """
    in_w = max(2.0, float(in_w or 1920))
    in_h = max(2.0, float(in_h or 1080))
    canvas_w = max(2.0, float(canvas_w or 1080))
    canvas_h = max(2.0, float(canvas_h or 1920))
    zoom = max(0.15, min(5.0, float(zoom if zoom is not None else 1.0)))
    pan_x = float(pan_x if pan_x is not None else 0.0)
    pan_y = float(pan_y if pan_y is not None else 0.0)

    if fit_mode == "crop":
        base_scale = max(canvas_w / in_w, canvas_h / in_h)
    else:
        base_scale = min(canvas_w / in_w, canvas_h / in_h)

    eff_scale = base_scale * zoom
    raw_sw = in_w * eff_scale
    raw_sh = in_h * eff_scale

    if force_even:
        scaled_w = _even(raw_sw, 2)
        scaled_h = _even(raw_sh, 2)
    else:
        scaled_w = max(2.0, raw_sw)
        scaled_h = max(2.0, raw_sh)

    vid_x = (canvas_w - scaled_w) / 2.0 + (pan_x * canvas_w)
    vid_y = (canvas_h - scaled_h) / 2.0 + (pan_y * canvas_h)

    # Smart edge clamping in DaVinci fill mode so panning doesn't accidentally reveal black bars
    if clamp_edges and fit_mode == "crop":
        if scaled_w >= canvas_w:
            vid_x = max(canvas_w - scaled_w, min(0.0, vid_x))
        if scaled_h >= canvas_h:
            vid_y = max(canvas_h - scaled_h, min(0.0, vid_y))

    if force_even:
        return int(scaled_w), int(scaled_h), int(round(vid_x)), int(round(vid_y))
    return scaled_w, scaled_h, vid_x, vid_y


def clamp_pan_for_transform(
    in_w: float,
    in_h: float,
    canvas_w: float,
    canvas_h: float,
    fit_mode: str,
    zoom: float,
    pan_x: float,
    pan_y: float,
    clamp_edges: bool = True,
):
    """
    Returns (clamped_pan_x, clamped_pan_y) so UI sliders and mouse drag stay within clean bounds.
    """
    pan_x = max(-1.5, min(1.5, float(pan_x)))
    pan_y = max(-1.5, min(1.5, float(pan_y)))
    if not clamp_edges or fit_mode != "crop":
        return round(pan_x, 4), round(pan_y, 4)

    in_w = max(2.0, float(in_w or 1920))
    in_h = max(2.0, float(in_h or 1080))
    canvas_w = max(2.0, float(canvas_w or 1080))
    canvas_h = max(2.0, float(canvas_h or 1920))
    zoom = max(0.15, min(5.0, float(zoom or 1.0)))

    base_scale = max(canvas_w / in_w, canvas_h / in_h)
    sw = in_w * base_scale * zoom
    sh = in_h * base_scale * zoom

    if sw >= canvas_w:
        max_px = (sw - canvas_w) / (2.0 * canvas_w)
        pan_x = max(-max_px, min(max_px, pan_x))
    if sh >= canvas_h:
        max_py = (sh - canvas_h) / (2.0 * canvas_h)
        pan_y = max(-max_py, min(max_py, pan_y))

    return round(pan_x, 4), round(pan_y, 4)


_ALL_TRANSFORM_CHANNELS = ("zoom", "pan_x", "pan_y", "rotation")

TRANSFORM_CHANNEL_COLORS = {
    "zoom": "#f59e0b",
    "pan_x": "#22c55e",
    "pan_y": "#a855f7",
    "rotation": "#f43f5e",
}


def _kf_channels(kf: dict) -> tuple:
    chs = kf.get("channels")
    if not chs or not isinstance(chs, (list, tuple, set)):
        return _ALL_TRANSFORM_CHANNELS
    valid = tuple(c for c in _ALL_TRANSFORM_CHANNELS if c in chs)
    return valid if valid else _ALL_TRANSFORM_CHANNELS


def _filter_keyframes_for_channel(kfs: list, channel: str) -> list:
    return [kf for kf in kfs if channel in _kf_channels(kf)]


def normalize_transform_keyframes(keyframes) -> list:
    """
    Normalizes, clamps, and time-sorts a list of DaVinci-style transform keyframes.
    Each keyframe: {"time": float, "zoom": float, "pan_x": float, "pan_y": float, "rotation": float, "ease": "smooth"|"linear", "channels": list}
    """
    if not keyframes or not isinstance(keyframes, (list, tuple)):
        return []
    cleaned = []
    for kf in keyframes:
        if not isinstance(kf, dict):
            continue
        try:
            t = max(0.0, float(kf.get("time", 0.0)))
            z = max(0.25, min(4.0, float(kf.get("zoom", 1.0))))
            px = max(-1.5, min(1.5, float(kf.get("pan_x", 0.0))))
            py = max(-1.5, min(1.5, float(kf.get("pan_y", 0.0))))
            rot = max(-360.0, min(360.0, float(kf.get("rotation", 0.0))))
            ease = "linear" if kf.get("ease") == "linear" else "smooth"
            chs = list(_kf_channels(kf))
            cleaned.append({
                "time": round(t, 3),
                "zoom": round(z, 3),
                "pan_x": round(px, 4),
                "pan_y": round(py, 4),
                "rotation": round(rot, 2),
                "ease": ease,
                "channels": chs,
            })
        except (TypeError, ValueError):
            continue
    cleaned.sort(key=lambda k: k["time"])
    # Merge keyframes at the exact same timestamp, preserving independent channels
    dedup = []
    for kf in cleaned:
        if dedup and abs(dedup[-1]["time"] - kf["time"]) < 0.015:
            prev = dedup[-1]
            prev_chs = set(_kf_channels(prev))
            new_chs = set(_kf_channels(kf))
            for ch in _ALL_TRANSFORM_CHANNELS:
                if ch in new_chs:
                    prev[ch] = kf[ch]
            prev["ease"] = kf["ease"]
            prev["channels"] = [c for c in _ALL_TRANSFORM_CHANNELS if c in (prev_chs | new_chs)]
        else:
            dedup.append(kf)
    return dedup


def _interpolate_channel(ch_kfs: list, key: str, t: float, default_val: float) -> float:
    if not ch_kfs:
        return float(default_val)
    if t <= ch_kfs[0]["time"] or len(ch_kfs) == 1:
        return float(ch_kfs[0][key])
    if t >= ch_kfs[-1]["time"]:
        return float(ch_kfs[-1][key])
    for i in range(len(ch_kfs) - 1):
        a = ch_kfs[i]
        b = ch_kfs[i + 1]
        if a["time"] <= t <= b["time"]:
            dt = b["time"] - a["time"]
            if dt <= 1e-6:
                return float(b[key])
            u = max(0.0, min(1.0, (t - a["time"]) / dt))
            if a.get("ease", "smooth") == "smooth":
                u = u * u * (3.0 - 2.0 * u)
            return float(a[key]) + (float(b[key]) - float(a[key])) * u
    return float(ch_kfs[-1][key])


def interpolate_transform_keyframes(
    keyframes,
    t: float,
    default_zoom: float = 1.0,
    default_pan_x: float = 0.0,
    default_pan_y: float = 0.0,
):
    """
    Evaluates (zoom, pan_x, pan_y) at time `t` seconds using smoothstep or linear interpolation,
    evaluating each channel independently.
    """
    z, px, py, _rot = interpolate_transform_keyframes_full(
        keyframes, t, default_zoom, default_pan_x, default_pan_y, 0.0
    )
    return z, px, py


def interpolate_transform_keyframes_full(
    keyframes,
    t: float,
    default_zoom: float = 1.0,
    default_pan_x: float = 0.0,
    default_pan_y: float = 0.0,
    default_rotation: float = 0.0,
):
    """
    Evaluates (zoom, pan_x, pan_y, rotation) at time `t` seconds using smoothstep or linear interpolation,
    evaluating each channel independently.
    """
    kfs = normalize_transform_keyframes(keyframes)
    if not kfs:
        return float(default_zoom), float(default_pan_x), float(default_pan_y), float(default_rotation)
    t = float(t)
    z = _interpolate_channel(_filter_keyframes_for_channel(kfs, "zoom"), "zoom", t, default_zoom)
    px = _interpolate_channel(_filter_keyframes_for_channel(kfs, "pan_x"), "pan_x", t, default_pan_x)
    py = _interpolate_channel(_filter_keyframes_for_channel(kfs, "pan_y"), "pan_y", t, default_pan_y)
    rot = _interpolate_channel(_filter_keyframes_for_channel(kfs, "rotation"), "rotation", t, default_rotation)
    return z, px, py, rot


def slice_keyframes_for_clip(
    keyframes,
    clip_tl_start: float,
    clip_tl_dur: float,
    speed: float = 1.0,
) -> list:
    """
    Converts timeline-level keyframes into clip-local keyframes for a clip
    spanning [clip_tl_start, clip_tl_start + clip_tl_dur] on the timeline.
    Note: FFmpeg sees the clip's source PTS [0, clip_tl_dur * speed] before setpts speed adjustment.
    """
    kfs = normalize_transform_keyframes(keyframes)
    if not kfs:
        return []
    t0 = float(clip_tl_start)
    t1 = t0 + max(0.05, float(clip_tl_dur))
    spd = max(0.25, min(4.0, float(speed or 1.0)))

    local_kfs = []
    for ch in _ALL_TRANSFORM_CHANNELS:
        ch_kfs = _filter_keyframes_for_channel(kfs, ch)
        if not ch_kfs:
            continue
        v_start = _interpolate_channel(ch_kfs, ch, t0, 1.0 if ch == "zoom" else 0.0)
        v_end = _interpolate_channel(ch_kfs, ch, t1, 1.0 if ch == "zoom" else 0.0)
        local_kfs.append({
            "time": 0.0, ch: v_start, "ease": ch_kfs[0].get("ease", "smooth"), "channels": [ch]
        })
        for kf in ch_kfs:
            if t0 + 0.015 < kf["time"] < t1 - 0.015:
                local_kfs.append({
                    "time": round((kf["time"] - t0) * spd, 3),
                    ch: kf[ch],
                    "ease": kf.get("ease", "smooth"),
                    "channels": [ch],
                })
        local_kfs.append({
            "time": round((t1 - t0) * spd, 3), ch: v_end, "ease": "smooth", "channels": [ch]
        })
    return normalize_transform_keyframes(local_kfs)


def _build_ffmpeg_piecewise_expr(keyframes: list, key: str, default_val: float = 0.0) -> str:
    """
    Builds an FFmpeg av_expr piecewise expression over time `t` (in seconds)
    for `zoom`, `pan_x`, or `pan_y`. Commas are escaped as `\\,` for filtergraphs.
    """
    if not keyframes:
        return f"{float(default_val):.4f}"
    if len(keyframes) == 1:
        return f"{float(keyframes[0][key]):.4f}"

    expr = f"{float(keyframes[-1][key]):.4f}"
    for i in range(len(keyframes) - 2, -1, -1):
        a = keyframes[i]
        b = keyframes[i + 1]
        t0 = float(a["time"])
        t1 = float(b["time"])
        v0 = float(a[key])
        v1 = float(b[key])
        dt = t1 - t0
        if dt <= 1e-4 or abs(v1 - v0) <= 1e-5:
            seg = f"{v0:.4f}"
        else:
            u = f"clip((t-{t0:.3f})/{dt:.3f}\\,0\\,1)"
            if a.get("ease", "smooth") == "smooth":
                u_smooth = f"pow({u}\\,2)*(3-2*{u})"
                seg = f"({v0:.4f}+({v1 - v0:+.4f})*{u_smooth})"
            else:
                seg = f"({v0:.4f}+({v1 - v0:+.4f})*{u})"
        expr = f"if(lt(t\\,{t1:.3f})\\,{seg}\\,{expr})"

    t_first = float(keyframes[0]["time"])
    v_first = float(keyframes[0][key])
    return f"if(lt(t\\,{t_first:.3f})\\,{v_first:.4f}\\,{expr})"


def render_transformed_pil_frame(
    pil_img: Image.Image,
    box_w: int,
    box_h: int,
    fit_mode: str = "crop",
    zoom: float = 1.0,
    pan_x: float = 0.0,
    pan_y: float = 0.0,
    flip_h: bool = False,
    clamp_edges: bool = True,
    rotation: float = 0.0,
) -> Image.Image:
    """
    Ultra-fast sub-pixel accurate Pillow renderer for the Studio Viewer Canvas.
    Matches FFmpeg export framing pixel-for-pixel.
    """
    box_w = max(2, int(box_w))
    box_h = max(2, int(box_h))
    src = pil_img.convert("RGB") if pil_img.mode != "RGB" else pil_img
    if flip_h:
        src = src.transpose(Image.Transpose.FLIP_LEFT_RIGHT)

    orig_w, orig_h = src.size
    scaled_w, scaled_h, vid_x, vid_y = compute_video_transform_geometry(
        orig_w,
        orig_h,
        box_w,
        box_h,
        fit_mode=fit_mode,
        zoom=zoom,
        pan_x=pan_x,
        pan_y=pan_y,
        clamp_edges=clamp_edges,
        force_even=False,
    )

    rot_deg = float(rotation or 0.0)
    has_rot = abs(rot_deg) >= 0.01

    ix0 = int(max(0, round(vid_x)))
    iy0 = int(max(0, round(vid_y)))
    ix1 = int(min(box_w, round(vid_x + scaled_w)))
    iy1 = int(min(box_h, round(vid_y + scaled_h)))

    # Prepare base canvas if foreground does not cover 100% (or when rotated)
    covers_all = (not has_rot) and (ix0 <= 0 and iy0 <= 0 and ix1 >= box_w and iy1 >= box_h)
    if not covers_all:
        if fit_mode == "blur":
            from PIL import ImageFilter
            bg_scale = max(box_w / max(1, orig_w), box_h / max(1, orig_h))
            bw = orig_w * bg_scale
            bh = orig_h * bg_scale
            bx0 = max(0.0, (bw - box_w) / 2.0) * (orig_w / bw)
            by0 = max(0.0, (bh - box_h) / 2.0) * (orig_h / bh)
            bx1 = bx0 + box_w * (orig_w / bw)
            by1 = by0 + box_h * (orig_h / bh)
            sub_w = max(48, box_w // 4)
            sub_h = max(48, box_h // 4)
            bg_sub = src.transform(
                (sub_w, sub_h),
                Image.Transform.EXTENT,
                (bx0, by0, bx1, by1),
                resample=Image.Resampling.BILINEAR,
            )
            bg_blurred = bg_sub.filter(ImageFilter.BoxBlur(6))
            canvas = bg_blurred.resize((box_w, box_h), Image.Resampling.BICUBIC)
        else:
            canvas = Image.new("RGB", (box_w, box_h), (0, 0, 0))
    else:
        canvas = None

    if has_rot:
        fg_w = max(2, int(round(scaled_w)))
        fg_h = max(2, int(round(scaled_h)))
        fg_scaled = src.resize((fg_w, fg_h), Image.Resampling.BILINEAR).convert("RGBA")
        fg_rot = fg_scaled.rotate(-rot_deg, resample=Image.Resampling.BICUBIC, expand=True)
        cx = vid_x + scaled_w / 2.0
        cy = vid_y + scaled_h / 2.0
        px0 = int(round(cx - fg_rot.width / 2.0))
        py0 = int(round(cy - fg_rot.height / 2.0))
        canvas.paste(fg_rot, (px0, py0), fg_rot)
        return canvas

    if ix1 > ix0 and iy1 > iy0:
        out_vis_w = ix1 - ix0
        out_vis_h = iy1 - iy0
        sx0 = (ix0 - vid_x) * (orig_w / scaled_w)
        sy0 = (iy0 - vid_y) * (orig_h / scaled_h)
        sx1 = (ix1 - vid_x) * (orig_w / scaled_w)
        sy1 = (iy1 - vid_y) * (orig_h / scaled_h)
        fg_patch = src.transform(
            (out_vis_w, out_vis_h),
            Image.Transform.EXTENT,
            (sx0, sy0, sx1, sy1),
            resample=Image.Resampling.BILINEAR,
        )
        if covers_all:
            return fg_patch
        canvas.paste(fg_patch, (ix0, iy0))

    return canvas if canvas is not None else Image.new("RGB", (box_w, box_h), (0, 0, 0))


def build_aspect_ratio_filter(
    target_ratio="original",
    fit_mode="crop",
    in_w=1920,
    in_h=1080,
    input_label="0:v",
    output_label="v_ratio",
    video_transform=None,
):
    """
    Constructs an FFmpeg filtergraph segment to convert video to target aspect ratio
    with full DaVinci Transform support (zoom, pan_x, pan_y, flip_h, clamp_edges).
    Returns: (filter_str, out_w, out_h)
    """
    try:
        in_w = int(in_w) if in_w else 1920
        in_h = int(in_h) if in_h else 1080
    except (ValueError, TypeError):
        in_w, in_h = 1920, 1080

    out_w, out_h = get_aspect_ratio_dimensions(target_ratio, in_w, in_h)

    vt = video_transform or {}
    zoom = float(vt.get("zoom", 1.0) if vt.get("zoom") is not None else 1.0)
    pan_x = float(vt.get("pan_x", 0.0) if vt.get("pan_x") is not None else 0.0)
    pan_y = float(vt.get("pan_y", 0.0) if vt.get("pan_y") is not None else 0.0)
    rotation = float(vt.get("rotation", 0.0) if vt.get("rotation") is not None else 0.0)
    flip_h = bool(vt.get("flip_h", False))
    clamp_edges = bool(vt.get("clamp_edges", True))
    keyframes = normalize_transform_keyframes(vt.get("keyframes"))

    z_kfs = _filter_keyframes_for_channel(keyframes, "zoom")
    px_kfs = _filter_keyframes_for_channel(keyframes, "pan_x")
    py_kfs = _filter_keyframes_for_channel(keyframes, "pan_y")
    rot_kfs = _filter_keyframes_for_channel(keyframes, "rotation")

    if len(z_kfs) == 1:
        zoom = z_kfs[0]["zoom"]
        z_kfs = []
    if len(px_kfs) == 1:
        pan_x = px_kfs[0]["pan_x"]
        px_kfs = []
    if len(py_kfs) == 1:
        pan_y = py_kfs[0]["pan_y"]
        py_kfs = []
    if len(rot_kfs) == 1:
        rotation = rot_kfs[0]["rotation"]
        rot_kfs = []

    z_anim = len(z_kfs) >= 2 and any(abs(k["zoom"] - z_kfs[0]["zoom"]) > 1e-3 for k in z_kfs[1:])
    px_anim = len(px_kfs) >= 2 and any(abs(k["pan_x"] - px_kfs[0]["pan_x"]) > 1e-3 for k in px_kfs[1:])
    py_anim = len(py_kfs) >= 2 and any(abs(k["pan_y"] - py_kfs[0]["pan_y"]) > 1e-3 for k in py_kfs[1:])
    rot_anim = len(rot_kfs) >= 2 and any(abs(k["rotation"] - rot_kfs[0]["rotation"]) > 1e-2 for k in rot_kfs[1:])

    if z_kfs and not z_anim:
        zoom = z_kfs[0]["zoom"]
        z_kfs = []
    if px_kfs and not px_anim:
        pan_x = px_kfs[0]["pan_x"]
        px_kfs = []
    if py_kfs and not py_anim:
        pan_y = py_kfs[0]["pan_y"]
        py_kfs = []
    if rot_kfs and not rot_anim:
        rotation = rot_kfs[0]["rotation"]
        rot_kfs = []

    has_animated_keyframes = z_anim or px_anim or py_anim or rot_anim
    has_rot = rot_anim or abs(rotation) > 0.01

    if has_animated_keyframes:
        eff_fit = "crop" if (target_ratio == "original" and fit_mode not in ("blur", "pad")) else fit_mode
        base_scale = max(out_w / in_w, out_h / in_h) if eff_fit == "crop" else min(out_w / in_w, out_h / in_h)
        z_expr = _build_ffmpeg_piecewise_expr(z_kfs, "zoom", zoom)
        px_expr = _build_ffmpeg_piecewise_expr(px_kfs, "pan_x", pan_x)
        py_expr = _build_ffmpeg_piecewise_expr(py_kfs, "pan_y", pan_y)

        w_expr = f"max(2\\,trunc(({in_w * base_scale:.6f}*({z_expr}))/2)*2)"
        h_expr = f"max(2\\,trunc(({in_h * base_scale:.6f}*({z_expr}))/2)*2)"
        vx_raw = f"((W-({w_expr}))/2+({px_expr})*W)"
        vy_raw = f"((H-({h_expr}))/2+({py_expr})*H)"
        if clamp_edges and eff_fit == "crop":
            vx_expr = f"if(gte({w_expr}\\,W)\\,clip({vx_raw}\\,W-({w_expr})\\,0)\\,{vx_raw})"
            vy_expr = f"if(gte({h_expr}\\,H)\\,clip({vy_raw}\\,H-({h_expr})\\,0)\\,{vy_raw})"
        else:
            vx_expr = vx_raw
            vy_expr = vy_raw

        flip_prefix = "hflip," if flip_h else ""
        uid = output_label.replace("[", "").replace("]", "")
        if eff_fit == "blur":
            bg_chain = (
                f"[bg_in_{uid}]scale={out_w}:{out_h}:force_original_aspect_ratio=increase:"
                f"in_range=auto:out_range=tv:out_color_matrix=bt709,"
                f"crop={out_w}:{out_h},boxblur=20:5,setsar=1[bg_{uid}];"
            )
        else:
            bg_chain = (
                f"[bg_in_{uid}]scale={out_w}:{out_h}:in_range=auto:out_range=tv:out_color_matrix=bt709,"
                f"setsar=1,drawbox=c=black:t=fill[bg_{uid}];"
            )

        if has_rot:
            rot_expr = _build_ffmpeg_piecewise_expr(rot_kfs, "rotation", rotation)
            max_z = max([zoom] + [k["zoom"] for k in z_kfs])
            max_sw = in_w * base_scale * max_z
            max_sh = in_h * base_scale * max_z
            rot_box = _even(math.ceil(math.hypot(max_sw, max_sh)) + 4, 4)
            fg_rot_chain = (
                f",format=rgba,rotate=a='({rot_expr})*PI/180':ow={rot_box}:oh={rot_box}:c=none"
            )
            ox_expr = f"({vx_expr})+(({w_expr})-w)/2"
            oy_expr = f"({vy_expr})+(({h_expr})-h)/2"
        else:
            fg_rot_chain = ""
            ox_expr = vx_expr
            oy_expr = vy_expr

        filter_str = (
            f"[{input_label}]{flip_prefix}split=2[bg_in_{uid}][fg_in_{uid}];"
            f"{bg_chain}"
            f"[fg_in_{uid}]scale=w='{w_expr}':h='{h_expr}':eval=frame:in_range=auto:out_range=tv:out_color_matrix=bt709"
            f"{fg_rot_chain}[fg_{uid}];"
            f"[bg_{uid}][fg_{uid}]overlay=x='{ox_expr}':y='{oy_expr}':eval=frame:format=auto,setsar=1[{output_label}]"
        )
        return filter_str, out_w, out_h

    has_custom_transform = (
        abs(zoom - 1.0) > 0.005
        or abs(pan_x) > 0.002
        or abs(pan_y) > 0.002
        or abs(rotation) > 0.01
        or flip_h
    )

    same_aspect = bool(in_w and in_h and abs((in_w / in_h) - (out_w / out_h)) < 0.01)

    # Fast path when no aspect change and no custom pan/zoom/flip
    if (target_ratio == "original" or same_aspect) and not has_custom_transform:
        if in_w == out_w and in_h == out_h:
            return f"[{input_label}]setsar=1[{output_label}]", out_w, out_h
        return f"[{input_label}]scale={out_w}:{out_h}:in_range=auto:out_range=tv:out_color_matrix=bt709,setsar=1[{output_label}]", out_w, out_h

    # Compute exact pixel placement matching Pillow preview
    eff_fit = "crop" if (target_ratio == "original" and has_custom_transform and fit_mode not in ("blur", "pad")) else fit_mode
    scaled_w, scaled_h, vid_x, vid_y = compute_video_transform_geometry(
        in_w,
        in_h,
        out_w,
        out_h,
        fit_mode=eff_fit,
        zoom=zoom,
        pan_x=pan_x,
        pan_y=pan_y,
        clamp_edges=clamp_edges,
        force_even=True,
    )

    flip_prefix = "hflip," if flip_h else ""

    if has_rot:
        rad = rotation * math.pi / 180.0
        uid = output_label.replace("[", "").replace("]", "")
        if eff_fit == "blur":
            bg_chain = (
                f"[bg_in_{uid}]scale={out_w}:{out_h}:force_original_aspect_ratio=increase:in_range=auto:out_range=tv:out_color_matrix=bt709,"
                f"crop={out_w}:{out_h},boxblur=20:5,setsar=1[bg_{uid}];"
            )
        else:
            bg_chain = (
                f"[bg_in_{uid}]scale={out_w}:{out_h}:in_range=auto:out_range=tv:out_color_matrix=bt709,"
                f"setsar=1,drawbox=c=black:t=fill[bg_{uid}];"
            )
        filter_str = (
            f"[{input_label}]{flip_prefix}split=2[bg_in_{uid}][fg_in_{uid}];"
            f"{bg_chain}"
            f"[fg_in_{uid}]scale={scaled_w}:{scaled_h}:in_range=auto:out_range=tv:out_color_matrix=bt709,"
            f"format=rgba,rotate=a={rad:.6f}:ow='rotw({rad:.6f})':oh='roth({rad:.6f})':c=none[fg_{uid}];"
            f"[bg_{uid}][fg_{uid}]overlay=x='round({vid_x}+({scaled_w}-w)/2)':y='round({vid_y}+({scaled_h}-h)/2)':format=auto,setsar=1[{output_label}]"
        )
        return filter_str, out_w, out_h

    # Compute visible intersection on [0, out_w] x [0, out_h]
    ix0 = max(0, min(out_w - 2, vid_x))
    iy0 = max(0, min(out_h - 2, vid_y))
    ix1 = max(ix0 + 2, min(out_w, vid_x + scaled_w))
    iy1 = max(iy0 + 2, min(out_h, vid_y + scaled_h))

    vis_w = _even(ix1 - ix0, 2)
    vis_h = _even(iy1 - iy0, 2)
    if ix0 + vis_w > out_w:
        ix0 = max(0, out_w - vis_w)
    if iy0 + vis_h > out_h:
        iy0 = max(0, out_h - vis_h)

    crop_x = max(0, min(max(0, scaled_w - vis_w), ix0 - vid_x))
    crop_y = max(0, min(max(0, scaled_h - vis_h), iy0 - vid_y))

    covers_full_canvas = (vis_w == out_w and vis_h == out_h and ix0 == 0 and iy0 == 0)

    if covers_full_canvas:
        filter_str = (
            f"[{input_label}]{flip_prefix}scale={scaled_w}:{scaled_h}:in_range=auto:out_range=tv:out_color_matrix=bt709,"
            f"crop={out_w}:{out_h}:{crop_x}:{crop_y},setsar=1[{output_label}]"
        )
    elif eff_fit == "blur":
        uid = output_label.replace("[", "").replace("]", "")
        filter_str = (
            f"[{input_label}]{flip_prefix}split=2[bg_in_{uid}][fg_in_{uid}];"
            f"[bg_in_{uid}]scale={out_w}:{out_h}:force_original_aspect_ratio=increase:in_range=auto:out_range=tv:out_color_matrix=bt709,"
            f"crop={out_w}:{out_h},boxblur=20:5[bg_{uid}];"
            f"[fg_in_{uid}]scale={scaled_w}:{scaled_h}:in_range=auto:out_range=tv:out_color_matrix=bt709,"
            f"crop={vis_w}:{vis_h}:{crop_x}:{crop_y}[fg_{uid}];"
            f"[bg_{uid}][fg_{uid}]overlay={ix0}:{iy0}:format=auto,setsar=1[{output_label}]"
        )
    else:
        filter_str = (
            f"[{input_label}]{flip_prefix}scale={scaled_w}:{scaled_h}:in_range=auto:out_range=tv:out_color_matrix=bt709,"
            f"crop={vis_w}:{vis_h}:{crop_x}:{crop_y},"
            f"pad={out_w}:{out_h}:{ix0}:{iy0}:color=black,setsar=1[{output_label}]"
        )

    return filter_str, out_w, out_h
