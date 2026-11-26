"""Map an acknowledged media output clock onto the edited timeline.

Only empty timeline gaps use elapsed wall time. Media playback never advances on
an estimate, stale input time, or a seek timeout. The backend owns A/V sync.
"""
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple


@dataclass
class SyncTickResult:
    action: str
    tl_sec: float
    src_sec: float
    active_clip_idx: int
    target_seek_ms: Optional[int] = None
    next_clip: Optional[Dict[str, Any]] = None
    is_gap: bool = False


class PlayheadSyncEngine:
    def __init__(self):
        self.seek_pending = False
        self.seek_target_ms = 0
        self.seek_target_tl = 0.0
        self.seek_start_ts = 0.0
        self.seek_initial_ms = -1
        self.seek_first_seen_ms = None
        self.vlc_smooth_sec = None  # compatibility: last confirmed source time
        self.vlc_last_perf = None
        self.vlc_last_ms = None
        self.vlc_last_set_time_ms = None
        self.in_gap = False
        self.gap_last_wall_ts = 0.0
        self.active_clip_idx = 0
        self._seek_guard_until = 0.0
        self._seek_guard_tl = 0.0
        self._seek_guard_ms = 0

    def prepare_seek(self, tl_sec, src_sec, is_playing, current_vlc_ms=-1,
                     force_seek=False, clip_idx=None) -> Tuple[bool, int]:
        target = round(max(0.0, float(src_sec)) * 1000)
        same_request = (self.seek_pending and self.seek_target_ms == target
                        and self.seek_target_tl == float(tl_sec)
                        and (clip_idx is None or clip_idx == self.active_clip_idx))
        if clip_idx is not None:
            self.active_clip_idx = int(clip_idx)
        self.in_gap = False
        if same_request and not force_seek:
            return False, target
        # Never swallow a distinct frame/nudge (the old tolerance was 150 ms).
        need_seek = force_seek or current_vlc_ms != target
        self.seek_pending = bool(is_playing)
        self.seek_target_ms = target
        self.seek_target_tl = float(tl_sec)
        self.seek_start_ts = time.monotonic()
        self.seek_initial_ms = current_vlc_ms
        self.seek_first_seen_ms = None
        self.vlc_smooth_sec = float(src_sec)
        self.vlc_last_ms = None
        self.vlc_last_set_time_ms = target
        self._seek_guard_until = time.monotonic() + 4.0 if is_playing else 0.0
        self._seek_guard_tl = float(tl_sec)
        self._seek_guard_ms = target
        return need_seek, target

    def enter_gap(self, tl_sec, clip_idx):
        self.in_gap = True
        self.gap_last_wall_ts = time.monotonic()
        self.active_clip_idx = clip_idx
        self.seek_pending = False

    def on_pause(self, cur_tl, cur_src):
        self.in_gap = False
        self.seek_pending = False
        self._seek_guard_until = 0.0
        self.seek_target_tl = cur_tl
        self.seek_target_ms = round(cur_src * 1000)
        self.vlc_smooth_sec = cur_src
        self.vlc_last_ms = None
        self.vlc_last_perf = None
        self.vlc_last_set_time_ms = None

    def on_stop(self, reset_position=True):
        self.on_pause(0.0 if reset_position else self.seek_target_tl,
                      0.0 if reset_position else self.seek_target_ms / 1000)
        self.seek_first_seen_ms = None
        if reset_position:
            self.active_clip_idx = 0

    @staticmethod
    def segments(project):
        # Merged clips retain sub-clips with independent source times/speeds.
        result = []
        for index, parent in enumerate(getattr(project, "clips", [])):
            start = float(parent["tl_start"])
            for child in parent.get("sub_clips") or [parent]:
                clip = dict(child)
                speed = max(0.25, float(clip.get("speed", 1.0)))
                duration = (float(clip["src_end"]) - float(clip["src_start"])) / speed
                clip.update(tl_start=start, tl_end=start + duration, tl_dur=duration)
                result.append((index, clip))
                start += duration
        return result

    def tick(self, current_vlc_ms, is_vlc_playing, speed, nle_project,
             total_duration, current_playhead_tl, presentation_ready=None):
        source = max(0.0, current_vlc_ms / 1000.0)
        segments = self.segments(nle_project)
        if self.in_gap:
            now = time.monotonic()
            target = current_playhead_tl + max(0, now - self.gap_last_wall_ts) * speed
            self.gap_last_wall_ts = now
            upcoming = next(((idx, c) for idx, c in segments
                             if c["tl_start"] >= current_playhead_tl - 1e-7), None)
            if upcoming and target >= upcoming[1]["tl_start"]:
                idx, clip = upcoming
                # Land on the boundary: UI lag must not skip the start of a clip.
                tl, src = clip["tl_start"], clip["src_start"]
                need, ms = self.prepare_seek(tl, src, True, current_vlc_ms, clip_idx=idx)
                return SyncTickResult("GAP_EXIT", tl, src, idx,
                                      ms if need else None, clip)
            if total_duration > 0 and target >= total_duration:
                self.in_gap = False
                return SyncTickResult("ENDED", total_duration, source, self.active_clip_idx)
            return SyncTickResult("GAP_ADVANCE", target, 0.0, self.active_clip_idx, is_gap=True)

        # A native PLAYBACK_RESTART acknowledgement is preferred. Legacy/test
        # callers must demonstrate forward progress after arriving at target.
        if presentation_ready is None:
            presentation_ready = current_vlc_ms >= 0 and is_vlc_playing
            if self.seek_pending:
                if self.seek_first_seen_ms is None and current_vlc_ms >= self.seek_target_ms:
                    self.seek_first_seen_ms = current_vlc_ms
                presentation_ready = (presentation_ready and self.seek_first_seen_ms is not None
                                      and current_vlc_ms > self.seek_first_seen_ms
                                      and current_vlc_ms >= self.seek_target_ms)
        if not presentation_ready or not is_vlc_playing:
            tl = self.seek_target_tl if self.seek_pending else current_playhead_tl
            src = self.seek_target_ms / 1000 if self.seek_pending else (self.vlc_smooth_sec or source)
            return SyncTickResult("SEEK_WAIT", tl, src, self.active_clip_idx)
        if (self.seek_pending or time.monotonic() < self._seek_guard_until) and current_vlc_ms >= 0:
            guard_ms = self.seek_target_ms if self.seek_pending else self._seek_guard_ms
            guard_tl = self.seek_target_tl if self.seek_pending else self._seek_guard_tl
            if current_vlc_ms < guard_ms - 60 and (time.monotonic() - self.seek_start_ts) < 4.0:
                return SyncTickResult("SEEK_WAIT", guard_tl, guard_ms / 1000, self.active_clip_idx)
        self.seek_pending = False
        self.vlc_smooth_sec = source
        self.vlc_last_ms = current_vlc_ms

        if not segments:
            return SyncTickResult("ADVANCE", source, source, self.active_clip_idx)
        slot = next((i for i, (idx, c) in enumerate(segments)
                     if idx == self.active_clip_idx and
                     c["tl_start"] <= current_playhead_tl < c["tl_end"]), None)
        if slot is None:
            slot = next((i for i, (idx, _) in enumerate(segments)
                         if idx == self.active_clip_idx), 0)
        idx, clip = segments[slot]
        if source >= clip["src_end"]:
            if slot + 1 >= len(segments):
                if total_duration > clip["tl_end"] + 1e-6:
                    self.enter_gap(clip["tl_end"], idx)
                    return SyncTickResult("GAP_ENTER", clip["tl_end"], clip["src_end"], idx, is_gap=True)
                return SyncTickResult("ENDED", clip["tl_end"], clip["src_end"], idx)
            next_idx, following = segments[slot + 1]
            if following["tl_start"] > clip["tl_end"] + 1e-6:
                self.enter_gap(clip["tl_end"], next_idx)
                return SyncTickResult("GAP_ENTER", clip["tl_end"], clip["src_end"], next_idx,
                                      next_clip=following, is_gap=True)
            self.active_clip_idx = next_idx
            # Truly contiguous source cuts can keep the decoder running.
            same_file = following.get("file_path") == clip.get("file_path")
            contiguous = same_file and abs(following["src_start"] - clip["src_end"]) < 1e-4
            if contiguous:
                tl = following["tl_start"] + max(0, source - following["src_start"]) / max(0.25, following.get("speed", 1.0))
                return SyncTickResult("CLIP_SEAM", min(tl, following["tl_end"]), source,
                                      next_idx, next_clip=following)
            _, ms = self.prepare_seek(following["tl_start"], following["src_start"], True,
                                      current_vlc_ms, True, next_idx)
            return SyncTickResult("CLIP_SEAM", following["tl_start"], following["src_start"],
                                  next_idx, ms, following)
        tl = clip["tl_start"] + max(0, source - clip["src_start"]) / max(0.25, clip.get("speed", 1.0))
        return SyncTickResult("ADVANCE", min(tl, clip["tl_end"]), source, idx)
