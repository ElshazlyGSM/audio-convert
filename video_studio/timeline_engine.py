"""
DaVinci-Style Multi-Track NLE Timeline Engine, Fast PyAV Frame Scrubbing & Audio Waveform Analyzer
Manages V1/A1 Video-Audio clips (split, trim, ripple delete, duplicate, reorder, per-clip transform/speed/volume),
V2 Images & Icons, V3 Text+ cards, V4 Logo watermarks, Undo/Redo stack, and subtitle timeline remapping.
Developer: ahmed elshazly | Elshazly.gsm@gmail.com
"""

import copy
import hashlib
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from .color_grading import extract_video_sample_frame

try:
    import av
except ImportError:
    av = None


class NLEProjectState:
    """
    Holds the complete multi-track NLE timeline state for the currently loaded video.
    Tracks:
      - V4: Logo / Watermark items
      - V3: Text+ Title / Caption overlay cards
      - V2: Media overlays (Pro Icons, Badges, Custom Images)
      - V1 + A1: Main Video & Audio clips (split, trim, reorder, speed, volume, per-clip pan/zoom)
    """

    MAX_UNDO = 40

    def __init__(self):
        self.source_path_str: str = ""
        self.source_duration: float = 0.0
        self.clips: List[Dict[str, Any]] = []
        self.media_items: List[Dict[str, Any]] = []   # Track V2 (icons & images)
        self.text_items: List[Dict[str, Any]] = []    # Track V3 (texts)
        self.logo_items: List[Dict[str, Any]] = []    # Track V4 (logos)
        self.audio_items: List[Dict[str, Any]] = []   # Track A2 (external audio & music)
        self.extra_tracks: Dict[str, List[Dict[str, Any]]] = {}
        self.track_enabled: Dict[str, bool] = {
            "V4": True,
            "V3": True,
            "V2": True,
            "V1": True,
            "A1": True,
            "A2": True,
        }
        self.track_locked: Dict[str, bool] = {
            "V4": False,
            "V3": False,
            "V2": False,
            "V1": False,
            "A1": False,
            "A2": False,
        }
        self.ripple_mode: bool = True
        self._id_counter: int = 1
        self._undo_stack: List[Dict[str, Any]] = []
        self._redo_stack: List[Dict[str, Any]] = []

    def next_id(self, prefix: str = "item") -> str:
        val = f"{prefix}_{self._id_counter}"
        self._id_counter += 1
        return val

    def is_track_locked(self, track_key: str) -> bool:
        if not hasattr(self, "track_locked") or not isinstance(self.track_locked, dict):
            self.track_locked = {}
        return bool(self.track_locked.get(track_key, False))

    def set_track_locked(self, track_key: str, locked: bool):
        if not hasattr(self, "track_locked") or not isinstance(self.track_locked, dict):
            self.track_locked = {}
        self.track_locked[track_key] = bool(locked)

    def toggle_track_lock(self, track_key: str) -> bool:
        new_val = not self.is_track_locked(track_key)
        self.set_track_locked(track_key, new_val)
        return new_val

    def snapshot_dict(self) -> Dict[str, Any]:
        return copy.deepcopy({
            "clips": self.clips,
            "media_items": self.media_items,
            "text_items": self.text_items,
            "logo_items": self.logo_items,
            "audio_items": getattr(self, "audio_items", []),
            "extra_tracks": getattr(self, "extra_tracks", {}),
            "track_enabled": self.track_enabled,
            "track_locked": getattr(self, "track_locked", {}),
            "ripple_mode": self.ripple_mode,
            "id_counter": self._id_counter,
        })

    def restore_snapshot(self, snap: Dict[str, Any]):
        data = copy.deepcopy(snap)
        self.clips = data.get("clips", [])
        self.media_items = data.get("media_items", [])
        self.text_items = data.get("text_items", [])
        self.logo_items = data.get("logo_items", [])
        self.audio_items = data.get("audio_items", [])
        self.extra_tracks = data.get("extra_tracks", {})
        self.track_enabled = data.get("track_enabled", {"V4": True, "V3": True, "V2": True, "V1": True, "A1": True, "A2": True})
        self.track_locked = data.get("track_locked", {"V4": False, "V3": False, "V2": False, "V1": False, "A1": False, "A2": False})
        self.ripple_mode = bool(data.get("ripple_mode", True))
        self._id_counter = max(self._id_counter, int(data.get("id_counter", 1)))
        self.recompute_timeline()

    def push_undo(self):
        self._undo_stack.append(self.snapshot_dict())
        if len(self._undo_stack) > self.MAX_UNDO:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        if hasattr(self, "on_push_undo_cb") and callable(self.on_push_undo_cb):
            try:
                self.on_push_undo_cb()
            except Exception:
                pass

    def can_undo(self) -> bool:
        return len(self._undo_stack) > 0

    def can_redo(self) -> bool:
        return len(self._redo_stack) > 0

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        self._redo_stack.append(self.snapshot_dict())
        snap = self._undo_stack.pop()
        self.restore_snapshot(snap)
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        self._undo_stack.append(self.snapshot_dict())
        snap = self._redo_stack.pop()
        self.restore_snapshot(snap)
        return True

    def init_from_source(self, duration_sec: float, filename: str = "", source_path: Any = None):
        target_path = source_path or (Path(filename) if filename else (Path(self.source_path_str) if self.source_path_str else None))
        self.reset_for_media(target_path, duration_sec)

    def reset_for_media(self, source_path: Optional[Path], duration_sec: float):
        if not source_path:
            self.source_path_str = ""
            self.source_duration = 0.0
            self.clips = []
            self.media_items = []
            self.text_items = []
            self.logo_items = []
            self.audio_items = []
            self.extra_tracks = {}
            self._undo_stack.clear()
            self._redo_stack.clear()
            self.recompute_timeline()
            return

        dur = max(0.5, float(duration_sec or 60.0))
        self.source_path_str = str(source_path)
        self.source_duration = dur
        stem = Path(source_path).stem
        self.clips = [
            {
                "id": self.next_id("clip"),
                "name": stem[:28],
                "src_start": 0.0,
                "src_end": round(dur, 3),
                "tl_start": 0.0,
                "speed": 1.0,
                "volume": 1.0,
                "muted": False,
                "audio_fade_in": 0.0,
                "audio_fade_out": 0.0,
                "audio_denoise": False,
                "custom_transform": False,
                "zoom": 1.0,
                "pan_x": 0.0,
                "pan_y": 0.0,
                "rotation": 0.0,
                "flip_h": False,
                "custom_color": False,
            }
        ]
        self.media_items = []
        self.text_items = []
        self.logo_items = []
        self.audio_items = []
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.recompute_timeline()

    def update_source_duration_if_single_untouched(self, duration_sec: float, source_path: Optional[Path] = None):
        dur = max(0.5, float(duration_sec or 0.0))
        self.source_duration = dur
        if len(self.clips) == 1 and abs(self.clips[0].get("src_start", 0.0)) < 0.05:
            self.clips[0]["src_end"] = round(dur, 3)
            if source_path:
                self.clips[0]["name"] = source_path.stem[:28]
        self.recompute_timeline()

    def recompute_timeline(self, pack_gaps: bool = False) -> float:
        if not self.clips:
            return 0.0

        def _sync_sub_clips(subs: List[Dict[str, Any]]) -> float:
            tot = 0.0
            for sc in subs:
                s0 = max(0.0, float(sc.get("src_start", 0.0)))
                s1 = max(s0 + 0.01, float(sc.get("src_end", s0 + 0.01)))
                spd = max(0.25, min(4.0, float(sc.get("speed", 1.0) or 1.0)))
                d = (s1 - s0) / spd
                sc["tl_dur"] = round(d, 3)
                tot += d
            return tot

        if pack_gaps:
            cur_t = 0.0
            for idx, c in enumerate(self.clips):
                if c.get("sub_clips"):
                    tl_dur = _sync_sub_clips(c["sub_clips"])
                    c["src_start"] = round(float(c["sub_clips"][0]["src_start"]), 3)
                    c["src_end"] = round(float(c["sub_clips"][-1]["src_end"]), 3)
                else:
                    s0 = max(0.0, float(c.get("src_start", 0.0)))
                    s1 = max(s0 + 0.08, float(c.get("src_end", max(1.0, self.source_duration))))
                    spd = max(0.25, min(4.0, float(c.get("speed", 1.0) or 1.0)))
                    c["src_start"] = round(s0, 3)
                    c["src_end"] = round(s1, 3)
                    c["speed"] = round(spd, 2)
                    tl_dur = (s1 - s0) / spd
                c["tl_start"] = round(cur_t, 3)
                c["tl_dur"] = round(tl_dur, 3)
                c["tl_end"] = round(cur_t + tl_dur, 3)
                c["index"] = idx
                cur_t += tl_dur
            return round(cur_t, 3)

        # Assign sequential fallback tl_start for any clip dict missing tl_start
        fallback_t = 0.0
        for c in self.clips:
            if c.get("sub_clips"):
                tl_dur = _sync_sub_clips(c["sub_clips"])
            else:
                s0 = max(0.0, float(c.get("src_start", 0.0)))
                s1 = max(s0 + 0.08, float(c.get("src_end", max(1.0, self.source_duration))))
                spd = max(0.25, min(4.0, float(c.get("speed", 1.0) or 1.0)))
                tl_dur = (s1 - s0) / spd
            if "tl_start" not in c or c.get("tl_start") is None:
                c["tl_start"] = round(fallback_t, 3)
            fallback_t = max(fallback_t, float(c["tl_start"])) + tl_dur

        # Stable sort by tl_start and enforce non-overlapping invariant while preserving gaps
        self.clips.sort(key=lambda x: float(x.get("tl_start", 0.0)))
        prev_end = 0.0
        for idx, c in enumerate(self.clips):
            if c.get("sub_clips"):
                tl_dur = _sync_sub_clips(c["sub_clips"])
                c["src_start"] = round(float(c["sub_clips"][0]["src_start"]), 3)
                c["src_end"] = round(float(c["sub_clips"][-1]["src_end"]), 3)
            else:
                s0 = max(0.0, float(c.get("src_start", 0.0)))
                s1 = max(s0 + 0.08, float(c.get("src_end", max(1.0, self.source_duration))))
                spd = max(0.25, min(4.0, float(c.get("speed", 1.0) or 1.0)))
                c["src_start"] = round(s0, 3)
                c["src_end"] = round(s1, 3)
                c["speed"] = round(spd, 2)
                tl_dur = (s1 - s0) / spd
            tl_s = max(prev_end, max(0.0, float(c.get("tl_start", prev_end))))
            c["tl_start"] = round(tl_s, 3)
            c["tl_dur"] = round(tl_dur, 3)
            c["tl_end"] = round(tl_s + tl_dur, 3)
            c["index"] = idx
            prev_end = c["tl_end"]
        return round(prev_end, 3)

    @property
    def total_duration(self) -> float:
        max_end = float(self.clips[-1].get("tl_end", 0.0)) if self.clips else float(self.source_duration or 0.0)
        for c in self.clips:
            v_end = float(c.get("tl_end", 0.0))
            a_st = float(c.get("audio_tl_start", c.get("tl_start", 0.0)))
            a_dur = float(c.get("audio_tl_dur", c.get("tl_dur", 0.0)))
            max_end = max(max_end, v_end, a_st + a_dur)
        tracks_to_check = [self.media_items, self.text_items, self.logo_items, getattr(self, "audio_items", [])]
        if hasattr(self, "extra_tracks") and self.extra_tracks:
            tracks_to_check.extend(self.extra_tracks.values())
        for t_list in tracks_to_check:
            for it in t_list:
                if it.get("enabled", True) and not it.get("full_duration", False):
                    max_end = max(max_end, float(it.get("end_sec", 0.0)))
        return max(0.2, round(max_end, 3))

    def get_timeline_gaps(self) -> List[Tuple[float, float]]:
        """Returns list of (gap_start, gap_end) intervals >= 0.04s on Track V1."""
        if not self.clips:
            return []
        gaps: List[Tuple[float, float]] = []
        prev_e = 0.0
        for c in self.clips:
            ts = float(c.get("tl_start", prev_e))
            if ts - prev_e >= 0.04:
                gaps.append((round(prev_e, 3), round(ts, 3)))
            prev_e = float(c.get("tl_end", ts))
        tot = self.total_duration
        if tot - prev_e >= 0.05:
            gaps.append((round(prev_e, 3), round(tot, 3)))
        return gaps

    def is_playhead_in_gap(self, tl_sec: float) -> Tuple[bool, Optional[int], float]:
        """
        Checks if tl_sec falls inside an empty gap between/before/after V1 clips.
        Returns (in_gap, next_clip_idx_or_None, next_clip_tl_start_or_total_end).
        """
        if not self.clips:
            return False, None, 0.0
        t = max(0.0, float(tl_sec))
        for idx, c in enumerate(self.clips):
            if t < c["tl_start"] - 0.02:
                return True, idx, float(c["tl_start"])
            if c["tl_start"] - 0.02 <= t <= c["tl_end"] + 0.02:
                return False, idx, float(c["tl_start"])
        if t > self.clips[-1]["tl_end"] + 0.02:
            return True, None, self.total_duration
        return False, len(self.clips) - 1, float(self.clips[-1]["tl_start"])

    def close_all_gaps(self) -> bool:
        if not self.clips or not self.get_timeline_gaps():
            return False
        self.push_undo()
        self.recompute_timeline(pack_gaps=True)
        return True

    def has_timeline_cuts_or_clip_fx(self) -> bool:
        """
        Returns True if the user split, trimmed, separated with gaps, deleted, reordered,
        changed speed/volume/transform on V1 clips, added external audio, or muted A1.
        """
        if getattr(self, "audio_items", None):
            return True
        if hasattr(self, "track_enabled") and not self.track_enabled.get("A1", True):
            return True
        if len(self.clips) != 1:
            return True
        if self.get_timeline_gaps():
            return True
        c = self.clips[0]
        if c.get("tl_start", 0.0) > 0.04:
            return True
        if c.get("src_start", 0.0) > 0.08:
            return True
        if self.source_duration > 0 and c.get("src_end", self.source_duration) < self.source_duration - 0.15:
            return True
        if abs(float(c.get("speed", 1.0)) - 1.0) > 0.02:
            return True
        if abs(float(c.get("volume", 1.0)) - 1.0) > 0.02 or c.get("muted", False):
            return True
        if c.get("custom_transform", False):
            return True
        if c.get("custom_color", False):
            return True
        return False

    def timeline_to_source(self, tl_sec: float) -> Tuple[int, Optional[Dict[str, Any]], float]:
        """
        Maps an edited timeline timestamp tl_sec -> (clip_index, clip_dict_or_None_if_gap, source_video_sec).
        When tl_sec falls inside a timeline gap, clip_dict is None and clip_index points to the upcoming
        (or last) clip with its boundary source timestamp.
        Boundary rule: at an exact cut seam between clips (t == clip[i].tl_end == clip[i+1].tl_start),
        t strictly belongs to the upcoming clip[i+1] so playback starts from the new cut smoothly.
        """
        if not self.clips:
            return 0, None, max(0.0, float(tl_sec))
        t = max(0.0, float(tl_sec))
        num_clips = len(self.clips)
        for idx, c in enumerate(self.clips):
            tl_s = float(c["tl_start"])
            tl_e = float(c["tl_end"])
            if t < tl_s:
                return idx, None, float(c["src_start"])
            is_last = (idx == num_clips - 1)
            is_inside = t < tl_e
            if is_inside:
                local_t = max(0.0, min(float(c.get("tl_dur", tl_e - tl_s)), t - tl_s))
                sub_clips = c.get("sub_clips")
                if sub_clips:
                    cur_sub_offset = 0.0
                    for sc in sub_clips:
                        sc_dur = float(sc.get("tl_dur", (float(sc["src_end"]) - float(sc["src_start"])) / max(0.25, float(sc.get("speed", 1.0)))))
                        if local_t < cur_sub_offset + sc_dur:
                            sub_local = max(0.0, local_t - cur_sub_offset)
                            sub_spd = max(0.25, float(sc.get("speed", 1.0)))
                            sub_src_t = float(sc["src_start"]) + sub_local * sub_spd
                            return idx, sc, max(float(sc["src_start"]), min(float(sc["src_end"]), sub_src_t))
                        cur_sub_offset += sc_dur
                    last_sc = sub_clips[-1]
                    return idx, last_sc, float(last_sc["src_end"])
                else:
                    src_t = c["src_start"] + local_t * float(c.get("speed", 1.0))
                    src_t = max(c["src_start"], min(c["src_end"], src_t))
                    return idx, c, src_t
        last = self.clips[-1]
        return num_clips - 1, None, float(last["src_end"])

    def source_to_timeline(self, src_sec: float, preferred_clip_idx: Optional[int] = None) -> Tuple[int, float]:
        """
        Maps a source timestamp back to (clip_idx, tl_sec), preferring preferred_clip_idx if still inside it.
        Accurately maps compound clips with sub_clips.
        """
        if not self.clips:
            return 0, max(0.0, float(src_sec))
        s = max(0.0, float(src_sec))

        def _map_clip_src(c, s_val):
            sub_clips = c.get("sub_clips")
            if sub_clips:
                cur_off = 0.0
                for sc in sub_clips:
                    sc_s0 = float(sc["src_start"])
                    sc_s1 = float(sc["src_end"])
                    sc_spd = max(0.25, float(sc.get("speed", 1.0)))
                    sc_dur = float(sc.get("tl_dur", (sc_s1 - sc_s0) / sc_spd))
                    if sc_s0 - 0.05 <= s_val <= sc_s1 + 0.05:
                        return float(c["tl_start"]) + cur_off + max(0.0, min(sc_dur, (s_val - sc_s0) / sc_spd))
                    cur_off += sc_dur
                return None
            else:
                s0 = float(c["src_start"])
                s1 = float(c["src_end"])
                if s0 - 0.05 <= s_val <= s1 + 0.05:
                    spd = max(0.25, float(c.get("speed", 1.0)))
                    return float(c["tl_start"]) + max(0.0, min(float(c.get("tl_dur", (s1 - s0) / spd)), (s_val - s0) / spd))
                return None

        if preferred_clip_idx is not None and 0 <= preferred_clip_idx < len(self.clips):
            mapped_t = _map_clip_src(self.clips[preferred_clip_idx], s)
            if mapped_t is not None:
                return preferred_clip_idx, min(float(self.clips[preferred_clip_idx]["tl_end"]), mapped_t)

        for idx, c in enumerate(self.clips):
            mapped_t = _map_clip_src(c, s)
            if mapped_t is not None:
                return idx, min(float(c["tl_end"]), mapped_t)

        return 0, float(self.clips[0].get("tl_start", 0.0))

    def move_clip_to_time(self, clip_idx: int, desired_tl_start: float, push_undo: bool = False) -> int:
        """
        Moves self.clips[clip_idx] freely along the timeline to create or adjust gaps between clips,
        or reorder across neighbors when dragged past a neighbor's midpoint.
        Returns the clip's index after recomputing timeline order.
        """
        if not self.clips or not (0 <= clip_idx < len(self.clips)):
            return max(0, clip_idx)
        if push_undo:
            self.push_undo()

        target = self.clips[clip_idx]
        cid = target["id"]
        dur = max(0.08, float(target.get("tl_dur", 1.0)))
        want_s = max(0.0, float(desired_tl_start))

        others = [c for i, c in enumerate(self.clips) if i != clip_idx]
        if not others:
            target["tl_start"] = round(want_s, 3)
            self.recompute_timeline(pack_gaps=False)
            return 0

        # Determine slot among others based on crossing neighbor midpoints
        insert_pos = 0
        for oc in others:
            oc_mid = float(oc["tl_start"]) + float(oc["tl_dur"]) * 0.5
            if want_s > oc_mid:
                insert_pos += 1
            else:
                break

        # Clamp against immediate left neighbor unless user crossed its midpoint (handled by insert_pos)
        if insert_pos > 0:
            left_end = float(others[insert_pos - 1]["tl_end"])
            if want_s < left_end:
                want_s = left_end

        target["tl_start"] = round(want_s, 3)
        new_order = others[:insert_pos] + [target] + others[insert_pos:]

        # Push subsequent clips right only if target's new end overlaps them
        running_end = round(want_s + dur, 3)
        for j in range(insert_pos + 1, len(new_order)):
            nc = new_order[j]
            ns = float(nc["tl_start"])
            nd = float(nc["tl_dur"])
            if ns < running_end:
                nc["tl_start"] = round(running_end, 3)
                running_end = round(running_end + nd, 3)
            else:
                running_end = round(ns + nd, 3)

        self.clips = new_order
        self.recompute_timeline(pack_gaps=False)
        for final_i, c in enumerate(self.clips):
            if c["id"] == cid:
                return final_i
        return min(insert_pos, len(self.clips) - 1)

    def split_clip_at(self, tl_sec: float, min_clip_dur: float = 0.12) -> Optional[int]:
        """
        Splits the V1 clip under tl_sec into two independent clips (DaVinci Razor/Blade tool).
        Supports both regular clips and merged compound clips (with sub_clips), preserving
        exact timeline positions, sub-clip integrity, and gaps.
        """
        if not self.clips:
            return None
        self.recompute_timeline()
        idx, c, src_split = self.timeline_to_source(tl_sec)
        if c is None:
            return None

        parent = self.clips[idx]
        if parent.get("sub_clips"):
            parent_tl_start = float(parent["tl_start"])
            parent_tl_end = float(parent["tl_end"])
            local_t = float(tl_sec) - parent_tl_start
            if local_t < min_clip_dur or (parent_tl_end - float(tl_sec)) < min_clip_dur:
                return None

            sub_clips = parent["sub_clips"]
            left_subs: List[Dict[str, Any]] = []
            right_subs: List[Dict[str, Any]] = []
            cur_off = 0.0
            split_done = False

            for sc in sub_clips:
                sc_spd = max(0.25, float(sc.get("speed", 1.0)))
                sc_dur = float(sc.get("tl_dur", (float(sc["src_end"]) - float(sc["src_start"])) / sc_spd))
                if split_done:
                    right_subs.append(copy.deepcopy(sc))
                elif local_t <= cur_off + min_clip_dur:
                    right_subs.append(copy.deepcopy(sc))
                    split_done = True
                elif local_t >= cur_off + sc_dur - min_clip_dur:
                    left_subs.append(copy.deepcopy(sc))
                    if local_t <= cur_off + sc_dur:
                        split_done = True
                else:
                    sub_local = local_t - cur_off
                    sub_src_split = float(sc["src_start"]) + sub_local * sc_spd
                    sub_src_split = max(float(sc["src_start"]), min(float(sc["src_end"]), sub_src_split))
                    l_sc = copy.deepcopy(sc)
                    r_sc = copy.deepcopy(sc)
                    r_sc["id"] = self.next_id("clip")
                    l_sc["src_end"] = round(sub_src_split, 3)
                    l_sc["tl_dur"] = round(sub_local, 3)
                    r_sc["src_start"] = round(sub_src_split, 3)
                    r_sc["tl_dur"] = round(max(0.01, sc_dur - sub_local), 3)
                    left_subs.append(l_sc)
                    right_subs.append(r_sc)
                    split_done = True
                cur_off += sc_dur

            if not left_subs or not right_subs:
                return None

            self.push_undo()
            base_name = parent.get("name", "Clip").split(" #")[0]
            if base_name.startswith("🔗"):
                base_name = "Clip"

            def _build_part(subs: List[Dict[str, Any]], tl_s: float, part_num: int) -> Dict[str, Any]:
                if len(subs) == 1:
                    part = copy.deepcopy(subs[0])
                    part.pop("sub_clips", None)
                    part.pop("is_compound", None)
                    part["id"] = parent["id"] if part_num == 1 else self.next_id("clip")
                    p_spd = max(0.25, float(part.get("speed", 1.0)))
                    p_dur = (float(part["src_end"]) - float(part["src_start"])) / p_spd
                    part["tl_start"] = round(tl_s, 3)
                    part["tl_dur"] = round(p_dur, 3)
                    part["tl_end"] = round(tl_s + p_dur, 3)
                    part["name"] = f"{base_name} #{idx + part_num}"
                    part.pop("custom_name", None)
                    return part
                part = copy.deepcopy(parent)
                part["id"] = parent["id"] if part_num == 1 else self.next_id("compound")
                part["sub_clips"] = subs
                part["is_compound"] = True
                p_dur = sum(
                    float(s.get("tl_dur", (float(s["src_end"]) - float(s["src_start"])) / max(0.25, float(s.get("speed", 1.0)))))
                    for s in subs
                )
                part["tl_start"] = round(tl_s, 3)
                part["tl_dur"] = round(p_dur, 3)
                part["tl_end"] = round(tl_s + p_dur, 3)
                part["src_start"] = subs[0]["src_start"]
                part["src_end"] = subs[-1]["src_end"]
                part["name"] = f"{base_name} #{idx + part_num}"
                part.pop("custom_name", None)
                return part

            left_clip = _build_part(left_subs, parent_tl_start, 1)
            right_clip = _build_part(right_subs, float(left_clip["tl_end"]), 2)
            self.clips[idx : idx + 1] = [left_clip, right_clip]
            for i, cl in enumerate(self.clips):
                if cl.get("custom_name"):
                    continue
                b = cl.get("name", "Clip").split(" #")[0]
                if len(self.clips) > 1 and not b.startswith("🔇") and not b.startswith("🔗"):
                    cl["name"] = f"{b} #{i + 1}"
            self.recompute_timeline(pack_gaps=False)
            return idx + 1

        spd = max(0.25, float(c.get("speed", 1.0)))
        left_dur = (src_split - c["src_start"]) / spd
        right_dur = (c["src_end"] - src_split) / spd
        if left_dur < min_clip_dur or right_dur < min_clip_dur:
            return None

        self.push_undo()
        orig_tl_start = float(c["tl_start"])
        right_clip = copy.deepcopy(c)
        right_clip["id"] = self.next_id("clip")
        base_name = c.get("name", "Clip").split(" #")[0]
        c["src_end"] = round(src_split, 3)
        c["tl_start"] = round(orig_tl_start, 3)
        right_clip["src_start"] = round(src_split, 3)
        right_clip["tl_start"] = round(orig_tl_start + left_dur, 3)
        if c.get("audio_tl_start") is not None:
            right_clip["audio_tl_start"] = round(orig_tl_start + left_dur, 3)
            right_clip["audio_src_start"] = round(src_split, 3)
            right_clip["audio_tl_dur"] = round(right_dur, 3)
            c["audio_tl_dur"] = round(left_dur, 3)
        if c.get("custom_transform", False) and c.get("keyframes"):
            from .aspect_ratios import slice_keyframes_for_clip
            orig_kfs = list(c.get("keyframes") or [])
            c["keyframes"] = slice_keyframes_for_clip(orig_kfs, clip_tl_start=0.0, clip_tl_dur=left_dur, speed=1.0)
            right_clip["keyframes"] = slice_keyframes_for_clip(orig_kfs, clip_tl_start=left_dur, clip_tl_dur=right_dur, speed=1.0)
        c["name"] = f"{base_name} #{idx + 1}"
        right_clip["name"] = f"{base_name} #{idx + 2}"
        c.pop("custom_name", None)
        right_clip.pop("custom_name", None)
        self.clips.insert(idx + 1, right_clip)
        for i, cl in enumerate(self.clips):
            if cl.get("custom_name"):
                continue
            b = cl.get("name", "Clip").split(" #")[0]
            if len(self.clips) > 1 and not b.startswith("🔇"):
                cl["name"] = f"{b} #{i + 1}"
        self.recompute_timeline(pack_gaps=False)
        return idx + 1

    def can_heal_cut(self, cut_idx: int) -> Tuple[bool, str]:
        """
        Determines whether cut_idx (the boundary between self.clips[cut_idx] and
        self.clips[cut_idx + 1]) is a valid Through Edit that can be healed/merged back
        seamlessly as if the cut never occurred.
        """
        if not self.clips or not (0 <= cut_idx < len(self.clips) - 1):
            return False, "رقم القطع غير موجود"

        c1 = self.clips[cut_idx]
        c2 = self.clips[cut_idx + 1]

        # 1. Source media match
        if c1.get("source") != c2.get("source"):
            return False, "المقطعان مستخرجان من ملفين مختلفين"

        # 2. Timeline adjacency (no gap and no overlap)
        tl_end_1 = float(c1.get("tl_start", 0.0)) + float(c1.get("tl_dur", 0.0))
        tl_start_2 = float(c2.get("tl_start", 0.0))
        tl_gap = round(tl_start_2 - tl_end_1, 3)
        if abs(tl_gap) > 0.04:
            if tl_gap > 0.04:
                return False, f"يوجد فاصل زمني (فراغ) {tl_gap:.2f}s بين المقطعين في التايم لاين"
            else:
                return False, f"يوجد تداخل زمني {abs(tl_gap):.2f}s بين المقطعين في التايم لاين"

        # 3. Source continuity (exact through edit - no frames trimmed, added, or skipped)
        src_end_1 = float(c1.get("src_end", 0.0))
        src_start_2 = float(c2.get("src_start", 0.0))
        src_diff = round(src_start_2 - src_end_1, 3)
        if abs(src_diff) > 0.04:
            if src_diff > 0.04:
                return False, f"تم حذف أو اقتصاص {src_diff:.2f}s من الفيديو عند الفاصل"
            else:
                return False, f"يوجد تكرار/تداخل {abs(src_diff):.2f}s في فريمات الفيديو عند الفاصل"

        # 4. Playback speed match
        spd_1 = float(c1.get("speed", 1.0) or 1.0)
        spd_2 = float(c2.get("speed", 1.0) or 1.0)
        if abs(spd_1 - spd_2) > 0.02:
            return False, f"سرعة التشغيل مختلفة ({spd_1:.2f}x vs {spd_2:.2f}x)"

        # 5. Audio volume and mute status match
        if bool(c1.get("muted", False)) != bool(c2.get("muted", False)):
            return False, "حالة كتم الصوت مختلفة بين المقطعين"
        vol_1 = float(c1.get("volume", 1.0) or 1.0)
        vol_2 = float(c2.get("volume", 1.0) or 1.0)
        if abs(vol_1 - vol_2) > 0.03:
            return False, "مستوى الصوت مختلف بين المقطعين"

        # 6. Audio timeline & source continuity (if independent audio tracking exists)
        if c1.get("audio_tl_start") is not None and c2.get("audio_tl_start") is not None:
            a_tl_end_1 = float(c1["audio_tl_start"]) + float(c1.get("audio_tl_dur", 0.0))
            a_tl_start_2 = float(c2["audio_tl_start"])
            if abs(a_tl_start_2 - a_tl_end_1) > 0.05:
                return False, "يوجد تعديل أو إزاحة في مسار صوت التايم لاين"
        if c1.get("audio_src_start") is not None and c2.get("audio_src_start") is not None:
            a_src_end_1 = float(c1["audio_src_start"]) + float(c1.get("audio_tl_dur", 0.0)) * spd_1
            a_src_start_2 = float(c2["audio_src_start"])
            if abs(a_src_start_2 - a_src_end_1) > 0.05:
                return False, "يوجد اختلاف في استمرارية فريمات الصوت الأصلية"

        # 7. Transform parameters match (pan_x, pan_y, zoom, rotation, flip_h)
        for param in ("zoom", "pan_x", "pan_y", "rotation", "flip_h"):
            v1 = c1.get(param)
            v2 = c2.get(param)
            if v1 is not None and v2 is not None:
                if isinstance(v1, bool):
                    if v1 != v2:
                        return False, "إعدادات قلب الفيديو (Flip) مختلفة بين المقطعين"
                elif abs(float(v1) - float(v2)) > 0.01:
                    return False, f"إعدادات تحريك/تكبير الفيديو ({param}) مختلفة بين المقطعين"

        return True, "المقطعان متطابقان ومتصلان بدون أي تعديل أو زيادة أو تأخير"

    def heal_cut(self, cut_idx: int) -> bool:
        """
        Merges self.clips[cut_idx] and self.clips[cut_idx + 1] into a single contiguous
        clip, restoring the state as if the cut had never happened.
        """
        can_heal, _reason = self.can_heal_cut(cut_idx)
        if not can_heal:
            return False

        self.push_undo()
        c1 = self.clips[cut_idx]
        c2 = self.clips[cut_idx + 1]

        # Extend c1 to encompass c2
        c1["src_end"] = c2["src_end"]
        c1["tl_dur"] = round(float(c1.get("tl_dur", 0.0)) + float(c2.get("tl_dur", 0.0)), 3)
        c1["tl_end"] = c2.get("tl_end", float(c2.get("tl_start", 0.0)) + float(c2.get("tl_dur", 0.0)))

        # Extend audio duration if tracked
        if c1.get("audio_tl_dur") is not None and c2.get("audio_tl_dur") is not None:
            c1["audio_tl_dur"] = round(float(c1["audio_tl_dur"]) + float(c2["audio_tl_dur"]), 3)

        # Merge sub_clips if present
        if c1.get("sub_clips") or c2.get("sub_clips"):
            sc1 = c1.get("sub_clips") or [dict(c1)]
            sc2 = c2.get("sub_clips") or [dict(c2)]
            c1["sub_clips"] = sc1 + sc2

        # Remove c2
        self.clips.pop(cut_idx + 1)
        self.recompute_timeline(pack_gaps=False)

        # Renumber clip names
        c1.pop("custom_name", None)
        for i, cl in enumerate(self.clips):
            if cl.get("custom_name"):
                continue
            b = cl.get("name", "Clip").split(" #")[0]
            if len(self.clips) > 1 and not b.startswith("🔇"):
                cl["name"] = f"{b} #{i + 1}"
            elif len(self.clips) == 1 and not b.startswith("🔇"):
                cl["name"] = b

        self.recompute_timeline(pack_gaps=False)
        return True

    def delete_clip(self, clip_idx: int, ripple: Optional[bool] = None) -> bool:
        if not self.clips or not (0 <= clip_idx < len(self.clips)):
            return False
        if len(self.clips) == 1:
            return False
        self.push_undo()
        removed = self.clips.pop(clip_idx)
        removed_dur = float(removed.get("tl_dur", 0.0))
        removed_start = float(removed.get("tl_start", 0.0))
        do_ripple = self.ripple_mode if ripple is None else bool(ripple)

        if do_ripple and removed_dur > 0:
            for j in range(clip_idx, len(self.clips)):
                self.clips[j]["tl_start"] = round(max(0.0, float(self.clips[j].get("tl_start", 0.0)) - removed_dur), 3)
        self.recompute_timeline(pack_gaps=False)

        if do_ripple and removed_dur > 0:
            new_tot = self.total_duration
            for track_list in (self.media_items, self.text_items, self.logo_items):
                for it in track_list:
                    if it.get("full_duration", False):
                        continue
                    s = float(it.get("start_sec", 0.0))
                    e = float(it.get("end_sec", 5.0))
                    if s >= removed_start + removed_dur:
                        it["start_sec"] = round(max(0.0, s - removed_dur), 2)
                        it["end_sec"] = round(max(it["start_sec"] + 0.3, e - removed_dur), 2)
                    elif e > removed_start:
                        it["end_sec"] = round(min(new_tot, max(s + 0.3, e - min(removed_dur, e - removed_start))), 2)
        return True

    def duplicate_clip(self, clip_idx: int) -> Optional[int]:
        if not self.clips or not (0 <= clip_idx < len(self.clips)):
            return None
        self.push_undo()
        orig = self.clips[clip_idx]
        dup = copy.deepcopy(orig)
        dup["id"] = self.next_id("clip")
        b = dup.get("name", "Clip").split(" #")[0]
        dup["name"] = f"{b} (Copy)"
        dup.pop("custom_name", None)
        dup_dur = float(orig.get("tl_dur", 1.0))
        dup["tl_start"] = round(float(orig.get("tl_end", 0.0)), 3)
        for j in range(clip_idx + 1, len(self.clips)):
            self.clips[j]["tl_start"] = round(float(self.clips[j].get("tl_start", 0.0)) + dup_dur, 3)
        self.clips.insert(clip_idx + 1, dup)
        self.recompute_timeline(pack_gaps=False)
        return clip_idx + 1

    def move_clip(self, from_idx: int, to_idx: int) -> Optional[int]:
        if not self.clips or from_idx == to_idx:
            return from_idx
        if not (0 <= from_idx < len(self.clips)) or not (0 <= to_idx < len(self.clips)):
            return None
        self.push_undo()
        c = self.clips.pop(from_idx)
        self.clips.insert(to_idx, c)
        self.recompute_timeline(pack_gaps=True)
        return to_idx

    def join_clips(self, clip_indices: List[int]) -> Optional[int]:
        """
        Merges / Joins two or more adjacent V1 clips into a single clip.
        If clips were adjacent cuts from the same file without gap, rejoins them natively.
        If non-contiguous (e.g. cuts removed in between), creates a Compound Clip with sub_clips.
        Pushes undo state and recomputes the timeline.
        Returns the index of the resulting merged clip.
        """
        if not self.clips or len(clip_indices) < 2:
            return None
        uniq = sorted(list(set(clip_indices)))
        if not all(0 <= i < len(self.clips) for i in uniq):
            return None
        # Enforce that clips to be merged must be a contiguous range of timeline indices
        if uniq != list(range(uniq[0], uniq[-1] + 1)):
            return None

        self.push_undo()
        first_idx = uniq[0]
        last_idx = uniq[-1]
        clips_to_merge = [self.clips[i] for i in uniq]

        # Check if they are pure contiguous cuts from the same video file without gaps or speed differences
        all_same_speed = len(set(float(c.get("speed", 1.0)) for c in clips_to_merge)) == 1
        no_existing_subclips = not any(c.get("sub_clips") for c in clips_to_merge)
        is_pure_seamless = all_same_speed and no_existing_subclips
        if is_pure_seamless:
            for i in range(len(clips_to_merge) - 1):
                ca = clips_to_merge[i]
                cb = clips_to_merge[i + 1]
                if round(float(ca.get("src_end", 0.0)), 2) != round(float(cb.get("src_start", 0.0)), 2):
                    is_pure_seamless = False
                    break
                if round(float(ca.get("tl_end", 0.0)), 2) != round(float(cb.get("tl_start", 0.0)), 2):
                    is_pure_seamless = False
                    break

        if is_pure_seamless:
            # Native direct join
            merged = copy.deepcopy(clips_to_merge[0])
            merged["src_end"] = clips_to_merge[-1]["src_end"]
            tot_dur = sum(float(c.get("tl_dur", 0.0)) for c in clips_to_merge)
            merged["tl_dur"] = round(tot_dur, 3)
            merged["tl_end"] = round(float(merged["tl_start"]) + tot_dur, 3)
            base_name = clips_to_merge[0].get("name", "Clip").split(" #")[0]
            merged["name"] = f"{base_name} #{first_idx + 1}"
            merged.pop("custom_name", None)
            self.clips[first_idx : last_idx + 1] = [merged]
        else:
            # Compound Clip Join
            sub_clips = []
            for c in clips_to_merge:
                if c.get("sub_clips"):
                    sub_clips.extend(copy.deepcopy(c["sub_clips"]))
                else:
                    sub_clips.append(copy.deepcopy(c))

            merged = copy.deepcopy(clips_to_merge[0])
            merged["id"] = self.next_id("compound")
            merged["sub_clips"] = sub_clips
            merged["is_compound"] = True
            tot_dur = sum(
                float(sc.get("tl_dur", (float(sc["src_end"]) - float(sc["src_start"])) / max(0.25, float(sc.get("speed", 1.0)))))
                for sc in sub_clips
            )
            merged["tl_dur"] = round(tot_dur, 3)
            merged["tl_end"] = round(float(merged["tl_start"]) + tot_dur, 3)
            merged["src_start"] = sub_clips[0]["src_start"]
            merged["src_end"] = sub_clips[-1]["src_end"]
            merged["name"] = f"🔗 مقطع مدمج ({len(sub_clips)} أجزاء)"
            merged.pop("custom_name", None)
            self.clips[first_idx : last_idx + 1] = [merged]

        for i, cl in enumerate(self.clips):
            if cl.get("custom_name"):
                continue
            if not cl.get("sub_clips") and not str(cl.get("name", "")).startswith("🔗"):
                b = cl.get("name", "Clip").split(" #")[0]
                if len(self.clips) > 1 and not b.startswith("🔇"):
                    cl["name"] = f"{b} #{i + 1}"

        self.recompute_timeline(pack_gaps=False)
        return first_idx

    def unmerge_clip(self, clip_idx: int) -> bool:
        """
        Unpacks a Compound Clip back into its separate individual clips on the timeline.
        """
        if not self.clips or not (0 <= clip_idx < len(self.clips)):
            return False
        c = self.clips[clip_idx]
        sub_clips = c.get("sub_clips")
        if not sub_clips:
            return False

        self.push_undo()
        tl_cursor = float(c.get("tl_start", 0.0))
        unpacked = []
        for i, sc in enumerate(sub_clips):
            nc = copy.deepcopy(sc)
            nc["id"] = self.next_id("clip")
            dur = float(nc.get("tl_dur", (float(nc["src_end"]) - float(nc["src_start"])) / max(0.25, float(nc.get("speed", 1.0)))))
            nc["tl_start"] = round(tl_cursor, 3)
            nc["tl_dur"] = round(dur, 3)
            nc["tl_end"] = round(tl_cursor + dur, 3)
            if "sub_clips" in nc:
                del nc["sub_clips"]
            if "is_compound" in nc:
                del nc["is_compound"]
            unpacked.append(nc)
            tl_cursor += dur

        self.clips[clip_idx : clip_idx + 1] = unpacked
        self.recompute_timeline(pack_gaps=False)
        return True

    def apply_silence_cuts_to_timeline(
        self,
        keep_intervals: List[Tuple[float, float]],
        remove_silences: bool = True,
        min_piece_sec: float = 0.10,
        is_ar: bool = True,
        merge_result: bool = True,
    ) -> int:
        """
        Applies detected speech keep_intervals directly onto the live V1/A1 clips!
        - If remove_silences=True and merge_result=True: cuts silences and unites/merges the resulting
          speech pieces into a single continuous unified clip (no cuts/fragments on timeline!).
        - If remove_silences=True and merge_result=False: keeps speech segments as separate clips.
        - If remove_silences=False: splits clips at silence boundaries and marks silent parts as muted
          clips so the user can review, drag, unmute, or delete them individually!
        Returns number of resulting clips (or 0 if no change).
        """
        if not self.clips or not keep_intervals:
            return 0

        clean_keep = sorted(
            [(max(0.0, float(s)), max(0.0, float(e))) for s, e in keep_intervals if float(e) - float(s) >= min_piece_sec],
            key=lambda x: x[0],
        )
        if not clean_keep:
            return 0

        first_base = self.clips[0].get("name", "Clip").split(" #")[0] if self.clips else "Clip"
        first_base = re.sub(r"(?:\s*\((?:بدون سكتات|No Silences)\))+$", "", first_base).strip() or "Clip"
        if first_base.startswith("🔇") or first_base.startswith("🔗"):
            first_base = "Clip"

        flat_clips: List[Dict[str, Any]] = []
        for c in self.clips:
            if c.get("sub_clips"):
                cur_tl = float(c.get("tl_start", 0.0))
                for sc in c["sub_clips"]:
                    leaf = copy.deepcopy(sc)
                    leaf.pop("sub_clips", None)
                    leaf.pop("is_compound", None)
                    leaf_spd = max(0.25, float(leaf.get("speed", 1.0)))
                    leaf_dur = float(leaf.get("tl_dur", (float(leaf["src_end"]) - float(leaf["src_start"])) / leaf_spd))
                    leaf["tl_start"] = round(cur_tl, 3)
                    leaf["tl_dur"] = round(leaf_dur, 3)
                    leaf["tl_end"] = round(cur_tl + leaf_dur, 3)
                    flat_clips.append(leaf)
                    cur_tl += leaf_dur
            else:
                leaf = copy.deepcopy(c)
                leaf.pop("sub_clips", None)
                leaf.pop("is_compound", None)
                flat_clips.append(leaf)

        new_clips: List[Dict[str, Any]] = []
        cur_packed_tl = 0.0
        speech_num = 1
        sil_label = "🔇 صمت" if is_ar else "🔇 Silence"

        for c in flat_clips:
            cs0 = float(c["src_start"])
            cs1 = float(c["src_end"])
            spd = max(0.25, float(c.get("speed", 1.0)))
            orig_tl_s = float(c.get("tl_start", cur_packed_tl))
            base_name = c.get("name", "Clip").split(" #")[0]
            if base_name.startswith("🔇"):
                base_name = "Clip"

            if remove_silences:
                for ks, ke in clean_keep:
                    if ke <= cs0:
                        continue
                    if ks >= cs1:
                        break
                    ov_s = max(cs0, ks)
                    ov_e = min(cs1, ke)
                    if (ov_e - ov_s) / spd >= min_piece_sec:
                        sub = copy.deepcopy(c)
                        sub["id"] = self.next_id("clip")
                        sub["src_start"] = round(ov_s, 3)
                        sub["src_end"] = round(ov_e, 3)
                        sub_dur = (ov_e - ov_s) / spd
                        if self.ripple_mode:
                            sub["tl_start"] = round(cur_packed_tl, 3)
                            cur_packed_tl += sub_dur
                        else:
                            sub["tl_start"] = round(orig_tl_s + (ov_s - cs0) / spd, 3)
                        sub["tl_dur"] = round(sub_dur, 3)
                        sub["tl_end"] = round(sub["tl_start"] + sub_dur, 3)
                        sub["name"] = f"{base_name} #{speech_num}"
                        sub.pop("custom_name", None)
                        speech_num += 1
                        new_clips.append(sub)
            else:
                cursor_src = cs0
                for ks, ke in clean_keep:
                    if ke <= cs0:
                        continue
                    if ks >= cs1:
                        break
                    ov_s = max(cs0, ks)
                    ov_e = min(cs1, ke)
                    # Preceding silence piece inside this clip
                    if (ov_s - cursor_src) / spd >= min_piece_sec:
                        sil_dur = (ov_s - cursor_src) / spd
                        sil_c = copy.deepcopy(c)
                        sil_c["id"] = self.next_id("clip")
                        sil_c["src_start"] = round(cursor_src, 3)
                        sil_c["src_end"] = round(ov_s, 3)
                        sil_c["tl_start"] = round(orig_tl_s + (cursor_src - cs0) / spd, 3)
                        sil_c["tl_dur"] = round(sil_dur, 3)
                        sil_c["tl_end"] = round(sil_c["tl_start"] + sil_dur, 3)
                        sil_c["muted"] = True
                        sil_c["name"] = sil_label
                        sil_c.pop("custom_name", None)
                        new_clips.append(sil_c)
                    # Speech piece
                    if (ov_e - ov_s) / spd >= min_piece_sec:
                        sp_dur = (ov_e - ov_s) / spd
                        sp_c = copy.deepcopy(c)
                        sp_c["id"] = self.next_id("clip")
                        sp_c["src_start"] = round(ov_s, 3)
                        sp_c["src_end"] = round(ov_e, 3)
                        sp_c["tl_start"] = round(orig_tl_s + (ov_s - cs0) / spd, 3)
                        sp_c["tl_dur"] = round(sp_dur, 3)
                        sp_c["tl_end"] = round(sp_c["tl_start"] + sp_dur, 3)
                        sp_c["name"] = f"{base_name} #{speech_num}"
                        sp_c.pop("custom_name", None)
                        speech_num += 1
                        new_clips.append(sp_c)
                    cursor_src = max(cursor_src, ov_e)
                # Trailing silence piece inside this clip
                if (cs1 - cursor_src) / spd >= min_piece_sec:
                    trail_dur = (cs1 - cursor_src) / spd
                    sil_c = copy.deepcopy(c)
                    sil_c["id"] = self.next_id("clip")
                    sil_c["src_start"] = round(cursor_src, 3)
                    sil_c["src_end"] = round(cs1, 3)
                    sil_c["tl_start"] = round(orig_tl_s + (cursor_src - cs0) / spd, 3)
                    sil_c["tl_dur"] = round(trail_dur, 3)
                    sil_c["tl_end"] = round(sil_c["tl_start"] + trail_dur, 3)
                    sil_c["muted"] = True
                    sil_c["name"] = sil_label
                    sil_c.pop("custom_name", None)
                    new_clips.append(sil_c)

        if not new_clips:
            return 0

        self.push_undo()
        if remove_silences and merge_result and len(new_clips) > 1:
            sub_clips = []
            for c in new_clips:
                if c.get("sub_clips"):
                    sub_clips.extend(copy.deepcopy(c["sub_clips"]))
                else:
                    sub_clips.append(copy.deepcopy(c))
            merged = copy.deepcopy(new_clips[0])
            merged["id"] = self.next_id("compound")
            merged["sub_clips"] = sub_clips
            merged["is_compound"] = True
            tot_dur = sum(
                float(sc.get("tl_dur", (float(sc["src_end"]) - float(sc["src_start"])) / max(0.25, float(sc.get("speed", 1.0)))))
                for sc in sub_clips
            )
            merged["tl_dur"] = round(tot_dur, 3)
            merged["tl_start"] = 0.0
            merged["tl_end"] = round(tot_dur, 3)
            merged["src_start"] = sub_clips[0]["src_start"]
            merged["src_end"] = sub_clips[-1]["src_end"]
            clip_title = f"{first_base} (بدون سكتات)" if is_ar else f"{first_base} (No Silences)"
            merged["name"] = clip_title
            merged.pop("custom_name", None)
            self.clips = [merged]
        else:
            self.clips = new_clips
        self.recompute_timeline(pack_gaps=bool(remove_silences and self.ripple_mode))
        return len(self.clips)

    def get_track_list(self, track_key: str) -> List[Dict[str, Any]]:
        if track_key == "V2":
            return self.media_items
        if track_key == "V3":
            return self.text_items
        if track_key == "V4":
            return self.logo_items
        if track_key == "A2" or track_key.startswith("AUD"):
            if not hasattr(self, "audio_items"):
                self.audio_items = []
            return self.audio_items
        if hasattr(self, "extra_tracks") and track_key in self.extra_tracks:
            return self.extra_tracks[track_key]
        return []

    def add_track(self, track_key: str, track_type: str = "text") -> List[Dict[str, Any]]:
        if not hasattr(self, "extra_tracks"):
            self.extra_tracks = {}
        if track_key not in self.extra_tracks:
            self.extra_tracks[track_key] = []
        return self.extra_tracks[track_key]

    def add_audio_item(
        self,
        audio_path: str,
        start_sec: float = 0.0,
        duration: Optional[float] = None,
        volume: float = 1.0,
    ) -> Dict[str, Any]:
        """
        Adds an external audio track (music/BGM/voiceover) onto Track A2.
        Pushes undo state and returns the created audio item dictionary.
        """
        p = Path(audio_path).resolve()
        dur = float(duration or 0.0)
        if dur <= 0.05:
            try:
                import subprocess, json
                res = subprocess.run(
                    [
                        "ffprobe", "-v", "error",
                        "-show_entries", "format=duration",
                        "-of", "json",
                        str(p),
                    ],
                    capture_output=True,
                    text=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    timeout=5,
                )
                data = json.loads(res.stdout)
                dur = float(data.get("format", {}).get("duration", 10.0))
            except Exception:
                dur = 10.0

        dur = max(0.5, dur)
        tl_s = max(0.0, float(start_sec))
        tl_e = round(tl_s + dur, 3)

        self.push_undo()
        if not hasattr(self, "audio_items"):
            self.audio_items = []

        item = {
            "id": self.next_id("aud"),
            "type": "audio",
            "name": p.stem,
            "path": str(p),
            "audio_path": str(p),
            "start_sec": round(tl_s, 3),
            "end_sec": round(tl_e, 3),
            "src_start": 0.0,
            "src_end": round(dur, 3),
            "duration": round(dur, 3),
            "volume": float(volume),
            "muted": False,
            "fade_in": 0.0,
            "fade_out": 0.0,
            "enabled": True,
        }
        self.audio_items.append(item)
        self.recompute_timeline()
        return item

    def delete_track(self, track_key: str) -> bool:
        self.push_undo()
        if hasattr(self, "extra_tracks") and track_key in self.extra_tracks:
            del self.extra_tracks[track_key]
            self.recompute_timeline()
            return True
        if track_key == "A2":
            if hasattr(self, "audio_items"):
                self.audio_items.clear()
            self.recompute_timeline()
            return True
        if track_key == "V2":
            self.media_items.clear()
            self.recompute_timeline()
            return True
        if track_key == "V3":
            self.text_items.clear()
            self.recompute_timeline()
            return True
        if track_key == "V4":
            self.logo_items.clear()
            self.recompute_timeline()
            return True
        return False

    def all_text_items(self) -> List[Dict[str, Any]]:
        items = list(self.text_items)
        if hasattr(self, "extra_tracks"):
            for k, t_list in self.extra_tracks.items():
                if k.startswith("TXT") or k.startswith("V3"):
                    items.extend(t_list)
        return items

    def all_media_items(self) -> List[Dict[str, Any]]:
        items = list(self.media_items)
        if hasattr(self, "extra_tracks"):
            for k, t_list in self.extra_tracks.items():
                if k.startswith("MED") or k.startswith("V2"):
                    items.extend(t_list)
        return items

    def all_logo_items(self) -> List[Dict[str, Any]]:
        items = list(self.logo_items)
        if hasattr(self, "extra_tracks"):
            for k, t_list in self.extra_tracks.items():
                if k.startswith("LOG") or k.startswith("V4"):
                    items.extend(t_list)
        return items

    def split_overlay_at(self, track_key: str, item_idx: int, tl_sec: float) -> Optional[int]:
        t_list = self.get_track_list(track_key)
        if not (0 <= item_idx < len(t_list)):
            return None
        item = t_list[item_idx]
        tot = self.total_duration
        s0 = 0.0 if item.get("full_duration") else float(item.get("start_sec", 0.0))
        e0 = tot if item.get("full_duration") else float(item.get("end_sec", tot))
        if tl_sec - s0 < 0.15 or e0 - tl_sec < 0.15:
            return None

        self.push_undo()
        item["full_duration"] = False
        item["start_sec"] = round(s0, 2)
        item["end_sec"] = round(tl_sec, 2)

        right_item = copy.deepcopy(item)
        right_item["id"] = self.next_id(track_key.lower())
        right_item["start_sec"] = round(tl_sec, 2)
        right_item["end_sec"] = round(e0, 2)
        t_list.insert(item_idx + 1, right_item)
        return item_idx + 1

    def is_item_visible_at(self, track_key: str, item: Dict[str, Any], tl_sec: float) -> bool:
        if not self.track_enabled.get(track_key, True):
            return False
        if not item.get("enabled", True):
            return False
        if item.get("full_duration", False):
            return True
        s = float(item.get("start_sec", 0.0))
        e = float(item.get("end_sec", max(5.0, self.total_duration)))
        return (s - 0.04) <= tl_sec <= (e + 0.04)

    def remap_srt_segments_to_timeline(self, segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Maps SRT/Whisper subtitle segments (in original source timestamps) onto the edited V1 timeline!
        Handles cuts, timeline gaps, deleted middle sections, reordered clips, duplicated hooks, and speed changes.
        """
        if not segments or not self.clips:
            return segments
        self.recompute_timeline()
        remapped = []
        for clip in self.clips:
            cs0 = clip["src_start"]
            cs1 = clip["src_end"]
            tl0 = clip["tl_start"]
            spd = max(0.25, float(clip.get("speed", 1.0)))
            for seg in segments:
                ss = float(seg.get("start", 0.0))
                se = float(seg.get("end", 0.0))
                ov_s = max(cs0, ss)
                ov_e = min(cs1, se)
                if ov_e - ov_s >= 0.12:
                    new_s = tl0 + (ov_s - cs0) / spd
                    new_e = tl0 + (ov_e - cs0) / spd
                    remapped.append({
                        "start": round(new_s, 3),
                        "end": round(new_e, 3),
                        "text": seg.get("text", ""),
                    })
        return remapped


def parse_srt_segments(srt_text: str) -> List[Dict[str, Any]]:
    """
    Parses standard SRT text into [{'start': float, 'end': float, 'text': str}, ...]
    so external .srt subtitle files can be remapped onto edited NLE clips.
    """
    import re
    segments: List[Dict[str, Any]] = []
    if not srt_text:
        return segments
    re_tc = re.compile(
        r"(\d{1,2}):(\d{2}):(\d{2})[,\.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,\.](\d{1,3})"
    )
    blocks = re.split(r"\r?\n\s*\r?\n", srt_text.lstrip("\ufeff").strip())
    for blk in blocks:
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if not lines:
            continue
        tc_idx = -1
        m = None
        for i, ln in enumerate(lines[:3]):
            m = re_tc.search(ln)
            if m:
                tc_idx = i
                break
        if m is None or tc_idx < 0:
            continue
        s_sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4).ljust(3, "0")[:3]) / 1000.0
        e_sec = int(m.group(5)) * 3600 + int(m.group(6)) * 60 + int(m.group(7)) + int(m.group(8).ljust(3, "0")[:3]) / 1000.0
        txt = "\n".join(lines[tc_idx + 1:]).strip()
        if txt and e_sec > s_sec:
            segments.append({"start": round(s_sec, 3), "end": round(e_sec, 3), "text": txt})
    return segments


class FastVideoPreviewProvider:
    """
    Ultra-low-latency video frame decoder powered by PyAV + C libswscale (with FFmpeg CLI fallback).
    Maintains a persistent packet/frame iterator for sequential 30 FPS playback (~1.5-4ms per frame)
    and seeks keyframes only on backward scrubs or large forward jumps!
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._container = None
        self._stream = None
        self._stream_rotation: int = 0
        self._frame_iter = None
        self._open_path: Optional[str] = None
        self._last_decoded_sec: float = -999.0
        self._last_max_dim: int = 0
        self._last_pil: Optional[Image.Image] = None

    def close(self):
        with self._lock:
            self._frame_iter = None
            if self._container is not None:
                try:
                    self._container.close()
                except Exception:
                    pass
                self._container = None
                self._stream = None
                self._stream_rotation = 0
                self._open_path = None
                self._last_decoded_sec = -999.0
                self._last_pil = None

    def get_frame(self, video_path: Path, timestamp_sec: float, max_dim: int = 640, fast_mode: bool = False, is_cancelled=None) -> Optional[Image.Image]:
        p_str = str(Path(video_path).resolve())
        ts = max(0.0, float(timestamp_sec or 0.0))
        max_dim = max(160, int(max_dim or 640))

        if av is not None:
            with self._lock:
                try:
                    if self._open_path != p_str or self._container is None:
                        self._frame_iter = None
                        if self._container is not None:
                            try:
                                self._container.close()
                            except Exception:
                                pass
                        self._container = av.open(p_str, timeout=5.0)
                        v_streams = [s for s in self._container.streams.video]
                        if not v_streams:
                            self._container.close()
                            self._container = None
                            return None
                        self._stream = v_streams[0]
                        self._stream.thread_type = "AUTO"
                        self._stream_rotation = 0
                        if hasattr(self._stream, "metadata") and self._stream.metadata:
                            try:
                                self._stream_rotation = int(round(float(self._stream.metadata.get("rotate", 0) or 0)))
                            except (ValueError, TypeError):
                                self._stream_rotation = 0
                        self._frame_iter = self._container.decode(self._stream)
                        self._open_path = p_str
                        self._last_decoded_sec = -999.0
                        self._last_pil = None

                    delta = ts - self._last_decoded_sec

                    # 1. Quick reuse if within tiny playback jitter window (-0.05s to +0.005s)
                    if (
                        (-0.05 <= delta <= 0.005 or abs(ts - getattr(self, "_last_requested_sec", -999)) < 1e-7)
                        and self._last_pil is not None
                        and self._last_max_dim == max_dim
                    ):
                        return self._last_pil

                    # 2. Seek when scrubbing backward (< -0.05s) or jumping forward (> 0.40s) or on reset
                    need_seek = (delta < -0.05) or (delta > 0.40) or (self._last_decoded_sec < 0) or (self._frame_iter is None)
                    if need_seek:
                        tb = float(self._stream.time_base) if self._stream.time_base else (1.0 / 30.0)
                        seek_sec = max(0.0, ts - 0.04)
                        seek_pts = int(seek_sec / tb)
                        try:
                            self._container.seek(seek_pts, stream=self._stream, any_frame=False, backward=True)
                        except Exception:
                            self._container.seek(int(seek_sec * av.time_base), any_frame=False, backward=True)
                        self._frame_iter = self._container.decode(self._stream)

                    best_frame = None
                    tb = float(self._stream.time_base) if self._stream.time_base else (1.0 / 30.0)
                    frames_checked = 0
                    max_scan = (30 if need_seek else 6) if fast_mode else (250 if need_seek else 16)
                    max_scan_time = 0.035 if fast_mode else 0.40
                    t_scan_start = time.perf_counter()

                    for frame in self._frame_iter:
                        if is_cancelled is not None and is_cancelled():
                            return None
                        frames_checked += 1
                        f_sec = float(frame.pts * tb) if frame.pts is not None else ts
                        best_frame = frame
                        self._last_decoded_sec = f_sec
                        if f_sec >= ts - 1e-7:
                            break
                        if fast_mode and (frames_checked >= max_scan or time.perf_counter() - t_scan_start > max_scan_time):
                            # A partial keyframe decode is not the requested frame.
                            return None

                    if best_frame is not None:
                        w, h = best_frame.width, best_frame.height
                        if max(w, h) > max_dim:
                            scale = max_dim / float(max(w, h))
                            nw = max(2, int(w * scale) & ~1)
                            nh = max(2, int(h * scale) & ~1)
                            rgb_frame = best_frame.reformat(width=nw, height=nh, format="rgb24")
                        else:
                            rgb_frame = best_frame.reformat(format="rgb24")
                        pil_im = rgb_frame.to_image()

                        f_rot = 0
                        try:
                            f_rot = int(round(float(getattr(best_frame, "rotation", 0) or getattr(self, "_stream_rotation", 0) or 0)))
                        except (ValueError, TypeError):
                            f_rot = 0

                        if f_rot:
                            rot_cw = (-f_rot) % 360
                            if rot_cw == 90:
                                pil_im = pil_im.transpose(Image.Transpose.ROTATE_270)
                            elif rot_cw == 180:
                                pil_im = pil_im.transpose(Image.Transpose.ROTATE_180)
                            elif rot_cw == 270:
                                pil_im = pil_im.transpose(Image.Transpose.ROTATE_90)

                        self._last_pil = pil_im
                        self._last_requested_sec = ts
                        self._last_max_dim = max_dim
                        return pil_im
                    elif self._last_pil is not None:
                        return self._last_pil
                except Exception:
                    self._frame_iter = None
                    try:
                        if self._container is not None:
                            self._container.close()
                    except Exception:
                        pass
                    self._container = None
                    self._open_path = None

        # Fallback to FFmpeg frame extractor
        try:
            return extract_video_sample_frame(video_path, timestamp=max(0.05, ts), max_dim=max_dim)
        except Exception:
            return None


class WaveformPeaks(list):
    """List of normalized peaks [0.0..1.0] with exact audio duration metadata."""
    def __init__(self, items=(), duration: float = 0.0):
        super().__init__(items)
        self.duration = float(duration)


def _process_audio_samples(samples: np.ndarray, num_buckets: Optional[int] = None) -> Optional[WaveformPeaks]:
    if samples is None or samples.size == 0:
        return None
    actual_dur = float(samples.size / 2000.0)

    if num_buckets is not None and num_buckets > 0:
        b = min(num_buckets, samples.size)
        splits = np.array_split(samples, b)
        p_max = np.array([float(np.max(ch)) if ch.size else 0.0 for ch in splits], dtype=np.float32)
        p_rms = np.array([float(np.sqrt(np.mean(ch ** 2))) if ch.size else 0.0 for ch in splits], dtype=np.float32)
    else:
        # Fixed 400 peaks/second (every 5 samples at 2000 Hz = 2.5 ms)
        # Avoid any array padding which dilates time coordinates!
        chunk_size = 5
        n_chunks = max(1, samples.size // chunk_size)
        reshaped = samples[:n_chunks * chunk_size].reshape(n_chunks, chunk_size)
        p_max = reshaped.max(axis=1)
        p_rms = np.sqrt(np.mean(reshaped ** 2, axis=1))
        if samples.size % chunk_size != 0 and samples.size > chunk_size:
            rem = samples[n_chunks * chunk_size:]
            p_max = np.append(p_max, rem.max())
            p_rms = np.append(p_rms, np.sqrt(np.mean(rem ** 2)))

    peaks = 0.65 * p_max + 0.35 * (p_rms * 2.0)
    p99 = float(np.percentile(peaks, 99)) if peaks.size else 1.0
    denom = max(100.0, p99)
    norm = np.clip(peaks / denom, 0.0, 1.0)
    # Subtle noise floor gate at 0.3% (0.003) so background hiss doesn't clutter pauses,
    # but actual low-volume speech, breathing or whispers are preserved and NEVER zeroed out!
    gate = 0.003
    norm = np.where(norm < gate, 0.0, (norm - gate) / (1.0 - gate))
    # Speech syllable contrast curve (gamma 0.82 lifts subtle voice details)
    norm = np.power(norm, 0.82)
    norm = np.clip(norm, 0.0, 1.0)
    # Fast vectorized rounding and conversion
    out_list = np.round(norm, 3).tolist()
    return WaveformPeaks(out_list, duration=actual_dur)


def _waveform_cache_path(media_path: Path, num_buckets: Optional[int]) -> Optional[Path]:
    try:
        st = media_path.stat()
        key = f"{media_path}|{st.st_size}|{st.st_mtime_ns}|{num_buckets}"
        digest = hashlib.sha1(key.encode("utf-8", errors="ignore")).hexdigest()
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ClipCraft" / "waveform_cache"
        base.mkdir(parents=True, exist_ok=True)
        return base / f"{digest}.npz"
    except Exception:
        return None


def extract_audio_waveform_peaks(
    media_path: Path,
    num_buckets: Optional[int] = None,
    ffmpeg_exe: Optional[str] = None,
    duration: Optional[float] = None,
) -> Optional[List[float]]:
    """
    Extracts real high-resolution audio waveform peak bars across the media file
    with disk caching, noise-floor gating, and speech dynamic enhancement so word and
    sentence boundaries are sharply distinguishable, just like DaVinci Resolve.
    """
    media_path = Path(media_path).resolve()
    if not media_path.is_file():
        return None

    cache_file = _waveform_cache_path(media_path, num_buckets)
    if cache_file and cache_file.is_file():
        try:
            with np.load(str(cache_file), allow_pickle=False) as z:
                arr = z["peaks"]
                dur = float(z["duration"][0])
                if arr is not None and arr.size > 0:
                    return WaveformPeaks(arr.tolist(), duration=dur)
        except Exception:
            pass

    def _save_cache(wf: WaveformPeaks):
        if not cache_file or not wf:
            return
        try:
            tmp = cache_file.with_suffix(".tmp.npz")
            np.savez_compressed(
                str(tmp),
                peaks=np.asarray(wf, dtype=np.float32),
                duration=np.asarray([float(wf.duration)], dtype=np.float64),
            )
            tmp.replace(cache_file)
        except Exception:
            pass

    # 1. Fast Native FFmpeg raw s16le stream at 2000 Hz (normal priority, skip video/subs/data)
    try:
        ff = ffmpeg_exe or "ffmpeg"
        cmd = [
            str(ff),
            "-hide_banner",
            "-loglevel", "error",
            "-threads", "0",
            "-i", str(media_path),
            "-vn", "-sn", "-dn",
            "-ac", "1",
            "-ar", "2000",
            "-f", "s16le",
            "-",
        ]
        cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            cmd,
            capture_output=True,
            creationflags=cflags,
            timeout=120,
        )
        if res.returncode == 0 and res.stdout:
            samples = np.abs(np.frombuffer(res.stdout, dtype=np.int16).astype(np.float32))
            res_peaks = _process_audio_samples(samples, num_buckets)
            if res_peaks:
                _save_cache(res_peaks)
                return res_peaks
    except Exception:
        pass

    # 2. PyAV fallback
    if av is not None:
        try:
            chunks = []
            with av.open(str(media_path)) as container:
                if not container.streams.audio:
                    return None
                a_stream = container.streams.audio[0]
                resampler = av.AudioResampler(format="s16", layout="mono", rate=2000)
                for frame in container.decode(a_stream):
                    for rf in resampler.resample(frame):
                        arr = rf.to_ndarray()
                        chunks.append(arr.reshape(-1))
            if chunks:
                samples = np.abs(np.concatenate(chunks).astype(np.float32))
                res_peaks = _process_audio_samples(samples, num_buckets)
                if res_peaks:
                    _save_cache(res_peaks)
                    return res_peaks
        except Exception:
            pass

    return None
