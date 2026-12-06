"""Embedded mpv preview with an output-synchronised clock.

The small VLC-shaped interface keeps window/inspector code independent of the
backend. No VLC input timestamps, estimated wall clock, or timeout is used as
proof that audio/video is ready. Native calls stay on the UI/transport thread.
"""
import ctypes as C
import ctypes.util
import os
import sys
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path


class State(IntEnum):
    NothingSpecial = 0
    Opening = 1
    Buffering = 2
    Playing = 3
    Paused = 4
    Stopped = 5
    Ended = 6
    Error = 7


class VideoAdjustOption:
    Enable = 0


class MediaSlaveType:
    subtitle = 0


@dataclass(frozen=True)
class PlaybackSnapshot:
    seconds: float
    ready: bool
    playing: bool
    seeking: bool
    ended: bool
    av_sync: float = 0.0
    error: object = None


class _Event(C.Structure):
    _fields_ = [("event_id", C.c_int), ("error", C.c_int),
                ("reply_userdata", C.c_uint64), ("data", C.c_void_p)]


class _EndFile(C.Structure):
    _fields_ = [("reason", C.c_int), ("error", C.c_int)]


class _Property(C.Structure):
    _fields_ = [("name", C.c_char_p), ("format", C.c_int), ("data", C.c_void_p)]


_library = None


def _load_library():
    global _library
    if _library is not None:
        return _library
    root = Path(__file__).resolve().parents[1]
    roots = [Path(getattr(sys, "_MEIPASS", root)), Path(sys.executable).parent,
             root / "tools" / "mpv", root]
    names = ("libmpv-2.dll", "mpv-2.dll") if os.name == "nt" else ("libmpv.so.2", "libmpv.dylib")
    candidates = [str(p / n) for p in roots for n in names if (p / n).is_file()]
    found = C.util.find_library("mpv")
    if found:
        candidates.append(found)
    if not candidates:
        raise RuntimeError("Preview runtime missing. Run: py -3.12 scripts/setup_mpv.py")
    lib = C.CDLL(candidates[0])
    signatures = {
        "mpv_create": (C.c_void_p, []),
        "mpv_initialize": (C.c_int, [C.c_void_p]),
        "mpv_set_option_string": (C.c_int, [C.c_void_p, C.c_char_p, C.c_char_p]),
        "mpv_set_property_string": (C.c_int, [C.c_void_p, C.c_char_p, C.c_char_p]),
        "mpv_get_property_string": (C.c_void_p, [C.c_void_p, C.c_char_p]),
        "mpv_command": (C.c_int, [C.c_void_p, C.POINTER(C.c_char_p)]),
        "mpv_wait_event": (C.POINTER(_Event), [C.c_void_p, C.c_double]),
        "mpv_observe_property": (C.c_int, [C.c_void_p, C.c_uint64, C.c_char_p, C.c_int]),
        "mpv_free": (None, [C.c_void_p]),
        "mpv_terminate_destroy": (None, [C.c_void_p]),
        "mpv_error_string": (C.c_char_p, [C.c_int]),
    }
    for name, (result, args) in signatures.items():
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args
    _library = lib
    return lib


class Media:
    def __init__(self, path):
        self.path = str(path)
        self.start = 0.0
        self.audio_only = False

    def add_option(self, option):
        if option.startswith(":start-time="):
            self.start = float(option.split("=", 1)[1])
        elif option == ":no-video":
            self.audio_only = True


class AudioEqualizer:
    def __init__(self):
        self.preamp = 0.0
        self.bands = {}

    def set_preamp(self, value):
        self.preamp = float(value)

    def set_amp_at_index(self, index, value):
        self.bands[int(index)] = float(value)


class Instance:
    def __init__(self, *legacy_options):
        _load_library()
        self.players = []

    def media_new(self, path):
        return Media(path)

    def media_player_new(self):
        player = MediaPlayer()
        self.players.append(player)
        return player

    def release(self):
        for player in self.players:
            player.release()
        self.players.clear()


class MediaPlayer:
    def __init__(self, *, audio_output=None, video_output=None):
        self.lib = _load_library()
        self.handle = self.lib.mpv_create()
        if not self.handle:
            raise RuntimeError("Could not create preview player")
        self.media = None
        self._loaded = False
        self._file_loaded = False
        self._deferred_seek = None
        self._waiting_restart = False
        self._error = None
        self._paused = True
        self._target = 0.0
        self._hwnd = None
        self._properties = {}
        options = {"config": "no", "terminal": "no", "msg-level": "all=no",
                   "idle": "yes", "keep-open": "yes", "pause": "yes",
                   "input-default-bindings": "no", "input-vo-keyboard": "no",
                   "osc": "no", "osd-level": "0", "video-sync": "audio",
                   "hr-seek": "yes", "hr-seek-framedrop": "yes",
                   "audio-buffer": "0.02", "hwdec": "auto-safe"}
        if audio_output:
            options["ao"] = audio_output
        if video_output:
            options["vo"] = video_output
        for key, val in options.items():
            self._check(self.lib.mpv_set_option_string(self.handle, key.encode(), val.encode()))
        self._check(self.lib.mpv_initialize(self.handle))
        # Native property notifications avoid blocking Tk on synchronous core
        # queries while a hardware decoder is seeking or uploading a frame.
        properties = {"time-pos": 5, "avsync": 5, "duration": 5, "video-format": 1,
                      "core-idle": 3, "seeking": 3, "eof-reached": 3}
        for ident, (name, fmt) in enumerate(properties.items(), 1):
            self._check(self.lib.mpv_observe_property(self.handle, ident, name.encode(), fmt))

    def _check(self, result):
        if result < 0:
            raise RuntimeError(self.lib.mpv_error_string(result).decode("utf-8", "replace"))
        return result

    def _get(self, name, default=None):
        if not self.handle:
            return default
        ptr = self.lib.mpv_get_property_string(self.handle, name.encode())
        if not ptr:
            return default
        try:
            return C.string_at(ptr).decode("utf-8", "replace")
        finally:
            self.lib.mpv_free(ptr)

    def _number(self, name, default=0.0):
        try:
            return float(self._get(name, default))
        except (TypeError, ValueError):
            return default

    def _set(self, name, value):
        self._check(self.lib.mpv_set_property_string(self.handle, name.encode(), str(value).encode()))

    def _command(self, *args):
        values = [str(a).encode("utf-8") for a in args]
        argv = (C.c_char_p * (len(values) + 1))(*values, None)
        self._check(self.lib.mpv_command(self.handle, argv))

    def _events(self):
        while self.handle:
            event = self.lib.mpv_wait_event(self.handle, 0).contents
            if event.event_id == 0:
                break
            if event.event_id == 21:  # MPV_EVENT_PLAYBACK_RESTART: output after seek/load
                self._waiting_restart = False
            elif event.event_id == 8:  # MPV_EVENT_FILE_LOADED: seek commands now accepted
                self._file_loaded = True
            elif event.event_id == 22 and event.data:  # MPV_EVENT_PROPERTY_CHANGE
                prop = C.cast(event.data, C.POINTER(_Property)).contents
                name = prop.name.decode()
                value = None
                if prop.data and prop.format == 5:
                    value = C.cast(prop.data, C.POINTER(C.c_double)).contents.value
                elif prop.data and prop.format == 3:
                    value = bool(C.cast(prop.data, C.POINTER(C.c_int)).contents.value)
                elif prop.data and prop.format == 1:
                    raw = C.cast(prop.data, C.POINTER(C.c_char_p)).contents.value
                    value = raw.decode("utf-8", "replace") if raw else None
                self._properties[name] = value
            elif event.event_id == 7 and event.data:  # MPV_EVENT_END_FILE
                end = C.cast(event.data, C.POINTER(_EndFile)).contents
                if end.reason == 4:
                    self._error = end.error
                    self._waiting_restart = False
        if self._file_loaded and self._deferred_seek is not None:
            target = self._deferred_seek
            self._deferred_seek = None
            self._waiting_restart = True
            self._command("seek", f"{target:.6f}", "absolute+exact")

    def snapshot(self):
        self._events()
        seeking = self._waiting_restart or self._deferred_seek is not None or bool(self._properties.get("seeking"))
        ended = bool(self._properties.get("eof-reached"))
        seconds = self._properties.get("time-pos")
        seconds = -1.0 if seconds is None else seconds
        ready = self._loaded and not seeking and seconds >= 0 and self._error is None
        playing = ready and not self._paused and self._properties.get("core-idle") is False
        if ready and (self._paused or not self._properties.get("video-format")):
            # Audio-only property events are emitted less often than video frame
            # events. Read the actual audio clock for drift correction, rather
            # than treating its last notification as a stalled output.
            seconds = self._number("time-pos", seconds)
        return PlaybackSnapshot(seconds, ready, playing, seeking, ended,
                                self._properties.get("avsync") or 0.0, self._error)

    def set_media(self, media):
        if self._loaded:
            self.stop()
        self.media = media
        self._target = media.start
        self._error = None

    def prepare(self):
        """Load/seek while paused; PLAYBACK_RESTART is the readiness barrier."""
        if self._loaded:
            return
        if self.media is None:
            raise RuntimeError("No preview media selected")
        self._events()
        self._set("pause", "yes")
        self._paused = True
        self._set("vid", "no" if self.media.audio_only else "auto")
        if self._hwnd is not None:
            self._set("wid", int(self._hwnd))
        self._set("start", f"{self._target:.6f}")
        self._waiting_restart = True
        self._file_loaded = False
        self._properties.update({"time-pos": None, "core-idle": True,
                                 "seeking": True, "eof-reached": False})
        self._command("loadfile", self.media.path, "replace")
        self._loaded = True

    def play(self):
        self.prepare()
        self.set_pause(0)
        return 0

    def set_pause(self, paused):
        self._paused = bool(paused)
        self._set("pause", "yes" if paused else "no")

    def pause(self):
        self.set_pause(not self._paused)

    def stop(self):
        if self.handle and self._loaded:
            self._command("stop")
        self._loaded = False
        self._file_loaded = False
        self._deferred_seek = None
        self._paused = True
        self._waiting_restart = False

    def set_time(self, milliseconds):
        target = max(0.0, milliseconds / 1000.0)
        self._target = target
        if not self._loaded:
            return
        self._events()  # Discard acknowledgements of earlier requests before this one.
        self._waiting_restart = True
        self._properties.update({"time-pos": None, "seeking": True, "eof-reached": False})
        if self._file_loaded:
            self._command("seek", f"{target:.6f}", "absolute+exact")
        else:
            # loadfile is asynchronous. Keep only the newest request until the
            # demuxer accepts seeks; never queue a series of obsolete positions.
            self._deferred_seek = target

    def get_time(self):
        return round(self.snapshot().seconds * 1000)

    def get_length(self):
        self._events()
        return round((self._properties.get("duration") or 0.0) * 1000)

    def get_state(self):
        snap = self.snapshot()
        if self._error is not None:
            return State.Error
        if not self._loaded:
            return State.Stopped
        if snap.ended:
            return State.Ended
        if not snap.ready:
            return State.Buffering
        return State.Paused if self._paused else State.Playing

    def is_playing(self):
        return self._loaded and not self._paused and self.get_state() not in (State.Error, State.Ended)

    def get_rate(self):
        return self._number("speed", 1.0)

    def set_rate(self, rate):
        self._set("speed", rate)

    def set_hwnd(self, hwnd):
        if self._hwnd == hwnd:
            return
        # mpv's wid is applied when the video output opens. For an existing
        # Windows output, reparent its child without restarting the decoder.
        if os.name == "nt" and self._hwnd and self._loaded:
            user32 = C.windll.user32
            user32.GetWindow.argtypes = [C.c_void_p, C.c_uint]
            user32.GetWindow.restype = C.c_void_p
            user32.SetParent.argtypes = [C.c_void_p, C.c_void_p]
            child = user32.GetWindow(self._hwnd, 5)  # GW_CHILD
            if child:
                user32.SetParent(child, hwnd)
                class Rect(C.Structure):
                    _fields_ = [(n, C.c_long) for n in ("left", "top", "right", "bottom")]
                rect = Rect()
                user32.GetClientRect.argtypes = [C.c_void_p, C.POINTER(Rect)]
                user32.MoveWindow.argtypes = [C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int]
                if user32.GetClientRect(hwnd, C.byref(rect)):
                    user32.MoveWindow(child, 0, 0, max(1, rect.right), max(1, rect.bottom), 1)
                self._hwnd = hwnd
                return  # Setting mpv's wid here would reinitialise VO and seek.
        self._set("wid", int(hwnd))
        self._hwnd = hwnd

    set_xwindow = set_hwnd
    set_nsobject = set_hwnd

    def audio_set_volume(self, volume):
        self._set("volume", volume)

    def audio_set_mute(self, muted):
        self._set("mute", "yes" if muted else "no")

    def audio_get_mute(self):
        return self._get("mute", "no") == "yes"

    def audio_set_delay(self, microseconds):
        self._set("audio-delay", microseconds / 1_000_000)

    def video_set_track(self, track):
        self._set("vid", "no" if track == -1 else str(track))

    def video_set_aspect_ratio(self, ratio):
        self._set("video-aspect-override", ratio or "-1")

    def video_set_crop_geometry(self, ratio):
        if isinstance(ratio, bytes):
            ratio = ratio.decode()
        self._set("panscan", 1 if ratio else 0)

    def video_set_adjust_int(self, option, value):
        # Colour composition is owned by the studio canvas, not the player.
        pass

    def add_slave(self, kind, uri, select):
        self._command("sub-add", uri, "select" if select else "auto")

    def set_equalizer(self, eq):
        frequencies = (60, 170, 310, 600, 1000, 3000, 6000, 12000, 14000, 16000)
        filters = [f"equalizer=f={frequencies[i]}:t=o:w=1:g={gain}"
                   for i, gain in sorted(eq.bands.items()) if gain]
        # Volume boost is already applied by the transport; do not double it.
        self._set("af", "lavfi=[" + ",".join(filters) + "]" if filters else "")

    def release(self):
        if self.handle:
            self.lib.mpv_terminate_destroy(self.handle)
            self.handle = None


class AudioMasteringPlayer(MediaPlayer):
    """Audio-only audition using the same FFmpeg filters as mastering export."""

    def __init__(self, *, audio_output=None):
        super().__init__(audio_output=audio_output, video_output="null")
        self._mastering_filters = ()
        self._mastering_graph_filters = ()

    def set_filters(self, filters):
        filters = tuple(filters)
        if filters == self._mastering_filters:
            return

        gain = next(item for item in filters if item.startswith("volume="))
        old = self._mastering_filters
        if self._file_loaded and not self._waiting_restart and old and len(old) == len(filters) and all(
            before == after or (before.startswith("volume=") and after == gain)
            for before, after in zip(old, filters)
        ):
            try:
                self._command("af-command", "mastering", "volume", gain.split("=", 1)[1],
                              "volume@mastering_gain")
            except RuntimeError:
                self._set_mastering_graph(filters)
        else:
            self._set_mastering_graph(filters)
        self._mastering_filters = filters

    def _set_mastering_graph(self, filters):
        graph = [item.replace("volume=", "volume@mastering_gain=", 1) if item.startswith("volume=") else item
                 for item in filters]
        meter = "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=Peak_level"
        self._set("af", "@mastering:lavfi=[" + ",".join((*graph, meter)) + "]")
        self._mastering_graph_filters = filters

    def set_time(self, milliseconds):
        # A seek rebuilds lavfi from its original options, so persist live
        # volume changes in the graph specification before seeking.
        if self._mastering_filters != self._mastering_graph_filters:
            self._set_mastering_graph(self._mastering_filters)
        super().set_time(milliseconds)

    def has_audio(self):
        return not self._file_loaded or self._get("aid", "no") != "no"

    def peak_db(self):
        return self._number("af-metadata/mastering/lavfi.astats.Overall.Peak_level", float("-inf"))
