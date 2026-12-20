import os
import re
import sys
import json
import time
import hashlib
import random
import asyncio
import requests
from requests.adapters import HTTPAdapter
import threading
import concurrent.futures
from pathlib import Path
from typing import Dict, Any, Optional, List
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, BackgroundTasks, Response, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# Add deps directory to sys.path if not present
DEPS_PATH = str(Path(__file__).resolve().parent.parent.parent / "deps")
if DEPS_PATH not in sys.path:
    sys.path.insert(0, DEPS_PATH)

from liquid_audio.config import config_manager, CONFIG_DIR
from liquid_audio.core.engine import MPVAudioEngine
from liquid_audio.core.resolver import SourceResolver
from liquid_audio.core.mpris import MPRISServer
from liquid_audio.core.downloader import TrackDownloader
from liquid_audio.core.playlist import PlaylistImporter
from liquid_audio.lyrics.lrclib import lrclib_client
from liquid_audio.core.playlists import playlist_manager
from liquid_audio.core.history import history_manager

app = FastAPI(title="Liquid Audio API")

@app.middleware("http")
async def no_cache_static_ui(request: Request, call_next):
    response = await call_next(request)
    p = request.url.path
    if p == "/" or p.endswith((".html", ".css", ".js")):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Core Instances
engine = MPVAudioEngine(
    ao=config_manager.get("audio", {}).get("ao", "pipewire,pulse,alsa"),
    gapless=config_manager.get("audio", {}).get("gapless", True),
    volume=config_manager.get("audio", {}).get("volume", 85)
)
resolver = SourceResolver()
downloader = TrackDownloader(on_track_downloaded=lambda p: resolver.local.scan_library())
playlist_importer = PlaylistImporter(ytmusic_provider=resolver.ytmusic)

# Playback Queue
class QueueManager:
    def __init__(self):
        self._lock = threading.RLock()
        self.queue: List[Dict[str, Any]] = []
        self.current_index: int = -1
        self.shuffle: bool = False
        self.repeat: str = "off"  # 'off', 'all', 'one'
        self.autoplay: bool = True  # Autoplay vibe radio when queue runs out
        self.video_mode: bool = False  # Off = Audio-only (default); On = Music Video Stage
        self._shuffle_history: List[int] = []
        self._version: int = 0

    def set_queue(self, tracks: List[Dict[str, Any]], start_index: int = 0):
        with self._lock:
            self.queue = list(tracks)
            if self.queue:
                self.current_index = max(0, min(int(start_index), len(self.queue) - 1))
            else:
                self.current_index = -1
            self._shuffle_history = []
            self._version += 1

    def add(self, track: Dict[str, Any]) -> int:
        with self._lock:
            self.queue.append(track)
            self._version += 1
            return len(self.queue)

    def remove(self, index: int) -> List[Dict[str, Any]]:
        with self._lock:
            if 0 <= index < len(self.queue):
                del self.queue[index]
                self._shuffle_history = []
                if index < self.current_index:
                    self.current_index -= 1
                elif self.current_index >= len(self.queue):
                    self.current_index = len(self.queue) - 1
                self._version += 1
            return list(self.queue)

    def clear(self):
        with self._lock:
            self.queue = []
            self.current_index = -1
            self._shuffle_history = []
            self._version += 1

    def get_current(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if 0 <= self.current_index < len(self.queue):
                return self.queue[self.current_index]
            return None

    def ensure_current(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if 0 <= self.current_index < len(self.queue):
                return self.queue[self.current_index]
            if self.queue:
                self.current_index = 0
                self._version += 1
                return self.queue[0]
            return None

    def play_or_insert_next(self, track_dict: Dict[str, Any]) -> None:
        with self._lock:
            if not self.queue:
                self.queue = [track_dict]
                self.current_index = 0
                self._shuffle_history = []
                self._version += 1
                return
            found = -1
            for idx, item in enumerate(self.queue):
                if item.get("id") == track_dict.get("id") and item.get("title") == track_dict.get("title"):
                    found = idx
                    break
            if found >= 0:
                self.current_index = found
            else:
                insert_idx = max(0, min(self.current_index + 1, len(self.queue)))
                self.queue.insert(insert_idx, track_dict)
                self.current_index = insert_idx
            self._version += 1

    def get_queue_copy(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self.queue)

    def get_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "queue": list(self.queue),
                "queue_index": self.current_index,
                "repeat": self.repeat,
                "shuffle": self.shuffle,
                "autoplay": self.autoplay,
                "video_mode": self.video_mode,
            }

    def get_next(self, manual: bool = False) -> Optional[Dict[str, Any]]:
        with self._lock:
            if not self.queue:
                return None
            if self.repeat == "one" and not manual:
                return self.get_current()
            if self.shuffle and len(self.queue) > 1:
                visited = set(self._shuffle_history)
                if 0 <= self.current_index < len(self.queue):
                    visited.add(self.current_index)
                candidates = [i for i in range(len(self.queue)) if i not in visited]
                if not candidates:
                    if self.repeat == "all":
                        self._shuffle_history = []
                        candidates = [i for i in range(len(self.queue)) if i != self.current_index]
                    else:
                        return None
                if 0 <= self.current_index < len(self.queue):
                    self._shuffle_history.append(self.current_index)
                self.current_index = random.choice(candidates)
                self._version += 1
                return self.queue[self.current_index]

            next_idx = self.current_index + 1
            if next_idx >= len(self.queue):
                if self.repeat == "all":
                    next_idx = 0
                else:
                    return None
            self.current_index = next_idx
            self._version += 1
            return self.queue[self.current_index]

    def get_prev(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if not self.queue:
                return None
            if self.shuffle and self._shuffle_history:
                prev_idx = self._shuffle_history.pop()
                if 0 <= prev_idx < len(self.queue):
                    self.current_index = prev_idx
                    self._version += 1
                    return self.queue[self.current_index]
            prev_idx = self.current_index - 1
            if prev_idx < 0:
                if self.repeat == "all":
                    prev_idx = len(self.queue) - 1
                else:
                    prev_idx = 0
            self.current_index = prev_idx
            self._version += 1
            return self.queue[self.current_index]

queue_mgr = QueueManager()
_play_gen_lock = threading.Lock()
_play_generation = 0


def _bg_upgrade_hires(my_gen: int, track_info: Dict[str, Any], base_meta: Dict[str, Any], base_uri: str = "", video_duration: float = 0.0) -> None:
    """Resolve Hi-Res/Lossless source in background and seamlessly swap at current playback position (Audio Mode only)."""
    try:
        if queue_mgr.video_mode or base_meta.get("video_id"):
            return
        clean_req = {k: v for k, v in track_info.items() if k not in ("direct_url_match", "is_direct_url")}
        hires_res, hires_chain = resolver.resolve(clean_req)
        if not hires_res or hires_res.priority >= 4:
            return

        with _play_gen_lock:
            stale = (my_gen != _play_generation)
        if stale or queue_mgr.video_mode:
            return

        ref_dur = float(base_meta.get("duration") or 0.0)
        if ref_dur > 0 and hires_res.duration and abs(float(hires_res.duration) - ref_dur) > 6.0:
            return

        # Pre-flight check HTTP stream reachability before interrupting active playback
        if str(hires_res.uri).startswith(("http://", "https://")):
            try:
                probe = requests.get(hires_res.uri, headers={"Range": "bytes=0-1023"}, stream=True, timeout=4)
                first_chunk = next(probe.iter_content(chunk_size=256), b"") if probe.status_code in (200, 206) else b""
                probe.close()
                if not first_chunk:
                    return
            except Exception:
                return

        # Wait briefly so initial YT playback is settled before swapping
        for _ in range(10):
            with _play_gen_lock:
                stale = (my_gen != _play_generation)
            if stale or queue_mgr.video_mode:
                return
            st = engine.get_state()
            if st.get("idle"):
                return
            if float(st.get("time_pos") or 0.0) >= 0.8 and not st.get("paused"):
                break
            time.sleep(0.25)

        with _play_gen_lock:
            stale = (my_gen != _play_generation)
        if stale or queue_mgr.video_mode:
            return
        st = engine.get_state()
        if st.get("idle"):
            return
        cur_pos = float(st.get("time_pos") or 0.0)
        upgraded_meta = {
            **base_meta,
            "source_name": hires_res.provider,
            "priority_tier": hires_res.priority,
            "is_lossless": hires_res.is_lossless,
            "chain_log": hires_chain,
        }
        with _play_gen_lock:
            stale = (my_gen != _play_generation)
        if stale or queue_mgr.video_mode:
            return
        if engine.load(hires_res.uri, track_meta=upgraded_meta, start_pos=cur_pos, fallback_uri=base_uri or None):
            broadcast_state(engine.get_state())
            # Verify upgraded stream actually stays alive; otherwise restore YouTube stream
            if base_uri:
                time.sleep(1.5)
                with _play_gen_lock:
                    stale = (my_gen != _play_generation)
                if not stale and not queue_mgr.video_mode:
                    post = engine.get_state()
                    if post.get("idle") or (not post.get("playing") and float(post.get("time_pos") or 0.0) == 0.0):
                        with _play_gen_lock:
                            stale = (my_gen != _play_generation)
                        if not stale and not queue_mgr.video_mode:
                            if engine.load(base_uri, track_meta=base_meta, start_pos=cur_pos):
                                broadcast_state(engine.get_state())
    except Exception as e:
        print(f"[HiResUpgrade] Background upgrade skipped: {e}")


# Helper function to play track
def play_track_internal(track_info: Dict[str, Any], start_pos: float = 0.0, record_history: bool = True) -> Dict[str, Any]:
    global _play_generation
    with _play_gen_lock:
        _play_generation += 1
        my_gen = _play_generation
    resolve_input = track_info
    # If an artist is passed directly, enqueue their top tracks into the queue manager
    if track_info.get("type") == "artist" or (track_info.get("id") and str(track_info.get("id")).startswith("UC")):
        artist_id = track_info.get("id") or track_info.get("title") or track_info.get("artist")
        artist_data = resolver.ytmusic.get_artist(artist_id) if artist_id else None
        if artist_data and artist_data.get("tracks"):
            artist_tracks = artist_data["tracks"]
            queue_mgr.set_queue(artist_tracks, 0)
            return play_track_internal(artist_tracks[0])
        resolve_input = {**resolve_input, "_skip_artist_lookup": True}

    # If an album is passed directly, enqueue its tracks
    if track_info.get("type") == "album" or (track_info.get("id") and str(track_info.get("id")).startswith("MPREb_")):
        album_id = track_info.get("id")
        album_data = resolver.ytmusic.get_album(album_id) if album_id else None
        if album_data and album_data.get("tracks"):
            album_tracks = album_data["tracks"]
            queue_mgr.set_queue(album_tracks, 0)
            return play_track_internal(album_tracks[0])
        resolve_input = {**resolve_input, "_skip_album_lookup": True}

    video_id = None
    video_stream_url = None
    direct_audio_url = None
    video_duration = 0.0
    should_bg_upgrade = False

    raw_id = str(track_info.get("video_id") or track_info.get("id") or "").strip()
    is_yt_id = bool(len(raw_id) == 11 and re.match(r"^[a-zA-Z0-9_-]{11}$", raw_id))
    has_local_path = bool(track_info.get("path") and os.path.exists(str(track_info.get("path"))))

    # In Video Mode, resolve matching YouTube Music Video + single-shot bundle so audio & video stay 100% synced
    if queue_mgr.video_mode:
        mv = resolver.ytmusic.resolve_music_video(
            title=track_info.get("title", ""),
            artist=track_info.get("artist", ""),
            track_id=track_info.get("video_id") or track_info.get("id"),
            track_type=track_info.get("type")
        )
        if mv and mv.get("video_id"):
            video_id = mv["video_id"]
            video_duration = float(mv.get("duration") or 0.0)
            video_stream_url = f"/api/video/stream/{video_id}"
            bundle = resolver.ytmusic.resolve_video_bundle(video_id)
            direct_audio_url = bundle.get("audio_url")
            resolve_input = {
                **resolve_input,
                "id": video_id,
                "type": "video",
                "direct_url_match": True
            }
    elif is_yt_id and not has_local_path and not track_info.get("direct_url_match"):
        # Instant start on YouTube; upgrade to Hi-Res/Lossless seamlessly in background if available
        resolve_input = {
            **resolve_input,
            "id": raw_id,
            "direct_url_match": True
        }
        should_bg_upgrade = True

    resolved, chain_log = resolver.resolve(resolve_input)
    if not resolved:
        return {"success": False, "error": "Could not resolve audio source from priority chain", "chain": chain_log}

    if not queue_mgr.video_mode and is_yt_id and not has_local_path and not direct_audio_url:
        ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        fut = ex.submit(resolver.ytmusic.resolve_stream_url, raw_id)
        try:
            resolved_url, _ = fut.result(timeout=4.0)
            if resolved_url:
                direct_audio_url = resolved_url
        except Exception:
            pass
        finally:
            ex.shutdown(wait=False)

    load_uri = direct_audio_url or resolved.uri
    source_tag = track_info.get("source") or ("local" if resolved.priority == 1 else "stream")
    file_path = track_info.get("path") or (resolved.uri if resolved.priority == 1 and os.path.exists(str(resolved.uri)) else None)

    meta = {
        "id": track_info.get("id") or resolved.uri,
        "video_id": video_id,
        "video_stream_url": video_stream_url,
        "title": track_info.get("title") or resolved.title or "Unknown Title",
        "artist": track_info.get("artist") or resolved.artist or "Unknown Artist",
        "album": track_info.get("album") or resolved.album or "Unknown Album",
        "cover_url": track_info.get("cover_url") or resolved.cover_url,
        "duration": track_info.get("duration") or resolved.duration or 0.0,
        "source": source_tag,
        "path": file_path,
        "source_name": resolved.provider,
        "priority_tier": resolved.priority,
        "is_lossless": resolved.is_lossless,
        "chain_log": chain_log
    }

    with _play_gen_lock:
        if _play_generation != my_gen:
            return {"success": False, "superseded": True, "error": "Superseded by newer playback request", "chain": chain_log}

    active_uri = load_uri
    fallback_uri = resolved.uri if (load_uri != resolved.uri) else None
    success = engine.load(load_uri, track_meta=meta, start_pos=start_pos, fallback_uri=fallback_uri)
    if not success and fallback_uri:
        active_uri = resolved.uri
        success = engine.load(resolved.uri, track_meta=meta, start_pos=start_pos)
    if success:
        if should_bg_upgrade:
            threading.Thread(
                target=_bg_upgrade_hires,
                args=(my_gen, track_info, meta, active_uri, video_duration),
                daemon=True,
            ).start()
        if record_history:
            history_manager.record_play(meta)
        return {"success": True, "track": meta, "chain": chain_log}
    return {"success": False, "error": "Audio engine failed to start stream playback", "chain": chain_log}

def get_next_track_or_autoplay(manual: bool = False, expected_gen: Optional[int] = None) -> Optional[Dict[str, Any]]:
    curr = None
    with queue_mgr._lock:
        if expected_gen is not None:
            with _play_gen_lock:
                if _play_generation != expected_gen:
                    return None
        track = queue_mgr.get_next(manual=manual)
        if track:
            return track
        if not queue_mgr.autoplay:
            return None
        curr = queue_mgr.get_current()

    if not curr:
        curr = engine.get_state().get("current_track")

    if curr and curr.get("title"):
        try:
            print(f"[Autoplay] Queue ended, querying vibe radio for: {curr.get('title')} - {curr.get('artist')}")
            vid = curr.get("video_id") or (curr.get("id") if curr.get("source") == "ytmusic" or curr.get("id") else None)
            vibe_tracks = resolver.ytmusic.get_vibe_radio(
                title=curr.get("title", ""),
                artist=curr.get("artist", ""),
                video_id=vid,
                limit=20
            )
            if vibe_tracks:
                with queue_mgr._lock:
                    if expected_gen is not None:
                        with _play_gen_lock:
                            if _play_generation != expected_gen:
                                return None
                    track = queue_mgr.get_next(manual=manual)
                    if track:
                        return track
                    if not queue_mgr.autoplay:
                        return None
                    existing_titles = {t.get("title", "").strip().lower() for t in queue_mgr.queue}
                    new_vibe = [t for t in vibe_tracks if t.get("title", "").strip().lower() not in existing_titles]
                    if new_vibe:
                        for vt in new_vibe:
                            vt["vibe_recommended"] = True
                            queue_mgr.add(vt)
                        track = queue_mgr.get_next(manual=manual)
                        return track
        except Exception as e:
            print(f"[Autoplay] Error fetching vibe radio recommendations: {e}")
    return None

def play_next_track(manual: bool = True):
    track = get_next_track_or_autoplay(manual=manual)
    if track:
        play_track_internal(track)

def play_prev_track():
    track = queue_mgr.get_prev()
    if track:
        play_track_internal(track)

def handle_track_end():
    print("[Engine] Track playback completed. Triggering next track...")
    with _play_gen_lock:
        gen_before = _play_generation
    track = get_next_track_or_autoplay(manual=False, expected_gen=gen_before)
    if not track:
        with _play_gen_lock:
            stale = (_play_generation != gen_before)
        if not stale:
            broadcast_state(engine.get_state())
        return
    with _play_gen_lock:
        if _play_generation != gen_before:
            return
    res = play_track_internal(track)
    if not res.get("success") and not res.get("superseded"):
        broadcast_state(engine.get_state())

engine.on_track_end = handle_track_end

# MPRIS Server
mpris_server = MPRISServer(engine=engine, on_next=play_next_track, on_prev=play_prev_track)

# Active WebSocket connections
loop = None
_ws_lock = threading.Lock()
active_connections: List[WebSocket] = []

def _attach_queue_state(state: Dict[str, Any]) -> Dict[str, Any]:
    state.update(queue_mgr.get_snapshot())
    curr = state.get("current_track")
    state["liked"] = bool(curr and playlist_manager.is_liked(curr))
    return state

def _remove_ws(ws: WebSocket) -> None:
    with _ws_lock:
        if ws in active_connections:
            active_connections.remove(ws)

def broadcast_state(state: Dict[str, Any]):
    _attach_queue_state(state)
    message = json.dumps({"type": "state", "data": state})
    with _ws_lock:
        conns = list(active_connections)
    if not conns or not loop or not loop.is_running():
        return
    for ws in conns:
        try:
            fut = asyncio.run_coroutine_threadsafe(ws.send_text(message), loop)
            def _on_done(f, sock=ws):
                try:
                    f.result()
                except Exception:
                    _remove_ws(sock)
            fut.add_done_callback(_on_done)
        except Exception:
            _remove_ws(ws)

engine.add_listener(broadcast_state)

# Models
class TrackRequest(BaseModel):
    id: Optional[str] = None
    video_id: Optional[str] = None
    uri: Optional[str] = None
    type: Optional[str] = None
    title: Optional[str] = "Unknown Title"
    artist: Optional[str] = "Unknown Artist"
    album: Optional[str] = ""
    duration: Optional[float] = 0.0
    duration_str: Optional[str] = None
    cover_url: Optional[str] = None
    source: Optional[str] = "ytmusic"
    path: Optional[str] = None
    codec: Optional[str] = None
    vibe_recommended: Optional[bool] = False
    is_lossless: Optional[bool] = False
    direct_url_match: Optional[bool] = False

class SeekRequest(BaseModel):
    seconds: float

class VolumeRequest(BaseModel):
    volume: int

class SettingsRequest(BaseModel):
    local_dirs: Optional[List[str]] = None
    subsonic: Optional[Dict[str, Any]] = None
    audio: Optional[Dict[str, Any]] = None
    downloads: Optional[Dict[str, Any]] = None

class PlaylistImportRequest(BaseModel):
    url: str

class CreatePlaylistRequest(BaseModel):
    name: str
    description: Optional[str] = ""
    tracks: Optional[List[Dict[str, Any]]] = None
    cover_url: Optional[str] = None

class UpdatePlaylistRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None

class AddTracksRequest(BaseModel):
    tracks: List[Dict[str, Any]]

class CreateFromQueueRequest(BaseModel):
    name: str
    description: Optional[str] = ""

class SaveHistoryRequest(BaseModel):
    name: str
    description: Optional[str] = ""

class YTMusicAuthRequest(BaseModel):
    headers_raw: str

# API Routes
@app.on_event("startup")
async def startup_event():
    global loop
    loop = asyncio.get_event_loop()
    engine.start()
    mpris_server.start()

@app.on_event("shutdown")
def shutdown_event():
    mpris_server.stop()
    engine.close()

@app.get("/api/player/state")
def get_player_state():
    return _attach_queue_state(engine.get_state())

@app.post("/api/player/play")
def player_play():
    curr = queue_mgr.get_current()
    if not curr:
        first = queue_mgr.ensure_current()
        if first:
            return play_track_internal(first)
        local_tracks = resolver.local.get_all_tracks()
        if local_tracks:
            return play_track_internal(local_tracks[0])
        trending = resolver.ytmusic.get_home_charts().get("trending", [])
        if trending:
            return play_track_internal(trending[0])
    if curr and engine.get_state().get("idle"):
        return play_track_internal(curr)
    return {"success": engine.play()}

@app.post("/api/player/pause")
def player_pause():
    return {"success": engine.pause()}

@app.post("/api/player/toggle")
def player_toggle():
    curr = queue_mgr.get_current()
    if not curr:
        first = queue_mgr.ensure_current()
        if first:
            return play_track_internal(first)
        local_tracks = resolver.local.get_all_tracks()
        if local_tracks:
            return play_track_internal(local_tracks[0])
        trending = resolver.ytmusic.get_home_charts().get("trending", [])
        if trending:
            return play_track_internal(trending[0])
    if curr and engine.get_state().get("idle"):
        return play_track_internal(curr)
    return {"success": engine.toggle_pause()}

@app.post("/api/player/stop")
def player_stop():
    return {"success": engine.stop()}

@app.post("/api/player/seek")
def player_seek(req: SeekRequest):
    return {"success": engine.seek(req.seconds)}

@app.post("/api/player/volume")
def player_volume(req: VolumeRequest):
    success = engine.set_volume(req.volume)
    config_manager.set("audio", {**config_manager.get("audio", {}), "volume": req.volume})
    return {"success": success}

@app.post("/api/player/gapless")
def player_gapless(enabled: bool):
    engine.set_gapless(enabled)
    config_manager.set("audio", {**config_manager.get("audio", {}), "gapless": enabled})
    return {"success": True}

@app.post("/api/player/crossfade")
def player_crossfade(seconds: float):
    engine.set_crossfade(seconds)
    config_manager.set("audio", {**config_manager.get("audio", {}), "crossfade": seconds})
    return {"success": True}

@app.post("/api/player/play-track")
def play_track_endpoint(track: TrackRequest):
    track_dict = track.dict()
    with queue_mgr._lock:
        prev_queue = list(queue_mgr.queue)
        prev_idx = queue_mgr.current_index
        prev_shuffle_history = list(queue_mgr._shuffle_history)
        queue_mgr.play_or_insert_next(track_dict)
        expected_version = queue_mgr._version
    try:
        res = play_track_internal(track_dict)
    except Exception:
        with queue_mgr._lock:
            if queue_mgr._version == expected_version:
                queue_mgr.queue = prev_queue
                queue_mgr.current_index = prev_idx
                queue_mgr._shuffle_history = prev_shuffle_history
                queue_mgr._version += 1
        broadcast_state(engine.get_state())
        raise
    if not res.get("success"):
        with queue_mgr._lock:
            if queue_mgr._version == expected_version:
                queue_mgr.queue = prev_queue
                queue_mgr.current_index = prev_idx
                queue_mgr._shuffle_history = prev_shuffle_history
                queue_mgr._version += 1
        if not res.get("superseded"):
            broadcast_state(engine.get_state())
    return res

@app.post("/api/queue/play-all")
def queue_play_all(tracks: List[TrackRequest], start_index: int = 0):
    track_dicts = [t.dict() for t in tracks]
    clamped_index = max(0, min(start_index, len(track_dicts) - 1)) if track_dicts else 0
    queue_mgr.set_queue(track_dicts, clamped_index)
    curr = queue_mgr.get_current()
    if curr:
        return play_track_internal(curr)
    return {"success": False}

@app.post("/api/queue/add")
def queue_add(track: TrackRequest):
    queue_len = queue_mgr.add(track.dict())
    broadcast_state(engine.get_state())
    return {"success": True, "queue_length": queue_len}

@app.post("/api/queue/remove")
def queue_remove(index: int):
    queue_copy = queue_mgr.remove(index)
    broadcast_state(engine.get_state())
    return {"success": True, "queue": queue_copy}

@app.post("/api/queue/clear")
def queue_clear():
    queue_mgr.clear()
    broadcast_state(engine.get_state())
    return {"success": True}

@app.post("/api/queue/next")
def queue_next():
    track = get_next_track_or_autoplay(manual=True)
    if track:
        return play_track_internal(track)
    return {"success": False, "message": "End of queue"}

@app.post("/api/queue/prev")
def queue_prev():
    track = queue_mgr.get_prev()
    if track:
        return play_track_internal(track)
    return {"success": False, "message": "Beginning of queue"}

@app.post("/api/queue/repeat")
def queue_repeat(mode: str):
    if mode in ["off", "all", "one"]:
        with queue_mgr._lock:
            queue_mgr.repeat = mode
        broadcast_state(engine.get_state())
        return {"success": True, "repeat": mode}
    return {"success": False, "error": "Invalid repeat mode"}

class AutoplayRequest(BaseModel):
    enabled: Optional[bool] = None

@app.post("/api/queue/shuffle")
def set_shuffle(req: Optional[AutoplayRequest] = None):
    with queue_mgr._lock:
        if req and req.enabled is not None:
            queue_mgr.shuffle = req.enabled
        else:
            queue_mgr.shuffle = not queue_mgr.shuffle
        queue_mgr._shuffle_history = []
        shuffle_val = queue_mgr.shuffle
    broadcast_state(engine.get_state())
    return {"success": True, "shuffle": shuffle_val}

@app.get("/api/queue/autoplay")
def get_autoplay():
    with queue_mgr._lock:
        return {"autoplay": queue_mgr.autoplay}

@app.post("/api/queue/autoplay")
def set_autoplay(req: Optional[AutoplayRequest] = None):
    with queue_mgr._lock:
        if req and req.enabled is not None:
            queue_mgr.autoplay = req.enabled
        else:
            queue_mgr.autoplay = not queue_mgr.autoplay
        autoplay_val = queue_mgr.autoplay
    broadcast_state(engine.get_state())
    return {"autoplay": autoplay_val}

@app.post("/api/player/dsp")
def set_dsp_preset(req: Dict[str, Any]):
    preset = engine.set_dsp_preset(str(req.get("preset") or "auto"))
    broadcast_state(engine.get_state())
    return {"success": True, "dsp_preset": preset}

def _resolve_yt_video_id(track_dict: Dict[str, Any]) -> Optional[str]:
    if not isinstance(track_dict, dict):
        return None
    src_tag = str(track_dict.get("source") or "").lower()
    src_name = str(track_dict.get("source_name") or "").lower()
    id_candidates = [track_dict.get("video_id")]
    if src_tag in ("", "ytmusic", "youtube", "youtube_online") and "saavn" not in src_name and "local" not in src_name:
        id_candidates.append(track_dict.get("id"))
    for candidate_id in id_candidates:
        val = str(candidate_id or "").strip()
        if len(val) == 11 and not val.startswith("saavn_") and re.match(r"^[a-zA-Z0-9_-]{11}$", val):
            return val

    title = str(track_dict.get("title") or "").strip()
    artist = str(track_dict.get("artist") or "").strip()
    if not title:
        return None
    query = f"{artist} - {title}".strip(" -") if artist and artist.lower() not in {"unknown artist", "youtube music", "local storage"} else title
    results = resolver.ytmusic.search(query, filter_type="songs", limit=5) or resolver.ytmusic.search(query, filter_type=None, limit=5)
    for item in results or []:
        cid = str(item.get("id") or "").strip()
        if len(cid) == 11 and re.match(r"^[a-zA-Z0-9_-]{11}$", cid):
            return cid
    return None


@app.post("/api/player/share-yt")
def share_youtube_link(req: Optional[Dict[str, Any]] = None):
    curr = (req or {}).get("track") or engine.get_state().get("current_track") or {}
    if not curr:
        return {"success": False, "error": "No track is currently playing"}

    vid = _resolve_yt_video_id(curr)
    if not vid:
        return {"success": False, "error": "Could not find a matching YouTube link"}

    return {
        "success": True,
        "video_id": vid,
        "url": f"https://youtu.be/{vid}",
        "watch_url": f"https://www.youtube.com/watch?v={vid}",
    }


@app.post("/api/liked/toggle")
def toggle_liked_track(req: Optional[Dict[str, Any]] = None):
    track = (req or {}).get("track") or engine.get_state().get("current_track")
    if not track or not track.get("title"):
        return {"success": False, "error": "No track to like"}
    res = playlist_manager.toggle_like(track)
    broadcast_state(engine.get_state())
    return {"success": True, **res}


@app.get("/api/liked/status")
def get_liked_status(id: Optional[str] = None, title: Optional[str] = None, artist: Optional[str] = None):
    if id or title:
        track = {"id": id, "title": title, "artist": artist}
    else:
        track = engine.get_state().get("current_track")
    return {"liked": bool(track and playlist_manager.is_liked(track))}


@app.post("/api/playlists/{playlist_id}/share-yt")
def share_playlist_youtube_link(playlist_id: str):
    pl = playlist_manager.get_by_id(playlist_id)
    if not pl:
        return {"success": False, "error": "Playlist not found"}
    tracks = (pl.get("tracks") or [])[:50]
    if not tracks:
        return {"success": False, "error": f'"{pl.get("name", "Playlist")}" has no tracks yet. Like some songs first!'}

    vids: List[str] = []
    seen = set()
    to_resolve: List[tuple[int, Dict[str, Any]]] = []
    ordered: List[Optional[str]] = [None] * len(tracks)

    for idx, t in enumerate(tracks):
        raw_vid = None
        src_tag = str(t.get("source") or "").lower()
        for cand in (t.get("video_id"), t.get("id") if src_tag in ("", "ytmusic", "youtube", "youtube_online") else None):
            val = str(cand or "").strip()
            if len(val) == 11 and not val.startswith("saavn_") and re.match(r"^[a-zA-Z0-9_-]{11}$", val):
                raw_vid = val
                break
        if raw_vid:
            ordered[idx] = raw_vid
        else:
            to_resolve.append((idx, t))

    if to_resolve:
        ex = concurrent.futures.ThreadPoolExecutor(max_workers=4)
        try:
            futs = {ex.submit(_resolve_yt_video_id, t): idx for idx, t in to_resolve}
            for fut, idx in futs.items():
                try:
                    ordered[idx] = fut.result(timeout=6.0)
                except Exception:
                    ordered[idx] = None
        finally:
            ex.shutdown(wait=False)

    for vid in ordered:
        if vid and vid not in seen:
            seen.add(vid)
            vids.append(vid)

    if not vids:
        return {"success": False, "error": "Could not resolve YouTube links for tracks in this playlist"}

    watch_videos_url = f"https://www.youtube.com/watch_videos?video_ids={','.join(vids)}"
    share_url = watch_videos_url
    playlist_url = watch_videos_url
    try:
        r = requests.get(watch_videos_url, allow_redirects=False, timeout=4)
        loc = r.headers.get("Location") or r.headers.get("location")
        if loc and ("list=" in loc or "watch?" in loc):
            share_url = loc
            m = re.search(r"[?&]list=([a-zA-Z0-9_-]+)", loc)
            if m:
                playlist_url = f"https://www.youtube.com/playlist?list={m.group(1)}"
    except Exception:
        pass

    return {
        "success": True,
        "url": share_url,
        "playlist_url": playlist_url,
        "watch_videos_url": watch_videos_url,
        "track_count": len(vids),
    }

@app.post("/api/player/video-mode")
def set_video_mode(req: Optional[AutoplayRequest] = None):
    with queue_mgr._lock:
        if req and req.enabled is not None:
            queue_mgr.video_mode = bool(req.enabled)
        else:
            queue_mgr.video_mode = not queue_mgr.video_mode
        video_mode = queue_mgr.video_mode

    st = engine.get_state()
    curr = st.get("current_track")
    has_video = False

    if video_mode and curr:
        cur_pos = float(st.get("time_pos") or 0.0)
        cur_dur = float(st.get("duration") or 0.0)
        mv = resolver.ytmusic.resolve_music_video(
            title=curr.get("title", ""),
            artist=curr.get("artist", ""),
            track_id=curr.get("video_id") or curr.get("id"),
            track_type=curr.get("type")
        )
        if mv and mv.get("video_id"):
            mv_vid = mv["video_id"]
            has_video = True
            stream_url = f"/api/video/stream/{mv_vid}"
            already_mv = (curr.get("id") == mv_vid or curr.get("video_id") == mv_vid) and ("YouTube" in str(curr.get("source_name") or ""))
            if already_mv:
                resolver.ytmusic.resolve_video_bundle(mv_vid)
                engine.update_current_track({"video_id": mv_vid, "video_stream_url": stream_url})
            else:
                mv_dur = float(mv.get("duration") or 0.0)
                same_len = (mv_dur == 0.0 or cur_dur == 0.0 or abs(mv_dur - cur_dur) <= 20.0)
                resume_at = cur_pos if (same_len and cur_pos > 1.5) else 0.0
                play_track_internal({**curr, "video_id": mv_vid}, start_pos=resume_at, record_history=False)
    elif not video_mode and curr:
        engine.update_current_track({"video_stream_url": None})

    broadcast_state(engine.get_state())
    return {"success": True, "video_mode": video_mode, "has_video": has_video}


@app.post("/api/window/fullscreen")
def set_window_fullscreen(req: Optional[AutoplayRequest] = None):
    handler = getattr(app.state, "fullscreen_handler", None)
    if callable(handler):
        enabled = handler(req.enabled if req else None)
        return {"success": True, "managed": True, "fullscreen": bool(enabled)}
    return {"success": True, "managed": False, "fullscreen": False}

video_http_session = requests.Session()
video_http_session.mount("https://", HTTPAdapter(pool_connections=8, pool_maxsize=16))
video_http_session.mount("http://", HTTPAdapter(pool_connections=4, pool_maxsize=8))

_video_segments_cache: Dict[str, List[Dict[str, Any]]] = {}
_video_segments_lock = threading.Lock()


@app.get("/api/video/segments/{video_id}")
def get_video_segments(video_id: str):
    vid = (video_id or "").strip()
    if not vid:
        return {"segments": []}

    with _video_segments_lock:
        cached = _video_segments_cache.get(vid)
    if cached is not None:
        return {"segments": cached}

    try:
        prefix4 = hashlib.sha256(vid.encode("utf-8")).hexdigest()[:4]
        resp = video_http_session.get(
            f"https://sponsor.ajay.app/api/skipSegments/{prefix4}",
            params={"categories": '["music_offtopic"]', "actionType": "skip"},
            timeout=2,
        )
        if resp.status_code == 404:
            with _video_segments_lock:
                if len(_video_segments_cache) >= 512:
                    _video_segments_cache.clear()
                _video_segments_cache[vid] = []
            return {"segments": []}

        if resp.status_code != 200:
            return {"segments": []}

        data = resp.json()
        segments: List[Dict[str, Any]] = []
        if isinstance(data, list):
            for item in data:
                if not isinstance(item, dict) or item.get("videoID") != vid:
                    continue
                for seg in item.get("segments") or []:
                    if not isinstance(seg, dict) or seg.get("actionType") != "skip":
                        continue
                    bounds = seg.get("segment")
                    if not isinstance(bounds, list) or len(bounds) != 2:
                        continue
                    try:
                        start = float(bounds[0])
                        end = float(bounds[1])
                        v_dur = float(seg.get("videoDuration") or 0.0)
                    except (TypeError, ValueError):
                        continue
                    if start >= 0.0 and end > start + 0.5 and v_dur >= 0.0:
                        segments.append({
                            "start": start,
                            "end": end,
                            "video_duration": v_dur,
                            "category": str(seg.get("category") or "music_offtopic"),
                        })
        segments.sort(key=lambda s: s["start"])
        with _video_segments_lock:
            if len(_video_segments_cache) >= 512:
                _video_segments_cache.clear()
            _video_segments_cache[vid] = segments
        return {"segments": segments}
    except Exception:
        return {"segments": []}


@app.get("/api/video/stream/{video_id}")
def stream_video(video_id: str, request: Request, quality: int = 480):
    max_h = max(360, min(720, int(quality)))
    meta = resolver.ytmusic.resolve_video_stream_url(video_id, max_height=max_h)
    if not meta or not meta.get("url"):
        raise HTTPException(status_code=404, detail="Music video stream unavailable")

    fwd_headers = dict(meta.get("headers") or {})
    range_hdr = request.headers.get("range")
    if range_hdr:
        fwd_headers["Range"] = range_hdr

    try:
        upstream = video_http_session.get(meta["url"], headers=fwd_headers, stream=True, timeout=(5, 15))
        if upstream.status_code in (403, 410):
            upstream.close()
            meta = resolver.ytmusic.resolve_video_stream_url(video_id, max_height=max_h, force_refresh=True)
            if not meta or not meta.get("url"):
                raise HTTPException(status_code=404, detail="Video stream expired")
            fwd_headers = dict(meta.get("headers") or {})
            if range_hdr:
                fwd_headers["Range"] = range_hdr
            upstream = video_http_session.get(meta["url"], headers=fwd_headers, stream=True, timeout=(5, 15))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Video proxy error: {e}")

    resp_headers = {"Accept-Ranges": "bytes"}
    for h in ("Content-Range", "Content-Length"):
        if h in upstream.headers:
            resp_headers[h] = upstream.headers[h]

    def iter_chunks():
        try:
            for chunk in upstream.iter_content(chunk_size=65536):
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    return StreamingResponse(
        iter_chunks(),
        status_code=upstream.status_code,
        media_type=upstream.headers.get("Content-Type", meta.get("mime", "video/mp4")),
        headers=resp_headers
    )

@app.get("/api/search")
def search(q: str, filter: Optional[str] = None):
    q_clean = q.strip()
    is_url = q_clean.startswith("http://") or q_clean.startswith("https://") or "youtu.be" in q_clean or "youtube.com" in q_clean or "spotify.com" in q_clean

    if is_url:
        import_res = playlist_importer.import_playlist(q_clean)
        if import_res.get("success"):
            imported_tracks = import_res.get("tracks", [])
            for t in imported_tracks:
                t["direct_url_match"] = True
                t["type"] = "song"

            return {
                "local": [],
                "subsonic": [],
                "online": imported_tracks,
                "playlists": []
            }

    # Sanitize filter so non-ytmusic filters (like 'online', 'local', 'subsonic') don't crash
    yt_filter = None
    if filter == "playlists":
        yt_filter = "playlists"
    elif filter in ["songs", "song"]:
        yt_filter = "songs"
    elif filter in ["albums", "album"]:
        yt_filter = "albums"
    elif filter in ["videos", "video"]:
        yt_filter = "videos"

    # Parallelize network searches using ThreadPoolExecutor for low latency
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=3)
    try:
        future_yt = executor.submit(resolver.ytmusic.search, q, yt_filter, 20)
        future_pl = executor.submit(resolver.ytmusic.search_playlists, q, 6) if (filter in [None, "all", "playlists", "online"]) else None
        local_results = resolver.local.search(q, limit=10)
        subsonic_results = resolver.subsonic.search(q, limit=10) if resolver.subsonic.is_available() else []

        try:
            yt_results = future_yt.result(timeout=6.0) if future_yt else []
        except Exception:
            yt_results = []

        try:
            yt_playlists = future_pl.result(timeout=6.0) if future_pl else []
        except Exception:
            yt_playlists = []
    finally:
        executor.shutdown(wait=False)

    formatted_local = []
    for t in local_results:
        formatted_local.append({
            "id": t["id"],
            "title": t["title"],
            "artist": t["artist"],
            "album": t["album"],
            "duration": t["duration"],
            "duration_str": f"{int(t['duration'] // 60)}:{int(t['duration'] % 60):02d}",
            "cover_url": f"/api/local/cover/{t['id']}" if t["has_cover"] else None,
            "type": "song",
            "is_lossless": t["is_lossless"],
            "codec": t["codec"],
            "source": "local",
            "path": t["path"]
        })

    return {
        "local": formatted_local,
        "subsonic": subsonic_results,
        "online": yt_results,
        "playlists": yt_playlists
    }

@app.get("/api/online/playlist/{playlist_id}")
def get_online_playlist(playlist_id: str):
    return resolver.ytmusic.get_playlist_tracks(playlist_id)

@app.post("/api/online/playlist/{playlist_id}/save")
def save_online_playlist(playlist_id: str):
    data = resolver.ytmusic.get_playlist_tracks(playlist_id)
    if data and data.get("tracks"):
        saved = playlist_manager.create(
            name=data.get("name") or "Imported Playlist",
            description=data.get("description") or "Imported from YouTube Music",
            tracks=data.get("tracks", []),
            cover_url=data.get("cover_url")
        )
        return {"success": True, "playlist": saved}
    return {"success": False, "error": "Could not fetch playlist tracks"}

@app.get("/api/home")
def get_home():
    charts = resolver.ytmusic.get_home_charts()
    trending = charts.get("trending", [])
    quick_picks = charts.get("quick_picks", [])

    recently_played = history_manager.get_history(limit=12)
    heavy_rotation = history_manager.get_heavy_rotation(limit=12)
    top_artists = history_manager.get_top_artists(limit=3)

    made_for_you = []
    made_for_you_title = "Made For You"

    if top_artists:
        fav_artist = top_artists[0]["artist"]
        made_for_you_title = f"Because you listen to {fav_artist}"
        sample_id = top_artists[0].get("sample_track_id")
        if sample_id and not str(sample_id).startswith("hist-"):
            made_for_you = resolver.ytmusic.get_vibe_radio("", fav_artist, video_id=sample_id)
        if not made_for_you:
            made_for_you = resolver.ytmusic.search(f"{fav_artist} hits", filter_type="songs", limit=12)
    elif recently_played:
        first_track = recently_played[0]
        made_for_you_title = f"Similar to {first_track.get('title')}"
        first_id = first_track.get("id")
        vid = first_id if (first_id and not str(first_id).startswith("hist-")) else None
        made_for_you = resolver.ytmusic.get_vibe_radio(first_track.get("title", ""), first_track.get("artist", ""), video_id=vid)

    return {
        "recently_played": recently_played,
        "heavy_rotation": heavy_rotation,
        "made_for_you": made_for_you,
        "made_for_you_title": made_for_you_title,
        "trending": trending,
        "quick_picks": quick_picks
    }

# History Management Endpoints
@app.get("/api/history")
def get_history_endpoint():
    return {
        "history": history_manager.get_history(limit=100),
        "heavy_rotation": history_manager.get_heavy_rotation(limit=20),
        "top_artists": history_manager.get_top_artists(limit=10)
    }

@app.post("/api/history/clear")
def clear_history_endpoint():
    return {"success": history_manager.clear()}

@app.delete("/api/history/{index}")
def remove_history_item_endpoint(index: int):
    return {"success": history_manager.remove_item(index)}

@app.post("/api/history/save-as-playlist")
def save_history_as_playlist_endpoint(req: SaveHistoryRequest):
    tracks = history_manager.get_history(limit=100)
    if not tracks:
        return {"error": "History is empty"}
    res = playlist_manager.create(
        name=req.name,
        description=req.description or "Created from listening history",
        tracks=tracks
    )
    return {"success": True, "playlist": res}

# Connected Accounts Endpoints
@app.get("/api/accounts/status")
def get_accounts_status():
    yt_auth_file = CONFIG_DIR / "ytmusic_auth.json"
    return {
        "ytmusic_connected": yt_auth_file.exists(),
        "spotify_connected": bool(config_manager.get("accounts", {}).get("spotify_username"))
    }

@app.post("/api/accounts/ytmusic/connect")
def connect_ytmusic(req: YTMusicAuthRequest):
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        auth_path = str(CONFIG_DIR / "ytmusic_auth.json")
        import ytmusicapi
        ytmusicapi.setup(filepath=auth_path, headers_raw=req.headers_raw)
        resolver.ytmusic.yt = ytmusicapi.YTMusic(auth_path)
        return {"success": True, "message": "YouTube Music account connected successfully!"}
    except Exception as e:
        return {"success": False, "error": str(e)}

@app.post("/api/accounts/ytmusic/disconnect")
def disconnect_ytmusic():
    auth_path = CONFIG_DIR / "ytmusic_auth.json"
    if auth_path.exists():
        auth_path.unlink()
    import ytmusicapi
    resolver.ytmusic.yt = ytmusicapi.YTMusic()
    return {"success": True}

@app.get("/api/album")
def get_album(browse_id: str):
    return resolver.ytmusic.get_album(browse_id)

@app.get("/api/artist")
def get_artist(channel_id: str):
    return resolver.ytmusic.get_artist(channel_id)

@app.get("/api/lyrics")
def get_lyrics(title: str, artist: str, album: Optional[str] = None, duration: Optional[float] = None, path: Optional[str] = None):
    return lrclib_client.get_lyrics(title, artist, album, duration, local_path=path)

@app.get("/api/local/tracks")
def get_local_tracks():
    tracks = resolver.local.get_all_tracks()
    for t in tracks:
        if t.get("has_cover"):
            t["cover_url"] = f"/api/local/cover/{t['id']}"
    return tracks

@app.post("/api/local/rescan")
def rescan_local():
    count = resolver.local.scan_library()
    return {"success": True, "count": count}

@app.get("/api/local/cover/{track_id}")
def get_local_cover(track_id: str):
    res = resolver.local.get_embedded_cover(track_id)
    if not res:
        raise HTTPException(status_code=404, detail="Cover not found")
    data, mime = res
    return Response(content=data, media_type=mime)

@app.get("/api/settings")
def get_settings():
    return config_manager.config

@app.post("/api/settings")
def update_settings(req: SettingsRequest):
    cfg = config_manager.config.copy()
    dirs_changed = req.local_dirs is not None
    if req.local_dirs is not None:
        cfg["local_dirs"] = req.local_dirs
    if req.subsonic is not None:
        cfg["subsonic"] = {**cfg.get("subsonic", {}), **req.subsonic}
    if req.audio is not None:
        cfg["audio"] = {**cfg.get("audio", {}), **req.audio}
        if "gapless" in req.audio:
            engine.set_gapless(req.audio["gapless"])
        if "crossfade" in req.audio:
            engine.set_crossfade(req.audio["crossfade"])
        if "ao" in req.audio:
            engine.set_ao(req.audio["ao"])
    if req.downloads is not None:
        cfg["downloads"] = {**cfg.get("downloads", {}), **req.downloads}
    config_manager.save(cfg)
    if req.subsonic is not None:
        resolver.subsonic.reload_config()
    if dirs_changed:
        threading.Thread(target=resolver.local.scan_library, daemon=True).start()
    return {"success": True, "config": config_manager.config}

@app.post("/api/settings/subsonic/test")
def test_subsonic():
    resolver.subsonic.reload_config()
    return resolver.subsonic.ping()

@app.post("/api/download")
def download_track(track: TrackRequest, bg_tasks: BackgroundTasks):
    track_dict = track.dict()
    success = downloader.download_track_async(track_dict)
    return {"success": success, "message": "Download initiated in background" if success else "Already downloading"}

@app.post("/api/playlist/import")
def import_playlist_endpoint(req: PlaylistImportRequest):
    res = playlist_importer.import_playlist(req.url)
    if res.get("success") and res.get("tracks"):
        # Automatically persist imported playlist in user library
        playlist_name = res.get("title", "Imported Playlist")
        desc = f"Imported from {req.url}"
        if res.get("type") == "track":
            playlist_name = f"Imported Track: {res.get('title')}"
        saved = playlist_manager.create(
            name=playlist_name,
            description=desc,
            tracks=res.get("tracks", []),
            cover_url=res.get("cover_url")
        )
        res["playlist_id"] = saved.get("id")
    return res

# Playlist Management Endpoints
@app.get("/api/playlists")
def get_playlists():
    return playlist_manager.get_all()

@app.post("/api/playlists")
def create_playlist(req: CreatePlaylistRequest):
    return playlist_manager.create(
        name=req.name,
        description=req.description or "",
        tracks=req.tracks or [],
        cover_url=req.cover_url
    )

@app.get("/api/playlists/{playlist_id}")
def get_playlist(playlist_id: str):
    p = playlist_manager.get_by_id(playlist_id)
    if not p:
        return {"error": "Playlist not found"}
    return p

@app.put("/api/playlists/{playlist_id}")
def update_playlist(playlist_id: str, req: UpdatePlaylistRequest):
    res = playlist_manager.update(playlist_id, name=req.name, description=req.description)
    if not res:
        return {"error": "Playlist not found"}
    return res

@app.delete("/api/playlists/{playlist_id}")
def delete_playlist(playlist_id: str):
    success = playlist_manager.delete(playlist_id)
    return {"success": success}

@app.post("/api/playlists/{playlist_id}/tracks")
def add_tracks_to_playlist(playlist_id: str, req: AddTracksRequest):
    res = playlist_manager.add_tracks(playlist_id, req.tracks)
    if not res:
        return {"error": "Playlist not found"}
    return res

@app.delete("/api/playlists/{playlist_id}/tracks/{track_index}")
def remove_track_from_playlist(playlist_id: str, track_index: int):
    res = playlist_manager.remove_track(playlist_id, track_index)
    if not res:
        return {"error": "Track or playlist not found"}
    return res

@app.post("/api/playlists/from-queue")
def create_playlist_from_queue(req: CreateFromQueueRequest):
    current_q = queue_mgr.get_queue_copy()
    if not current_q:
        return {"error": "Current playback queue is empty"}
    res = playlist_manager.create_from_queue(req.name, current_q, req.description or "")
    return {"success": True, "playlist": res}

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    with _ws_lock:
        active_connections.append(websocket)
    try:
        # Send initial state snapshot
        st = _attach_queue_state(engine.get_state())
        await websocket.send_text(json.dumps({"type": "state", "data": st}))
        while True:
            data = await websocket.receive_text()
            # Can receive ping or client commands
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        _remove_ws(websocket)

# Mount static files
STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
