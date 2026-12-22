import os
import sys
import json
import time
import socket
import select
import threading
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional, Callable, List

LOSSY_ENHANCER_AF = (
    "lavfi=[extrastereo=m=1.25,"
    "equalizer=f=65:width_type=o:width=1.4:g=4.0,"
    "equalizer=f=10000:width_type=o:width=1.5:g=3.5,"
    "acompressor=threshold=-18dB:ratio=2.0:attack=15:release=160:makeup=1.5dB,"
    "alimiter=limit=0.96]"
)

DSP_PRESETS = {
    "auto": LOSSY_ENHANCER_AF,
    "normal": "",
    "8d": "lavfi=[apulsator=hz=0.15,aecho=0.8:0.88:40:0.25]",
    "slowed": "lavfi=[atempo=0.86,aecho=0.8:0.9:80|140:0.45|0.3]",
    "lofi": "lavfi=[lowpass=f=3200,highpass=f=180,aecho=0.8:0.7:40:0.25]",
    "bass": "lavfi=[equalizer=f=65:width_type=o:width=1.4:g=7.5,equalizer=f=120:width_type=o:width=1.2:g=4.0,alimiter=limit=0.95]",
}


class MPVAudioEngine:
    def __init__(self, socket_path: Optional[str] = None, ao: str = "pipewire,pulse,alsa", gapless: bool = True, volume: int = 85, on_track_end: Optional[Callable[[], None]] = None):
        if socket_path:
            self.socket_path = socket_path
        else:
            runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
            base_dir = Path(runtime_dir) if runtime_dir else (Path.home() / ".cache" / "liquid_audio")
            base_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.socket_path = str(base_dir / f"liquid_audio_mpv_{os.getuid()}.sock")
        self.ao = ao or "pipewire,pulse,alsa"
        self.gapless = gapless
        self.crossfade = 2.0  # seconds
        self.dsp_preset = "auto"
        self.on_track_end = on_track_end
        init_vol = max(0, min(100, int(volume)))

        self.proc: Optional[subprocess.Popen] = None
        self.sock: Optional[socket.socket] = None
        self._lock = threading.RLock()
        self._ipc_lock = threading.RLock()
        self._running = False
        self._poller_thread: Optional[threading.Thread] = None
        self._req_id = 0
        self._recv_buf = ""
        self._load_epoch = 0
        self._was_playing = False
        self._track_end_fired = False
        self._mpv_duration_confirmed = False
        self._telemetry_cached = False
        self._last_telemetry_fetch = 0.0
        self._last_bitrate_fetch = 0.0
        self._cached_codec = "None"
        self._cached_audio_params = {}
        self._cached_ao = "PipeWire/Pulse"
        self._cached_bitrate = 0
        self._fallback_uri: Optional[str] = None
        self._fallback_meta: Optional[Dict[str, Any]] = None
        self._fallback_start_pos: float = 0.0
        self._load_started_at: float = 0.0
        self._saw_non_idle: bool = False

        self.state: Dict[str, Any] = {
            "connected": False,
            "playing": False,
            "paused": True,
            "idle": True,
            "time_pos": 0.0,
            "sampled_at": time.time(),
            "duration": 0.0,
            "volume": init_vol,
            "current_track": None,
            "telemetry": {
                "codec": "None",
                "format": "Unknown",
                "sample_rate": 0,
                "bit_depth": "Unknown",
                "bitrate_kbps": 0,
                "channels": "Stereo",
                "ao": "None",
                "quality_tier": "Standard",
                "source": "None",
                "priority_tier": 0,
                "enhanced": False
            }
        }
        self.listeners: List[Callable[[Dict[str, Any]], None]] = []

    def _cleanup_ipc(self, terminate_proc: bool = True) -> None:
        with self._ipc_lock:
            if self.sock:
                try:
                    self.sock.close()
                except Exception:
                    pass
                self.sock = None
            self._recv_buf = ""
            if terminate_proc and self.proc:
                try:
                    if self.proc.poll() is None:
                        self.proc.terminate()
                        self.proc.wait(timeout=1.0)
                except Exception:
                    try:
                        self.proc.kill()
                    except Exception:
                        pass
                self.proc = None
        with self._lock:
            self.state["connected"] = False

    def start(self) -> bool:
        with self._ipc_lock:
            if self.is_alive():
                return True

            self._cleanup_ipc(terminate_proc=True)

            if os.path.exists(self.socket_path):
                try:
                    os.remove(self.socket_path)
                except Exception:
                    pass

            with self._lock:
                init_vol = self.state["volume"]

            cmd = [
                "mpv",
                "--idle=yes",
                "--no-video",
                f"--gapless-audio={'yes' if self.gapless else 'no'}",
                f"--ao={self.ao}",
                "--ytdl=yes",
                "--ytdl-format=bestaudio[ext=webm]/bestaudio/best",
                "--ytdl-raw-options=extractor-retries=3",
                f"--input-ipc-server={self.socket_path}",
                "--demuxer-max-bytes=32M",
                "--demuxer-readahead-secs=20",
                "--audio-pitch-correction=yes",
                f"--volume={init_vol}"
            ]

            try:
                self.proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            except FileNotFoundError:
                print("[MPV] mpv binary not found in PATH!")
                self.proc = None
                return False

            # Wait for socket to become available
            for _ in range(30):
                if os.path.exists(self.socket_path):
                    break
                time.sleep(0.1)

            if not os.path.exists(self.socket_path):
                print("[MPV] Failed to start IPC socket.")
                self._cleanup_ipc(terminate_proc=True)
                return False

            try:
                self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                self.sock.connect(self.socket_path)
                self.sock.setblocking(True)
            except Exception as e:
                print(f"[MPV] Socket connection failed: {e}")
                self._cleanup_ipc(terminate_proc=True)
                return False

            with self._lock:
                self.state["connected"] = True

            self._running = True
            self._poller_thread = threading.Thread(target=self._telemetry_loop, daemon=True)
            self._poller_thread.start()
            print(f"[MPV] Engine started with socket {self.socket_path}")
            return True

    def is_alive(self) -> bool:
        with self._ipc_lock:
            return self.proc is not None and self.proc.poll() is None and self.sock is not None

    def _send_command(self, cmd: List[Any]) -> Optional[Dict[str, Any]]:
        with self._ipc_lock:
            if not self.is_alive():
                if not self.start():
                    return None

            try:
                self._req_id += 1
                my_id = self._req_id
                msg = json.dumps({"command": cmd, "request_id": my_id}) + "\n"
                self.sock.sendall(msg.encode("utf-8"))

                start_time = time.time()
                while time.time() - start_time < 2.0:
                    while "\n" in self._recv_buf:
                        line, self._recv_buf = self._recv_buf.split("\n", 1)
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            data = json.loads(line)
                            if data.get("request_id") == my_id:
                                return data
                        except json.JSONDecodeError:
                            continue

                    # Read more from socket
                    ready, _, _ = select.select([self.sock], [], [], 0.2)
                    if ready:
                        chunk = self.sock.recv(4096)
                        if not chunk:
                            self._cleanup_ipc(terminate_proc=False)
                            return None
                        self._recv_buf += chunk.decode("utf-8", errors="ignore")

                return None
            except Exception as e:
                self._cleanup_ipc(terminate_proc=False)
                return None

    def get_property(self, name: str) -> Any:
        res = self._send_command(["get_property", name])
        if res and res.get("error") == "success":
            return res.get("data")
        return None

    def set_property(self, name: str, value: Any) -> bool:
        res = self._send_command(["set_property", name, value])
        return res is not None and res.get("error") == "success"

    def _apply_auto_enhancer(self, track_meta: Optional[Dict[str, Any]]) -> bool:
        """Apply selected DSP preset or gentle EQ/dynamics enhancement for non-lossless tracks in auto mode."""
        with self._lock:
            preset = self.dsp_preset if self.dsp_preset in DSP_PRESETS else "auto"
        if preset == "normal":
            af_str = ""
        elif preset == "auto":
            is_lossless = bool((track_meta or {}).get("is_lossless"))
            priority_tier = int((track_meta or {}).get("priority_tier") or 4)
            af_str = LOSSY_ENHANCER_AF if ((not is_lossless) and (priority_tier >= 4)) else ""
        else:
            af_str = DSP_PRESETS[preset]

        try:
            if af_str:
                return bool(self.set_property("af", af_str))
            self.set_property("af", "")
        except Exception:
            try:
                self.set_property("af", "")
            except Exception:
                pass
        return False

    def set_dsp_preset(self, preset: str) -> str:
        clean = str(preset or "auto").strip().lower()
        if clean not in DSP_PRESETS:
            clean = "auto"
        with self._lock:
            self.dsp_preset = clean
            track_meta = self.state.get("current_track")
        enhanced = self._apply_auto_enhancer(track_meta)
        with self._lock:
            if isinstance(self.state.get("telemetry"), dict):
                self.state["telemetry"]["enhanced"] = enhanced
            result_preset = self.dsp_preset
        self._notify_listeners()
        return result_preset

    def load(
        self,
        uri: str,
        track_meta: Optional[Dict[str, Any]] = None,
        start_pos: float = 0.0,
        fallback_uri: Optional[str] = None,
    ) -> bool:
        with self._lock:
            self._load_epoch += 1
            self._was_playing = False
            self._track_end_fired = False
            self._mpv_duration_confirmed = False
            self._fallback_uri = fallback_uri if (fallback_uri and fallback_uri != uri) else None
            self._fallback_meta = track_meta
            self._fallback_start_pos = float(start_pos or 0.0)
            self._load_started_at = time.monotonic()
            self._saw_non_idle = False
            self._telemetry_cached = False
            self._last_telemetry_fetch = 0.0
            self._last_bitrate_fetch = 0.0
            self._cached_codec = "None"
            self._cached_audio_params = {}
            self._cached_bitrate = 0
            cached_ao = self._cached_ao

        with self._ipc_lock:
            if not self.is_alive() and not self.start():
                return False
            enhanced = self._apply_auto_enhancer(track_meta)
            cmd = ["loadfile", uri, "replace"]
            if start_pos and float(start_pos) > 1.0:
                cmd.append(f"start={float(start_pos):.2f}")
            res = self._send_command(cmd)
            if not (res and res.get("error") == "success"):
                return False
            if not self.set_property("pause", False):
                return False

        meta_dur = float((track_meta or {}).get("duration") or 0.0)
        with self._lock:
            self._load_epoch += 1
            self._was_playing = False
            self._track_end_fired = False
            self._mpv_duration_confirmed = False
            self.state["current_track"] = track_meta
            self.state["playing"] = True
            self.state["paused"] = False
            self.state["idle"] = False
            self.state["time_pos"] = round(float(start_pos or 0.0), 2)
            self.state["sampled_at"] = time.time()
            self.state["duration"] = meta_dur
            self.state["telemetry"] = {
                "codec": "NONE",
                "format": "Unknown",
                "sample_rate": 0,
                "sample_rate_khz": 0.0,
                "bit_depth": "Unknown",
                "bitrate_kbps": 0.0,
                "channels": "Stereo",
                "ao": cached_ao,
                "quality_tier": "Lossless" if (track_meta or {}).get("is_lossless") else "Stream",
                "source": (track_meta or {}).get("source_name", "Stream"),
                "priority_tier": (track_meta or {}).get("priority_tier", 4),
                "lossless": bool((track_meta or {}).get("is_lossless")),
                "enhanced": enhanced
            }
        self._notify_listeners()
        return True

    def play(self) -> bool:
        if self.set_property("pause", False):
            with self._lock:
                self.state["paused"] = False
                self.state["playing"] = not self.state["idle"]
            self._notify_listeners()
            return True
        return False

    def pause(self) -> bool:
        if self.set_property("pause", True):
            with self._lock:
                self.state["paused"] = True
                self.state["playing"] = False
            self._notify_listeners()
            return True
        return False

    def toggle_pause(self) -> bool:
        paused = self.get_property("pause")
        if paused is None:
            return False
        new_paused = not bool(paused)
        if self.set_property("pause", new_paused):
            with self._lock:
                self.state["paused"] = new_paused
                self.state["playing"] = not new_paused and not self.state["idle"]
            self._notify_listeners()
            return True
        return False

    def stop(self) -> bool:
        with self._lock:
            self._load_epoch += 1
            self._was_playing = False
            self._track_end_fired = False
            self._mpv_duration_confirmed = False
            self._fallback_uri = None
            self._fallback_meta = None
            self._fallback_start_pos = 0.0
        res = self._send_command(["stop"])
        with self._lock:
            self.state["playing"] = False
            self.state["paused"] = True
            self.state["idle"] = True
            self.state["time_pos"] = 0.0
            self.state["sampled_at"] = time.time()
        self._notify_listeners()
        return res is not None

    def seek(self, seconds: float) -> bool:
        target = max(0.0, float(seconds))
        res = self._send_command(["seek", target, "absolute"])
        if res is not None and res.get("error") == "success":
            with self._lock:
                self._track_end_fired = False
                self.state["time_pos"] = round(target, 2)
                self.state["sampled_at"] = time.time()
            self._notify_listeners()
            return True
        return False

    def set_volume(self, volume: int) -> bool:
        vol = max(0, min(100, int(volume)))
        with self._lock:
            self.state["volume"] = vol
        ok = self.set_property("volume", vol)
        self._notify_listeners()
        return ok

    def set_ao(self, ao: str) -> None:
        new_ao = ao or "pipewire,pulse,alsa"
        with self._lock:
            self.ao = new_ao
        self.set_property("ao", new_ao)

    def set_gapless(self, enabled: bool) -> bool:
        with self._lock:
            self.gapless = enabled
        return self.set_property("gapless-audio", "yes" if enabled else "no")

    def set_crossfade(self, seconds: float) -> None:
        with self._lock:
            self.crossfade = max(0.0, min(12.0, float(seconds)))

    def _update_telemetry(self) -> None:
        if not self.is_alive():
            return

        now = time.time()
        with self._lock:
            epoch_start = self._load_epoch
            need_static = (not self._telemetry_cached) or (now - self._last_telemetry_fetch > 15.0)
            need_bitrate = (now - self._last_bitrate_fetch > 3.0) or (self._cached_bitrate == 0)

        idle = self.get_property("idle-active")
        if idle is None:
            return

        if idle:
            with self._lock:
                if self._load_epoch != epoch_start:
                    return
                was_idle = bool(self.state.get("idle", True))
                was_playing = bool(self.state.get("playing", False))
                self.state["idle"] = True
                self.state["playing"] = False
                self.state["paused"] = False
                self.state["time_pos"] = 0.0
                self.state["sampled_at"] = time.time()
                should_notify = (not was_idle) or was_playing
            if should_notify:
                self._notify_listeners()
            return

        paused = self.get_property("pause")
        time_pos = self.get_property("time-pos")
        dur = self.get_property("duration")

        codec = None
        audio_params = None
        ao = None
        if need_static:
            codec = self.get_property("audio-codec-name")
            audio_params = self.get_property("audio-params")
            ao = self.get_property("current-ao")

        bitrate = None
        if need_bitrate:
            bitrate = self.get_property("audio-bitrate")

        dur_val = 0.0
        if dur is not None:
            try:
                dur_val = float(dur)
            except (TypeError, ValueError):
                dur_val = 0.0

        with self._lock:
            if self._load_epoch != epoch_start:
                return

            if dur_val > 0:
                self.state["duration"] = round(dur_val, 2)
                self._mpv_duration_confirmed = True

            # Query static audio properties until resolved, then refresh periodically
            if need_static:
                self._last_telemetry_fetch = now
                self._cached_codec = codec or "None"
                self._cached_audio_params = audio_params if isinstance(audio_params, dict) else {}
                self._cached_ao = ao or "PipeWire/Pulse"

                if self._cached_codec != "None" and self._cached_audio_params.get("samplerate", 0) > 0 and dur_val > 0:
                    self._telemetry_cached = True

            # Update bitrate every 3 seconds while playing
            if need_bitrate:
                self._last_bitrate_fetch = now
                self._cached_bitrate = bitrate or 0

            codec_val = self._cached_codec
            audio_params_val = self._cached_audio_params
            bitrate_val = self._cached_bitrate
            ao_val = self._cached_ao

            sample_rate = audio_params_val.get("samplerate", 0)
            fmt = audio_params_val.get("format", "unknown")
            channels = audio_params_val.get("channels", "Stereo")

            # Determine bit depth
            bit_depth = "16-bit"
            if "s32" in fmt or "32" in fmt:
                bit_depth = "24-bit / 32-bit"
            elif "s24" in fmt or "24" in fmt:
                bit_depth = "24-bit"
            elif "s16" in fmt or "16" in fmt:
                bit_depth = "16-bit"
            elif "f32" in fmt or "float" in fmt:
                bit_depth = "32-bit Float"

            # Merge with track source info
            curr_track = self.state.get("current_track") or {}
            source_name = curr_track.get("source_name", "Stream")
            priority_tier = curr_track.get("priority_tier", 4)

            # Determine quality tier
            codec_upper = codec_val.upper()
            is_lossless = codec_upper in ["FLAC", "ALAC", "WAV", "PCM", "APE"]

            quality_tier = "Standard Quality"
            if is_lossless:
                if sample_rate >= 88200 or "24" in bit_depth or "32" in bit_depth:
                    quality_tier = "Hi-Res Lossless"
                else:
                    quality_tier = "Lossless"
            elif "saavn" in source_name.lower() or "studio" in source_name.lower() or priority_tier == 3:
                quality_tier = "Studio 320k Master"
            elif codec_upper in ["OPUS", "AAC"]:
                quality_tier = "High Quality (Stream)"

            if time_pos is not None:
                try:
                    self.state["time_pos"] = round(float(time_pos), 2)
                except (TypeError, ValueError):
                    pass
            self.state["sampled_at"] = time.time()
            if paused is not None:
                self.state["paused"] = bool(paused)
            self.state["idle"] = False
            self.state["playing"] = not self.state["paused"] and not self.state["idle"]

            prev_enhanced = bool((self.state.get("telemetry") or {}).get("enhanced", False))
            self.state["telemetry"] = {
                "codec": codec_val.upper(),
                "format": fmt,
                "sample_rate": sample_rate,
                "sample_rate_khz": round(sample_rate / 1000.0, 1) if sample_rate else 0.0,
                "bit_depth": bit_depth,
                "bitrate_kbps": round(bitrate_val / 1000.0, 1) if bitrate_val else 0.0,
                "channels": channels,
                "ao": ao_val,
                "quality_tier": quality_tier,
                "source": source_name,
                "priority_tier": priority_tier,
                "lossless": is_lossless,
                "enhanced": prev_enhanced
            }

    def _telemetry_loop(self) -> None:
        last_second = 0
        while self._running:
            try:
                with self._lock:
                    is_active = bool(
                        self.state.get("playing", False)
                        and not self.state.get("paused", True)
                        and not self.state.get("idle", False)
                    )
                time.sleep(0.15 if is_active else 0.5)
                if self.is_alive():
                    self._update_telemetry()

                    # Check track completion or async load failure fallback
                    track_ended = False
                    fb_args = None
                    with self._lock:
                        time_pos = self.state.get("time_pos", 0.0)
                        duration = self.state.get("duration", 0.0)
                        idle = self.state.get("idle", False)
                        paused = self.state.get("paused", True)

                        if not idle:
                            self._saw_non_idle = True

                        if not self._track_end_fired:
                            if self.state.get("playing") and time_pos > 0.5:
                                self._was_playing = True
                                self._fallback_uri = None

                            if self._was_playing and not paused:
                                if idle:
                                    track_ended = True
                                elif self._mpv_duration_confirmed and duration > 5.0 and time_pos >= (duration - 0.5):
                                    track_ended = True

                            if track_ended:
                                self._was_playing = False
                                self._track_end_fired = True
                                self._fallback_uri = None

                        if (
                            idle
                            and not self._was_playing
                            and self._fallback_uri
                            and (self._saw_non_idle or (time.monotonic() - self._load_started_at) >= 0.4)
                        ):
                            fb_args = (self._fallback_uri, self._fallback_meta, self._fallback_start_pos)
                            self._fallback_uri = None
                            self._fallback_meta = None
                            self._load_started_at = time.monotonic()

                        is_active = bool(
                            self.state.get("playing")
                            and not self.state.get("paused")
                            and not self.state.get("idle")
                        )

                    if fb_args:
                        print(f"[Engine] Primary stream went idle before playback; retrying fallback: {fb_args[0]}")
                        threading.Thread(target=self.load, args=fb_args, daemon=True).start()

                    if track_ended and self.on_track_end:
                        threading.Thread(target=self._run_on_track_end, daemon=True).start()

                    # Notify every ~0.5s during active playback, avoiding idle thrashing
                    if is_active:
                        now = int(time.time() * 2)
                        if now != last_second:
                            last_second = now
                            self._notify_listeners()
            except Exception as e:
                time.sleep(1.0)

    def _run_on_track_end(self) -> None:
        try:
            if self.on_track_end:
                self.on_track_end()
        except Exception as ex:
            print(f"[Engine] on_track_end callback error: {ex}")

    def add_listener(self, listener: Callable[[Dict[str, Any]], None]) -> None:
        with self._lock:
            self.listeners.append(listener)

    def _notify_listeners(self) -> None:
        with self._lock:
            snapshot = self.get_state()
            listeners = list(self.listeners)
        for listener in listeners:
            try:
                listener(snapshot)
            except Exception:
                pass

    def update_current_track(self, updates: Dict[str, Any]) -> None:
        with self._lock:
            if isinstance(self.state.get("current_track"), dict):
                self.state["current_track"].update(updates)

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            curr = self.state["current_track"]
            telem = self.state["telemetry"]
            return {
                "connected": self.state["connected"],
                "playing": self.state["playing"],
                "paused": self.state["paused"],
                "idle": self.state["idle"],
                "time_pos": self.state["time_pos"],
                "sampled_at": self.state.get("sampled_at", time.time()),
                "duration": self.state["duration"],
                "volume": self.state["volume"],
                "current_track": dict(curr) if isinstance(curr, dict) else curr,
                "telemetry": dict(telem) if isinstance(telem, dict) else telem,
                "crossfade": self.crossfade,
                "gapless": self.gapless,
                "dsp_preset": self.dsp_preset
            }

    def close(self) -> None:
        self._running = False
        with self._ipc_lock:
            if self.sock:
                try:
                    self._send_command(["quit"])
                except Exception:
                    pass
            self._cleanup_ipc(terminate_proc=True)
            if os.path.exists(self.socket_path):
                try:
                    os.remove(self.socket_path)
                except Exception:
                    pass
