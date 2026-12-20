import sys
import re
from pathlib import Path
from difflib import SequenceMatcher
from typing import Dict, Any, Optional, List

DEPS_PATH = str(Path(__file__).resolve().parent.parent.parent / "deps")
if DEPS_PATH not in sys.path:
    sys.path.insert(0, DEPS_PATH)

import yt_dlp
from liquid_audio.sources.base import BaseAudioProvider, ResolvedSource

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
    t = re.sub(r"\(feat\..*?\)|\[feat\..*?\]", "", t, flags=re.I)
    t = re.sub(r"[^\w\s]", " ", t)
    return " ".join(t.lower().split())

def string_sim(a: str, b: str) -> float:
    return SequenceMatcher(None, clean_text(a), clean_text(b)).ratio()

class SoundCloudProvider(BaseAudioProvider):
    name = "SoundCloud (HQ Stream)"
    priority = 3

    def __init__(self):
        self._ydl_opts = {
            "format": "bestaudio/best",
            "quiet": True,
            "skip_download": True,
            "noplaylist": True,
            "socket_timeout": 6,
            "extract_flat": True
        }

    def is_available(self) -> bool:
        return True

    def resolve_track(self, title: str, artist: str, album: Optional[str] = None, duration: Optional[float] = None) -> Optional[ResolvedSource]:
        req_tags = get_version_tags(title)
        query = f"scsearch5:{artist} {title}".strip()
        try:
            with yt_dlp.YoutubeDL(self._ydl_opts) as ydl:
                info = ydl.extract_info(query, download=False)
                entries = (info or {}).get("entries") or []
                if not entries:
                    return None

                clean_t = clean_text(title)
                if not clean_t:
                    return None

                for e in entries:
                    if not isinstance(e, dict):
                        continue
                    t_cand = e.get("title") or ""
                    u_cand = e.get("uploader") or ""
                    d_cand = float(e.get("duration") or 0)

                    # 1. Exact version tag match (no remixes if not requested)
                    if req_tags != get_version_tags(t_cand):
                        continue

                    # 2. Strict title similarity (word-boundary guard against short-title substring bypass)
                    t_score = string_sim(title, t_cand)
                    title_in_cand = bool(re.search(rf"\b{re.escape(clean_t)}\b", clean_text(t_cand)))
                    if t_score < 0.82 and not title_in_cand:
                        continue

                    # 3. Artist match check
                    a_score = string_sim(artist, u_cand) if artist else 0.7
                    art_words = [w for w in re.split(r"[\s,]+", artist.lower()) if len(w) >= 2]
                    if artist and not any(w in u_cand.lower() or w in t_cand.lower() for w in art_words) and a_score < 0.35:
                        continue

                    # 4. Duration tolerance
                    if duration and d_cand > 0:
                        if abs(d_cand - duration) > 15:
                            continue

                    # 5. Extract direct audio stream URL instead of returning HTML webpage_url
                    stream_url = None
                    raw_url = e.get("url")
                    if raw_url and raw_url != e.get("webpage_url") and not str(raw_url).startswith("https://soundcloud.com/"):
                        stream_url = raw_url
                    else:
                        track_url = e.get("webpage_url") or raw_url
                        if track_url:
                            stream_opts = {k: v for k, v in self._ydl_opts.items() if k != "extract_flat"}
                            try:
                                with yt_dlp.YoutubeDL(stream_opts) as ydl_stream:
                                    s_info = ydl_stream.extract_info(track_url, download=False)
                                    if isinstance(s_info, dict):
                                        stream_url = s_info.get("url")
                                        if not stream_url and isinstance(s_info.get("formats"), list):
                                            audio_fmts = [f for f in s_info["formats"] if isinstance(f, dict) and f.get("url")]
                                            if audio_fmts:
                                                stream_url = audio_fmts[-1]["url"]
                            except Exception:
                                stream_url = None
                    if not stream_url:
                        continue

                    return ResolvedSource(
                        provider=self.name,
                        priority=self.priority,
                        uri=stream_url,
                        codec="opus",
                        is_lossless=False,
                        title=t_cand,
                        artist=u_cand or artist,
                        album=album or "SoundCloud Stream",
                        duration=d_cand or duration or 0.0,
                        cover_url=e.get("thumbnail"),
                        extra_meta={
                            "soundcloud_id": e.get("id"),
                            "confidence": round(t_score, 2),
                            "quality_tier": "SoundCloud Verified Stream"
                        }
                    )
        except Exception:
            return None
        return None

    def search(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        return []
