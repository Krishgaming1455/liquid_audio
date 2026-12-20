import re
import html
import requests
from difflib import SequenceMatcher
from typing import Dict, Any, Optional, List

from liquid_audio.sources.base import BaseAudioProvider, ResolvedSource

VERSION_KEYWORDS = {
    "remix", "mix", "acoustic", "live", "unplugged", "reprise",
    "cover", "slowed", "reverb", "instrumental", "karaoke",
    "female", "male", "lofi", "lo-fi", "mashup", "rap", "amv",
    "version", "extended", "club", "dub", "flip"
}

def get_version_tags(text: str) -> set:
    if not text:
        return set()
    words = re.findall(r"\b[a-zA-Z-]+\b", text.lower())
    return {w for w in words if w in VERSION_KEYWORDS}

def clean_text(t: str) -> str:
    if not t:
        return ""
    t = html.unescape(t)
    t = re.sub(r"\(feat\..*?\)|\[feat\..*?\]|\(From\s+.*?\)|\[From\s+.*?\]", "", t, flags=re.I)
    t = re.sub(r"[^\w\s]", " ", t)
    return " ".join(t.lower().split())

def string_sim(a: str, b: str) -> float:
    return SequenceMatcher(None, clean_text(a), clean_text(b)).ratio()

class AudiusProvider(BaseAudioProvider):
    name = "Audius Studio (320kbps)"
    priority = 3

    def __init__(self):
        self.base_url = "https://discoveryprovider.audius.co/v1"
        self.headers = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) LiquidAudio/2.0",
            "Accept": "application/json"
        }

    def is_available(self) -> bool:
        return True

    def search(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        url = f"{self.base_url}/tracks/search"
        params = {"query": query, "app_name": "liquid_audio"}
        try:
            r = requests.get(url, params=params, headers=self.headers, timeout=4)
            if r.status_code != 200:
                return []
            data = r.json().get("data", [])
            formatted = []
            for t in data[:limit]:
                track_id = t.get("id")
                if not track_id:
                    continue
                user = t.get("user") or {}
                artist_name = user.get("name") or user.get("handle") or "Audius Artist"
                stream_url = f"{self.base_url}/tracks/{track_id}/stream?app_name=liquid_audio"
                artwork = t.get("artwork") or {}
                cover_url = artwork.get("480x480") or artwork.get("150x150")

                formatted.append({
                    "id": track_id,
                    "title": t.get("title", ""),
                    "artist": artist_name,
                    "album": "Audius Release",
                    "duration": float(t.get("duration", 0.0) or 0.0),
                    "stream_url": stream_url,
                    "cover_url": cover_url,
                    "codec": "MP3",
                    "bitrate": 320,
                    "is_lossless": False,
                    "is_studio": True,
                    "source": "audius"
                })
            return formatted
        except Exception:
            return []

    def resolve_track(self, title: str, artist: str, album: Optional[str] = None, duration: Optional[float] = None) -> Optional[ResolvedSource]:
        req_tags = get_version_tags(title)
        query = f"{artist} {title}".strip() if artist else title
        candidates = self.search(query, limit=8)
        if not candidates and artist:
            candidates = self.search(title, limit=8)

        best = None
        highest_score = 0.0

        for cand in candidates:
            cand_tags = get_version_tags(cand["title"])
            if req_tags != cand_tags:
                continue

            t_score = string_sim(title, cand["title"])
            if t_score < 0.82:
                continue

            a_score = string_sim(artist, cand["artist"]) if artist else 0.7
            if artist and a_score < 0.35:
                art_words = [w for w in re.split(r"[\s,]+", artist.lower()) if len(w) >= 2]
                if not any(w in cand["artist"].lower() for w in art_words):
                    continue

            score = (t_score * 0.7) + (a_score * 0.3)

            if duration and cand["duration"] > 0:
                diff = abs(cand["duration"] - duration)
                if diff <= 6:
                    score += 0.08
                elif diff > 16:
                    continue

            if score > highest_score and score >= 0.84:
                highest_score = score
                best = cand

        if best:
            return ResolvedSource(
                provider=self.name,
                priority=self.priority,
                uri=best["stream_url"],
                codec="mp3",
                is_lossless=False,
                title=best["title"],
                artist=best["artist"],
                album=best["album"],
                duration=best["duration"],
                cover_url=best["cover_url"],
                extra_meta={
                    "confidence": round(highest_score, 2),
                    "bitrate_kbps": 320,
                    "quality_tier": "Studio 320k Master (Audius)",
                    "audius_id": best["id"]
                }
            )
        return None
