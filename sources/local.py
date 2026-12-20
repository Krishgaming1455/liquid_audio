import os
import re
import sys
import hashlib
from pathlib import Path
from typing import Dict, Any, Optional, List
from difflib import SequenceMatcher

# Add deps directory to sys.path if not present
DEPS_PATH = str(Path(__file__).resolve().parent.parent.parent / "deps")
if DEPS_PATH not in sys.path:
    sys.path.insert(0, DEPS_PATH)

import mutagen
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.wave import WAVE

from liquid_audio.sources.base import BaseAudioProvider, ResolvedSource
from liquid_audio.config import config_manager

AUDIO_EXTENSIONS = {".flac", ".alac", ".wav", ".m4a", ".mp3", ".ogg", ".opus", ".aiff"}
LOSSLESS_EXTENSIONS = {".flac", ".alac", ".wav", ".aiff"}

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

def normalize_text(text: str) -> str:
    if not text:
        return ""
    text = text.lower()
    # Strip common noise: feat, ft, remastered, deluxe, audio, video
    text = re.sub(r"\(feat\..*?\)|\[feat\..*?\]|\(ft\..*?\)|\[ft\..*?\]", "", text)
    text = re.sub(r"\(remastered.*?\)|\[remastered.*?\]", "", text)
    text = re.sub(r"\(deluxe.*?\)|\[deluxe.*?\]", "", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())

def string_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalize_text(a), normalize_text(b)).ratio()

class LocalLibraryProvider(BaseAudioProvider):
    name = "Local Library"
    priority = 1

    def __init__(self):
        self.tracks: Dict[str, Dict[str, Any]] = {}
        self.is_scanning = False
        self.scan_library()

    def is_available(self) -> bool:
        return len(self.tracks) > 0 or len(self._get_watch_dirs()) > 0

    def _get_watch_dirs(self) -> List[Path]:
        dirs = config_manager.get("local_dirs", [str(Path.home() / "Music")])
        res = []
        for d in dirs:
            p = Path(d).expanduser()
            if p.exists() and p.is_dir():
                res.append(p)
        return res

    def scan_library(self) -> int:
        if self.is_scanning:
            return len(self.tracks)
        self.is_scanning = True
        new_tracks: Dict[str, Dict[str, Any]] = {}

        watch_dirs = self._get_watch_dirs()
        for root_dir in watch_dirs:
            for root, _, files in os.walk(root_dir):
                for file in files:
                    ext = os.path.splitext(file)[1].lower()
                    if ext in AUDIO_EXTENSIONS:
                        full_path = os.path.join(root, file)
                        try:
                            meta = self._extract_metadata(full_path, ext)
                            if meta:
                                track_id = hashlib.sha256(full_path.encode()).hexdigest()[:16]
                                meta["id"] = track_id
                                meta["path"] = full_path
                                new_tracks[track_id] = meta
                        except Exception as e:
                            continue

        self.tracks = new_tracks
        self.is_scanning = False
        print(f"[LocalLibrary] Scanned {len(self.tracks)} tracks across {len(watch_dirs)} directories.")
        return len(self.tracks)

    def _extract_metadata(self, file_path: str, ext: str) -> Optional[Dict[str, Any]]:
        filename = os.path.basename(file_path)
        base_name = os.path.splitext(filename)[0]

        title = base_name
        artist = "Unknown Artist"
        album = "Unknown Album"
        year = None
        duration = 0.0
        sample_rate = 44100
        bits_per_sample = 16
        channels = 2
        bitrate = 0

        is_lossless = ext in LOSSLESS_EXTENSIONS

        try:
            audio = mutagen.File(file_path)
            if audio is None:
                return None

            if audio.info:
                duration = round(getattr(audio.info, "length", 0.0), 2)
                sample_rate = getattr(audio.info, "sample_rate", 44100)
                channels = getattr(audio.info, "channels", 2)
                bitrate = getattr(audio.info, "bitrate", 0)
                bits_per_sample = getattr(audio.info, "bits_per_sample", 16)

            tags = audio.tags
            if tags:
                # Helper to get first tag value
                def get_tag(keys: List[str]) -> Optional[str]:
                    for k in keys:
                        if k in tags:
                            val = tags[k]
                            if isinstance(val, list) and val:
                                return str(val[0])
                            return str(val)
                    return None

                t = get_tag(["title", "TIT2", "\xa9nam", "TITLE"])
                if t:
                    title = t
                a = get_tag(["artist", "TPE1", "\xa9ART", "ARTIST", "albumartist"])
                if a:
                    artist = a
                al = get_tag(["album", "TALB", "\xa9alb", "ALBUM"])
                if al:
                    album = al
                y = get_tag(["date", "TDRC", "\xa9day", "DATE", "year"])
                if y:
                    year = y[:4]
        except Exception:
            pass

        codec = ext.replace(".", "").upper()
        if codec == "M4A":
            codec = "ALAC" if is_lossless else "AAC"

        return {
            "title": title,
            "artist": artist,
            "album": album,
            "year": year,
            "duration": duration,
            "sample_rate": sample_rate,
            "bits_per_sample": bits_per_sample,
            "channels": channels,
            "bitrate": bitrate,
            "codec": codec,
            "is_lossless": is_lossless,
            "extension": ext,
            "has_cover": self._has_embedded_cover(file_path, ext)
        }

    def _has_embedded_cover(self, file_path: str, ext: str) -> bool:
        try:
            if ext == ".flac":
                audio = FLAC(file_path)
                return bool(audio.pictures)
            elif ext == ".mp3":
                audio = MP3(file_path)
                return bool(audio.tags and audio.tags.getall("APIC"))
            elif ext == ".m4a":
                audio = MP4(file_path)
                return bool(audio.tags and audio.tags.get("covr"))
        except Exception:
            pass
        return False

    def get_embedded_cover(self, track_id: str) -> Optional[tuple[bytes, str]]:
        track = self.tracks.get(track_id)
        if not track:
            return None
        file_path = track["path"]
        ext = track["extension"]
        try:
            if ext == ".flac":
                audio = FLAC(file_path)
                if audio.pictures:
                    pic = audio.pictures[0]
                    return pic.data, pic.mime
            elif ext == ".mp3":
                audio = MP3(file_path)
                if audio.tags:
                    apics = audio.tags.getall("APIC")
                    if apics:
                        return apics[0].data, apics[0].mime
            elif ext == ".m4a":
                audio = MP4(file_path)
                if audio.tags and audio.tags.get("covr"):
                    cov = audio.tags["covr"][0]
                    mime = "image/png" if cov.imageformat == MP4.COVER_FORMAT_PNG else "image/jpeg"
                    return bytes(cov), mime
        except Exception:
            pass
        return None

    def resolve_track(self, title: str, artist: str, album: Optional[str] = None, duration: Optional[float] = None) -> Optional[ResolvedSource]:
        req_tags = get_version_tags(title)
        best_match = None
        highest_score = 0.0

        for track_id, track in self.tracks.items():
            cand_tags = get_version_tags(track["title"])
            if req_tags != cand_tags:
                continue

            t_score = string_similarity(title, track["title"])
            if t_score < 0.82:
                continue

            a_score = string_similarity(artist, track["artist"]) if artist else 0.7
            if artist and a_score < 0.35:
                art_words = [w for w in re.split(r"[\s,]+", artist.lower()) if len(w) >= 2]
                if not any(w in track["artist"].lower() for w in art_words):
                    continue

            # Weighted score: title is 65%, artist is 35%
            score = (t_score * 0.65) + (a_score * 0.35)

            # Bonus for duration match within 5 seconds
            if duration and track["duration"] > 0:
                diff = abs(track["duration"] - duration)
                if diff <= 5:
                    score += 0.08
                elif diff > 18:
                    continue

            # Lossless preference bonus
            if track["is_lossless"]:
                score += 0.05

            if score > highest_score and score >= 0.85:
                highest_score = score
                best_match = track

        if best_match:
            cover_url = f"/api/local/cover/{best_match['id']}" if best_match["has_cover"] else None
            return ResolvedSource(
                provider=self.name,
                priority=self.priority,
                uri=best_match["path"],
                codec=best_match["codec"].lower(),
                is_lossless=best_match["is_lossless"],
                title=best_match["title"],
                artist=best_match["artist"],
                album=best_match["album"],
                duration=best_match["duration"],
                cover_url=cover_url,
                extra_meta={
                    "confidence": round(highest_score, 2),
                    "local_id": best_match["id"],
                    "bits_per_sample": best_match["bits_per_sample"],
                    "sample_rate": best_match["sample_rate"]
                }
            )
        return None

    def search(self, query: str, limit: int = 20) -> List[Dict[str, Any]]:
        norm_q = normalize_text(query)
        if not norm_q:
            return []
        results = []
        for track_id, track in self.tracks.items():
            t_norm = normalize_text(track["title"])
            a_norm = normalize_text(track["artist"])
            al_norm = normalize_text(track["album"])
            if norm_q in t_norm or norm_q in a_norm or norm_q in al_norm:
                results.append(track)
                if len(results) >= limit:
                    break
        return results

    def get_all_tracks(self) -> List[Dict[str, Any]]:
        return list(self.tracks.values())
