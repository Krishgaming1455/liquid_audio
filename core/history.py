import json
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Dict, Any, List, Optional
from liquid_audio.config import CONFIG_DIR

HISTORY_FILE = CONFIG_DIR / "history.json"

class HistoryManager:
    def __init__(self):
        self._lock = threading.RLock()
        self._history: List[Dict[str, Any]] = []
        with self._lock:
            self._load()

    def _load(self):
        with self._lock:
            if not HISTORY_FILE.exists():
                self._history = []
                return
            try:
                with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        self._history = data
                    else:
                        self._history = []
            except Exception as e:
                print(f"[History] Error loading history from {HISTORY_FILE}: {e}")
                self._history = []

    def _save(self):
        with self._lock:
            tmp_path = None
            try:
                CONFIG_DIR.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=HISTORY_FILE.parent,
                    prefix="history_",
                    suffix=".tmp",
                    delete=False,
                ) as f:
                    tmp_path = f.name
                    json.dump(self._history, f, indent=2, ensure_ascii=False)
                os.replace(tmp_path, HISTORY_FILE)
                tmp_path = None
            except Exception as e:
                print(f"[History] Error saving history: {e}")
            finally:
                if tmp_path and os.path.exists(tmp_path):
                    try:
                        os.unlink(tmp_path)
                    except Exception:
                        pass

    def record_play(self, track: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not track or not track.get("title"):
            return None

        title = track.get("title", "").strip()
        artist = track.get("artist", "").strip()
        track_id = track.get("id") or f"{title.lower()}::{artist.lower()}"

        with self._lock:
            existing_idx = None
            for i, item in enumerate(self._history):
                item_id = item.get("id") or f"{item.get('title','').strip().lower()}::{item.get('artist','').strip().lower()}"
                if item_id == track_id or (item.get("title") == title and item.get("artist") == artist):
                    existing_idx = i
                    break

            now = time.time()
            if existing_idx is not None:
                record = self._history.pop(existing_idx)
                record["play_count"] = record.get("play_count", 1) + 1
                record["played_at"] = now
                if track.get("cover_url") and not record.get("cover_url"):
                    record["cover_url"] = track.get("cover_url")
                if track.get("duration") and not record.get("duration"):
                    record["duration"] = track.get("duration")
                self._history.insert(0, record)
            else:
                record = {
                    "id": track.get("id") or f"hist-{uuid.uuid4().hex[:8]}",
                    "title": title,
                    "artist": artist or "Unknown Artist",
                    "album": track.get("album", ""),
                    "duration": float(track.get("duration", 0) or 0),
                    "cover_url": track.get("cover_url", ""),
                    "source": track.get("source", "stream"),
                    "is_lossless": track.get("is_lossless", False),
                    "played_at": now,
                    "play_count": 1
                }
                self._history.insert(0, record)

            # Cap history to 250 items
            if len(self._history) > 250:
                self._history = self._history[:250]

            self._save()
            return dict(record)

    def get_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._history[:limit]]

    def get_heavy_rotation(self, limit: int = 15) -> List[Dict[str, Any]]:
        with self._lock:
            # Sort by play_count descending, then played_at descending
            sorted_tracks = sorted(
                self._history,
                key=lambda x: (x.get("play_count", 1), x.get("played_at", 0)),
                reverse=True
            )
            return [dict(item) for item in sorted_tracks[:limit]]

    def get_top_artists(self, limit: int = 5) -> List[Dict[str, Any]]:
        with self._lock:
            artist_counts: Dict[str, Dict[str, Any]] = {}
            for item in self._history:
                artist = item.get("artist") or "Unknown Artist"
                if artist == "Unknown Artist":
                    continue
                if artist not in artist_counts:
                    artist_counts[artist] = {
                        "artist": artist,
                        "play_count": 0,
                        "cover_url": item.get("cover_url") or "",
                        "sample_track_id": item.get("id") or ""
                    }
                artist_counts[artist]["play_count"] += item.get("play_count", 1)
                if not artist_counts[artist]["cover_url"] and item.get("cover_url"):
                    artist_counts[artist]["cover_url"] = item.get("cover_url")

            sorted_artists = sorted(artist_counts.values(), key=lambda x: x["play_count"], reverse=True)
            return sorted_artists[:limit]

    def import_external_tracks(self, tracks: List[Dict[str, Any]]) -> int:
        with self._lock:
            existing_ids = {
                item.get("id") or f"{item.get('title','').strip().lower()}::{item.get('artist','').strip().lower()}"
                for item in self._history
            }
            added = 0
            now = time.time()
            for idx, t in enumerate(tracks):
                if not t or not t.get("title"):
                    continue
                title = t.get("title", "").strip()
                artist = t.get("artist", "").strip()
                t_id = t.get("id") or f"{title.lower()}::{artist.lower()}"
                if t_id not in existing_ids:
                    existing_ids.add(t_id)
                    self._history.append({
                        "id": t.get("id") or f"hist-{uuid.uuid4().hex[:8]}",
                        "title": title,
                        "artist": artist or "Unknown Artist",
                        "album": t.get("album", ""),
                        "duration": float(t.get("duration", 0) or 0),
                        "cover_url": t.get("cover_url", ""),
                        "source": t.get("source", "ytmusic"),
                        "is_lossless": False,
                        "played_at": now - (idx * 300),
                        "play_count": 1
                    })
                    added += 1
            if added > 0:
                if len(self._history) > 250:
                    self._history = self._history[:250]
                self._save()
            return added

    def clear(self) -> bool:
        with self._lock:
            self._history = []
            self._save()
            return True

    def remove_item(self, index: int) -> bool:
        with self._lock:
            if 0 <= index < len(self._history):
                self._history.pop(index)
                self._save()
                return True
            return False

history_manager = HistoryManager()
