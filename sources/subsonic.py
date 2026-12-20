import hashlib
import secrets
import requests
import urllib.parse
from typing import Dict, Any, Optional, List
from difflib import SequenceMatcher

from liquid_audio.sources.base import BaseAudioProvider, ResolvedSource
from liquid_audio.config import config_manager

def string_similarity(a: str, b: str) -> float:
    from liquid_audio.sources.local import normalize_text
    return SequenceMatcher(None, normalize_text(a), normalize_text(b)).ratio()

class SubsonicProvider(BaseAudioProvider):
    name = "Subsonic / Navidrome"
    priority = 2

    def __init__(self):
        self._cfg = config_manager.get("subsonic", {})

    def reload_config(self):
        self._cfg = config_manager.get("subsonic", {})

    def is_available(self) -> bool:
        self.reload_config()
        return bool(self._cfg.get("enabled") and self._cfg.get("url") and self._cfg.get("username"))

    def _get_auth_params(self) -> Dict[str, str]:
        url = self._cfg.get("url", "").rstrip("/")
        user = self._cfg.get("username", "")
        password = self._cfg.get("password", "")
        legacy = self._cfg.get("legacy_auth", False)

        params = {
            "u": user,
            "v": "1.16.1",
            "c": "LiquidAudio",
            "f": "json"
        }

        if legacy:
            params["p"] = password
        else:
            salt = secrets.token_hex(6)
            token = hashlib.md5((password + salt).encode("utf-8")).hexdigest()
            params["s"] = salt
            params["t"] = token

        return params

    def ping(self) -> Dict[str, Any]:
        if not self._cfg.get("url"):
            return {"success": False, "message": "No server URL configured"}
        url = f"{self._cfg.get('url').rstrip('/')}/rest/ping.view"
        params = self._get_auth_params()
        try:
            r = requests.get(url, params=params, timeout=5)
            data = r.json().get("subsonic-response", {})
            if data.get("status") == "ok":
                return {"success": True, "version": data.get("version"), "server": data.get("type", "Subsonic")}
            else:
                err = data.get("error", {}).get("message", "Unknown error")
                return {"success": False, "message": err}
        except Exception as e:
            return {"success": False, "message": str(e)}

    def search(self, query: str, limit: int = 20) -> List[Dict[str, Any]]:
        if not self.is_available():
            return []
        url = f"{self._cfg.get('url').rstrip('/')}/rest/search3.view"
        params = self._get_auth_params()
        params["query"] = query
        params["songCount"] = str(limit)

        try:
            r = requests.get(url, params=params, timeout=6)
            data = r.json().get("subsonic-response", {})
            songs = data.get("searchResult3", {}).get("song", [])
            results = []
            for s in songs:
                suffix = s.get("suffix", "").lower()
                is_lossless = suffix in ["flac", "alac", "wav", "aiff"]
                results.append({
                    "id": s.get("id"),
                    "title": s.get("title"),
                    "artist": s.get("artist"),
                    "album": s.get("album"),
                    "duration": s.get("duration") or 0,
                    "codec": suffix.upper(),
                    "is_lossless": is_lossless,
                    "bitrate": s.get("bitRate", 0),
                    "cover_id": s.get("coverArt")
                })
            return results
        except Exception as e:
            print(f"[Subsonic] Search error: {e}")
            return []

    def get_stream_url(self, song_id: str) -> str:
        base_url = self._cfg.get("url", "").rstrip("/")
        params = self._get_auth_params()
        params["id"] = song_id
        params["format"] = "raw"  # stream uncompressed / original FLAC
        query_str = urllib.parse.urlencode(params)
        return f"{base_url}/rest/stream.view?{query_str}"

    def get_cover_url(self, cover_id: str) -> Optional[str]:
        if not cover_id:
            return None
        base_url = self._cfg.get("url", "").rstrip("/")
        params = self._get_auth_params()
        params["id"] = cover_id
        params["size"] = "600"
        query_str = urllib.parse.urlencode(params)
        return f"{base_url}/rest/getCoverArt.view?{query_str}"

    def resolve_track(self, title: str, artist: str, album: Optional[str] = None, duration: Optional[float] = None) -> Optional[ResolvedSource]:
        if not self.is_available():
            return None

        candidates = self.search(f"{artist} {title}", limit=10)
        if not candidates:
            candidates = self.search(title, limit=10)

        best_match = None
        highest_score = 0.0

        for s in candidates:
            t_score = string_similarity(title, s.get("title") or "")
            if t_score < 0.45:
                continue
            a_score = string_similarity(artist, s.get("artist") or "")
            score = (t_score * 0.65) + (a_score * 0.35)

            s_dur = float(s.get("duration") or 0)
            if duration and s_dur > 0:
                diff = abs(s_dur - duration)
                if diff <= 4:
                    score += 0.08
                elif diff > 25:
                    score -= 0.15

            if s["is_lossless"]:
                score += 0.05

            if score > highest_score and score >= 0.78:
                highest_score = score
                best_match = s

        if best_match:
            stream_url = self.get_stream_url(best_match["id"])
            cover_url = self.get_cover_url(best_match.get("cover_id"))
            return ResolvedSource(
                provider=self.name,
                priority=self.priority,
                uri=stream_url,
                codec=best_match["codec"].lower(),
                is_lossless=best_match["is_lossless"],
                title=best_match["title"],
                artist=best_match["artist"],
                album=best_match["album"],
                duration=best_match["duration"],
                cover_url=cover_url,
                extra_meta={
                    "confidence": round(highest_score, 2),
                    "subsonic_id": best_match["id"],
                    "bitrate": best_match["bitrate"]
                }
            )
        return None
