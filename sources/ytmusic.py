import re
import sys
import time
import threading
import requests
from pathlib import Path
from typing import Dict, Any, Optional, List

# Add deps directory to sys.path if not present
DEPS_PATH = str(Path(__file__).resolve().parent.parent.parent / "deps")
if DEPS_PATH not in sys.path:
    sys.path.insert(0, DEPS_PATH)

from ytmusicapi import YTMusic
import yt_dlp

from liquid_audio.config import CONFIG_DIR
from liquid_audio.sources.base import BaseAudioProvider, ResolvedSource

class YTMusicProvider(BaseAudioProvider):
    name = "YouTube Music"
    priority = 4

    def __init__(self):
        auth_file = CONFIG_DIR / "ytmusic_auth.json"
        try:
            if auth_file.exists():
                print(f"[YTMusic] Initializing authenticated session from {auth_file}")
                self.yt = YTMusic(str(auth_file))
            else:
                self.yt = YTMusic()
        except Exception as e:
            print(f"[YTMusic] Warning initializing ytmusicapi: {e}")
            try:
                self.yt = YTMusic()
            except Exception:
                self.yt = None

        self._stream_cache: Dict[str, tuple[str, float, str]] = {}  # video_id -> (url, expiry, codec)
        self._video_match_cache: Dict[str, Dict[str, Any]] = {}  # key -> {video_id, title, duration}
        self._video_stream_cache: Dict[str, tuple[Dict[str, Any], float]] = {}  # video_id:height -> (meta, expiry)
        self._visitor_data: Optional[tuple[str, float]] = None  # (visitor_data, expiry)
        self._video_extract_lock = threading.Lock()
        self._ydl_opts = {
            "format": "bestaudio/best",
            "noplaylist": True,
            "quiet": True,
            "skip_download": True,
            "socket_timeout": 10
        }

    def is_available(self) -> bool:
        return True

    def resolve_url_or_id(self, query: str) -> Optional[Dict[str, Any]]:
        query = query.strip()
        vid = None
        # Match youtu.be/<id>, watch?v=<id>, embed/<id>, shorts/<id>
        m = re.search(r"(?:v=|youtu\.be\/|vi\/|embed\/|shorts\/)([a-zA-Z0-9_-]{11})", query)
        if m:
            vid = m.group(1)
        elif len(query) == 11 and re.match(r"^[a-zA-Z0-9_-]{11}$", query):
            vid = query

        if not vid or not self.yt:
            return None

        try:
            data = self.yt.get_song(vid)
            details = data.get("videoDetails", {})
            thumbnails = details.get("thumbnail", {}).get("thumbnails", [])
            cover = thumbnails[-1].get("url") if thumbnails else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
            duration_sec = int(details.get("lengthSeconds", 0) or 0)
            m_sec = duration_sec // 60
            s_sec = duration_sec % 60
            return {
                "id": vid,
                "title": details.get("title", "YouTube Track"),
                "artist": details.get("author", "YouTube"),
                "album": "Single",
                "duration": duration_sec,
                "duration_str": f"{m_sec}:{s_sec:02d}",
                "cover_url": cover,
                "type": "video",
                "is_lossless": False,
                "source": "ytmusic",
                "direct_url_match": True
            }
        except Exception as e:
            print(f"[YTMusic] resolve_url_or_id error for {vid}: {e}")
            return None

    def search(self, query: str, filter_type: Optional[str] = None, limit: int = 25) -> List[Dict[str, Any]]:
        if not self.yt:
            return []

        # Check if query contains an exact URL or Video ID
        exact_item = self.resolve_url_or_id(query)

        # Normalize filter_type: only valid filters accepted by ytmusicapi
        valid_filters = {"albums", "artists", "playlists", "community_playlists", "featured_playlists", "songs", "videos", "podcasts", "episodes"}
        sanitized_filter = filter_type if filter_type in valid_filters else None

        # If query was a URL/ID and we resolved an exact title, search using that title for related tracks
        search_term = exact_item["title"] if (exact_item and ("youtube.com" in query or "youtu.be" in query)) else query

        try:
            res = self.yt.search(search_term, filter=sanitized_filter) if sanitized_filter else self.yt.search(search_term)
            if not res and sanitized_filter:
                # Fallback to search without filter if filter yielded nothing
                res = self.yt.search(search_term)

            formatted = []
            if exact_item:
                formatted.append(exact_item)

            for item in res[:limit]:
                # Avoid duplicate of exact match
                if exact_item and (item.get("videoId") == exact_item["id"] or item.get("title") == exact_item["title"]):
                    continue

                result_type = item.get("resultType", "song")
                
                # Extract cover
                thumbnails = item.get("thumbnails", [])
                cover_url = thumbnails[-1].get("url") if thumbnails else None

                if result_type == "artist":
                    artist_name_val = item.get("title") or item.get("artist") or (item.get("artists") and item["artists"][0].get("name")) or item.get("name") or "Artist"
                    artist_id = item.get("browseId") or item.get("channelId") or (item.get("artists") and item["artists"][0].get("id")) or ""
                    subs = item.get("subscribers")
                    item_title = artist_name_val
                    artist_name = f"Artist • {subs}" if subs else "Artist"
                    item_id = artist_id
                    duration_sec = 0
                    duration_str = ""
                    album_name = ""
                elif result_type == "album":
                    item_title = item.get("title", "")
                    artists = item.get("artists", [])
                    artist_name = ", ".join(a.get("name", "") for a in artists) if artists else (item.get("artist") or "Album")
                    item_id = item.get("browseId", "")
                    duration_sec = 0
                    duration_str = ""
                    album_name = item_title
                elif result_type == "playlist":
                    item_title = item.get("title", "")
                    artist_name = item.get("author") or "Playlist"
                    item_id = item.get("browseId", "")
                    duration_sec = 0
                    duration_str = ""
                    album_name = ""
                else:
                    item_title = item.get("title", "")
                    item_id = item.get("videoId") or item.get("id") or ""
                    artists = item.get("artists", [])
                    artist_name = ", ".join(a.get("name", "") for a in artists) if artists else (item.get("artist") or "YouTube Music")
                    duration_str = item.get("duration", "0:00")
                    duration_sec = self._parse_duration(duration_str)
                    album_info = item.get("album")
                    album_name = album_info.get("name") if isinstance(album_info, dict) else (album_info or "")

                formatted.append({
                    "id": item_id,
                    "title": item_title,
                    "artist": artist_name,
                    "album": album_name,
                    "duration": duration_sec,
                    "duration_str": duration_str,
                    "cover_url": cover_url,
                    "type": result_type,
                    "is_lossless": False,
                    "source": "ytmusic"
                })
            return formatted
        except Exception as e:
            print(f"[YTMusic] Search error: {e}")
            if exact_item:
                return [exact_item]
            return []

    def search_playlists(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        if not self.yt:
            return []

        # Check if query contains an exact playlist ID
        m = re.search(r"[?&]list=([a-zA-Z0-9_-]+)", query)
        if m:
            pl_id = m.group(1)
            try:
                pl_data = self.get_playlist_tracks(pl_id)
                if pl_data and pl_data.get("tracks"):
                    return [{
                        "id": pl_id,
                        "name": pl_data.get("name", "YouTube Playlist"),
                        "description": pl_data.get("description", "Direct URL Match"),
                        "cover_url": pl_data.get("cover_url"),
                        "track_count": len(pl_data.get("tracks", []))
                    }]
            except Exception as e:
                print(f"[YTMusic] Direct playlist parse error: {e}")

        try:
            res = self.yt.search(query, filter="playlists", limit=limit)
            playlists = []
            for item in res[:limit]:
                thumbnails = item.get("thumbnails", [])
                cover_url = thumbnails[-1].get("url") if thumbnails else None
                b_id = item.get("browseId", "")
                clean_id = b_id[2:] if b_id.startswith("VL") else b_id

                author_info = item.get("author")
                author_name = author_info if isinstance(author_info, str) else ", ".join(a.get("name", "") for a in author_info) if isinstance(author_info, list) else ""

                playlists.append({
                    "id": clean_id,
                    "browse_id": b_id,
                    "name": item.get("title", ""),
                    "author": author_name or "YouTube Curator",
                    "description": f"Curated by {author_name or 'YouTube'}",
                    "track_count": item.get("itemCount") or "Multiple",
                    "cover_url": cover_url or "https://images.unsplash.com/photo-1511671782779-c97d3d27a1d4?w=500&q=80",
                    "source": "youtube_online"
                })
            return playlists
        except Exception as e:
            print(f"[YTMusic] Playlist search error: {e}")
            return []

    def get_playlist_tracks(self, playlist_id: str, limit: int = 100) -> Dict[str, Any]:
        if not self.yt:
            return {"name": "Playlist", "tracks": []}
        try:
            clean_id = playlist_id[2:] if playlist_id.startswith("VL") else playlist_id
            data = self.yt.get_playlist(clean_id, limit=limit)
            tracks = []
            for t in data.get("tracks", []):
                artists = t.get("artists", [])
                artist_name = ", ".join(a.get("name", "") for a in artists) if artists else "Unknown Artist"
                thumbnails = t.get("thumbnails", [])
                cover = thumbnails[-1].get("url") if thumbnails else None
                tracks.append({
                    "id": t.get("videoId"),
                    "title": t.get("title", "Unknown Title"),
                    "artist": artist_name,
                    "album": t.get("album", {}).get("name", "") if isinstance(t.get("album"), dict) else "",
                    "duration": float(t.get("duration_seconds", 0) or 0),
                    "cover_url": cover,
                    "source": "ytmusic"
                })

            cover = data.get("thumbnails", [{}])[-1].get("url") if data.get("thumbnails") else None

            return {
                "id": clean_id,
                "name": data.get("title", "YouTube Playlist"),
                "description": data.get("description", "Imported from YouTube Music"),
                "author": data.get("author", {}).get("name", "") if isinstance(data.get("author"), dict) else "",
                "cover_url": cover or "https://images.unsplash.com/photo-1511671782779-c97d3d27a1d4?w=500&q=80",
                "track_count": len(tracks),
                "tracks": tracks
            }
        except Exception as e:
            print(f"[YTMusic] get_playlist_tracks error: {e}")
            return {"name": "Playlist", "tracks": []}

    def get_vibe_radio(self, title: str, artist: str, video_id: Optional[str] = None, limit: int = 25) -> List[Dict[str, Any]]:
        if not self.yt:
            return []
        try:
            vid = video_id if (video_id and len(video_id) == 11) else None
            if not vid and (title or artist):
                clean_q = f"{title} {artist}".strip()
                search_res = self.yt.search(clean_q, filter="songs", limit=1)
                if search_res:
                    vid = search_res[0].get("videoId")

            if not vid:
                return []

            watch = self.yt.get_watch_playlist(videoId=vid, limit=limit)
            tracks = []
            for t in watch.get("tracks", []):
                t_vid = t.get("videoId")
                if t_vid == vid:
                    continue
                artists = t.get("artists", [])
                artist_name = ", ".join(a.get("name", "") for a in artists) if artists else "Unknown Artist"
                thumbnails = t.get("thumbnails", [])
                cover = thumbnails[-1].get("url") if thumbnails else None
                tracks.append({
                    "id": t_vid,
                    "title": t.get("title", "Unknown Title"),
                    "artist": artist_name,
                    "album": t.get("album", {}).get("name", "") if isinstance(t.get("album"), dict) else "",
                    "duration": float(t.get("duration_seconds", 0) or 0),
                    "cover_url": cover,
                    "source": "ytmusic",
                    "vibe_recommended": True
                })
            return tracks
        except Exception as e:
            print(f"[YTMusic] get_vibe_radio error: {e}")
            return []

    def get_home_charts(self) -> Dict[str, Any]:
        if not self.yt:
            return {"trending": [], "quick_picks": []}
        try:
            charts = self.yt.get_charts(country="US")
            trending_songs = []

            vids = charts.get("videos")
            if isinstance(vids, dict):
                songs = vids.get("items", [])
                for s in songs[:20]:
                    thumbnails = s.get("thumbnails", [])
                    cover = thumbnails[-1].get("url") if thumbnails else None
                    artists = s.get("artists", [])
                    artist_name = ", ".join(a.get("name", "") for a in artists) if artists else "Unknown Artist"
                    trending_songs.append({
                        "id": s.get("videoId"),
                        "title": s.get("title"),
                        "artist": artist_name,
                        "cover_url": cover,
                        "type": "song",
                        "source": "ytmusic"
                    })
            elif isinstance(vids, list) and vids:
                pl_id = vids[0].get("playlistId")
                if pl_id:
                    pl_data = self.get_playlist_tracks(pl_id, limit=20)
                    trending_songs = pl_data.get("tracks", [])

            if not trending_songs:
                trending_songs = self.search("Top Hits 2026", filter_type=None, limit=15)

            return {"trending": trending_songs}
        except Exception as e:
            print(f"[YTMusic] Get charts error: {e}")
            fallback_items = self.search("Top Hits 2026", filter_type=None, limit=15)
            return {"trending": fallback_items}

    def get_user_home(self) -> List[Dict[str, Any]]:
        if not self.yt:
            return []
        try:
            home = self.yt.get_home()
            sections = []
            for sec in home:
                title = sec.get("title", "")
                contents = sec.get("contents", [])
                tracks = []
                for item in contents:
                    vid = item.get("videoId")
                    if not vid:
                        continue
                    thumbnails = item.get("thumbnails", [])
                    cover = thumbnails[-1].get("url") if thumbnails else None
                    artists = item.get("artists", [])
                    artist_name = ", ".join(a.get("name", "") for a in artists) if artists else "Unknown Artist"
                    tracks.append({
                        "id": vid,
                        "title": item.get("title", "Unknown Title"),
                        "artist": artist_name,
                        "cover_url": cover,
                        "source": "ytmusic"
                    })
                if tracks:
                    sections.append({
                        "title": title,
                        "tracks": tracks[:15]
                    })
            return sections
        except Exception as e:
            print(f"[YTMusic] get_user_home error: {e}")
            return []

    def get_user_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        if not self.yt:
            return []
        try:
            history = self.yt.get_history()
            tracks = []
            for item in history[:limit]:
                vid = item.get("videoId")
                if not vid:
                    continue
                thumbnails = item.get("thumbnails", [])
                cover = thumbnails[-1].get("url") if thumbnails else None
                artists = item.get("artists", [])
                artist_name = ", ".join(a.get("name", "") for a in artists) if artists else "Unknown Artist"
                tracks.append({
                    "id": vid,
                    "title": item.get("title", "Unknown Title"),
                    "artist": artist_name,
                    "album": item.get("album", {}).get("name", "") if isinstance(item.get("album"), dict) else "",
                    "duration": float(item.get("duration_seconds", 0) or 0),
                    "cover_url": cover,
                    "source": "ytmusic"
                })
            return tracks
        except Exception as e:
            print(f"[YTMusic] get_user_history error: {e}")
            return []

    def get_artist(self, channel_id: str) -> Dict[str, Any]:
        if not self.yt:
            return {}
        try:
            cid = (channel_id or "").strip()
            # If channel_id is not a UC/FE browse ID, resolve it by searching artists
            if not cid or not (cid.startswith("UC") or cid.startswith("FE")):
                search_res = self.yt.search(cid, filter="artists") if cid else []
                if search_res:
                    cid = search_res[0].get("browseId") or (search_res[0].get("artists") and search_res[0]["artists"][0].get("id")) or cid

            raw = self.yt.get_artist(cid) if (cid and (cid.startswith("UC") or cid.startswith("FE"))) else {}
            if not raw:
                # Fallback to search songs for the artist
                fallback_name = channel_id or "Artist"
                search_songs = self.search(f"{fallback_name} songs", filter_type="songs", limit=30)
                return {
                    "id": cid or channel_id,
                    "name": fallback_name,
                    "description": "Artist",
                    "subscribers": "",
                    "cover_url": search_songs[0].get("cover_url") if search_songs else None,
                    "tracks": search_songs
                }

            name = raw.get("name", "Unknown Artist")
            subs = raw.get("subscribers", "")
            desc = raw.get("description", "") or (f"Artist • {subs} subscribers" if subs else "Artist")
            thumbnails = raw.get("thumbnails", [])
            cover_url = thumbnails[-1].get("url") if thumbnails else None

            # Collect songs: try playlist of all songs first, fallback to results
            raw_tracks = []
            if raw.get("songs") and isinstance(raw["songs"], dict):
                browse_id = raw["songs"].get("browseId")
                if browse_id:
                    try:
                        pl = self.yt.get_playlist(browse_id, limit=50)
                        raw_tracks = pl.get("tracks", [])
                    except Exception as e:
                        print(f"[YTMusic] Error fetching artist playlist: {e}")
                if not raw_tracks:
                    raw_tracks = raw["songs"].get("results", [])

            if not raw_tracks:
                raw_tracks = self.search(f"{name} songs", filter_type="songs", limit=30)
                return {
                    "id": cid,
                    "name": name,
                    "description": desc,
                    "subscribers": subs,
                    "cover_url": cover_url,
                    "tracks": raw_tracks
                }

            formatted_tracks = []
            for t in raw_tracks:
                vid = t.get("videoId") or t.get("id")
                if not vid:
                    continue
                t_artists = t.get("artists", [])
                t_artist_name = ", ".join(a.get("name", "") for a in t_artists) if t_artists else name
                t_album = t.get("album", {})
                album_name = t_album.get("name", "") if isinstance(t_album, dict) else (t_album or "")
                duration_str = t.get("duration", "0:00")
                duration_sec = t.get("duration_seconds") or self._parse_duration(duration_str)
                t_thumbs = t.get("thumbnails", [])
                t_cover = t_thumbs[-1].get("url") if t_thumbs else cover_url

                formatted_tracks.append({
                    "id": vid,
                    "title": t.get("title", "Unknown"),
                    "artist": t_artist_name,
                    "album": album_name,
                    "duration": duration_sec,
                    "duration_str": duration_str,
                    "cover_url": t_cover,
                    "type": "song",
                    "is_lossless": False,
                    "source": "ytmusic"
                })

            return {
                "id": cid,
                "name": name,
                "description": desc,
                "subscribers": subs,
                "cover_url": cover_url,
                "tracks": formatted_tracks
            }
        except Exception as e:
            print(f"[YTMusic] Get artist error: {e}")
            fallback_songs = self.search(f"{channel_id} songs", filter_type="songs", limit=25)
            return {
                "id": channel_id,
                "name": channel_id,
                "description": "Artist",
                "subscribers": "",
                "cover_url": fallback_songs[0].get("cover_url") if fallback_songs else None,
                "tracks": fallback_songs
            }

    def get_album(self, browse_id: str) -> Dict[str, Any]:
        if not self.yt:
            return {}
        try:
            album_data = self.yt.get_album(browse_id)
            thumbs = album_data.get("thumbnails") or []
            cover_url = thumbs[-1].get("url") if thumbs else None
            album_title = album_data.get("title") or "Album"
            album_artist = ", ".join(a.get("name", "") for a in (album_data.get("artists") or [])) or "Unknown Artist"
            tracks = []
            for t in album_data.get("tracks") or []:
                vid = t.get("videoId")
                if not vid:
                    continue
                t_artists = t.get("artists") or []
                t_artist_name = ", ".join(a.get("name", "") for a in t_artists) if t_artists else album_artist
                duration_str = t.get("duration") or "0:00"
                tracks.append({
                    "id": vid,
                    "title": t.get("title") or "Unknown Track",
                    "artist": t_artist_name,
                    "album": album_title,
                    "duration": t.get("duration_seconds") or self._parse_duration(duration_str),
                    "duration_str": duration_str,
                    "cover_url": cover_url,
                    "type": "song",
                    "is_lossless": False,
                    "source": "ytmusic"
                })
            return {
                "title": album_title,
                "artist": album_artist,
                "year": album_data.get("year"),
                "cover_url": cover_url,
                "tracks": tracks
            }
        except Exception as e:
            print(f"[YTMusic] Get album error: {e}")
            return {}

    _VISIONOS_UA = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 15_7_3) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15"
    )

    def _get_visitor_data(self) -> str:
        """Return cached YouTube visitorData (24h TTL) for InnerTube player requests."""
        now = time.time()
        if self._visitor_data and now < self._visitor_data[1]:
            return self._visitor_data[0]
        vd = ""
        if self.yt is not None:
            vd = ((getattr(self.yt, "context", None) or {}).get("client") or {}).get("visitorData") or ""
        if not vd:
            try:
                r = requests.get(
                    "https://music.youtube.com",
                    headers={"User-Agent": self._VISIONOS_UA, "Cookie": "SOCS=CAISAiAD"},
                    timeout=4,
                )
                yec = r.cookies.get("__Secure-YEC")
                if yec:
                    vd = yec
                else:
                    m = re.search(r'"VISITOR_DATA":"([^"]+)"', r.text)
                    if m:
                        vd = m.group(1)
            except Exception:
                pass
        if vd:
            self._visitor_data = (vd, now + 86400)
        return vd

    def _innertube_visionos_player(self, video_id: str) -> Optional[Dict[str, Any]]:
        """Fast-path InnerTube /player call using VISIONOS client for unciphered URLs."""
        if not video_id or not re.match(r"^[a-zA-Z0-9_-]{11}$", video_id):
            return None
        visitor_data = self._get_visitor_data()
        client_ctx: Dict[str, Any] = {
            "clientName": "VISIONOS",
            "clientVersion": "1.02",
            "deviceMake": "Apple",
            "deviceModel": "RealityDevice17,1",
            "userAgent": self._VISIONOS_UA,
            "osName": "visionOS",
            "osVersion": "26.5.23O471",
            "hl": "en",
            "gl": "US",
        }
        if visitor_data:
            client_ctx["visitorData"] = visitor_data
        payload = {
            "context": {"client": client_ctx},
            "videoId": video_id,
            "contentCheckOk": True,
            "racyCheckOk": True,
        }
        headers = {
            "User-Agent": self._VISIONOS_UA,
            "X-YouTube-Client-Name": "101",
            "X-YouTube-Client-Version": "1.02",
            "Origin": "https://www.youtube.com",
        }
        if visitor_data:
            headers["X-Goog-Visitor-Id"] = visitor_data
        try:
            resp = requests.post(
                "https://www.youtube.com/youtubei/v1/player?prettyPrint=false",
                json=payload,
                headers=headers,
                timeout=4,
            )
            resp.raise_for_status()
            data = resp.json()
            if (data.get("playabilityStatus") or {}).get("status") != "OK":
                return None
            if not (data.get("streamingData") or {}).get("adaptiveFormats"):
                return None
            return data
        except Exception:
            return None

    @staticmethod
    def _video_sort_key(f: Dict[str, Any], is_avc1: bool) -> tuple:
        """Prefer AVC1 and <=30fps (lowest fps >= 24) to avoid 60fps software-decode lag."""
        fps = float(f.get("fps") or 30)
        fps_ok = 1 if fps <= 30 else 0
        fps_pref = -fps if fps >= 24 else -(1000.0 + fps)
        return (
            1 if is_avc1 else 0,
            fps_ok,
            int(f.get("height") or 0),
            fps_pref,
            float(f.get("tbr") or f.get("averageBitrate") or f.get("bitrate") or 0),
        )

    def resolve_stream_url(self, video_id: str) -> tuple[str, str]:
        # Check in-memory cache
        now = time.time()
        if video_id in self._stream_cache:
            url, expiry, codec = self._stream_cache[video_id]
            if now < expiry:
                return url, codec

        # Fast-path: VISIONOS InnerTube /player (unciphered, no JS challenge)
        data = self._innertube_visionos_player(video_id)
        if data:
            formats = (data.get("streamingData") or {}).get("adaptiveFormats") or []
            for itag in (251, 140, 139):
                fmt = next((f for f in formats if f.get("itag") == itag and f.get("url")), None)
                if fmt:
                    stream_url = fmt["url"]
                    codec = "opus" if itag == 251 else "mp4a"
                    self._stream_cache[video_id] = (stream_url, now + 10800, codec)
                    return stream_url, codec

        video_url = f"https://www.youtube.com/watch?v={video_id}"
        with yt_dlp.YoutubeDL(self._ydl_opts) as ydl:
            info = ydl.extract_info(video_url, download=False)
            stream_url = info.get("url")
            codec = info.get("acodec", "opus")
            # Cache for 3 hours
            self._stream_cache[video_id] = (stream_url, now + 10800, codec)
            return stream_url, codec

    def resolve_music_video(
        self,
        title: str,
        artist: str = "",
        track_id: Optional[str] = None,
        track_type: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        clean_id = str(track_id or "").strip()
        is_yt_id = bool(len(clean_id) == 11 and re.match(r"^[a-zA-Z0-9_-]{11}$", clean_id))

        if track_type == "video" and is_yt_id:
            return {"video_id": clean_id, "title": title, "artist": artist, "duration": 0.0}

        cache_key = f"{clean_id}::{(title or '').lower()}::{(artist or '').lower()}"
        if cache_key in self._video_match_cache:
            return self._video_match_cache[cache_key]

        clean_title = re.sub(r"\(From\s+.*?\)|\[From\s+.*?\]|\(feat\..*?\)|\[feat\..*?\]", "", title or "", flags=re.I).strip()
        artist_lower = (artist or "").strip().lower()
        clean_artist = "" if not artist or artist_lower in {"unknown artist", "youtube music", "local storage", "artist name", "artist"} else artist.split(",")[0].strip()
        query = f"{clean_artist} {clean_title}".strip() or title or ""

        def _title_tokens(s: str) -> set:
            cleaned = re.sub(r"[^\w\s]", " ", (s or "").lower())
            cleaned = cleaned.replace("_", " ")
            stop = {
                "official", "music", "video", "audio", "lyrics", "lyric", "hd", "4k",
                "ft", "feat", "by", "the", "a", "an", "full", "song", "version", "ver",
                "english", "japanese", "korean", "spanish", "french", "german", "italian", "chinese", "russian"
            }
            return {w for w in cleaned.split() if len(w) > 1 and w not in stop}

        def _raw_tokens(s: str) -> set:
            cleaned = re.sub(r"[^\w\s]", " ", (s or "").lower()).replace("_", " ")
            return {w for w in cleaned.split() if w}

        def _score_best_python(cands: List[Dict[str, Any]]) -> Optional[int]:
            primary_part = re.split(r"[\(\[\|\-]", clean_title)[0].strip() or clean_title
            target_tokens = _title_tokens(clean_title)
            use_raw = not target_tokens
            if use_raw:
                target_tokens = _raw_tokens(clean_title)
                primary_tokens = _raw_tokens(primary_part) or target_tokens
            else:
                primary_tokens = _title_tokens(primary_part) or target_tokens
            artist_tokens = _title_tokens(clean_artist) if clean_artist else set()
            q_words = set(re.findall(r"[a-z0-9]+", (title or "").lower()))
            skip_words = ("reaction", "tutorial", "karaoke", "slowed", "reverb", "instrumental", "cover", "shorts", "short")

            best_idx = None
            best_score = (-1, -1, -1, -1, -1)
            for idx, cand in enumerate(cands):
                cid = str(cand.get("id") or "")
                if len(cid) != 11:
                    continue
                c_title = cand.get("title") or ""
                c_lower = c_title.lower()
                c_words = set(re.findall(r"[a-z0-9]+", c_lower))
                if any(sw in c_words and sw not in q_words for sw in skip_words):
                    continue

                cand_title_tokens = _raw_tokens(c_title) if use_raw else _title_tokens(c_title)
                cand_artist_tokens = _title_tokens(cand.get("artist") or "")
                cand_all_tokens = cand_title_tokens | cand_artist_tokens
                eff_primary = (primary_tokens - artist_tokens) or primary_tokens
                p_overlap = (len(eff_primary & cand_title_tokens) / len(eff_primary)) if eff_primary else 0.0
                t_overlap = (len(target_tokens & cand_title_tokens) / len(target_tokens)) if target_tokens else 0.0
                if p_overlap < 0.5 or t_overlap < 0.34:
                    continue

                if artist_tokens:
                    direct_ov = len(artist_tokens & cand_artist_tokens) / len(artist_tokens)
                    any_ov = len(artist_tokens & cand_all_tokens) / len(artist_tokens)
                    if direct_ov > 0.0:
                        artist_tier = 3
                        a_ov = direct_ov
                    elif any_ov > 0.0 and p_overlap >= 0.75:
                        artist_tier = 2
                        a_ov = any_ov
                    else:
                        continue
                else:
                    artist_tier = 2
                    a_ov = 1.0

                official_bonus = 1 if "official" in c_lower else 0
                score = (artist_tier, int(a_ov * 100), int(p_overlap * 100), int(t_overlap * 100), official_bonus)
                if score > best_score:
                    best_score = score
                    best_idx = idx
            return best_idx

        chosen = None
        if query and self.yt:
            vids = self.search(query, filter_type="videos", limit=8)
            if is_yt_id:
                for cand in vids:
                    if str(cand.get("id") or "") == clean_id:
                        chosen = {
                            "video_id": clean_id,
                            "title": cand.get("title", title),
                            "artist": cand.get("artist", artist),
                            "duration": float(cand.get("duration") or 0.0)
                        }
                        break

            if not chosen:
                secondary_query = f"{clean_artist} {clean_title} official music video".strip()
                sec_vids = self.search(secondary_query, filter_type="videos", limit=8)
                combined = []
                seen_ids = set()
                for cand in (vids + sec_vids):
                    cid = str(cand.get("id") or "")
                    if cid and cid not in seen_ids:
                        seen_ids.add(cid)
                        combined.append(cand)

                best_idx = None
                try:
                    from liquid_audio.rust_video_lib import score_best_video_candidate
                    rust_cands = [
                        (
                            str(c.get("id") or ""),
                            str(c.get("title") or ""),
                            str(c.get("artist") or ""),
                            float(c.get("duration") or 0.0),
                        )
                        for c in combined
                    ]
                    best_idx = score_best_video_candidate(title or "", artist or "", rust_cands)
                except Exception:
                    best_idx = _score_best_python(combined)

                if best_idx is not None and 0 <= best_idx < len(combined):
                    best_cand = combined[best_idx]
                    chosen = {
                        "video_id": str(best_cand.get("id") or ""),
                        "title": best_cand.get("title", title),
                        "artist": best_cand.get("artist", artist),
                        "duration": float(best_cand.get("duration") or 0.0)
                    }

        if not chosen and is_yt_id:
            chosen = {"video_id": clean_id, "title": title, "artist": artist, "duration": 0.0}

        if chosen:
            self._video_match_cache[cache_key] = chosen
        return chosen

    def resolve_video_bundle(self, video_id: str, force_refresh: bool = False) -> Dict[str, Any]:
        """Extract audio + all MP4 AVC1 video heights (360/480/720) in one single yt-dlp call."""
        if not video_id:
            return {}
        with self._video_extract_lock:
            now = time.time()
            cached_videos = {}
            all_cached = not force_refresh
            for h in (360, 480, 720):
                ck = f"{video_id}:{h}"
                if ck in self._video_stream_cache and now < self._video_stream_cache[ck][1]:
                    cached_videos[h] = self._video_stream_cache[ck][0]
                else:
                    all_cached = False
            cached_audio = self._stream_cache.get(video_id)
            audio_valid = bool(cached_audio and now < cached_audio[1])
            if all_cached and audio_valid:
                return {"audio_url": cached_audio[0], "audio_codec": cached_audio[2], "videos": cached_videos}

            # Fast-path: VISIONOS InnerTube /player
            data = self._innertube_visionos_player(video_id)
            if data:
                formats = (data.get("streamingData") or {}).get("adaptiveFormats") or []
                audio_url = None
                audio_codec = "opus"
                for itag in (251, 140, 139):
                    fmt = next((f for f in formats if f.get("itag") == itag and f.get("url")), None)
                    if fmt:
                        audio_url = fmt["url"]
                        audio_codec = "opus" if itag == 251 else "mp4a"
                        break

                mp4_avc1 = [
                    f for f in formats
                    if f.get("url")
                    and str(f.get("mimeType") or "").startswith("video/mp4")
                    and "avc1" in str(f.get("mimeType") or "")
                    and f.get("height")
                ]
                videos_out: Dict[int, Dict[str, Any]] = {}
                for cap in (360, 480, 720):
                    fitting = [f for f in mp4_avc1 if (f.get("height") or 0) <= cap]
                    if not fitting:
                        fitting = [f for f in mp4_avc1 if (f.get("height") or 0) <= 720] or mp4_avc1
                    if not fitting:
                        continue
                    fitting.sort(key=lambda f: self._video_sort_key(f, True), reverse=True)
                    chosen_f = fitting[0]
                    meta = {
                        "url": chosen_f["url"],
                        "mime": "video/mp4",
                        "headers": {"User-Agent": self._VISIONOS_UA},
                        "height": chosen_f.get("height"),
                    }
                    videos_out[cap] = meta

                if audio_url and videos_out:
                    self._stream_cache[video_id] = (audio_url, now + 7200, audio_codec)
                    for cap, meta in videos_out.items():
                        self._video_stream_cache[f"{video_id}:{cap}"] = (meta, now + 7200)
                    return {"audio_url": audio_url, "audio_codec": audio_codec, "videos": videos_out}

            video_url = f"https://www.youtube.com/watch?v={video_id}"
            opts = {
                "noplaylist": True,
                "quiet": True,
                "skip_download": True,
                "socket_timeout": 10
            }
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(video_url, download=False)
                formats = info.get("formats") or []
                default_headers = info.get("http_headers") or {}

                # Best direct HTTPS audio format
                audio_cands = [
                    f for f in formats
                    if f.get("url") and f.get("acodec") not in (None, "none")
                    and f.get("vcodec") in (None, "none")
                    and str(f.get("protocol") or "").startswith("http")
                    and "m3u8" not in str(f.get("protocol") or "")
                ]
                audio_url = None
                audio_codec = "opus"
                if audio_cands:
                    audio_cands.sort(
                        key=lambda f: (1 if "opus" in str(f.get("acodec")) else 0, float(f.get("abr") or f.get("tbr") or 0)),
                        reverse=True
                    )
                    best_a = audio_cands[0]
                    audio_url = best_a.get("url")
                    audio_codec = str(best_a.get("acodec") or "opus").split(".")[0]
                    self._stream_cache[video_id] = (audio_url, now + 7200, audio_codec)

                # Progressive HTTPS MP4 video formats sorted once, then assigned per height cap
                mp4_https = [
                    f for f in formats
                    if f.get("url") and f.get("ext") == "mp4"
                    and f.get("vcodec") not in (None, "none")
                    and str(f.get("protocol") or "") == "https"
                ]
                videos_out: Dict[int, Dict[str, Any]] = {}
                for cap in (360, 480, 720):
                    fitting = [f for f in mp4_https if (f.get("height") or 0) <= cap]
                    if not fitting:
                        fitting = [f for f in mp4_https if (f.get("height") or 0) <= 720] or mp4_https
                    if not fitting:
                        continue
                    fitting.sort(
                        key=lambda f: self._video_sort_key(
                            f, str(f.get("vcodec") or "").startswith("avc1")
                        ),
                        reverse=True
                    )
                    chosen_f = fitting[0]
                    meta = {
                        "url": chosen_f["url"],
                        "mime": "video/mp4",
                        "headers": chosen_f.get("http_headers") or default_headers,
                        "height": chosen_f.get("height")
                    }
                    self._video_stream_cache[f"{video_id}:{cap}"] = (meta, now + 7200)
                    videos_out[cap] = meta

                return {"audio_url": audio_url, "audio_codec": audio_codec, "videos": videos_out}
            except Exception as e:
                print(f"[YTMusic] Failed extracting video bundle for {video_id}: {e}")
                return {}

    def resolve_video_stream_url(self, video_id: str, max_height: int = 480, force_refresh: bool = False) -> Optional[Dict[str, Any]]:
        if not video_id:
            return None
        now = time.time()
        cap = 360 if max_height <= 360 else (480 if max_height <= 480 else 720)
        cache_key = f"{video_id}:{cap}"
        if not force_refresh and cache_key in self._video_stream_cache:
            meta, expiry = self._video_stream_cache[cache_key]
            if now < expiry:
                return meta

        bundle = self.resolve_video_bundle(video_id, force_refresh=force_refresh)
        return (bundle.get("videos") or {}).get(cap)

    def resolve_track(self, title: str, artist: str, album: Optional[str] = None, duration: Optional[float] = None) -> Optional[ResolvedSource]:
        query = f"{artist} - {title}"
        results = self.search(query, filter_type="songs", limit=5)
        if not results:
            results = self.search(title, filter_type="songs", limit=5)
        if not results:
            return None

        candidates = [r for r in (results or []) if r.get("id") and len(str(r.get("id"))) == 11]
        if not candidates:
            return None

        top = candidates[0]
        video_id = top["id"]
        try:
            stream_url, codec = self.resolve_stream_url(video_id)
            return ResolvedSource(
                provider=self.name,
                priority=self.priority,
                uri=stream_url,
                codec=codec,
                is_lossless=False,
                title=top["title"],
                artist=top["artist"],
                album=top.get("album", album or ""),
                duration=top.get("duration", duration or 0.0),
                cover_url=top.get("cover_url"),
                extra_meta={"video_id": video_id}
            )
        except Exception as e:
            print(f"[YTMusic] Failed resolving stream URL for {video_id}: {e}")
            return None

    def _parse_duration(self, duration_str: str) -> float:
        if not duration_str or not isinstance(duration_str, str):
            return 0.0
        parts = duration_str.split(":")
        try:
            if len(parts) == 3:
                return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
            elif len(parts) == 2:
                return int(parts[0]) * 60 + int(parts[1])
            return float(parts[0])
        except ValueError:
            return 0.0
