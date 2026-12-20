import os
import re
import sys
import threading
from typing import Dict, Any, Optional, Callable

try:
    import dbus
    import dbus.service
    import dbus.mainloop.glib
    from gi.repository import GLib
    HAS_DBUS = True
except ImportError:
    HAS_DBUS = False

MPRIS_PATH = "/org/mpris/MediaPlayer2"
MPRIS_IFACE = "org.mpris.MediaPlayer2"
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
PROPERTIES_IFACE = "org.freedesktop.DBus.Properties"

class MPRISServer:
    def __init__(self, engine, on_next: Optional[Callable] = None, on_prev: Optional[Callable] = None):
        self.engine = engine
        self.on_next = on_next
        self.on_prev = on_prev
        self.bus = None
        self.bus_name = None
        self.service_object = None
        self.glib_loop = None
        self.thread = None
        self.available = False

    def start(self) -> bool:
        if not HAS_DBUS:
            print("[MPRIS] dbus-python or GLib not available, MPRIS integration disabled.")
            return False

        if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
            print("[MPRIS] DBUS_SESSION_BUS_ADDRESS not found, skipping MPRIS service.")
            return False

        try:
            ml = dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
            self.bus = dbus.SessionBus(mainloop=ml)
            self.bus_name = dbus.service.BusName("org.mpris.MediaPlayer2.LiquidAudio", self.bus)
            self.service_object = _MPRISDBusObject(self, self.bus)
            self.available = True

            self.engine.add_listener(self._on_engine_update)

            self._glib_ctx = GLib.MainContext.new()
            self.glib_loop = GLib.MainLoop.new(self._glib_ctx, False)
            self.thread = threading.Thread(target=self._run_glib_loop, daemon=True)
            self.thread.start()
            print("[MPRIS] Registered D-Bus service: org.mpris.MediaPlayer2.LiquidAudio")
            return True
        except Exception as e:
            print(f"[MPRIS] Failed to initialize D-Bus session bus: {e}")
            self.available = False
            return False

    def _run_glib_loop(self):
        self.glib_loop.run()

    def _on_engine_update(self, state: Dict[str, Any]):
        if not self.available or not self.service_object:
            return
        try:
            self.service_object.update_state(state)
        except Exception:
            pass

    def stop(self):
        if self.glib_loop and self.glib_loop.is_running():
            self.glib_loop.quit()

if HAS_DBUS:
    class _MPRISDBusObject(dbus.service.Object):
        def __init__(self, mpris_server, bus):
            super().__init__(bus, MPRIS_PATH)
            self.server = mpris_server
            self.engine = mpris_server.engine
            self._lock = threading.Lock()
            self.last_track_id = None
            self.last_status = "Stopped"

        def _get_playback_status(self, st: Dict[str, Any]) -> str:
            if st.get("playing"):
                return "Playing"
            if st.get("paused") and not st.get("idle"):
                return "Paused"
            return "Stopped"

        def update_state(self, state: Dict[str, Any]):
            status = self._get_playback_status(state)
            curr_track = state.get("current_track") or {}
            track_id = str(curr_track.get("id") or curr_track.get("title") or "none")

            changed_props = {}
            with self._lock:
                if status != self.last_status:
                    self.last_status = status
                    changed_props["PlaybackStatus"] = status

                if track_id != self.last_track_id:
                    self.last_track_id = track_id
                    changed_props["Metadata"] = self._get_metadata_dict(curr_track, state.get("duration") or 0.0)

            if changed_props:
                def _emit():
                    try:
                        self.PropertiesChanged(PLAYER_IFACE, changed_props, [])
                    except Exception:
                        pass
                    return False

                GLib.idle_add(_emit)

        def _get_metadata_dict(self, track: Optional[Dict[str, Any]], duration: float) -> dbus.Dictionary:
            meta = {}
            if not track:
                return dbus.Dictionary(meta, signature="sv")

            title = str(track.get("title") or "Unknown Title")
            artist = str(track.get("artist") or "Unknown Artist")
            album = str(track.get("album") or "Unknown Album")
            cover_url = track.get("cover_url") or ""
            raw_id = str(track.get("id") or "1")
            safe_id = re.sub(r"[^A-Za-z0-9_]", "_", raw_id).strip("_") or "1"

            meta["mpris:trackid"] = dbus.ObjectPath(f"/org/mpris/MediaPlayer2/track/{safe_id}")
            meta["xesam:title"] = dbus.String(title)
            meta["xesam:artist"] = dbus.Array([dbus.String(artist)], signature="s")
            meta["xesam:album"] = dbus.String(album)

            if duration and duration > 0:
                meta["mpris:length"] = dbus.Int64(int(float(duration) * 1_000_000))  # microseconds

            if cover_url:
                meta["mpris:artUrl"] = dbus.String(str(cover_url))

            return dbus.Dictionary(meta, signature="sv")

        # Root interface org.mpris.MediaPlayer2
        @dbus.service.method(MPRIS_IFACE)
        def Raise(self):
            pass

        @dbus.service.method(MPRIS_IFACE)
        def Quit(self):
            self.engine.stop()

        # Player interface org.mpris.MediaPlayer2.Player
        @dbus.service.method(PLAYER_IFACE)
        def Next(self):
            if self.server.on_next:
                self.server.on_next()

        @dbus.service.method(PLAYER_IFACE)
        def Previous(self):
            if self.server.on_prev:
                self.server.on_prev()

        @dbus.service.method(PLAYER_IFACE)
        def Pause(self):
            self.engine.pause()

        @dbus.service.method(PLAYER_IFACE)
        def PlayPause(self):
            self.engine.toggle_pause()

        @dbus.service.method(PLAYER_IFACE)
        def Stop(self):
            self.engine.stop()

        @dbus.service.method(PLAYER_IFACE)
        def Play(self):
            self.engine.play()

        @dbus.service.method(PLAYER_IFACE, in_signature="x")
        def Seek(self, offset_usec):
            curr_pos = self.engine.get_state().get("time_pos", 0.0)
            new_pos = max(0.0, curr_pos + (offset_usec / 1_000_000.0))
            self.engine.seek(new_pos)

        @dbus.service.method(PLAYER_IFACE, in_signature="ox")
        def SetPosition(self, track_id, position_usec):
            self.engine.seek(position_usec / 1_000_000.0)

        @dbus.service.signal(PLAYER_IFACE, signature="x")
        def Seeked(self, position_usec):
            pass

        # org.freedesktop.DBus.Properties
        @dbus.service.signal(PROPERTIES_IFACE, signature="sa{sv}as")
        def PropertiesChanged(self, interface_name, changed_properties, invalidated_properties):
            pass

        @dbus.service.method(PROPERTIES_IFACE, in_signature="ss", out_signature="v")
        def Get(self, interface_name, property_name):
            if interface_name == MPRIS_IFACE:
                if property_name == "CanQuit":
                    return True
                if property_name == "CanRaise":
                    return True
                if property_name == "HasTrackList":
                    return False
                if property_name == "Identity":
                    return "Liquid Audio"
                if property_name == "SupportedUriSchemes":
                    return dbus.Array(["file", "http", "https"], signature="s")
                if property_name == "SupportedMimeTypes":
                    return dbus.Array(["audio/flac", "audio/x-flac", "audio/wav", "audio/aac", "audio/ogg", "audio/mp4"], signature="s")

            elif interface_name == PLAYER_IFACE:
                st = self.engine.get_state()
                if property_name == "PlaybackStatus":
                    return self._get_playback_status(st)
                if property_name == "LoopStatus":
                    return "None"
                if property_name == "Rate":
                    return 1.0
                if property_name == "Shuffle":
                    return False
                if property_name == "Metadata":
                    return self._get_metadata_dict(st.get("current_track"), st.get("duration", 0.0))
                if property_name == "Volume":
                    return float(st.get("volume", 85) / 100.0)
                if property_name == "Position":
                    return dbus.Int64(int(st.get("time_pos", 0.0) * 1_000_000))
                if property_name == "CanControl":
                    return True
                if property_name == "CanPlay":
                    return True
                if property_name == "CanPause":
                    return True
                if property_name == "CanSeek":
                    return True
                if property_name == "CanGoNext":
                    return True
                if property_name == "CanGoPrevious":
                    return True

            raise dbus.exceptions.DBusException(
                f"Unknown property: {property_name} on interface {interface_name}",
                name="org.freedesktop.DBus.Error.UnknownProperty"
            )

        @dbus.service.method(PROPERTIES_IFACE, in_signature="s", out_signature="a{sv}")
        def GetAll(self, interface_name):
            res = {}
            if interface_name == MPRIS_IFACE:
                res["CanQuit"] = True
                res["CanRaise"] = True
                res["HasTrackList"] = False
                res["Identity"] = "Liquid Audio"
                res["SupportedUriSchemes"] = dbus.Array(["file", "http", "https"], signature="s")
                res["SupportedMimeTypes"] = dbus.Array(["audio/flac", "audio/wav", "audio/aac", "audio/ogg"], signature="s")
            elif interface_name == PLAYER_IFACE:
                st = self.engine.get_state()
                res["PlaybackStatus"] = self._get_playback_status(st)
                res["LoopStatus"] = "None"
                res["Rate"] = 1.0
                res["Shuffle"] = False
                res["Metadata"] = self._get_metadata_dict(st.get("current_track"), st.get("duration", 0.0))
                res["Volume"] = float(st.get("volume", 85) / 100.0)
                res["Position"] = dbus.Int64(int(st.get("time_pos", 0.0) * 1_000_000))
                res["CanControl"] = True
                res["CanPlay"] = True
                res["CanPause"] = True
                res["CanSeek"] = True
                res["CanGoNext"] = True
                res["CanGoPrevious"] = True
            return dbus.Dictionary(res, signature="sv")
