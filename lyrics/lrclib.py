import re
import json
import hashlib
import requests
from pathlib import Path
from typing import Dict, Any, Optional, List

from liquid_audio.config import CACHE_DIR

LYRICS_CACHE_DIR = CACHE_DIR / "lyrics"
LYRICS_CACHE_DIR.mkdir(parents=True, exist_ok=True)

class LRCLibClient:
    BASE_URL = "https://lrclib.net/api"
    UNISON_URL = "https://unison.betterlyrics.org/lyrics"
    HEADERS = {
        "User-Agent": "LiquidAudio/1.0.0 (https://github.com/liquid-audio; contact: liquid-audio@desktop.app)"
    }

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update(self.HEADERS)

    def _get_cache_path(self, title: str, artist: str, duration: Optional[float] = None) -> Path:
        dur_bucket = int(round(duration / 5.0) * 5) if duration and duration > 0 else 0
        key = f"v2_{artist.lower()}__{title.lower()}__{dur_bucket}"
        filename = hashlib.sha256(key.encode("utf-8")).hexdigest() + ".json"
        return LYRICS_CACHE_DIR / filename

    def get_lyrics(self, title: str, artist: str, album: Optional[str] = None, duration: Optional[float] = None, local_path: Optional[str] = None) -> Dict[str, Any]:
        cache_path = self._get_cache_path(title, artist, duration)
        if cache_path.exists():
            try:
                with open(cache_path, "r", encoding="utf-8") as f:
                    cached = json.load(f)
                    if "varieties" in cached and cached["varieties"]:
                        return cached
            except Exception:
                pass

        exact_res = self._fetch_exact(title, artist, album, duration)
        search_results = self._fetch_search(title, artist)
        unison_res = self._fetch_unison(title, artist, album, duration)

        embedded_lyrics = None
        if local_path and Path(local_path).exists():
            embedded_lyrics = self._extract_embedded_lyrics(local_path)

        parsed = self._process_varieties(exact_res, search_results, embedded_lyrics, title, artist, duration, unison=unison_res)
        
        # Save cache
        try:
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump(parsed, f, indent=2)
        except Exception:
            pass

        return parsed

    def _fetch_exact(self, title: str, artist: str, album: Optional[str], duration: Optional[float]) -> Optional[Dict[str, Any]]:
        params = {
            "track_name": title,
            "artist_name": artist
        }
        if album:
            params["album_name"] = album
        if duration and duration > 0:
            params["duration"] = int(round(duration))

        try:
            r = self.session.get(f"{self.BASE_URL}/get", params=params, timeout=5)
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        return None

    def _fetch_search(self, title: str, artist: str) -> List[Dict[str, Any]]:
        clean_title = re.sub(r"\(feat\..*?\)|\[feat\..*?\]|\(From\s+.*?\)|\[From\s+.*?\]", "", title, flags=re.I).strip()
        query = f"{artist} {clean_title}".strip()
        try:
            r = self.session.get(f"{self.BASE_URL}/search", params={"q": query}, timeout=6)
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, list) and data:
                    return data
        except Exception:
            pass

        if not clean_title or query == clean_title:
            return []

        # Try title only
        try:
            r = self.session.get(f"{self.BASE_URL}/search", params={"q": clean_title}, timeout=5)
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, list):
                    return data
        except Exception:
            pass

        return []

    def _fetch_unison(self, title: str, artist: str, album: Optional[str], duration: Optional[float]) -> Optional[Dict[str, Any]]:
        params: Dict[str, Any] = {
            "song": title,
            "artist": artist,
        }
        if album:
            params["album"] = album
        if duration and duration > 0:
            params["duration"] = int(round(duration))

        try:
            r = self.session.get(self.UNISON_URL, params=params, timeout=4)
            if r.status_code == 200:
                payload = r.json()
                data = payload.get("data") if isinstance(payload, dict) else None
                if isinstance(data, dict) and data.get("lyrics"):
                    return {
                        "format": str(data.get("format") or "").lower(),
                        "lyrics": str(data.get("lyrics") or ""),
                        "sync_type": data.get("syncType"),
                    }
        except Exception:
            pass
        return None

    def _extract_embedded_lyrics(self, path_str: str) -> Optional[str]:
        try:
            import mutagen
            audio = mutagen.File(path_str)
            if audio is None:
                return None
            
            # ID3 tags
            for key in audio.keys():
                if key.startswith("USLT") or key.startswith("SYLT") or "lyrics" in key.lower():
                    val = audio[key]
                    if hasattr(val, "text"):
                        if isinstance(val.text, list):
                            parts = []
                            for item in val.text:
                                if isinstance(item, tuple) and item:
                                    parts.append(str(item[0]))
                                else:
                                    parts.append(str(item))
                            text = "\n".join(parts).strip()
                            if text:
                                return text
                        else:
                            text = str(val.text).strip()
                            if text:
                                return text
                    else:
                        text = str(val).strip()
                        if text:
                            return text

            # FLAC / Vorbis comments
            for key in ["lyrics", "unsyncedlyrics"]:
                if key in audio:
                    val = audio[key]
                    return "\n".join(val) if isinstance(val, list) else str(val)
        except Exception:
            pass
        return None

    def _process_varieties(self, exact: Optional[Dict[str, Any]], search_list: List[Dict[str, Any]], embedded: Optional[str], title: str, artist: str, duration: Optional[float] = None, unison: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        varieties: List[Dict[str, Any]] = []
        seen_plain_hashes = set()
        seen_synced_hashes = set()

        if search_list:
            clean_artist = re.split(r"[,&/]+", artist or "")[0].strip()
            artist_lower = clean_artist.lower()
            artist_tokens = [w for w in re.findall(r"\w+", artist_lower) if len(w) >= 2]
            check_artist = bool(artist_tokens) and artist_lower not in {"unknown artist", "youtube music", "local storage", "artist"}
            clean_title_base = re.sub(r"\(feat\..*?\)|\[feat\..*?\]|\(From\s+.*?\)|\[From\s+.*?\]", "", title or "", flags=re.I).strip()
            title_tokens = {w for w in re.findall(r"\w+", clean_title_base.lower()) if len(w) >= 2}

            filtered_search = []
            for c in search_list:
                if not isinstance(c, dict):
                    continue
                c_track_l = (c.get("trackName") or "").lower()
                c_artist_l = (c.get("artistName") or "").lower()
                if check_artist:
                    c_art_words = set(re.findall(r"\w+", c_artist_l)) | set(re.findall(r"\w+", c_track_l))
                    if not any(t in c_art_words for t in artist_tokens):
                        continue
                if title_tokens:
                    c_title_words = set(re.findall(r"\w+", c_track_l))
                    if not (title_tokens & c_title_words):
                        continue
                c_dur = float(c.get("duration") or 0)
                if duration and duration > 0 and c_dur > 0 and abs(c_dur - float(duration)) > 15.0:
                    continue
                filtered_search.append(c)
            search_list = filtered_search

        if search_list and duration and duration > 0:
            search_list = sorted(
                search_list,
                key=lambda c: (
                    0 if c.get("syncedLyrics") else 1,
                    abs(float(c.get("duration") or 0) - float(duration)) if c.get("duration") else 9999.0,
                ),
            )

        candidates: List[Dict[str, Any]] = []
        if exact:
            candidates.append(exact)
        candidates.extend(search_list)

        is_instrumental = bool(exact and exact.get("instrumental"))

        synced_count = 0
        plain_count = 0

        for cand in candidates:
            if not isinstance(cand, dict):
                continue
            if cand.get("instrumental"):
                is_instrumental = True
                continue

            synced_raw = cand.get("syncedLyrics")
            plain_raw = cand.get("plainLyrics")
            c_track = cand.get("trackName") or title
            c_artist = cand.get("artistName") or artist

            # Process Synced Variety
            if synced_raw:
                sync_hash = hashlib.md5(synced_raw.strip().encode("utf-8")).hexdigest()
                if sync_hash not in seen_synced_hashes:
                    seen_synced_hashes.add(sync_hash)
                    lines = self.parse_lrc(synced_raw)
                    if lines:
                        synced_count += 1
                        label = f"Synced Karaoke (v{synced_count})" if synced_count > 1 else "Synced Karaoke (Primary)"
                        if c_artist and c_artist.lower() != artist.lower():
                            label += f" - {c_artist}"
                        plain_text = plain_raw or "\n".join(l["text"] for l in lines)
                        varieties.append({
                            "id": f"synced-{synced_count}",
                            "label": label,
                            "type": "synced",
                            "lines": lines,
                            "plain": plain_text,
                            "source": "LRCLIB Synced"
                        })

            # Process Plain Reading Variety
            if plain_raw:
                plain_clean = plain_raw.strip()
                p_hash = hashlib.md5(plain_clean.encode("utf-8")).hexdigest()
                if p_hash not in seen_plain_hashes:
                    seen_plain_hashes.add(p_hash)
                    plain_count += 1
                    label = f"Full Reading Sheet (v{plain_count})" if plain_count > 1 else "Full Reading Sheet"
                    if c_artist and c_artist.lower() != artist.lower():
                        label += f" - {c_artist}"
                    varieties.append({
                        "id": f"plain-{plain_count}",
                        "label": label,
                        "type": "plain",
                        "lines": [],
                        "plain": plain_clean,
                        "source": "LRCLIB Plain"
                    })

        # Add Unison lyrics if found
        if unison and unison.get("lyrics"):
            u_fmt = unison.get("format")
            u_raw = unison["lyrics"].strip()
            if u_fmt == "lrc" and u_raw:
                u_hash = hashlib.md5(u_raw.encode("utf-8")).hexdigest()
                if u_hash not in seen_synced_hashes:
                    seen_synced_hashes.add(u_hash)
                    u_lines = self.parse_lrc(u_raw)
                    if u_lines:
                        synced_count += 1
                        varieties.append({
                            "id": f"synced-{synced_count}",
                            "label": "Synced Karaoke (Unison)",
                            "type": "synced",
                            "lines": u_lines,
                            "plain": "\n".join(l["text"] for l in u_lines),
                            "source": "Unison Synced"
                        })
            elif u_fmt == "plain" and u_raw:
                u_hash = hashlib.md5(u_raw.encode("utf-8")).hexdigest()
                if u_hash not in seen_plain_hashes:
                    seen_plain_hashes.add(u_hash)
                    plain_count += 1
                    varieties.append({
                        "id": f"plain-{plain_count}",
                        "label": "Full Reading Sheet (Unison)",
                        "type": "plain",
                        "lines": [],
                        "plain": u_raw,
                        "source": "Unison Plain"
                    })

        # Add Embedded tag lyrics if found
        if embedded and embedded.strip():
            emb_hash = hashlib.md5(embedded.strip().encode("utf-8")).hexdigest()
            if emb_hash not in seen_plain_hashes:
                seen_plain_hashes.add(emb_hash)
                varieties.insert(0, {
                    "id": "embedded-local",
                    "label": "Embedded Local File Lyrics",
                    "type": "plain",
                    "lines": [],
                    "plain": embedded.strip(),
                    "source": "Local Metadata"
                })

        if is_instrumental and not varieties:
            return {
                "synced": False,
                "lines": [],
                "plain": "♪ Instrumental Piece - No Lyrics ♪",
                "instrumental": True,
                "varieties": []
            }

        if not varieties:
            return {
                "synced": False,
                "lines": [],
                "plain": "No lyrics found for this track.",
                "instrumental": False,
                "varieties": []
            }

        # Primary default is the first synced variety, or the first variety
        primary = next((v for v in varieties if v["type"] == "synced"), varieties[0])

        return {
            "synced": primary["type"] == "synced",
            "lines": primary["lines"],
            "plain": primary["plain"],
            "instrumental": False,
            "active_variety_id": primary["id"],
            "varieties": varieties
        }

    @staticmethod
    def parse_lrc(lrc_text: str) -> List[Dict[str, Any]]:
        offset_pattern = re.compile(r"^\[offset:\s*([+-]?\d+(?:\.\d+)?)\s*\]$", re.I)
        ts_pattern = re.compile(r"\[(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?\]")
        word_stamp_re = re.compile(r"<\d{1,2}:\d{2}(?:\.\d{1,3})?>")
        offset_ms = 0.0
        lines = []
        for line in lrc_text.splitlines():
            line = line.strip()
            off_match = offset_pattern.match(line)
            if off_match:
                try:
                    offset_ms = float(off_match.group(1))
                except ValueError:
                    offset_ms = 0.0
                continue
            timestamps = ts_pattern.findall(line)
            if timestamps:
                text = word_stamp_re.sub("", ts_pattern.sub("", line)).strip()
                for min_str, sec_str, ms_str in timestamps:
                    minutes = int(min_str)
                    seconds = int(sec_str)
                    ms = int(ms_str.ljust(3, "0")[:3]) if ms_str else 0
                    time_sec = round(minutes * 60 + seconds + ms / 1000.0, 2)
                    lines.append({"time": time_sec, "text": text})
        if offset_ms != 0.0:
            offset_sec = offset_ms / 1000.0
            for item in lines:
                item["time"] = max(0.0, round(item["time"] - offset_sec, 2))
        lines.sort(key=lambda x: x["time"])
        return lines

lrclib_client = LRCLibClient()
