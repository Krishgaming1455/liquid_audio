import re
import html
import base64
import requests
from difflib import SequenceMatcher
from typing import Dict, Any, Optional, List
from Crypto.Cipher import DES

from liquid_audio.sources.base import BaseAudioProvider, ResolvedSource

DES_KEY = b"38346591"

def decrypt_saavn_url(encrypted_media_url: str) -> Optional[str]:
    try:
        cipher = DES.new(DES_KEY, DES.MODE_ECB)
        encrypted_bytes = base64.b64decode(encrypted_media_url.strip())
        decrypted = cipher.decrypt(encrypted_bytes)
        pad = decrypted[-1]
        dec_url = decrypted[:-pad].decode("utf-8")
        # Upgrade to 320kbps highest studio bitrate
        hq_url = dec_url.replace("_96.mp4", "_320.mp4").replace("_160.mp4", "_320.mp4")
        return hq_url
    except Exception as e:
        return None

VERSION_KEYWORDS = {
    "remix", "mix", "acoustic", "live", "unplugged", "reprise",
    "cover", "slowed", "reverb", "instrumental", "karaoke",
    "female", "male", "lofi", "lo-fi", "mashup", "rap", "amv",
    "version", "extended", "club", "dub"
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

class SaavnProvider(BaseAudioProvider):
    name = "JioSaavn Studio (320kbps)"
    priority = 3

    def __init__(self):
        self.headers = {
            "User-Agent": "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/119.0",
            "Accept": "application/json, text/plain, */*"
        }

    def is_available(self) -> bool:
        return True

    def search(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        clean_q = re.sub(r"\(feat\..*?\)|\[feat\..*?\]|\(From\s+.*?\)|\[From\s+.*?\]", "", query, flags=re.I).strip()
        url = f"https://www.jiosaavn.com/api.php?__call=search.getResults&_format=json&n={limit}&p=1&q={requests.utils.quote(clean_q)}&_marker=0"
        try:
            r = requests.get(url, headers=self.headers, timeout=5)
            if r.status_code != 200:
                return []
            data = r.json()
            songs = data.get("results", [])
            formatted = []
            for s in songs:
                enc = s.get("encrypted_media_url")
                if not enc:
                    continue
                stream_url = decrypt_saavn_url(enc)
                if not stream_url:
                    continue
                title = html.unescape(s.get("song") or "")
                artist = html.unescape(s.get("singers") or s.get("primary_artists") or "")
                cover = (s.get("image") or "").replace("150x150.jpg", "500x500.jpg")
                duration = float(s.get("duration") or 0)

                formatted.append({
                    "id": s.get("id"),
                    "title": title,
                    "artist": artist,
                    "album": html.unescape(s.get("album", "")),
                    "duration": duration,
                    "stream_url": stream_url,
                    "cover_url": cover,
                    "codec": "AAC",
                    "bitrate": 320,
                    "is_lossless": False,
                    "is_studio": True,
                    "source": "saavn"
                })
            return formatted
        except Exception:
            return []

    def resolve_track(self, title: str, artist: str, album: Optional[str] = None, duration: Optional[float] = None) -> Optional[ResolvedSource]:
        req_tags = get_version_tags(title)

        primary_artist = re.split(r"[,&/]+", artist)[0].strip() if artist else ""
        candidates = []
        seen_ids = set()

        queries = [title]
        if primary_artist:
            queries.insert(0, f"{title} {primary_artist}")

        for q in queries:
            for s in self.search(q, limit=6):
                if s["id"] not in seen_ids:
                    seen_ids.add(s["id"])
                    candidates.append(s)
            if len(candidates) >= 8:
                break

        best = None
        highest_score = 0.0

        for s in candidates:
            cand_tags = get_version_tags(s["title"])
            # Exact version tag match: prevent mixing up remixes, covers, acoustic, etc.
            if req_tags != cand_tags:
                continue

            t_score = string_sim(title, s["title"])
            if t_score < 0.82:
                continue

            a_score = string_sim(artist, s["artist"]) if artist else 0.7
            if artist and a_score < 0.35:
                # Check if any significant artist word matches
                art_words = [w for w in re.split(r"[\s,]+", artist.lower()) if len(w) >= 2]
                if not any(w in s["artist"].lower() for w in art_words):
                    continue

            score = (t_score * 0.7) + (a_score * 0.3)

            if duration and s["duration"] > 0:
                diff = abs(s["duration"] - duration)
                if diff <= 6:
                    score += 0.08
                elif diff > 18:
                    # Duration difference > 18s indicates a different edit or song
                    continue

            if score > highest_score and score >= 0.84:
                highest_score = score
                best = s

        if best:
            return ResolvedSource(
                provider=self.name,
                priority=self.priority,
                uri=best["stream_url"],
                codec="aac",
                is_lossless=False,
                title=best["title"],
                artist=best["artist"],
                album=best["album"],
                duration=best["duration"],
                cover_url=best["cover_url"],
                extra_meta={
                    "confidence": round(highest_score, 2),
                    "bitrate_kbps": 320,
                    "quality_tier": "Studio High-Res (320kbps AAC)"
                }
            )
        return None
