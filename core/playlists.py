import copy
import json
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Dict, Any, List, Optional
from liquid_audio.config import CONFIG_DIR

PLAYLISTS_FILE = CONFIG_DIR / "playlists.json"
LIKED_PLAYLIST_ID = "liked-songs"


def _build_liked_playlist_template() -> Dict[str, Any]:
    return {
        "id": LIKED_PLAYLIST_ID,
        "name": "Liked Songs",
        "description": "Your liked songs — ready to share with one link.",
        "cover_url": "https://images.unsplash.com/photo-1514525253161-7a46d19cd819?w=500&q=80",
        "created_at": time.time(),
        "tracks": [],
    }

DEFAULT_SEED_PLAYLISTS: List[Dict[str, Any]] = [
    {
        "id": "audiophile-lossless-essentials",
        "name": "Audiophile FLAC Showcase",
        "description": "Bit-perfect Hi-Res and Lossless FLAC demonstration tracks.",
        "cover_url": "https://images.unsplash.com/photo-1511671782779-c97d3d27a1d4?w=500&q=80",
        "created_at": time.time(),
        "tracks": [
            {
                "title": "Contact",
                "artist": "Daft Punk",
                "album": "Random Access Memories",
                "duration": 381.0,
                "cover_url": "https://images.unsplash.com/photo-1514525253161-7a46d19cd819?w=500&q=80",
                "source": "local",
                "is_lossless": True
            },
            {
                "title": "Time",
                "artist": "Pink Floyd",
                "album": "The Dark Side of the Moon",
                "duration": 425.0,
                "cover_url": "https://images.unsplash.com/photo-1470225620780-dba8ba36b745?w=500&q=80",
                "source": "local",
                "is_lossless": True
            }
        ]
    },
    {
        "id": "bollywood-studio-masters",
        "name": "Bollywood Studio Masters (320k)",
        "description": "Pristine 320kbps AAC studio master audio streams from JioSaavn.",
        "cover_url": "https://c.saavncdn.com/465/Mashooqa-From-Cocktail-2-Hindi-2026-20260519130936-500x500.jpg",
        "created_at": time.time(),
        "tracks": [
            {
                "title": "Mashooqa (From “Cocktail 2”)",
                "artist": "Pritam, Mahmood, Raghav Chaitanya",
                "album": "Cocktail 2",
                "duration": 230.0,
                "cover_url": "https://c.saavncdn.com/465/Mashooqa-From-Cocktail-2-Hindi-2026-20260519130936-500x500.jpg",
                "source": "saavn",
                "id": "NwgOjWWTwyM"
            },
            {
                "title": "Guzarish",
                "artist": "Satinder Sartaaj",
                "album": "Guzarish",
                "duration": 284.0,
                "cover_url": "https://images.unsplash.com/photo-1508700115892-45ecd05ae2ad?w=500&q=80",
                "source": "saavn"
            }
        ]
    },
    {
        "id": "synthwave-midnight-drive",
        "name": "Synthwave & Midnight Drive",
        "description": "Retro synthesizers, deep basslines, and neon night vibes.",
        "cover_url": "https://images.unsplash.com/photo-1509198397868-475647b2a1e5?w=500&q=80",
        "created_at": time.time(),
        "tracks": [
            {
                "title": "Midnight City",
                "artist": "M83",
                "album": "Hurry Up, We're Dreaming",
                "duration": 243.0,
                "cover_url": "https://images.unsplash.com/photo-1509198397868-475647b2a1e5?w=500&q=80",
                "source": "stream"
            },
            {
                "title": "Resonance",
                "artist": "HOME",
                "album": "Odyssey",
                "duration": 212.0,
                "cover_url": "https://images.unsplash.com/photo-1518709268805-4e9042af9f23?w=500&q=80",
                "source": "stream"
            }
        ]
    }
]

class PlaylistManager:
    def __init__(self, file_path: Path = PLAYLISTS_FILE):
        self._lock = threading.RLock()
        self.file_path = file_path
        self._playlists: List[Dict[str, Any]] = []
        with self._lock:
            self.load()

    def load(self) -> None:
        with self._lock:
            if self.file_path.exists():
                try:
                    with open(self.file_path, "r", encoding="utf-8") as f:
                        self._playlists = json.load(f)
                        if isinstance(self._playlists, list) and len(self._playlists) > 0:
                            self.ensure_liked_playlist()
                            return
                except Exception as e:
                    print(f"[Playlists] Failed to read playlists from {self.file_path}: {e}")

            # Seed with initial playlists (deep copy to avoid mutating module-level defaults)
            self._playlists = copy.deepcopy(DEFAULT_SEED_PLAYLISTS)
            self.ensure_liked_playlist()
            self.save()

    def ensure_liked_playlist(self) -> Dict[str, Any]:
        with self._lock:
            for p in self._playlists:
                if p.get("id") == LIKED_PLAYLIST_ID:
                    return p
            liked = _build_liked_playlist_template()
            self._playlists.insert(0, liked)
            self.save()
            return liked

    @staticmethod
    def _track_key(track: Optional[Dict[str, Any]]) -> tuple:
        if not isinstance(track, dict):
            return ("", "")
        vid = str(track.get("video_id") or "").strip()
        tid = str(track.get("id") or "").strip()
        if len(vid) == 11:
            return ("yt", vid)
        if tid and not tid.startswith("hist-"):
            return ("id", tid)
        if track.get("path"):
            return ("path", str(track.get("path")))
        title = str(track.get("title") or "").strip().lower()
        artist = str(track.get("artist") or "").strip().lower()
        return ("meta", title, artist)

    def is_liked(self, track: Optional[Dict[str, Any]]) -> bool:
        if not track:
            return False
        key = self._track_key(track)
        title_l = str(track.get("title") or "").strip().lower()
        with self._lock:
            liked = self.ensure_liked_playlist()
            for t in liked.get("tracks", []):
                if self._track_key(t) == key:
                    return True
                if title_l and str(t.get("title") or "").strip().lower() == title_l:
                    a1 = str(track.get("artist") or "").strip().lower()
                    a2 = str(t.get("artist") or "").strip().lower()
                    if a1 and a2 and (a1 in a2 or a2 in a1):
                        return True
            return False

    def toggle_like(self, track: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            liked = self.ensure_liked_playlist()
            tracks = liked.setdefault("tracks", [])
            key = self._track_key(track)
            title_l = str(track.get("title") or "").strip().lower()
            artist_l = str(track.get("artist") or "").strip().lower()
            match_idx = None
            for idx, t in enumerate(tracks):
                if self._track_key(t) == key:
                    match_idx = idx
                    break
                if title_l and str(t.get("title") or "").strip().lower() == title_l:
                    a2 = str(t.get("artist") or "").strip().lower()
                    if artist_l and a2 and (artist_l in a2 or a2 in artist_l):
                        match_idx = idx
                        break

            if match_idx is not None:
                tracks.pop(match_idx)
                is_now_liked = False
            else:
                track_obj = {
                    "id": track.get("video_id") or track.get("id") or track.get("path"),
                    "video_id": track.get("video_id"),
                    "title": track.get("title", "Unknown Title"),
                    "artist": track.get("artist", "Unknown Artist"),
                    "album": track.get("album", ""),
                    "duration": float(track.get("duration", 0) or 0),
                    "cover_url": track.get("cover_url"),
                    "source": track.get("source") or track.get("source_name") or "stream",
                    "path": track.get("path"),
                    "is_lossless": bool(track.get("is_lossless")),
                }
                tracks.insert(0, track_obj)
                is_now_liked = True

            self.save()
            return {"liked": is_now_liked, "track_count": len(tracks)}

    def save(self) -> None:
        with self._lock:
            tmp_path = None
            try:
                self.file_path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=self.file_path.parent,
                    prefix="playlists_",
                    suffix=".tmp",
                    delete=False,
                ) as f:
                    tmp_path = f.name
                    json.dump(self._playlists, f, indent=2)
                os.replace(tmp_path, self.file_path)
                tmp_path = None
            except Exception as e:
                print(f"[Playlists] Failed to save playlists to {self.file_path}: {e}")
            finally:
                if tmp_path and os.path.exists(tmp_path):
                    try:
                        os.unlink(tmp_path)
                    except Exception:
                        pass

    def get_all(self) -> List[Dict[str, Any]]:
        with self._lock:
            # Return summary list
            res = []
            for p in self._playlists:
                tracks = p.get("tracks", [])
                total_duration = sum(t.get("duration", 0) for t in tracks)
                cover = p.get("cover_url")
                if not cover and tracks:
                    cover = next((t.get("cover_url") for t in tracks if t.get("cover_url")), None)
                res.append({
                    "id": p.get("id"),
                    "name": p.get("name"),
                    "description": p.get("description", ""),
                    "cover_url": cover or "https://images.unsplash.com/photo-1511671782779-c97d3d27a1d4?w=500&q=80",
                    "track_count": len(tracks),
                    "total_duration": total_duration,
                    "created_at": p.get("created_at", 0)
                })
            return res

    def get_by_id(self, playlist_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            for p in self._playlists:
                if p.get("id") == playlist_id:
                    tracks = p.get("tracks", [])
                    total_duration = sum(t.get("duration", 0) for t in tracks)
                    cover = p.get("cover_url")
                    if not cover and tracks:
                        cover = next((t.get("cover_url") for t in tracks if t.get("cover_url")), None)
                    p_copy = copy.deepcopy(p)
                    p_copy["track_count"] = len(tracks)
                    p_copy["total_duration"] = total_duration
                    p_copy["cover_url"] = cover or "https://images.unsplash.com/photo-1511671782779-c97d3d27a1d4?w=500&q=80"
                    return p_copy
            return None

    def create(self, name: str, description: str = "", tracks: Optional[List[Dict[str, Any]]] = None, cover_url: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            tracks = list(tracks or [])
            p_id = f"pl-{uuid.uuid4().hex[:10]}"
            
            # Infer cover if not provided
            if not cover_url and tracks:
                cover_url = next((t.get("cover_url") for t in tracks if t.get("cover_url")), None)

            playlist = {
                "id": p_id,
                "name": name.strip() or "Untitled Playlist",
                "description": (description or "").strip(),
                "cover_url": cover_url or "https://images.unsplash.com/photo-1511671782779-c97d3d27a1d4?w=500&q=80",
                "created_at": time.time(),
                "tracks": tracks
            }
            self._playlists.append(playlist)
            self.save()
            return copy.deepcopy(playlist)

    def update(self, playlist_id: str, name: Optional[str] = None, description: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            for p in self._playlists:
                if p.get("id") == playlist_id:
                    if name is not None:
                        p["name"] = name.strip() or p["name"]
                    if description is not None:
                        p["description"] = (description or "").strip()
                    self.save()
                    return copy.deepcopy(p)
            return None

    def delete(self, playlist_id: str) -> bool:
        if playlist_id == LIKED_PLAYLIST_ID:
            return False
        with self._lock:
            before_len = len(self._playlists)
            self._playlists = [p for p in self._playlists if p.get("id") != playlist_id]
            if len(self._playlists) < before_len:
                self.save()
                return True
            return False

    def add_tracks(self, playlist_id: str, new_tracks: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        with self._lock:
            for p in self._playlists:
                if p.get("id") == playlist_id:
                    existing = p.setdefault("tracks", [])
                    for t in new_tracks:
                        # Clean track object
                        track_obj = {
                            "id": t.get("id") or t.get("video_id") or t.get("path"),
                            "title": t.get("title", "Unknown Title"),
                            "artist": t.get("artist", "Unknown Artist"),
                            "album": t.get("album", ""),
                            "duration": float(t.get("duration", 0) or 0),
                            "cover_url": t.get("cover_url"),
                            "source": t.get("source") or t.get("source_name") or "stream",
                            "path": t.get("path"),
                            "is_lossless": bool(t.get("is_lossless"))
                        }
                        existing.append(track_obj)
                    
                    # Update cover if empty
                    if not p.get("cover_url") and existing:
                        p["cover_url"] = next((tr.get("cover_url") for tr in existing if tr.get("cover_url")), None)

                    self.save()
                    return copy.deepcopy(p)
            return None

    def remove_track(self, playlist_id: str, track_index: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            for p in self._playlists:
                if p.get("id") == playlist_id:
                    tracks = p.get("tracks", [])
                    if 0 <= track_index < len(tracks):
                        tracks.pop(track_index)
                        self.save()
                        return copy.deepcopy(p)
            return None

    def create_from_queue(self, name: str, queue_tracks: List[Dict[str, Any]], description: str = "") -> Dict[str, Any]:
        with self._lock:
            title = name.strip() if name and name.strip() else f"Queue Mix ({time.strftime('%b %d')})"
            desc = description.strip() if description else f"Created from active playback queue on {time.strftime('%Y-%m-%d %H:%M')}"
            return self.create(name=title, description=desc, tracks=queue_tracks)

playlist_manager = PlaylistManager()
